"""Smoke and fire in a shot, phase 6b (issue #91): `emit` of either, simulated once and then only read."""
import json
import os
import subprocess
import time

import pytest

from manimvox.shots import fluids, sims
from manimvox.shots.blender_app import BlenderError
from manimvox.shots.engines import QUALITIES, BlenderEngine, EngineStatus, get_engine
from manimvox.shots.presets import DESCRIBE_FLUIDS, FLUIDS
from manimvox.shots.shot import load_shot, timing

from .test_shots_effects import MODEL, _boxes
from .test_shots_motion import _project

SMOKE = {"asset": "box", "emit": "smoke", "from": "open", "to": "close"}
AT = {"open": 1.0, "close": 2.0}


def _shot(tmp_path, effects, **more):
    root = _project(tmp_path, {"assets": MODEL}, m={"clips": {}})
    _boxes(root / "research" / "assets" / "m.gltf")
    return root, _again(root, effects, **more)


def _again(root, effects, **more):
    (root / "shots" / "demo.json").write_text(json.dumps({"assets": MODEL, "marks": ["open", "close"],
                                                          "effects": effects, **more}))
    return load_shot(root, "demo")


def _job(root, shot, times, quality="draft", at=None, length=20.0):
    return get_engine("blender").compile(shot, timing(shot, times=at or AT, length=length), QUALITIES[quality], times,
                                         root)


def test_smoke_is_simulated_from_its_first_mark_until_it_has_gone_and_each_frame_shows_its_moment(tmp_path):
    root, shot = _shot(tmp_path, [SMOKE])
    gone = 2.0 + FLUIDS["smoke"]["after"]
    job = _job(root, shot, [0.0, 1.0, 1.5, gone - fluids.OUT / 2, gone, gone + 1])
    ((folder, sim),) = job.sims.items()
    (fx,) = job.input["effects"]
    assert fx["kind"] == "fluid" and fx["folder"] == folder and folder.startswith("build/shots/demo/fluid-")
    last = round((gone - 1.0) * fluids.RATE) + 1
    assert fx["steps"] == [0, 1, 16, last - 15, last, 0]
    assert fx["left"] == [1, 1, 1, 0.5, 0, 0]  # it thins out, and is never cut off
    spec = sim.job["simulate"]
    assert spec["steps"] == last and spec["on"] == fluids.RATE and spec["asset"] == "box"
    assert set(DESCRIBE_FLUIDS) == set(FLUIDS)


def test_from_the_start_it_is_already_in_the_air_and_the_model_stands_still_until_then(tmp_path):
    root, shot = _shot(tmp_path, [{**SMOKE, "from": "start"}],
                       motion=[{"asset": "box", "move": [3, 0, 0], "from": "start", "to": "end"}])
    job = _job(root, shot, [0.0])
    ((_, sim),) = job.sims.items()
    before = round(FLUIDS["smoke"]["before"] * fluids.RATE)
    assert job.input["effects"][0]["steps"] == [before + 1]
    along = [p[1] for p in sim.job["placed"]["box"]]
    assert set(along[:before + 1]) == {0.0} and along[before + 10] > 0
    # after the steps comes how the shot opens, which the model is stood by as in a render
    assert sim.job["framing_from"] == sim.job["simulate"]["steps"] == len(along) - 1 and along[-1] == 0


def test_one_that_gives_nothing_off_is_not_simulated(tmp_path):
    root, shot = _shot(tmp_path, [{**SMOKE, "amount": 0}])
    assert not _job(root, shot, [1.5]).sims and _job(root, shot, [1.5]).input["effects"] == []
    root, shot = _shot(tmp_path / "late", [SMOKE])
    assert not _job(root, shot, [0.2], at={"open": 1.0, "close": 1.0}).sims


def test_a_preview_a_draft_and_a_final_share_one_simulation_and_only_what_moves_the_smoke_makes_another(tmp_path):
    root, shot = _shot(tmp_path, [SMOKE])

    def folder(shot, times=(1.5,), quality="draft", at=None):
        (one,) = _job(root, shot, list(times), quality, at).sims
        return one
    first = folder(shot)
    assert folder(shot, [0.0, 1.0, 3.0], "final") == folder(shot, [1.7], "preview") == first
    same = {"camera": {"lens": 85}, "world": {"light": "night"}}
    assert folder(_again(root, [{**SMOKE, "color": "#ff0000"}], **same)) == first
    turn = [{"asset": "box", "turn": 90, "from": "start", "to": "end"}]
    others = [folder(_again(root, [SMOKE], motion=turn)), folder(_again(root, [{**SMOKE, "amount": 2}])),
              folder(_again(root, [{**SMOKE, "parts": ["core"]}])), folder(_again(root, [{**SMOKE, "emit": "fire"}])),
              folder(_again(root, [SMOKE]), at={"open": 1.0, "close": 3.0})]
    assert len({first, *others}) == 6
    model = root / "research" / "assets" / "m.gltf"
    model.write_text(model.read_text().replace("0.6, 0.6, 0.6", "0.5, 0.6, 0.6"))
    assert folder(_again(root, [SMOKE])) != first


