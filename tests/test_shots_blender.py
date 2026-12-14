"""Realistic 3D shots (issue #91): the licence boundary, finding Blender, and running a job on it."""
import ast
import json
import stat
import sys
from pathlib import Path

import pytest

from manimvox.shots import blender_app as engine
from manimvox.shots.blender_app import BRIDGE, BlenderError

SRC = Path(engine.__file__).resolve().parents[1]  # src/manimvox
BRIDGE_DIR = BRIDGE.parent


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            names.add("." if node.level else (node.module or "").split(".")[0])
    return names


def test_no_mit_module_imports_blenders_api():
    # the licence boundary: only the GPL bridge folder may use bpy (or Blender's mathutils)
    for path in SRC.rglob("*.py"):
        if BRIDGE_DIR in path.parents:
            continue
        assert not _imports(path) & {"bpy", "mathutils", "bmesh"}, f"{path} imports Blender's API"


def test_the_bridge_is_gpl_and_imports_nothing_from_manimvox():
    for path in BRIDGE_DIR.rglob("*.py"):
        head = path.read_text(encoding="utf-8").splitlines()[0]
        assert head == "# SPDX-License-Identifier: GPL-3.0-or-later", path
        assert not _imports(path) & {"manimvox", "."}, f"{path} imports manimvox"
    for path in BRIDGE_DIR.iterdir():  # everything else in the folder, the Flamenco job type included
        if path.is_file() and path.name != "LICENSE" and path.suffix != ".pyc":
            comment = "#" if path.suffix == ".py" else "//"
            head = path.read_text(encoding="utf-8").splitlines()[0]
            assert head == f"{comment} SPDX-License-Identifier: GPL-3.0-or-later", path
    assert "GNU GENERAL PUBLIC LICENSE" in (BRIDGE_DIR / "LICENSE").read_text()
    pyproject = (SRC.parents[1] / "pyproject.toml").read_text()
    assert 'license = "MIT AND GPL-3.0-or-later"' in pyproject
    assert '"src/manimvox/shots/blender/LICENSE"' in pyproject


def _fake_blender(tmp_path, body: str) -> Path:
    """A stand-in for Blender: prints a version, or runs `body` with the job path as $JOB."""
    exe = tmp_path / "blender"
    exe.write_text(f'#!/bin/sh\nfor a in "$@"; do JOB="$a"; done\n'
                   f'case "$*" in *--version*) echo "Blender 5.3.1"; exit 0;; esac\n{body}\n')
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    return exe


pytestmark_posix = pytest.mark.skipif(sys.platform == "win32", reason="the stand-in is a shell script")


@pytestmark_posix
def test_finds_blender_from_the_env_and_checks_its_version(tmp_path, monkeypatch):
    exe = _fake_blender(tmp_path, "")
    monkeypatch.setenv("MANIMVOX_BLENDER", str(exe))
    assert engine.require_blender() == (exe, (5, 3, 1))
    old = tmp_path / "old"
    old.mkdir()
    monkeypatch.setenv("MANIMVOX_BLENDER", str(_fake_blender(old, "").with_name("blender")))
    (old / "blender").write_text('#!/bin/sh\necho "Blender 3.6.0"\n')
    with pytest.raises(BlenderError, match="too old"):
        engine.require_blender()


def test_a_missing_blender_says_how_to_get_it(tmp_path, monkeypatch):
    monkeypatch.setenv("MANIMVOX_BLENDER", str(tmp_path / "nope"))
    with pytest.raises(BlenderError, match="does not exist: install Blender 4.2 or later"):
        engine.require_blender()


@pytestmark_posix
def test_run_job_reads_the_bridges_events_and_hands_it_the_job(tmp_path):
    exe = _fake_blender(tmp_path, 'cat "$JOB" > "$(dirname "$JOB")/seen.json"\n'
                                  'echo "Blender noise"\necho \'MANIMVOX {"event": "ready", "ms": 5}\'\n'
                                  'echo \'MANIMVOX {"event": "frame", "n": 1, "ms": 7}\'\n'
                                  'echo \'MANIMVOX {"event": "done", "ms": 9}\'')
    seen = []
    events = engine.run_job({"engine": "eevee"}, tmp_path / "w", exe, on_event=seen.append)
    assert [e["event"] for e in events] == ["ready", "frame", "done"] and seen == events
    assert json.loads((tmp_path / "w" / "seen.json").read_text()) == {"engine": "eevee"}


