"""Experimental features: off unless turned on, one name per feature, like uv's and ruff's preview mode.

A feature is on when the `MANIMVOX_EXPERIMENTAL` environment variable names it (names separated by commas, for a
whole machine or one shell) or a project's series.json lists it under "experimental" (for that project). Names are
compared without case. An unknown name is ignored, so a config keeps working after its feature graduates and its
name is removed from FEATURES.
A feature is turned on or off only by a person, with `manimvox experimental on|off NAME` or by editing series.json:
the agent tools can list features but not change them, so no model can turn one on by itself.
"""
from __future__ import annotations

import contextlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ENV = "MANIMVOX_EXPERIMENTAL"
KEY = "experimental"
FEATURES = {
    "gpu": "GPU layers (issue #77): WGSL shader blocks, their previews and the GPU spike",
    "shots": "Realistic 3D shots (issue #91): Blender-rendered scenes and the shots spike",
}


class ExperimentalOff(ValueError):
    """A command needs an experimental feature that is off; the message says how to turn it on."""


def _norm(name: str) -> str:
    return name.strip().lower()


def env_features(environ=None) -> set[str]:
    """The names MANIMVOX_EXPERIMENTAL lists, lowercased."""
    raw = (os.environ if environ is None else environ).get(ENV)
    return {_norm(n) for n in raw.split(",") if n.strip()} if isinstance(raw, str) else set()


def project_features(root: Path | None) -> set[str]:
    """The names the series.json at `root` lists under "experimental", lowercased. None when there is no project or
    no key, or when the value is not a list of names: load_project refuses that file, so the gate must not read
    part of it as on."""
    if root is None:
        return set()
    try:
        data = json.loads((Path(root) / "series.json").read_text(encoding="utf-8"))
        return {_norm(n) for n in check_names(data.get(KEY, []) if isinstance(data, dict) else [])}
    except (OSError, ValueError):
        return set()  # load_project reports a broken series.json; the gate only reads it


def project_of(folder: str | Path | None) -> Path | None:
    """The project `folder` is in (it or a parent holds series.json), or None outside one. Every reader of the gate
    looks a project up this way, so a subfolder sees the same features from the CLI, the spike and the tools."""
    from .project import ProjectError, find_project

    if folder is None:
        return None
    try:
        return find_project(Path(folder).expanduser())
    except ProjectError:
        return None


def here() -> Path | None:
    """The project the working folder is in, or None outside one (commands like the GPU spike run anywhere)."""
    return project_of(Path.cwd())


def enabled(name: str, root: Path | None = None) -> bool:
    """Whether `name` is on: in MANIMVOX_EXPERIMENTAL, or in the series.json of the project at `root`."""
    name = _norm(name)
    return name in env_features() or name in project_features(root)


def check_names(raw: object) -> list[str]:
    """Validate series.json's "experimental" value and return it; raises ValueError when it is not a list of names."""
    if not isinstance(raw, list) or not all(isinstance(n, str) for n in raw):
        raise ValueError(f"'{KEY}' must be a list of feature names such as [\"gpu\"], got {raw!r}")
    return list(raw)


_warned: set[str] = set()


def require(name: str, root: Path | None = None) -> None:
    """Stop with a one-line hint when `name` is off; when it is on, say once per process that it is experimental."""
    if not enabled(name, root):
        raise ExperimentalOff(f"{FEATURES[name].split(' (')[0]} are experimental and off: set {ENV}={name}, or add "
                              f"\"{name}\" to \"{KEY}\" in series.json (`manimvox experimental on {name}`)")
    if name not in _warned:
        _warned.add(name)
        print(f"note: experimental feature '{name}' is on; it may change or go away", file=sys.stderr)


def set_feature(root: Path, name: str, on: bool) -> list[str]:
    """Turn `name` on or off in the series.json at `root`, keeping every other key, and return the new list."""
    name = _norm(name)
    if name not in FEATURES:
        raise ValueError(f"unknown experimental feature {name!r}; known: {', '.join(FEATURES)}")
    f = (Path(root) / "series.json").resolve()  # through a link to a shared file: write the file itself
    with _locked(f):
        return _set(f, name, on)


def _set(f: Path, name: str, on: bool) -> list[str]:
    data = json.loads(f.read_text(encoding="utf-8"))
    if not isinstance(data, dict):  # a bad file, so ValueError like every other series.json problem
        raise ValueError(f"{f} must hold a JSON object, got {type(data).__name__}")  # noqa: TRY004
    names = [n for n in check_names(data.get(KEY, [])) if _norm(n) != name] + ([name] if on else [])
    if names:
        data[KEY] = names
    else:
        data.pop(KEY, None)
    _write_atomic(f, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return names


def _on_windows() -> bool:
    """A seam for tests: faking Windows by setting os.name would make every new Path a WindowsPath on Python 3.11."""
    return os.name == "nt"


def _writable(folder: Path) -> bool:
    """Whether a new file can be made in `folder` (made and removed at once)."""
    try:
        fd, name = tempfile.mkstemp(prefix=".manimvox-", dir=folder)
    except OSError:
        return False
    os.close(fd)
    Path(name).unlink(missing_ok=True)
    return True


@contextlib.contextmanager
def _locked(path: Path, wait: float = 10.0):
    """Hold `path`.lock while reading and rewriting `path`, so two changes at once cannot lose one."""
    lock = path.with_name(path.name + ".lock")
    start = time.monotonic()
    writable, asked = False, None  # whether the folder takes files, asked at most once a second
    while True:
        try:
            os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            break
        except FileExistsError:
            if time.monotonic() - start > wait:
                raise ValueError(f"{lock} is held by another change; if none is running, delete it") from None
        except PermissionError as e:
            # Windows refuses to create a file that is still being deleted (by the last change, an antivirus or an
            # indexer, for however long it holds it); such a file cannot even be looked at, so it does not "exist".
            # Then, if another file can be made beside it, the lock is busy and is waited for like one. A lock that
            # does exist (left read-only by a crash), a folder that refuses files, or any other system: real, at once.
            left = os.path.exists(lock)
            busy = False
            if _on_windows() and not left:
                if asked is None or time.monotonic() - asked > 1.0:  # its permissions may change while we wait
                    writable, asked = _writable(lock.parent), time.monotonic()
                busy = writable
            if not busy or time.monotonic() - start > wait:
                hint = "; it is left over from a change that stopped: if none is running, delete it" if left else ""
                raise ValueError(f"cannot create the lock {lock}: {e.strerror or e}{hint}") from e
        time.sleep(0.05)
    try:
        yield
    finally:
        lock.unlink(missing_ok=True)


def _write_atomic(path: Path, text: str) -> None:
    """Replace `path` in one step, so a crash mid-write never leaves half a series.json."""
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            out.write(text)
        os.chmod(tmp, path.stat().st_mode & 0o7777)  # mkstemp makes it owner-only; keep the file's own mode
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)