@pytest.fixture
def solver(monkeypatch):
    """The bridge's `simulate`, faked: it writes each step's file and fluid.json, and notes every run."""
    from pathlib import Path

    runs = []

    def run(job, work, blender, on_event=None, **_):
        runs.append(work)
        out = Path(job["out"])
        out.mkdir(parents=True, exist_ok=True)
        for k in range(1, job["simulate"]["steps"] + 1):
            (out / fluids.step_file(k)).write_bytes(b"x")
        if solver.fails:
            raise BlenderError("no memory")
        on_event({"event": "step", "n": 1, "of": 2, "ms": 3000})
        (out / fluids.DONE).write_text("{}")
        return []
    solver.fails, solver.runs = False, runs
    monkeypatch.setattr(sims, "run_job", run)
    monkeypatch.setattr(BlenderEngine, "_app", lambda self: Path("blender"))
    return solver


def test_a_simulation_runs_once_whole_or_not_at_all_and_a_farm_gets_only_the_steps_its_frames_show(tmp_path, solver):
    root, shot = _shot(tmp_path, [SMOKE])
    engine, notes = get_engine("blender"), []
    job = _job(root, shot, [0.0, 1.0, 1.5])
    (folder,) = job.sims
    solver.fails = True
    with pytest.raises(BlenderError, match="no memory"):
        engine.prepare(job, root, [1, 2, 3])
    assert not list((root / "build" / "shots" / "demo").iterdir())  # nothing half done is left to be read
    solver.fails = False
    had = list(job.files)
    engine.prepare(job, root, [1, 3], notes.append)
    assert job.files == [*had, *(root / folder / f for f in (fluids.DONE, "00016.vdb"))]
    assert all(p.is_file() for p in job.files) and len(solver.runs) == 2
    assert "once" in notes[0] and "1 of 2 steps" in notes[1]
    engine.prepare(_job(root, shot, [1.9], "final"), root, [1])
    assert len(solver.runs) == 2


def test_only_the_newest_simulations_of_a_shot_are_kept_and_all_of_the_last_day(tmp_path, solver):
    root, shot = _shot(tmp_path, [SMOKE])
    folders, now = [], time.time()
    for k in range(sims.KEEP + 3):
        job = _job(root, shot, [1.5], at={"open": 1.0, "close": 2.0 + k / 10})
        get_engine("blender").prepare(job, root, [1])
        folders += job.sims
    assert all((root / f).is_dir() for f in folders)  # a series that uses a shot in many ways finds them all again
    for k, f in enumerate(folders):
        os.utime(root / f, (now - 2 * sims.RECENT + k,) * 2)
    get_engine("blender").prepare(job, root, [1])
    assert [f for f in folders if (root / f).is_dir()] == folders[-sims.KEEP - 1:]
    half = root / "build" / "shots" / "demo" / ".fluid-0123-999999999-1"  # left by a manimvox that was stopped
    half.mkdir()
    get_engine("blender").prepare(_job(root, shot, [1.5], at={"open": 1.0, "close": 9.0}), root, [1])
    assert os.name == "nt" or not half.exists()


def test_a_simulation_that_lost_some_of_its_files_is_worked_out_again(tmp_path, solver):
    root, shot = _shot(tmp_path, [SMOKE])
    job = _job(root, shot, [1.5])
    (folder,) = job.sims
    for lost in (fluids.DONE, "00016.vdb"):
        get_engine("blender").prepare(job, root, [1])
        (root / folder / lost).unlink()
        runs = len(solver.runs)
        get_engine("blender").prepare(job, root, [1])
        assert len(solver.runs) == runs + 1 and (root / folder / lost).is_file()


