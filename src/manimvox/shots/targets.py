"""Where a shot renders (issue #91 section 4.2; experimental, feature "shots"), looked up by name like engines.

The engine says how a shot is drawn; the target says where. `local` runs the engine on this machine. `flamenco`
sends the job to a Flamenco render farm the user runs (see flamenco.py). Previews and drafts render here unless told
otherwise; series.json's shots.where says where a final renders.

A target that sends the scene and the project's files off this machine is `remote`, and rendering on it asks first:
the question starts "Send shot", and only --yes, MANIMVOX_ALLOW_UPLOAD=1 or an agent tool's allow_upload answers it,
never MANIMVOX_ASSUME_YES. Before it asks, it says how many frames will render and, from this project's earlier
renders, about how long they take."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .engines import Job, RenderEngine


class UnknownTarget(ValueError):
    pass


@dataclass(frozen=True)
class TargetStatus:
    ready: bool
    detail: str  # what it is and where, or why it cannot render and what to do


@dataclass(frozen=True)
class Estimate:
    """How much rendering a job is: its frames and, when this project has timed one like it, about how long."""
    frames: int
    seconds: float | None  # all the frames on one machine, from an earlier render of this project; None if none
    measured: str = ""  # where that render ran, such as "local"
    price: Price | None = None  # what the target charges, for a cloud GPU

    def text(self) -> str:
        frames = f"{self.frames} frame{'s' if self.frames != 1 else ''}"
        if self.seconds is None:
            said = f"{frames}; no frame like these has been timed in this project yet"
        else:
            where = "this machine" if self.measured == "local" else self.measured
            said = (f"{frames}, about {_duration(self.seconds)} of rendering for one machine as timed on {where} "
                    "(a farm's workers share it)")
        if self.price is None:
            return said
        said += f"; {self.price.what} at ${self.price.per_hour:.2f} an hour each, billed by the second"
        if self.seconds is None:
            said += ", so the total is not known before it runs"
        else:  # GPU time is what is paid for, however many GPUs share it
            said += (f": about ${self.price.per_hour * self.seconds / 3600:.2f} if a {self.price.gpu} is as quick as "
                     f"{'this machine' if self.measured == 'local' else self.measured} (it is usually quicker), plus "
                     "each GPU's start-up and the image's first build")
        if self.price.limit:
            said += f"; {self.price.limit}"
        return said


@dataclass(frozen=True)
class Price:
    gpu: str  # such as L40S
    per_hour: float  # US dollars for one GPU
    what: str  # how many, where: "up to 10 L40S GPUs on Modal"
    limit: str = ""  # what bounds the cost of a GPU that hangs


@dataclass
class Usage:
    """What a render on rented GPUs used, added up as its calls come back. The seconds are measured in each call, so
    they are close to what is billed, not the bill itself."""
    gpu: str  # such as L40S
    per_hour: float  # US dollars for one GPU; its CPU and memory are billed besides
    calls: int  # all the render's calls
    limit: float  # seconds after which a call is stopped
    frames: int = 0  # back so far
    told: int = 0  # calls that came back with their times
    startup: float = 0.0  # GPU seconds before drawing: the container's start, reading the job, loading the scene
    drawing: float = 0.0  # GPU seconds after that
    wall: float = 0.0  # seconds on this machine, from the first call to the last one back
    built: bool | None = None  # whether the image was built for this render; None when that is not known
    building: float = 0.0  # seconds until the calls could start, with the image's build in them

    @property
    def billed(self) -> float:
        return self.startup + self.drawing

    @property
    def cost(self) -> float:
        return self.billed * self.per_hour / 3600

    def text(self) -> str:
        cost = f"about ${self.cost:.2f}" if self.cost >= 0.01 else "under $0.01"
        said = (f"{self.frames} frame{'s' if self.frames != 1 else ''} in {_clock(self.wall)}, {_clock(self.billed)} of "
                f"GPU time billed ({cost}, CPU and memory not included), of which "
                f"{_clock(self.startup)} start-up")
        if lost := self.calls - self.told:
            said += (f"; not counting {lost} call{'s' if lost != 1 else ''} that did not report back, each stopped "
                     f"after {_clock(self.limit)} at most")
        if self.built is not None:
            said += (f"; the image was built first, in {_clock(self.building)}" if self.built
                     else "; the image came from the cache")
        return said


def _clock(seconds: float) -> str:
    """A measured time, to the second: 45 s, 3 min 40 s, 1 h 5 min."""
    s = round(seconds)
    if s < 60:
        return f"{s} s"
    big, small, units = (s // 60, s % 60, ("min", "s")) if s < 3600 else (s // 3600, s % 3600 // 60, ("h", "min"))
    return f"{big} {units[0]}" + (f" {small} {units[1]}" if small else "")


@dataclass(frozen=True)
class Drawn:
    by: str  # what drew the frames, such as "Modal, 1 L40S GPU"
    usage: Usage | None = None  # what it used, on rented GPUs


def _duration(seconds: float) -> str:
    if seconds < 90:
        return f"{seconds:.0f} s"
    if seconds < 5400:
        return f"{seconds / 60:.0f} min"
    return f"{seconds / 3600:.1f} h"


class RenderTarget:
    name = ""
    description = ""
    remote = False  # it sends the scene and the project's files off this machine: rendering there asks first

    def status(self, root: Path, engine: RenderEngine) -> TargetStatus:
        raise NotImplementedError

    def fingerprint(self, root: Path, engine: RenderEngine) -> str:
        """What the picture depends on besides the job (the engine's version where it runs): part of the cache
        key."""
        raise NotImplementedError

    def price(self, root: Path) -> Price | None:
        """What it charges, for the question asked before a render there; None when it is not paid by the hour."""
        return None

    def destination(self, root: Path) -> str:
        """Who receives the scene and files, for the question asked before a remote render."""
        return "this machine"

    def run(self, engine: RenderEngine, job: Job, root: Path, out: Path, frames: list[int],
            progress: Callable[[str], None] = lambda _: None) -> Drawn:
        """Draw `frames` of `job` into `out`, as the engine's own run does; returns what drew them, and on rented
        GPUs what it used. A rented render that fails says what it used in its error."""
        raise NotImplementedError


class LocalTarget(RenderTarget):
    name = "local"
    description = "this machine"

    def status(self, root, engine):
        st = engine.status()
        return TargetStatus(st.ready, st.detail)

    def fingerprint(self, root, engine):
        return engine.fingerprint()

    def run(self, engine, job, root, out, frames, progress=lambda _: None):
        return Drawn(engine.run(job, root, out, frames, progress))


def _flamenco() -> RenderTarget:
    from .flamenco import FlamencoTarget

    return FlamencoTarget()


def _modal() -> RenderTarget:
    from .modal_target import ModalTarget

    return ModalTarget()


_FACTORIES: dict[str, Callable[[], RenderTarget]] = {}
_LIVE: dict[str, RenderTarget] = {}


def register(name: str, factory: Callable[[], RenderTarget]) -> None:
    _FACTORIES[name] = factory
    _LIVE.pop(name, None)


def target_names() -> list[str]:
    return sorted(_FACTORIES)


def get_target(name: str) -> RenderTarget:
    if name not in _FACTORIES:
        raise UnknownTarget(f"unknown render target {name!r} (known: {', '.join(target_names())})")
    if name not in _LIVE:
        _LIVE[name] = _FACTORIES[name]()
    return _LIVE[name]


register("local", LocalTarget)
register("flamenco", _flamenco)
register("modal", _modal)
