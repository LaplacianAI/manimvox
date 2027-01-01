"""Modal (modal.com) as a render target (issue #91 phase 4b): a shot's frames rendered on cloud GPUs rented by the
second, through Modal's Python SDK (the optional extra manimvox[modal], Apache-2.0).

A render builds one image (Debian, the libraries Blender's Linux build needs, and that build from
download.blender.org, cached by Modal after its first build), puts the bridge, the job and the project files it
reads on a Volume that lasts only for the render, and maps the frames over up to `gpus` GPUs at once, a few frames
a call. Each call starts Blender with the bridge as this machine does (modal_worker.py) and returns its frames,
which are written into the shot's cache as they come back; the app stops when the render ends or manimvox stops,
so nothing goes on billing. In series.json:

    "shots": {"where": "modal", "modal": {"gpu": "L40S", "gpus": 10}}

`gpu` is one of Modal's GPU types (L40S), `gpus` how many render at once (10, Modal's limit for a Starter plan),
`chunk` the frames each call renders (4), `timeout` the minutes a call may run before Modal stops it (60), `blender`
the Blender version (5.3.1). Modal's own login is used:
`modal token new`, or MODAL_TOKEN_ID and MODAL_TOKEN_SECRET. This module never uses Blender's Python API."""
from __future__ import annotations

import hashlib
import os
import re
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from .blender_app import BRIDGE
from .engines import frame_name, write_atomic
from .render import ShotsError, settings
from .targets import Drawn, Price, RenderTarget, TargetStatus, Usage

# US dollars a second for one GPU, from modal.com/pricing on 2026-12-15; a GPU's own price is what a render pays for
PRICES = {"T4": 0.000150, "L4": 0.000206, "A10": 0.000275, "L40S": 0.000553, "A100-40GB": 0.000608,
          "A100-80GB": 0.000747, "RTX-PRO-6000": 0.000942, "H100": 0.001192, "H200": 0.001386, "B200": 0.002081}
GPU, GPUS, CHUNK, BLENDER = "L40S", 10, 4, "5.3.1"
# the image builder this image is built with, unless the user chose one: an older workspace's default (2024.10) is
# refused by modal 1.7, which names 2025.06 instead
BUILDER, BUILDER_ENV = "2025.06", "MODAL_IMAGE_BUILDER_VERSION"
_builder_lock, _builder_users = threading.Lock(), 0
# minutes one call may take before Modal stops it: a chunk of Cycles frames, and the most a hung Blender is paid for
TIMEOUT = 60
# what Blender's Linux build needs on Debian, besides the NVIDIA driver Modal provides
APT = ["curl", "ca-certificates", "xz-utils", "libx11-6", "libxi6", "libxxf86vm1", "libxfixes3", "libxrender1",
       "libxkbcommon0", "libsm6", "libice6", "libgl1", "libegl1", "libglib2.0-0"]


def _options(root: Path) -> dict:
    value = settings(root).get("modal", {})
    if not isinstance(value, dict):
        raise ShotsError(f"series.json shots.modal must be an object such as {{\"gpu\": \"L40S\"}}, got {value!r}")
    gpu = value.get("gpu", GPU)
    if gpu not in PRICES:
        raise ShotsError(f"series.json shots.modal.gpu must be one of {', '.join(PRICES)}, got {gpu!r}")
    out = {"gpu": gpu}
    for key, default, most in (("gpus", GPUS, None), ("chunk", CHUNK, None), ("timeout", TIMEOUT, 24 * 60)):
        n = value.get(key, default)
        if not isinstance(n, int) or isinstance(n, bool) or n < 1 or (most and n > most):
            limit = f"1 to {most}" if most else "1 or more"
            raise ShotsError(f"series.json shots.modal.{key} must be a whole number, {limit}, got {n!r}")
        out[key] = n
    blender = value.get("blender", BLENDER)
    if not isinstance(blender, str) or not re.fullmatch(r"\d+\.\d+\.\d+", blender):
        raise ShotsError(f"series.json shots.modal.blender must be a Blender release such as {BLENDER}, got "
                         f"{blender!r}")
    out["blender"] = blender
    return out


def blender_url(version: str) -> str:
    major_minor = ".".join(version.split(".")[:2])
    return f"https://download.blender.org/release/Blender{major_minor}/blender-{version}-linux-x64.tar.xz"


def _signed_in(modal) -> bool:
    """Whether Modal's own settings hold a login (MODAL_TOKEN_ID and MODAL_TOKEN_SECRET, or .modal.toml): read
    locally, without calling Modal."""
    try:
        conf = modal.config.config
        return bool((conf.get("token_id") and conf.get("token_secret")) or os.environ.get("MODAL_OAUTH_REFRESH_TOKEN"))
    except Exception:  # noqa: BLE001 - a settings file Modal cannot read is the same as none
        return False