def test_a_longer_shot_and_what_another_model_does_simulate_nothing_again(tmp_path):
    root, _ = _shot(tmp_path, [])

    def sims(effect, length, motion=(), at=None):
        (root / "shots" / "demo.json").write_text(json.dumps({
            "assets": {**MODEL, "other": MODEL["box"]}, "marks": ["open", "close"], "effects": [effect],
            "motion": list(motion)}))
        return _job(root, load_shot(root, "demo"), [1.5], at=at, length=length).sims
    turn = {"asset": "box", "turn": 90, "from": "open", "to": "close"}
    assert len({f for length in (8.0, 8.0333, 12.0) for f in sims(SMOKE, length, [turn])}) == 1
    assert len({f for length in (8.0, 8.0333) for f in sims({**SMOKE, "to": "end"}, length, [turn])}) == 1
    assert sims(SMOKE, 8.0, [turn]).keys() == sims(SMOKE, 8.0, [turn, {**turn, "asset": "other"}]).keys()
    # and nothing for a frame that shows none of it
    shot = load_shot(root, "demo")
    assert not _job(root, shot, [0.2]).sims and _job(root, shot, [0.2, 1.2]).sims


def test_a_jump_is_a_step_of_its_own(tmp_path):
    root, shot = _shot(tmp_path, [SMOKE], motion=[
        {"asset": "box", "move": [5, 0, 0], "from": "open", "to": "close"}])
    ((_, sim),) = _job(root, shot, [1.5], at={"open": 1.0, "close": 2.0}).sims.items()
    assert sim.job["simulate"]["jumps"] == []
    shot = _again(root, [{**SMOKE, "from": "start"}], motion=[
        {"asset": "box", "move": [5, 0, 0], "from": "open", "to": "close"}])
    ((_, sim),) = _job(root, shot, [1.5], at={"open": 1.01, "close": 1.01}).sims.items()
    (step,) = sim.job["simulate"]["jumps"]
    along = [p[1] for p in sim.job["placed"]["box"]]
    assert along[step - 2] == 0 and along[step - 1] == 5  # the steps are numbered from 1


def test_every_restart_of_a_loop_is_a_jump_though_it_comes_right_on_a_step(tmp_path):
    from .test_shots_motion import _animated_cube

    root, _ = _shot(tmp_path, [])
    _animated_cube(root / "research" / "assets" / "m.gltf", lift=6)
    missed, seen = 0, 0
    for speed in (0.5, 1, 1.25, 2, 3):
        shot = _again(root, [SMOKE], motion=[{"asset": "box", "play": "Rise", "loop": True, "speed": speed,
                                              "from": "open", "to": "end"}])
        for start in (0.2, 0.6, 1.0, 1.7, 2.0):
            ((_, sim),) = _job(root, shot, [start + 1], at={"open": start, "close": 9.0}, length=10.0).sims.items()
            at = [t for _, t in sim.job["motion"]["box"]["track"][:sim.job["framing_from"]]]
            back = {k + 1 for k in range(1, len(at)) if at[k] < at[k - 1]}
            seen, missed = seen + len(back), missed + len(back ^ set(sim.job["simulate"]["jumps"]))
    assert seen > 100 and missed == 0


def test_a_preview_says_that_it_simulates(tmp_path, solver, monkeypatch, capsys):
    from manimvox.cli import main

    monkeypatch.setenv("MANIMVOX_EXPERIMENTAL", "shots")
    monkeypatch.setattr(BlenderEngine, "fingerprint", lambda self: "blender")
    monkeypatch.setattr(BlenderEngine, "status", lambda self: EngineStatus(True, "here"))
    monkeypatch.setattr(BlenderEngine, "run",
                        lambda self, job, root, out, frames, note: (out.mkdir(), (out / "00001.png").write_bytes(b"p")))
    root, _ = _shot(tmp_path, [SMOKE])
    monkeypatch.chdir(root)
    assert main(["shots", "preview", "demo", "--at", "open"]) == 0
    assert "shots: simulating" in capsys.readouterr().out


def test_the_question_before_a_farm_render_counts_the_simulation(tmp_path, solver, monkeypatch):
    from manimvox.shots import render, targets

    class Farm(targets.RenderTarget):
        name, remote = "farm", True

        def status(self, root, engine):
            return targets.TargetStatus(True, "here")

        def fingerprint(self, root, engine):
            return "farm"
    monkeypatch.setitem(targets._FACTORIES, "farm", Farm)
    monkeypatch.setenv("MANIMVOX_EXPERIMENTAL", "shots")
    root, _ = _shot(tmp_path, [SMOKE])
    monkeypatch.setattr(BlenderEngine, "check", lambda self, shot: [])
    asked = []
    with pytest.raises(render.ShotsError, match="not sent"):
        render.render_shot(root, "demo", where="farm", engine="blender", times=AT, length=2.0,
                           confirm=lambda q: asked.append(q) or False)
    assert len(solver.runs) == 1 and "12 project files" in asked[0]  # the model, fluid.json and a step for each of 10


