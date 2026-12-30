"""Find Blender and run a job on it as a separate program (issue #91; experimental, feature "shots").

manimvox never imports Blender's Python API: it writes a JSON job and runs
`blender -b --factory-startup --python blender/bridge.py -- job.json`. The bridge (GPL-3.0-or-later, in the
`blender` folder beside this file) builds and renders the scene and reports each step on stdout as
`MANIMVOX {json}`."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from .process import EngineError, stream

BRIDGE = Path(__file__).parent / "blender" / "bridge.py"
MARK = "MANIMVOX {"  # how the bridge's events start (bridge.say)
ENV = "MANIMVOX_BLENDER"
MIN_VERSION = (4, 2)  # glTF import, AgX and the EEVEE ids the bridge knows
APPS = {
    "darwin": ["/Applications/Blender.app/Contents/MacOS/Blender"],
    "win32": [r"C:\Program Files\Blender Foundation\Blender\blender.exe"],
}


class BlenderError(EngineError):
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


def run_job(job: dict, work: Path, blender: Path, on_event: Callable[[dict], None] | None = None,
            timeout: float | None = None, script: Path = BRIDGE) -> list[dict]:
    """Run `job` on Blender in a separate process with `script` (the bridge, bridge.py, or the maker, make.py)
    and return its events. Raises BlenderError with the script's own error, or the end of Blender's output, when it
    fails."""
    work.mkdir(parents=True, exist_ok=True)
    spec = work / "job.json"
    spec.write_text(json.dumps(job, indent=2), encoding="utf-8")
    cmd = [str(blender), "-b", "--factory-startup", "--python-exit-code", "1", "--python", str(script), "--",
           str(spec)]
    events: list[dict] = []
    tail: list[str] = []

    def read(line: str) -> None:
        nonlocal tail
        # Blender's own output shares the pipe and is buffered apart from the bridge's, so an event may
        # follow some of it on one line: the marker is looked for anywhere in the line
        at = line.find(MARK)
        if at < 0:
            tail = (tail + [line.rstrip()])[-20:]
            return
        if at:
            tail = (tail + [line[:at].rstrip()])[-20:]
        try:
            event, end = json.JSONDecoder().raw_decode(line, at + len(MARK) - 1)  # text may follow it
        except ValueError:  # cut by Blender's output: kept as text, never fatal
            tail = (tail + [line[at:].rstrip()])[-20:]
            return
        if line[end:].strip():
            tail = (tail + [line[end:].rstrip()])[-20:]
        events.append(event)
        if on_event is not None:
            on_event(event)

    try:
        code = stream(cmd, read, timeout)
    except OSError as e:
        raise BlenderError(f"{blender} did not start: {e}") from e
    if code is None:
        raise BlenderError(f"Blender did not finish within {timeout:g} s and was stopped")
    errors = [e["message"] for e in events if e.get("event") == "error"]
    if code != 0 or errors or not any(e.get("event") == "done" for e in events):
        detail = errors[0] if errors else "\n".join(tail[-8:])
        raise BlenderError(f"Blender failed (exit {code}): {detail}")
    return events