def _builder_version(modal) -> str:
    return modal.config.config.get("image_builder_version") or BUILDER


def _python_refused(modal) -> str | None:
    """Why the image cannot have this machine's Python, which it must (the worker goes to the container by value),
    or None. Read from the SDK's own table, which is not public: a newer SDK without it is not checked here."""
    try:
        from modal._image import SUPPORTED_PYTHON_SERIES
    except ImportError:
        return None
    here, builder = f"{sys.version_info[0]}.{sys.version_info[1]}", _builder_version(modal)
    series = SUPPORTED_PYTHON_SERIES.get(builder)
    if series is None or here in series:
        return None
    return (f"Modal's image builder {builder} has no Python {here}, which the render's image must have (this "
            f"machine's): run manimvox with one of {', '.join(s for s in series if not s.endswith('t'))}")


@contextmanager
def _builder(modal):
    """Build with BUILDER unless the user chose a builder: an older workspace's default is refused by modal 1.7.
    Modal reads the choice from the environment, so renders in threads share it, and the last one out removes it."""
    global _builder_users
    with _builder_lock:
        own = bool(_builder_users) or not modal.config.config.get("image_builder_version")
        if own:
            _builder_users += 1
            os.environ[BUILDER_ENV] = BUILDER
    try:
        yield
    finally:
        if own:
            with _builder_lock:
                _builder_users -= 1
                if not _builder_users:
                    os.environ.pop(BUILDER_ENV, None)


def _image_built(image) -> bool | None:
    """Whether Modal built `image` for this render (True) or had it cached (False). Read from the SDK's own object,
    which is not public: None when it does not say."""
    for name, inner in vars(image).items():
        if name.startswith("_sync_original"):
            hit = getattr(inner, "_cache_hit", None)
            return None if hit is None else not hit
    return None


def _remote_paths(files, root: Path) -> list[tuple[Path, str]]:
    """Each file the job reads, and where it goes on the Volume: under project/, as it sits in the project (the job
    names it so), each once. A file whose contents are outside the project, a link to one included, is refused before
    anything is sent: the user agreed to send the project's files."""
    out: dict[str, Path] = {}
    for f in files:
        src = Path(f) if Path(f).is_absolute() else root / f
        real = src.resolve()
        if not real.is_relative_to(root.resolve()):
            link = f" (it links to {real})" if real != Path(os.path.abspath(src)) else ""
            raise ShotsError(f"{f} is outside the project {root}{link}, "
                             "and Modal gets only the project's files: copy it into the project (research/assets/ "
                             "for a model)")
        named = Path(os.path.abspath(src))
        rel = named.relative_to(os.path.abspath(root)) if named.is_relative_to(os.path.abspath(root)) else \
            real.relative_to(root.resolve())
        out.setdefault("/project/" + rel.as_posix(), src)
    return [(src, dest) for dest, src in out.items()]


def _modal():
    try:
        import modal
    except ImportError:
        return None
    return modal