@pytest.fixture
def brief(monkeypatch):
    """Smoke and fire that are gone soon after their second mark, so a test simulates little that it does not see."""
    for look in FLUIDS.values():
        monkeypatch.setitem(look, "after", 0.3)


def _draw(root, shot, times, out, length=1.2):
    import dataclasses

    from PIL import Image

    engine, quality = get_engine("blender"), dataclasses.replace(QUALITIES["draft"], size=(320, 180))
    job = engine.compile(shot, timing(shot, times={"open": 0.3, "close": 0.8}, length=length), quality, times, root)
    frames = list(range(1, len(times) + 1))
    engine.prepare(job, root, frames)
    engine.run(job, root, out, frames)
    return job, [Image.open(out / f"{n:05d}.png").convert("RGB") for n in frames]


@pytest.mark.blender
def test_blender_fire_burns_from_its_mark_on_a_moving_model_and_a_preview_shows_what_the_render_does(tmp_path):
    from .test_shots import _blender
    from .test_shots_particles import _apart

    _blender()
    more = {"world": {"light": "dramatic"}, "motion": [{"asset": "box", "move": [2, 0, 0], "from": "start",
                                                        "to": "end"}]}
    root, bare = _shot(tmp_path, [], **more)
    times = [0.2, 0.7, 1.1]
    _, without = _draw(root, bare, times, tmp_path / "bare")
    fire = _again(root, [{**SMOKE, "emit": "fire"}], **more)
    job, burning = _draw(root, fire, times, tmp_path / "many")
    before, during, after = (_apart(a, b) for a, b in zip(burning, without))
    assert before < 0.05 and during > 1 and after > 0.1, (before, during, after)
    red, _, blue = (sum(c.getdata()) - sum(d.getdata()) for c, d in zip(burning[1].split(), without[1].split()))
    assert red > 2 * abs(blue)
    (folder,) = job.sims
    made = (root / folder).stat().st_ino
    _, (alone,) = _draw(root, fire, [0.7], tmp_path / "alone")
    assert _apart(alone, burning[1]) < 0.05 and (root / folder).stat().st_ino == made  # not simulated again


WHERE = """
import json, sys
import bpy, numpy
folder, step = sys.argv[-2:]
made = json.load(open(folder + "/fluid.json"))
volume = bpy.data.volumes.new("v")
volume.filepath = folder + "/" + step
volume.grids.load()
try:
    import openvdb
except ImportError:
    import pyopenvdb as openvdb
cells = numpy.zeros([round(s / made["cell"]) for s in made["size"]], dtype="f")
openvdb.read(folder + "/" + step, "density").copyToArray(cells)
at = numpy.argwhere(cells > 0.05)
low = numpy.array(made["low"]) + made["cell"] / 2
print("WHERE " + json.dumps([(low + at.min(axis=0) * made["cell"]).tolist(), (low + at.max(axis=0) * made["cell"]).tolist(),
                             made["cell"], (cells > 0.05).any(axis=(0, 1)).tolist()] if len(at) else None))
"""


def _where(tmp_path, job, root, step, levels=False):
    """Simulate `job`, then: the lowest and the highest cell with smoke at `step`, and a cell's size; or, with
    `levels`, whether there is any at each height."""
    engine = get_engine("blender")
    engine.prepare(job, root, [1])
    (folder,) = job.sims
    (tmp_path / "where.py").write_text(WHERE)
    ran = subprocess.run([str(engine._app()), "-b", "--factory-startup", "--python", str(tmp_path / "where.py"), "--",
                          str(root / folder), fluids.step_file(step)], check=False, capture_output=True, text=True,
                         timeout=120)
    (line,) = [k for k in ran.stdout.splitlines() if k.startswith("WHERE ")] or [ran.stdout + ran.stderr]
    got = json.loads(line.removeprefix("WHERE "))
    assert got, "there is no smoke at all"
    return got[3] if levels else got[:3]


@pytest.mark.blender
def test_blender_smoke_comes_off_the_part_named_where_it_is(tmp_path, brief):
    from .test_shots import _blender

    _blender()
    root, shot = _shot(tmp_path, [{**SMOKE, "parts": ["core"]}])
    job = _job(root, shot, [0.3], at={"open": 0.3, "close": 0.4}, length=0.5)
    low, high, cell = _where(tmp_path, job, root, 1)
    # the skin, 2 units across, is made 4 / sqrt(3) across, on the ground; the core is 0.4 of it, in its middle
    skin = 2 / 3 ** 0.5
    for axis, middle in enumerate((0, 0, skin)):
        assert (low[axis] + high[axis]) / 2 == pytest.approx(middle, abs=cell * 1.5)
        assert (high[axis] - low[axis]) / 2 == pytest.approx(skin * 0.4, abs=cell * 3)


