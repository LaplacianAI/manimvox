"""Find Blender and run a job on it as a separate program (issue #91; experimental, feature "shots").

manimvox never imports Blender's Python API: it writes a JSON job and runs
`blender -b --factory-startup --python blender/bridge.py -- job.json`. The bridge (GPL-3.0-or-later, in the
`blender` folder beside this file) builds and renders the scene and reports each step on stdout as
`MANIMVOX {json}`."""
from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path

BRIDGE = Path(__file__).parent / "blender" / "bridge.py"
ENV = "MANIMVOX_BLENDER"
MIN_VERSION = (4, 2)  # glTF import, AgX and the EEVEE ids the bridge knows
APPS = {
    "darwin": ["/Applications/Blender.app/Contents/MacOS/Blender"],
    "win32": [r"C:\Program Files\Blender Foundation\Blender\blender.exe"],
}


class BlenderError(RuntimeError):
    """Blender is missing, too old, or a job failed; the message says which and what to do."""


def find_blender() -> Path | None:
    """Blender from MANIMVOX_BLENDER, then PATH, then where its installer puts it; None when none is found."""
    given = os.environ.get(ENV, "").strip()
    if given:
        return Path(given).expanduser()
    on_path = shutil.which("blender")
    if on_path:
        return Path(on_path)
    candidates = list(APPS.get(sys.platform, []))
    if sys.platform == "win32":  # versioned folders: Blender 4.2, Blender 5.3 ...
        root = Path(r"C:\Program Files\Blender Foundation")
        candidates += [str(p / "blender.exe") for p in sorted(root.glob("Blender *"), reverse=True)]
    return next((Path(c) for c in candidates if Path(c).is_file()), None)


def blender_version(path: Path) -> tuple[int, int, int]:
    """The version `blender --version` prints. Raises BlenderError when it does not run."""
    try:
        out = subprocess.run([str(path), "--factory-startup", "--version"], capture_output=True, text=True,
                             timeout=60, check=False).stdout
    except (OSError, subprocess.TimeoutExpired) as e:
        raise BlenderError(f"{path} did not run: {e}") from e
    m = re.search(r"Blender (\d+)\.(\d+)\.(\d+)", out)
    if not m:
        raise BlenderError(f"{path} is not Blender (no version in its output)")
    return int(m[1]), int(m[2]), int(m[3])


def require_blender() -> tuple[Path, tuple[int, int, int]]:
    """Blender, found and new enough, or a BlenderError saying how to get it."""
    path = find_blender()
    if path is None or not path.exists():
        where = f"{ENV}={path} does not exist" if path else "Blender was not found"
        raise BlenderError(f"{where}: install Blender {'.'.join(map(str, MIN_VERSION))} or later "
                           f"(https://www.blender.org/download/, or `brew install --cask blender`), or set {ENV} "
                           "to its program")
    version = blender_version(path)
    if version[:2] < MIN_VERSION:
        raise BlenderError(f"Blender {'.'.join(map(str, version))} at {path} is too old; manimvox needs "
                           f"{'.'.join(map(str, MIN_VERSION))} or later")
    return path, version


BUILTIN_HDRIS = ("studio", "city", "courtyard", "forest", "interior", "night", "sunrise", "sunset")


def hdri(name: str) -> str:
    """A path to an .exr or .hdr file, or the name of one of the CC0 studio-light HDRIs Blender ships, which the
    bridge finds in Blender's own data files."""
    p = Path(name).expanduser()
    if p.suffix.lower() in (".exr", ".hdr"):
        if not p.is_file():
            raise BlenderError(f"no HDRI at {p}")
        return str(p.resolve())
    if name not in BUILTIN_HDRIS:
        raise BlenderError(f"HDRI {name!r} is neither an .exr/.hdr file nor one Blender ships "
                           f"({', '.join(BUILTIN_HDRIS)})")
    return name


def run_job(job: dict, work: Path, blender: Path, on_event: Callable[[dict], None] | None = None,
            timeout: float | None = None) -> list[dict]:
    """Run `job` (see bridge.py) on Blender in a separate process and return its events. Raises BlenderError with
    the bridge's own error, or the end of Blender's output, when it fails."""
    work.mkdir(parents=True, exist_ok=True)
    spec = work / "job.json"
    spec.write_text(json.dumps(job, indent=2), encoding="utf-8")
    cmd = [str(blender), "-b", "--factory-startup", "--python-exit-code", "1", "--python", str(BRIDGE), "--",
           str(spec)]
    events: list[dict] = []
    tail: list[str] = []
    try:
        # its own process group, so stopping it also stops anything it started that holds the pipe open
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1,
                                start_new_session=sys.platform != "win32")
    except OSError as e:
        raise BlenderError(f"{blender} did not start: {e}") from e
    timed_out = threading.Event()

    def kill() -> None:
        if sys.platform != "win32":
            import signal

            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
        else:
            proc.kill()

    def stop() -> None:  # a hung Blender prints nothing more, so the deadline is kept apart from the reading
        timed_out.set()
        kill()

    timer = threading.Timer(timeout, stop) if timeout is not None else None
    if timer is not None:
        timer.daemon = True
        timer.start()
    try:
        for line in proc.stdout:
            if line.startswith("MANIMVOX "):
                try:
                    event = json.loads(line[len("MANIMVOX "):])
                except ValueError:  # cut by Blender's own output in the same pipe: kept as text, never fatal
                    tail = (tail + [line.rstrip()])[-20:]
                    continue
                events.append(event)
                if on_event is not None:
                    on_event(event)
            else:
                tail = (tail + [line.rstrip()])[-20:]
        code = proc.wait()
    except BaseException:
        kill()
        proc.wait()
        raise
    finally:
        if timer is not None:
            timer.cancel()
    if timed_out.is_set():
        raise BlenderError(f"Blender did not finish within {timeout:g} s and was stopped")
    errors = [e["message"] for e in events if e.get("event") == "error"]
    if code != 0 or errors or not any(e.get("event") == "done" for e in events):
        detail = errors[0] if errors else "\n".join(tail[-8:])
        raise BlenderError(f"Blender failed (exit {code}): {detail}")
    return events
