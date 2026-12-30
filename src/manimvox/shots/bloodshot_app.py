"""Find Bloodshot, build the program that draws shots with it, and run it (issue #91; experimental, feature "shots").

Bloodshot (https://github.com/anomalyco/bloodshot, MIT) is a film studio written in the Blood language, and a film is a
program built inside its source folder. manimvox's is one program for every shot, bloodshot/shot.blood: it is built once
in the folder MANIMVOX_BLOODSHOT names, then reads each scene from a JSON file. Bloodshot promises no compatibility
before 1.0, so only VERSION is used, checked by its source."""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import platform
import plistlib
import shutil
import sys
import tempfile
import time
from collections.abc import Callable, Mapping
from pathlib import Path

from .engines import frame_name, write_atomic
from .process import EngineError, NotStarted, stream

ENV = "MANIMVOX_BLOODSHOT"
VERSION = "0.1.1"
SOURCE = "49494ece94a045f8c840d8884164f71bbfb3e975e27077acb2b7aa1b1131b504"  # source_digest of that release
RELEASE = f"https://github.com/anomalyco/bloodshot/releases/tag/v{VERSION}"
PROGRAM = Path(__file__).parent / "bloodshot" / "shot.blood"
SKY = Path(__file__).parent / "blender" / "sky.py"
NAME = "manimvox_shot"  # the program's name among Bloodshot's films
DENOISER = "BLOODSHOT_OIDN_LIB"  # Bloodshot's own variable: Open Image Denoise's library
BLENDER = Path("/Applications/Blender.app")  # what Bloodshot 0.1.1 lacks and Blender brings: a denoiser and skies
HOMEBREW = Path("/opt/homebrew/opt/open-image-denoise/lib/libOpenImageDenoise.dylib")
BATCH = 60  # frames a process draws
WROTE = "stills: wrote "
FAULT = "bloodshot error "


class BloodshotError(EngineError):
    """Bloodshot is missing, another version, or failed; the message says which and what to do."""


def source_digest(root: Path) -> str:
    """A hash of Bloodshot's source, without its example films, where a user's own go too (and shot.blood)."""
    h = hashlib.sha256()
    for path in sorted((root / "src").rglob("*"), key=lambda p: p.relative_to(root).as_posix()):
        rel = path.relative_to(root)
        if path.is_file() and rel.parts[1] != "examples" and path.name != ".DS_Store":
            h.update(f"{rel.as_posix()}\0{hashlib.sha256(path.read_bytes()).hexdigest()}\n".encode())
    return h.hexdigest()


def require_bloodshot() -> Path:
    """Bloodshot's source folder, set up. Raises BloodshotError when it cannot draw here."""
    if sys.platform != "darwin" or platform.machine() != "arm64":
        raise BloodshotError("manimvox draws with Bloodshot only on Macs with Apple silicon")
    given = os.environ.get(ENV, "").strip()
    get = f"unpack bloodshot-source-{VERSION}.tar.gz from {RELEASE}"
    if not given:
        raise BloodshotError(f"not set up: {get}, run ./scripts/bloodshot setup in it, and set {ENV} to its folder")
    root = Path(given).expanduser()
    if not (root / "scripts" / "bloodshot").is_file() or not (root / "src").is_dir():
        raise BloodshotError(f"{ENV}={given} is not Bloodshot's source folder: {get}")
    if source_digest(root) != SOURCE:
        raise BloodshotError(f"{root} is not the source of Bloodshot {VERSION}, the one version manimvox works with: "
                             f"{get}")
    if not any(root.glob(".toolchain/blood-*/bin/blood")) or not (root / "pkg").is_dir():
        raise BloodshotError(f"Bloodshot's compiler is not installed: run ./scripts/bloodshot setup in {root}")
    denoiser()
    return root.resolve()


def _blender() -> Path:
    """The Blender.app the user has, by its usual place when MANIMVOX_BLENDER and PATH lead to no app."""
    from .blender_app import find_blender

    found = find_blender()
    return next((p for p in (found.resolve().parents if found else ()) if p.suffix == ".app"), BLENDER)