@pytest.mark.blender
def test_blender_a_flat_model_on_the_ground_burns(tmp_path, brief):
    from .test_shots import _blender

    _blender()
    root, shot = _shot(tmp_path, [{**SMOKE, "emit": "fire"}])
    model = root / "research" / "assets" / "m.gltf"
    doc = json.loads(model.read_text())
    doc["nodes"][0]["scale"] = [1, 0.005, 1]
    model.write_text(json.dumps(doc))
    job = _job(root, shot, [1.2], at={"open": 0.3, "close": 1.3}, length=1.4)
    low, high, cell = _where(tmp_path, job, root, 28)
    assert high[2] - low[2] > cell * 3 and low[2] > -cell  # it rises from the ground, and none is under it


@pytest.mark.blender
def test_blender_a_loop_that_jumps_back_leaves_no_fire_on_the_way(tmp_path, brief):
    from .test_shots import _blender
    from .test_shots_motion import _animated_cube

    _blender()
    root, _ = _shot(tmp_path, [])
    _animated_cube(root / "research" / "assets" / "m.gltf", lift=6)  # up 6 of its sides, and back at once
    shot = _again(root, [SMOKE], motion=[{"asset": "box", "play": "Rise", "speed": 4, "loop": True, "from": "start",
                                          "to": "end"}])
    # from just before it is at the top; a step after it is back there is smoke at the foot and at the top only
    job = _job(root, shot, [0.3], at={"open": 0.22, "close": 0.36}, length=0.45)
    ((_, sim),) = job.sims.items()
    cells = _where(tmp_path, job, root, sim.job["simulate"]["jumps"][0] + 1, levels=True)
    empty = max(len(run) for run in "".join("x" if c else "." for c in cells).strip(".").split("x"))
    assert empty > len(cells) / 3, cells


@pytest.mark.blender
@pytest.mark.parametrize("model", ["skinned", "nested"])
def test_blender_a_fast_model_leaves_no_gaps_however_it_is_moved(tmp_path, brief, model):
    from .test_shots import _blender
    from .test_shots_particles import _two_bones

    _blender()
    root, _ = _shot(tmp_path, [])
    path = root / "research" / "assets" / "m.gltf"
    if model == "skinned":
        _two_bones(path, lift=12)
        motion, effect = {"play": "Left", "speed": 6}, SMOKE
    else:
        doc = json.loads(path.read_text())  # its core hangs five nodes deep
        n = len(doc["nodes"])
        doc["nodes"][0]["children"] = [1, n]
        doc["nodes"] += [{"name": f"in{k}", "children": [n + k + 1 if k < 3 else 2]} for k in range(4)]
        path.write_text(json.dumps(doc))
        motion, effect = {"move": [0, 4, 0]}, {**SMOKE, "parts": ["core"]}
    shot = _again(root, [effect], motion=[{"asset": "box", "from": "open", "to": "close", **motion}])
    job = _job(root, shot, [0.5], at={"open": 0.3, "close": 0.5}, length=0.6)
    cells = _where(tmp_path, job, root, 7, levels=True)
    trail = "".join("x" if c else "." for c in cells).strip(".")
    assert len(trail) > len(cells) / 4 and "." not in trail, trail


@pytest.mark.blender
def test_blender_a_model_that_grows_smokes_by_its_full_size_and_where_it_goes_later_does_not_matter(tmp_path, brief):
    from .test_shots import _blender

    _blender()
    root, _ = _shot(tmp_path, [])

    def space(*motion):
        shot = _again(root, [SMOKE], motion=[{"asset": "box", **m} for m in motion])
        job = _job(root, shot, [0.5], at={"open": 0.3, "close": 0.5}, length=0.8)
        get_engine("blender").prepare(job, root, [1])
        (folder,) = job.sims
        return json.loads((root / folder / fluids.DONE).read_text())
    still = space()
    grown = space({"scale": 0.1, "from": "start", "to": "open"}, {"scale": 10, "from": "open", "to": "close"})
    away = space({"move": [20, 0, 0], "from": "close", "to": "end"})
    # it is not quite grown on the last step that gives any off
    assert grown["unit"] == pytest.approx(still["unit"], rel=0.2)
    assert grown["size"] == pytest.approx(still["size"], rel=0.25)
    assert away["size"] == pytest.approx(still["size"], rel=0.05)