@pytestmark_posix
@pytest.mark.parametrize(("body", "match"), [
    ("echo 'MANIMVOX {\"event\": \"error\", \"message\": \"no mesh in the model\"}'; exit 1", "no mesh in the model"),
    ("echo 'Segmentation fault'; exit 139", "exit 139.*Segmentation fault"),
    ("echo 'MANIMVOX {\"event\": \"ready\", \"ms\": 1}'", "exit 0"),  # stopped before done: never a silent success
])
def test_run_job_fails_with_the_reason(tmp_path, body, match):
    with pytest.raises(BlenderError, match=match):
        engine.run_job({}, tmp_path / "w", _fake_blender(tmp_path, body))


@pytestmark_posix
def test_a_hung_blender_is_stopped_at_the_timeout(tmp_path):
    import time

    t0 = time.monotonic()
    with pytest.raises(BlenderError, match="did not finish within 1 s"):
        engine.run_job({}, tmp_path / "w", _fake_blender(tmp_path, "echo started; sleep 30"), timeout=1)
    assert time.monotonic() - t0 < 10


@pytestmark_posix
def test_a_stopped_manimvox_stops_blender_too(tmp_path):
    import os
    import signal
    import subprocess
    import time

    pid_file = tmp_path / "blender.pid"
    exe = _fake_blender(tmp_path, f'echo $$ > "{pid_file}"; exec sleep 30')
    code = ("import sys; from pathlib import Path; from manimvox.shots import blender_app as engine; "
            f"engine.run_job({{}}, Path({str(tmp_path / 'w')!r}), Path({str(exe)!r}))")
    runner = subprocess.Popen([sys.executable, "-c", code])
    deadline = time.monotonic() + 20
    while not (pid_file.exists() and pid_file.read_text().strip()) and time.monotonic() < deadline:
        time.sleep(0.05)
    blender = int(pid_file.read_text())
    runner.send_signal(signal.SIGTERM)
    assert runner.wait(timeout=10) == 128 + signal.SIGTERM
    for _ in range(100):  # the killed stand-in is reaped by init a moment later
        try:
            os.kill(blender, 0)
        except ProcessLookupError:
            break
        time.sleep(0.05)
    else:
        os.kill(blender, signal.SIGKILL)
        pytest.fail("Blender was left running after manimvox was stopped")


@pytestmark_posix
def test_a_cut_event_line_is_not_fatal(tmp_path):
    exe = _fake_blender(tmp_path, 'echo \'MANIMVOX {"event": "fra\'\necho \'MANIMVOX {"event": "done", "ms": 1}\'')
    assert [e["event"] for e in engine.run_job({}, tmp_path / "w", exe)] == ["done"]


def test_doctor_does_not_start_blender_while_the_feature_is_off(monkeypatch):
    from manimvox import tools
    from manimvox.shots import blender_app as eng

    monkeypatch.delenv("MANIMVOX_EXPERIMENTAL", raising=False)
    monkeypatch.setattr(eng, "blender_version", lambda p: pytest.fail("Blender was started"))
    row = next(r for r in tools.doctor().rows if r.what.startswith("3d blender"))
    assert "feature shots is off" in row.what


@pytestmark_posix
def test_an_event_mixed_with_blenders_output_on_one_line_is_read(tmp_path):
    exe = _fake_blender(tmp_path, "printf 'Blender quit MANIMVOX {\"event\": \"done\", \"ms\": 1} trailing\\n'")
    assert [e["event"] for e in engine.run_job({}, tmp_path / "w", exe)] == ["done"]


@pytestmark_posix
def test_output_that_is_not_utf8_is_not_fatal(tmp_path, monkeypatch):
    monkeypatch.setenv("LC_ALL", "C")
    exe = _fake_blender(tmp_path, "printf 'mod\\350le.glb\\n'; echo 'MANIMVOX {\"event\": \"done\", \"ms\": 1}'")
    assert [e["event"] for e in engine.run_job({}, tmp_path / "w", exe)] == ["done"]


def test_doctor_says_when_manimvox_blender_names_nothing(monkeypatch, tmp_path):
    from manimvox import tools

    monkeypatch.delenv("MANIMVOX_EXPERIMENTAL", raising=False)
    monkeypatch.setenv("MANIMVOX_BLENDER", str(tmp_path / "typo"))
    row = next(r for r in tools.doctor().rows if r.what.startswith("3d blender"))
    assert "does not exist" in row.what and "found at" not in row.what