def denoiser() -> Path:
    """Open Image Denoise's library: BLOODSHOT_OIDN_LIB, else Blender's or Homebrew's. Raises BloodshotError."""
    given = os.environ.get(DENOISER, "").strip()
    places = [Path(given).expanduser()] if given else [
        _blender() / "Contents" / "Resources" / "lib" / "libOpenImageDenoise.dylib", HOMEBREW]
    found = next((p for p in places if p.is_file()), None)
    if found is None:
        raise BloodshotError(f"{DENOISER}={given} does not exist" if given else
                             f"Bloodshot needs Open Image Denoise, which comes with Blender: install Blender, or set "
                             f"{DENOISER} to libOpenImageDenoise.dylib")
    return found.resolve()  # the program runs in a folder of its own


def look() -> str:
    """What the picture depends on besides the job and Bloodshot, for the cache key: manimvox's program, how a sky is
    converted, and the Blender that brings the denoiser and the studio skies (nothing when there is none)."""
    try:
        blender = plistlib.loads((_blender() / "Contents" / "Info.plist").read_bytes())["CFBundleShortVersionString"]
    except (OSError, ValueError, KeyError):
        blender = "none"
    return f"program {_digest(PROGRAM)} skies {_digest(SKY)} blender {blender}"


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def studio_sky(name: str) -> Path:
    """One of the studio HDRIs Blender ships (CC0), by name. Raises BloodshotError when there is no Blender."""
    app = _blender()
    found = sorted((app / "Contents" / "Resources").glob(f"*/datafiles/studiolights/world/{name}.exr"))
    if not found:
        raise BloodshotError(f"the sky {name!r} comes with Blender, and {app} has none: install Blender, or give the "
                             "shot a .hdr or .exr file of its own (world.hdri)")
    return found[-1]


def _environment(env: Mapping[str, str]) -> dict[str, str]:
    """`env` without the user's own BLOODSHOT_ settings, which would change the picture behind the cache's back."""
    return {k: v for k, v in env.items() if not k.startswith("BLOODSHOT_")}


def built(root: Path) -> Path:
    """Where this version of the program is kept once built, in the folder Bloodshot leaves out of its own git."""
    return root / "target" / "manimvox" / f"shot-{_digest(PROGRAM)}"


def build(root: Path, note: Callable[[str], None] = lambda _: None) -> Path:
    """The program that draws shots, built if it is not there yet. Raises BloodshotError."""
    out = built(root)
    if out.is_file():
        return out
    note("shots: building manimvox's Bloodshot program, once: about 2 minutes")
    with _alone(out.parent):  # Bloodshot fails a build whose source is written again meanwhile
        if not out.is_file():  # another render may have built it while this one waited
            _build(root, out)
    return out


@contextlib.contextmanager
def _alone(folder: Path):
    """Hold `folder` against other manimvox processes, waiting for one that has it. The system lets go of it when this
    process ends, however it does."""
    import fcntl  # not on Windows, where Bloodshot does not run

    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / ".lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def _build(root: Path, out: Path) -> None:
    film = root / "src" / "examples" / "flagship" / f"{NAME}.blood"
    film.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(PROGRAM, film)
    lines: list[str] = []
    try:
        code = stream(["bash", "scripts/bloodshot", "build", NAME], lines.append, env=_environment(os.environ),
                      cwd=str(root))
    except NotStarted as e:
        raise BloodshotError(f"cannot build in {root}: {e}") from e
    made = root / "target" / NAME
    if code != 0 or not made.is_file():
        raise BloodshotError(f"Bloodshot could not build {film}: {_reason(lines, code)}")
    write_atomic(out, lambda p: shutil.copy2(made, p))


def _reason(lines: list[str], code: int | None) -> str:
    """Its own error, or the end of what it printed."""
    faults = [line.strip() for line in lines if line.startswith(FAULT)]
    return faults[-1] if faults else "\n".join(line.rstrip() for line in lines[-8:]) or f"exit {code}"


def mirrored_hdr(data: bytes) -> bytes:
    """A Radiance .hdr whose rows run the other way: its size line says which way they do. Raises ValueError."""
    top, blank, rest = data.partition(b"\n\n")
    size, end, pixels = rest.partition(b"\n")
    turned = {b"+X": b"-X", b"-X": b"+X"}
    words = size.split()
    if not blank or not end or len(words) != 4 or words[2] not in turned:
        raise ValueError("not a Radiance .hdr whose rows run across")
    words[2] = turned[words[2]]
    return top + blank + b" ".join(words) + end + pixels