class ModalTarget(RenderTarget):
    name = "modal"
    description = "Modal (modal.com): cloud GPUs rented by the second, through its Python SDK (manimvox[modal])"
    remote = True

    def status(self, root, engine):
        if engine.name != "blender":
            return TargetStatus(False, f"Modal renders Blender jobs; this shot's engine is {engine.name}")
        try:
            o = _options(root)
        except ShotsError as e:
            return TargetStatus(False, str(e))
        modal = _modal()
        if modal is None:
            return TargetStatus(False, "Modal's Python SDK is not installed: install manimvox[modal] (ask the user "
                                       "first)")
        if not _signed_in(modal):
            return TargetStatus(False, "Modal has no login on this machine: run `modal token new` (or set "
                                       "MODAL_TOKEN_ID and MODAL_TOKEN_SECRET); it needs a Modal account with a "
                                       "payment method for GPUs")
        if refused := _python_refused(modal):
            return TargetStatus(False, refused)
        return TargetStatus(True, f"Modal {modal.__version__}: up to {o['gpus']} {o['gpu']} GPUs at "
                                  f"${PRICES[o['gpu']] * 3600:.2f} an hour each, Blender {o['blender']}")

    def fingerprint(self, root, engine):
        # the picture depends on the Blender release and the bridge, not on which GPU draws it
        bridge = hashlib.sha256(BRIDGE.read_bytes()).hexdigest()[:16]
        return f"blender {_options(root)['blender']} on modal bridge {bridge}"

    def price(self, root):
        o = _options(root)
        return Price(o["gpu"], PRICES[o["gpu"]] * 3600, f"up to {o['gpus']} {o['gpu']} GPUs on Modal",
                     f"a call still running after {o['timeout']} min (shots.modal.timeout) is stopped, so a hung GPU "
                     "costs at most that")

    def destination(self, root):
        o = _options(root)
        return f"Modal (modal.com), on up to {o['gpus']} {o['gpu']} GPUs"

    def run(self, engine, job, root, out, frames, progress=lambda _: None):
        import json

        from .flamenco import chunks
        from .modal_worker import make_worker

        modal = _modal()
        if modal is None:
            raise ShotsError("Modal's Python SDK is not installed: install manimvox[modal] (ask the user first)")
        o = _options(root)
        if refused := _python_refused(modal):
            raise ShotsError(refused)
        staged = _remote_paths(job.files, root)
        parts = chunks(frames, o["chunk"]).split(";")
        spec = json.dumps({**job.input, "frames": []}).encode()
        total, failed, began = len(frames), [], None
        usage = Usage(o["gpu"], PRICES[o["gpu"]] * 3600, len(parts), o["timeout"] * 60)

        def spent() -> str:
            """What was used up to now, for the error a stopped render ends with."""
            if began is None:
                return ""  # no call was made
            usage.wall = time.perf_counter() - began
            return f"; {usage.text()}"

        progress(f"shots: modal: {total} frames in {len(parts)} calls on up to {min(o['gpus'], len(parts))} "
                 f"{o['gpu']} GPUs")
        try:
            image = (modal.Image.debian_slim(python_version=f"{sys.version_info[0]}.{sys.version_info[1]}")
                     .apt_install(*APT)
                     .run_commands(f"curl -fsSL {blender_url(o['blender'])} | tar -xJ -C /opt",
                                   f"ln -s /opt/blender-{o['blender']}-linux-x64/blender /usr/local/bin/blender"))
            app = modal.App("manimvox-shots")
            with _builder(modal), modal.Volume.ephemeral() as volume:
                with volume.batch_upload() as batch:
                    batch.put_file(str(BRIDGE), "/bridge.py")
                    batch.put_file(_bytes(spec), "/job.json")
                    for src, dest in staged:
                        batch.put_file(str(src), dest)
                render = app.function(image=image, gpu=o["gpu"], timeout=o["timeout"] * 60, serialized=True,
                                      include_source=False, max_containers=o["gpus"],
                                      volumes={"/job": volume})(make_worker())
                opened = time.perf_counter()
                with app.run():  # builds the image, unless Modal has it
                    began = time.perf_counter()
                    usage.built, usage.building = _image_built(image), began - opened
                    # a failed call comes back as its error, so the other GPUs' frames are still written
                    for done in render.map(parts, order_outputs=False, return_exceptions=True):
                        usage.wall = time.perf_counter() - began
                        if isinstance(done, BaseException):  # Modal's own: a timeout, a lost container
                            failed.append(f"{type(done).__name__}: {done}")
                            continue
                        usage.told += 1
                        usage.startup += done["startup"]
                        usage.drawing += done["drawing"]
                        if done["error"]:
                            failed.append(done["error"])
                            continue
                        for n, png in done["frames"]:
                            try:
                                write_atomic(out / frame_name(n), lambda p, png=png: p.write_bytes(png))
                            except OSError as e:  # this machine's disk, not Modal
                                raise ShotsError(f"could not write frame {n} into {out}: {e}; the frames already "
                                                 f"written are kept{spent()}") from e
                        usage.frames += len(done["frames"])
                        progress(f"shots: modal: {usage.frames} of {total} frames back")
        except ShotsError:
            raise
        except KeyboardInterrupt:  # the GPUs are stopped by now: say what they cost
            if began is not None:
                progress(f"shots: modal: stopped{spent()}")
            raise
        except Exception as e:  # Modal's own errors (login, quota, the app stopping) are one line here
            # the SDK's table of the image's Pythons is private, so its own refusal is explained here too
            here = f"{sys.version_info[0]}.{sys.version_info[1]}"
            hint = (f" (the image must have this machine's Python, {here}: run manimvox with a Python Modal's image "
                    "builder has)") if "python" in str(e).lower() else ""
            raise ShotsError(f"Modal: {type(e).__name__}: {e}{hint}; the frames already back are kept, and the same "
                             f"render run again renders only the rest{spent()}") from e
        if failed:
            raise ShotsError(f"Modal: {len(failed)} of {len(parts)} calls failed, the first with {failed[0]}; the other "
                             f"{usage.frames} frames are kept, and the same render run again renders only the rest; "
                             f"{usage.text()}")
        missing = [n for n in frames if not (out / frame_name(n)).is_file()]
        if missing:
            raise ShotsError(f"Modal returned no frame {missing[0]} ({len(missing)} missing); run the render again; "
                             f"{usage.text()}")
        most = min(o["gpus"], len(parts))
        return Drawn(f"Modal, {'1' if most == 1 else f'up to {most}'} {o['gpu']} GPU{'s' if most > 1 else ''}", usage)


def _bytes(data: bytes):
    import io

    return io.BytesIO(data)