def sky_file(sky: str, root: Path) -> Path:
    """The shot's sky (a file relative to the project, or a studio HDRI's name) as Bloodshot reads it: a mirrored .hdr,
    kept in the project's build folder. Blender turns an .exr into one, as Bloodshot reads few of them. Raises
    BloodshotError."""
    from .blender_app import BlenderError, require_blender
    from .blender_app import run_job as run_blender

    src = Path(root) / sky if Path(sky).suffix else studio_sky(sky)
    out = Path(root) / "build" / "shots" / "skies" / f"{src.stem}-{_digest(src)}-{_digest(SKY)[:8]}.hdr"
    if out.is_file():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".", dir=out.parent) as work:
        made = Path(work) / out.name
        try:
            if src.suffix.lower() == ".hdr":
                made.write_bytes(mirrored_hdr(src.read_bytes()))
            else:
                run_blender({"sky": str(src), "to": str(made)}, Path(work), require_blender()[0], script=SKY)
        except (BlenderError, ValueError) as e:
            raise BloodshotError(f"the sky {src.name}: {e}") from None
        made.replace(out)
    return out


def run_job(job: dict, root: Path, out: Path, frames: list[int], program: Path,
            on_frame: Callable[[int, float], None] = lambda *_: None) -> None:
    """Draw `frames` (numbered from 1) of the scene `job`, whose files are relative to `root`, into `out`. Raises
    BloodshotError."""
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".job-", dir=out) as work:  # its own: another run may draw this shot too
        _run(job, root, out, frames, program, on_frame, Path(work))


def _run(job: dict, root: Path, out: Path, frames: list[int], program: Path, on_frame: Callable[[int, float], None],
         work: Path) -> None:
    models = [{**m, "file": str(Path(root) / m["file"])} for m in job["models"]]
    scene = {**job, "sky": str(sky_file(job["sky"], root)), "models": models}
    size = tuple(scene.pop("size"))
    (work / "scene.json").write_text(json.dumps(scene), encoding="utf-8")
    env = {**_environment(os.environ), "MANIMVOX_SCENE": str(work / "scene.json"), "BLOODSHOT_DENOISE": "oidn",
           DENOISER: str(denoiser())}
    todo, stuck = list(frames), False
    while todo:
        done, lines, code = _draw(program, work, out, todo[:BATCH], size, env, on_frame)
        todo = [n for n in todo if n not in done]
        if code == 0 and done:
            stuck = False
            continue
        # macOS now and then stops a heavy frame that holds the GPU (anomalyco/bloodshot#841): go on from there, and
        # give up on a frame that fails twice
        if (stuck and not done) or not any("GPU" in line for line in lines):
            raise BloodshotError(f"Bloodshot failed at frame {todo[0] if todo else frames[-1]}: {_reason(lines, code)}")
        stuck = not done


def _draw(program: Path, work: Path, out: Path, frames: list[int], size: tuple[int, int], env: dict[str, str],
          on_frame: Callable[[int, float], None]) -> tuple[set[int], list[str], int | None]:
    """One run of the program: the frames it drew, what it printed and its exit code."""
    done: set[int] = set()
    lines: list[str] = []
    last = time.perf_counter()

    def read(line: str) -> None:
        nonlocal last
        lines.append(line)
        if not line.startswith(WROTE):
            return
        drawn = Path(line[len(WROTE):].rpartition(" at ")[0])
        n = int(drawn.stem[1:]) + 1  # f0.png is the first
        write_atomic(out / frame_name(n), lambda p: _keep(drawn, p, size))
        done.add(n)
        now = time.perf_counter()
        on_frame(n, now - last)
        last = now

    # it draws an even number of pixels each way: one more is cut off again. Its own shutter is left off, as the
    # scene's cameras hold the motion blur
    even = "x".join(str(v + v % 2) for v in size)
    cmd = [str(program), "--stills", str(work / "frames"), "--at", ",".join(f"f{n - 1}" for n in frames), "--size",
           even, "--scale", "1", "--shutter-samples", "1", "--shutter-deg", "0", "--no-dither"]
    try:
        code = stream(cmd, read, env=env, cwd=str(work))
    except NotStarted as e:
        raise BloodshotError(str(e)) from e
    return done, lines, code


def _keep(drawn: Path, to: Path, size: tuple[int, int]) -> None:
    from PIL import Image

    with Image.open(drawn) as img:
        same = img.size == size
        if not same:
            img.crop((0, 0, *size)).save(to, format="PNG")
    if same:
        shutil.copyfile(drawn, to)
    drawn.unlink()
