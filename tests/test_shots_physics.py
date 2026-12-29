"""Models that fall, phase 6c (issue #91): `physics` in a shot's motion, worked out once and then only read."""
import base64
import dataclasses
import json
import math
import struct
import subprocess
from itertools import pairwise
from pathlib import Path

import pytest

from manimvox.shots import physics, sims
from manimvox.shots.engines import QUALITIES, BlenderEngine, get_engine
from manimvox.shots.render import check_shot
from manimvox.shots.shot import ShotError, load_shot, timing

from .test_shots_motion import _animated_cube
from .test_shots_particles import _two_bones

SIDES = [0, 1, 3, 0, 3, 2, 4, 6, 7, 4, 7, 5, 0, 4, 5, 0, 5, 1, 2, 3, 7, 2, 7, 6, 0, 2, 6, 0, 6, 4, 1, 5, 7, 1, 7, 3]


def _solids(path: Path, parts: dict, tris: dict | None = None) -> None:
    """A real glTF, Y up: under a node `all`, a node for each of `parts`, a box (its middle, its size) or, when it is in
    `tris`, a mesh (its middle, its vertices) of those triangles."""
    path.parent.mkdir(parents=True, exist_ok=True)
    blob, views, accessors, meshes, nodes = b"", [], [], [], []

    def add(data, component, count, kind, **more):
        nonlocal blob
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(data)})
        blob += data
        accessors.append({"bufferView": len(views) - 1, "componentType": component, "count": count, "type": kind,
                          **more})
        return len(accessors) - 1
    for name, (middle, form) in parts.items():
        faces = (tris or {}).get(name)
        if faces is None:
            faces, form = SIDES, [(x * form[0] / 2, y * form[1] / 2, z * form[2] / 2)
                                  for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
        ends = {k: [f(p[a] for p in form) for a in range(3)] for k, f in (("min", min), ("max", max))}
        at = add(b"".join(struct.pack("<3f", *p) for p in form), 5126, len(form), "VEC3", **ends)
        meshes.append({"primitives": [{"attributes": {"POSITION": at},
                                       "indices": add(struct.pack(f"<{len(faces)}I", *faces), 5125, len(faces),
                                                      "SCALAR")}]})
        nodes.append({"name": name, "mesh": len(meshes) - 1, "translation": list(middle)})
    nodes.append({"name": "all", "children": list(range(len(nodes)))})
    path.write_text(json.dumps({
        "asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [len(nodes) - 1]}], "nodes": nodes,
        "meshes": meshes, "accessors": accessors, "bufferViews": views,
        "buffers": [{"byteLength": len(blob),
                     "uri": "data:application/octet-stream;base64," + base64.b64encode(blob).decode()}]}))


CRATE = {"c": ((0, 0, 0), (0.5, 0.5, 0.5))}
TABLE = {"top": ((0, 0.55, 0), (2, 0.1, 1)), "left": ((-0.9, 0.25, 0), (0.1, 0.5, 0.8)),
         "right": ((0.9, 0.25, 0), (0.1, 0.5, 0.8))}
FALL = {"asset": "crate", "physics": "fall", "from": "start", "to": "end"}
AT = {"open": 1.0, "close": 2.0}


def _shot(tmp_path, motion, crate=None, **more):
    """A crate, half a metre, 2 m up, and a table beside it."""
    root = tmp_path / "proj"
    if not (root / "a").is_dir():
        _solids(root / "a" / "crate.gltf", CRATE)
        _solids(root / "a" / "table.gltf", TABLE)
        (root / "shots").mkdir()
    assets = more.pop("assets", {"crate": {"file": "a/crate.gltf", "at": [0, 2, 0], **(crate or {})},
                                 "table": {"file": "a/table.gltf", "at": [3, 0, 0]}})
    (root / "shots" / "demo.json").write_text(json.dumps({"assets": assets, "marks": ["open", "close"],
                                                          "motion": motion, **more}))
    return root, load_shot(root, "demo")


def _job(root, shot, times, quality="draft", at=None, length=4.0):
    quality = dataclasses.replace(QUALITIES[quality], size=(320, 180))
    return get_engine("blender").compile(shot, timing(shot, times={**AT, **(at or {})}, length=length), quality, times,
                                         root)


def _fall(job):
    """The simulation of a job's falls."""
    return job.sims[job.input["physics"]["folder"]].job


def test_a_fall_is_read_and_told_in_a_few_words(tmp_path):
    _, shot = _shot(tmp_path, [FALL, {**FALL, "asset": "table", "parts": ["right", "left"], "push": [3, 0, -1.5],
                                      "bounce": 0.6, "from": "open", "to": "close"}])
    assert [m.text() for m in shot.motion] == ["crate fall start->end",
                                               "table fall [left, right] push [3, 0, -1.5] bounce 0.6 open->close"]
    assert "fall" in json.dumps(shot.data(tmp_path / "proj"))


@pytest.mark.parametrize(("item", "says"), [
    ({**FALL, "physics": "explode"}, "physics must be fall, got 'explode'"),
    ({**FALL, "physics": ["fall"]}, "physics must be fall"),
    ({**FALL, "push": 3}, "push must be [right, up, toward the camera] in metres a second"),
    ({**FALL, "push": [0, 1e6, 0]}, "push[1] must be a number from -100 to 100"),
    ({**FALL, "bounce": 2}, "bounce must be a number from 0 to 1"),
    ({**FALL, "turn": 90}, "must do one thing"),
    ({"asset": "crate", "turn": 90, "push": [1, 0, 0], "from": "start", "to": "end"}, "push is only for physics"),
    ({**FALL, "asset": "table", "parts": ["leg"]}, "'leg' (no node has it)"),
    ({**FALL, "asset": "table", "parts": ["all", "left"]}, "all and left share meshes"),
])
def test_a_fall_with_a_fault_says_what_it_is(tmp_path, item, says):
    with pytest.raises(ShotError) as e:
        _shot(tmp_path, [item])
    assert says in str(e.value)


def test_what_falls_is_moved_by_nothing_else_from_then_on_and_falls_once(tmp_path):
    move = {"asset": "crate", "move": [1, 0, 0], "from": "start", "to": "end"}
    _shot(tmp_path, [move, {**FALL, "from": "open"}])  # what it did before the fall may last longer than that
    for late in ("open", "close"):
        with pytest.raises(ShotError, match="starts once crate falls"):
            _shot(tmp_path, [{**move, "from": late}, {**FALL, "from": "open"}])
    with pytest.raises(ShotError, match="fall in two items"):
        _shot(tmp_path, [FALL, {**FALL, "from": "open"}])
    legs = [{**FALL, "asset": "table", "parts": [p], "from": f} for p, f in (("left", "open"), ("right", "close"))]
    _shot(tmp_path, [*legs, {**move, "asset": "table", "from": "close"}])  # what is left of it may still move
    with pytest.raises(ShotError, match="fall in two items"):
        _shot(tmp_path, [*legs, {**FALL, "asset": "table"}])


def test_a_part_on_a_skeleton_cannot_fall_by_itself(tmp_path):
    root, _ = _shot(tmp_path, [])
    _two_bones(root / "a" / "table.gltf")
    with pytest.raises(ShotError, match="body bend with a skeleton"):
        _shot(tmp_path, [{**FALL, "asset": "table", "parts": ["body"]}])


def test_a_model_is_held_as_it_was_let_go_and_its_speed_is_read_just_before(tmp_path):
    root, shot = _shot(tmp_path, [{"asset": "crate", "move": [4, 0, 0], "from": "start", "to": "end"},
                                  {**FALL, "from": "open", "to": "close"}])
    job = _job(root, shot, [0.5, 1.0, 3.0])
    along = [p[1] for p in job.input["placed"]["crate"][:3]]
    assert along[0] < along[1] == along[2]
    fall = _fall(job)
    (body,), times = fall["fall"]["bodies"], fall["fall"]["times"]
    assert (body["from"], body["until"], body["lead"]) == (1.0, 2.0, [0.99, 1.0])
    assert {0.99, 1.0, 2.0} <= set(times) and times[0] >= 0.97 and times[-1] == 2.0
    assert all(b - a > 1e-4 for a, b in pairwise(times))
    # each step, and then the times the ground is found at
    assert fall["framing_from"] == len(times) < len(fall["placed"]["crate"])


def test_one_that_is_put_elsewhere_that_moment_goes_as_it_went_until_then(tmp_path):
    def lead(motion, at, **more):
        root, shot = _shot(tmp_path, motion, **more)
        return _fall(_job(root, shot, [0.0], at=at))["fall"]["bodies"][0]["lead"]
    lift, marks = {"asset": "crate", "move": [0, 2, 0], "from": "open", "to": "close"}, ["open", "close", "late"]
    # it is lifted at once, and did not fly there
    at = {"open": 1.0, "close": 1.0, "late": 1.0}
    assert lead([lift, {**FALL, "from": "late"}], at, marks=marks) == [0.9899, 0.9999]
    assert lead([FALL], {}) is None  # at rest: nothing is before the shot
    # a clip that starts over then: as fast as it went
    _animated_cube(tmp_path / "proj" / "a" / "crate.gltf")
    loop = {"asset": "crate", "play": "Rise", "loop": True, "from": "start", "to": "end"}
    assert lead([loop, {**FALL, "from": "close"}], {}) == [1.9899, 1.9999]


def test_a_loop_starts_over_between_two_steps_close_together_so_it_hits_nothing_on_its_way_back(tmp_path):
    root, _ = _shot(tmp_path, [])
    _animated_cube(root / "a" / "table.gltf")
    loop = {"asset": "table", "play": "Rise", "loop": True, "from": "start", "to": "end"}
    fall = _fall(_job(*_shot(tmp_path, [FALL, loop]), [0.0]))
    times, at = fall["fall"]["times"], [t for _, t in fall["motion"]["table"]["track"]]
    back = [b - a for a, b, p, q in zip(times, times[1:], at, at[1:]) if q < p]
    assert len(back) >= 3 and max(back) == pytest.approx(physics.JUMP, abs=1e-6)


def test_a_fall_with_no_time_to_happen_is_not_worked_out(tmp_path):
    root, shot = _shot(tmp_path, [{**FALL, "from": "close"}])
    for at in ({"close": 4.0}, {"close": 4.0, "open": 4.0}):
        job = _job(root, shot, [0.0], at=at)
        assert not job.sims and "physics" not in job.input
    # and what else moves the model goes on
    root, shot = _shot(tmp_path, [{"asset": "crate", "move": [4, 0, 0], "from": "start", "to": "end"},
                                  {**FALL, "from": "open", "to": "close"}])
    along = [p[1] for p in _job(root, shot, [1.0, 2.0], at={"close": 1.0}).input["placed"]["crate"][:2]]
    assert along[1] > along[0] + 0.5


def test_every_quality_and_camera_shares_one_fall_and_whatever_is_in_its_way_makes_another(tmp_path):
    root, shot = _shot(tmp_path, [FALL])

    def folder(shot, times=(0.5,), quality="draft", **more):
        (one,) = _job(root, shot, list(times), quality, **more).sims
        return one
    first = folder(shot)
    assert first.startswith("build/shots/demo/physics-")
    assert {folder(shot, (0.0, 3.0)), folder(shot, quality="final"), folder(shot, length=4.03),
            folder(_shot(tmp_path, [FALL], camera={"lens": 35, "elevation": 40})[1])} == {first}
    push = {"asset": "table", "move": [-1, 0, 0], "from": "open", "to": "close"}
    others = [folder(_shot(tmp_path, m)[1]) for m in ([{**FALL, "bounce": 0.5}], [{**FALL, "push": [1, 0, 0]}],
                                                      [FALL, push], [{**FALL, "to": "close"}])]
    assert len({first, *others}) == 5


def test_smoke_on_a_falling_model_is_worked_out_after_its_fall_and_no_other_smoke_waits_for_it(tmp_path):
    smoke = {"asset": "crate", "emit": "smoke", "from": "start", "to": "end"}
    root, shot = _shot(tmp_path, [FALL], effects=[smoke, {**smoke, "asset": "table"}])
    job = _job(root, shot, [0.5])
    kinds = [Path(f).name.split("-")[0] for f in job.sims]
    assert kinds == ["physics", "fluid", "fluid"]
    _, mine, other = (s.job for s in job.sims.values())
    assert mine["physics"]["folder"] == job.input["physics"]["folder"] and "physics" not in other
    assert len(mine["physics"]["clock"]) == mine["simulate"]["steps"] + 1


def test_the_fall_goes_to_the_farm_with_the_job(tmp_path, monkeypatch):
    def run(job, work, blender, on_event=None, **_):
        Path(job["out"]).mkdir(parents=True)
        for name in (physics.STEPS, physics.DONE):
            (Path(job["out"]) / name).write_text("x")
        return []
    monkeypatch.setattr(sims, "run_job", run)
    monkeypatch.setattr(BlenderEngine, "_app", lambda self: Path("blender"))
    root, shot = _shot(tmp_path, [FALL])
    job, notes = _job(root, shot, [0.0, 0.5]), []
    had = list(job.files)
    get_engine("blender").prepare(job, root, [1], notes.append)
    (folder,) = job.sims
    assert job.files == [*had, root / folder / physics.DONE, root / folder / physics.STEPS]
    assert notes == ["shots: simulating the fall of crate, once: later previews and renders reuse it"]


def test_a_check_warns_of_a_falling_model_in_the_wrong_unit(tmp_path):
    root, _ = _shot(tmp_path, [FALL])
    assert not [w for w in check_shot(root, "demo")[1] if "falls" in w]
    _solids(root / "a" / "crate.gltf", {"c": ((0, 0, 0), (80, 80, 80))})
    (warning,) = [w for w in check_shot(root, "demo")[1] if "falls" in w]
    assert "80 m long" in warning and "assets.crate.size" in warning
    _shot(tmp_path, [FALL], crate={"size": 0.5})
    assert not [w for w in check_shot(root, "demo")[1] if "falls" in w]


PROBE = """
import json, sys
from pathlib import Path
source, path = sys.argv[-2:]
g = {"__name__": "probe", "__file__": source}
exec(compile(Path(source).read_text().split("\\ntry:\\n    main()")[0], source, "exec"), g)
job = json.loads(Path(path).read_text())
(view, reach), radius, floor, parts, poses, born = g["stand"](job)
g["effects"]({**job, "effects": [f for f in job.get("effects") or [] if f["kind"] == "cut"]}, parts, radius, poses, born, floor)
planes = [o for o in g["bpy"].data.objects if o.name.startswith("table cut")]
def seen():
    out = {}
    if planes:  # a point on each, and the way across it
        out["cuts"] = [[list(o.matrix_world.translation), list(o.matrix_world.to_3x3().normalized().col[axis])]
                       for o in planes]
    for aid, meshes in parts.items():
        for m in meshes:
            at = g["points"]([m])
            m_ = g["bpy"].data.objects[aid].matrix_world
            out[aid + "/" + m.get("manimvox_node", m.name)] = {
                "low": at.min(axis=0).tolist(), "high": at.max(axis=0).tolist(), "middle": at.mean(axis=0).tolist(),
                "out": float(g["numpy"].linalg.norm(at - g["numpy"].array(view), axis=1).max() / reach)}
    return out
axis = {"right": 0, "top": 2}.get(next((f["side"] for f in job.get("effects") or [] if f["kind"] == "cut"), None), 0)
frames = []
for n in range(1, len(job["track"]) + 1):
    g["bpy"].context.scene.frame_set(n)
    frames.append(seen())
posed = []
for p in poses:
    g["pose_as"](p)
    posed.append(seen())
print("PROBE " + json.dumps({"metre": g["bpy"].data.objects[g["HOLDER"]].scale.x, "floor": floor, "frames": frames,
                             "poses": posed, "view": [*view, reach],
                             "whole": len(g["chosen"]("table", ["all"], parts)) if "table" in parts else 0}))
"""


@pytest.fixture
def drawn(tmp_path):
    """Works out a shot's falls and stands its models on each of `times`, as a render does: where each mesh is, by
    asset/node, and what the camera frames, all in metres; with the job."""
    from .test_shots import _blender

    _blender()

    def draw(shot_, times, **more):
        root, shot = shot_
        engine, job = get_engine("blender"), _job(root, shot, times, **more)
        engine.prepare(job, root, [1])
        (tmp_path / "probe.py").write_text(PROBE)
        (tmp_path / "job.json").write_text(json.dumps({**job.input, "root": str(root)}))
        from manimvox.shots.blender_app import BRIDGE

        ran = subprocess.run([str(engine._app()), "-b", "--factory-startup", "--python", str(tmp_path / "probe.py"),
                              "--", str(BRIDGE), str(tmp_path / "job.json")], check=False, capture_output=True,
                             text=True, timeout=120)
        (line,) = [k for k in ran.stdout.splitlines() if k.startswith("PROBE ")] or [ran.stdout + ran.stderr]
        got = json.loads(line.removeprefix("PROBE "))
        for frame in (*got["frames"], *got["poses"]):
            for at, _ in frame.get("cuts", []):
                at[:] = [v / got["metre"] for v in at]
            for part in (v for k, v in frame.items() if k != "cuts"):
                for k in ("low", "high", "middle"):
                    part[k] = [v / got["metre"] for v in part[k]]
        return got, job
    return draw


@pytest.mark.blender
def test_blender_a_model_falls_as_the_formula_says_lands_at_height_0_and_stays_in_the_frame(tmp_path, drawn):
    times = [0.0, 0.2, 0.4, 0.6, 3.9]
    got, _ = drawn(_shot(tmp_path, [{**FALL, "push": [2, 0, 0]}],
                         assets={"crate": {"file": "a/crate.gltf", "at": [0, 2, 0]}}), times)
    lows = [f["crate/c"]["low"][2] - got["floor"] / got["metre"] for f in got["frames"]]
    assert lows[0] == pytest.approx(2, abs=0.01)  # nothing stands at height 0, and the ground is there all the same
    for t, low, f in zip(times[1:4], lows[1:4], got["frames"][1:4]):
        assert low == pytest.approx(2 - 9.81 * t * t / 2, abs=0.03)
        assert f["crate/c"]["middle"][0] - got["frames"][0]["crate/c"]["middle"][0] == pytest.approx(2 * t, abs=0.03)
    assert lows[-1] == pytest.approx(0, abs=0.01)
    outs = [f["crate/c"]["out"] for f in got["frames"] + got["poses"]]
    assert 0.9 < max(outs) <= 1.01
    # and with no ground to be seen it still lands
    got, _ = drawn(_shot(tmp_path, [FALL], world={"ground": False},
                         assets={"crate": {"file": "a/crate.gltf", "at": [0, 2, 0]}}), [0.0, 3.9])
    first, last = (f["crate/c"]["low"][2] for f in got["frames"])
    assert got["floor"] is None and first - last == pytest.approx(2, abs=0.01)


@pytest.mark.blender
def test_blender_a_ball_bounces_as_high_as_it_should_and_stops_at_its_mark(tmp_path, drawn):
    times = [k / 60 for k in range(120)]
    assets = {"crate": {"file": "a/crate.gltf", "at": [0, 1, 0]}}
    ups = {}
    for bounce in (0.0, 0.7):
        got, _ = drawn(_shot(tmp_path, [{**FALL, "bounce": bounce}], assets=assets), times)
        lows = [f["crate/c"]["low"][2] - got["floor"] / got["metre"] for f in got["frames"]]
        landed = math.ceil((2 / 9.81) ** 0.5 * 60) + 2
        ups[bounce] = max(lows[landed:])
        assert min(lows) > -0.01  # never into the ground
    assert ups[0.0] < 0.03 and ups[0.7] == pytest.approx(0.7 ** 2, abs=0.08)
    got, _ = drawn(_shot(tmp_path, [{**FALL, "to": "open"}], assets=assets), [0.3, 0.35, 3.0], at={"open": 0.3})
    a, b, c = (f["crate/c"]["low"][2] for f in got["frames"])
    assert a == pytest.approx(b, abs=1e-4) == c and a - got["floor"] / got["metre"] == pytest.approx(
        1 - 9.81 * 0.09 / 2, abs=0.02)


@pytest.mark.blender
def test_blender_a_model_let_go_as_it_moves_keeps_its_speed_and_its_turn(tmp_path, drawn):
    assets = {"crate": {"file": "a/crate.gltf", "at": [0, 2, 0], "size": 0.5}}
    motion = [{"asset": "crate", "move": [2, 0, 0], "turn": 120, "from": "start", "to": "close"},
              {**FALL, "from": "open"}]
    times = [0.99, 1.0, 1.1, 1.2]
    got, _ = drawn(_shot(tmp_path, motion, assets=assets), times)
    x = [f["crate/c"]["middle"][0] for f in got["frames"]]
    before = (x[1] - x[0]) / 0.01
    assert before > 0.5 and (x[3] - x[1]) / 0.2 == pytest.approx(before, rel=0.05)
    # it is a box: how wide it looks says how far it has turned
    wide = [f["crate/c"]["high"][0] - f["crate/c"]["low"][0] for f in got["frames"]]
    turned = [60, 60 + 9, 60 + 18]  # half way at its mark, and at its fastest there: 90 degrees a second
    for w, a in zip(wide[1:], turned):
        a = math.radians(a)
        assert w == pytest.approx(0.5 * (abs(math.cos(a)) + abs(math.sin(a))), abs=0.02)


@pytest.mark.blender
def test_blender_parts_fall_by_themselves_off_a_model_that_goes_on(tmp_path, drawn):
    motion = [{"asset": "table", "move": [0, 1, 0], "from": "start", "to": "close"},
              {**FALL, "asset": "table", "parts": ["left", "right"], "from": "open"}]
    assets = {"table": {"file": "a/table.gltf"}}
    got, _ = drawn(_shot(tmp_path, motion, assets=assets), [0.0, 0.5, 1.0, 3.5])
    first, half, gone, last = got["frames"]
    for f in (half, gone):  # until then they go with the rest
        up = f["table/top"]["low"][2] - first["table/top"]["low"][2]
        assert up > 0.1
        for leg in ("table/left", "table/right"):
            for end in ("low", "high"):
                assert f[leg][end] == pytest.approx([a + b for a, b in zip(first[leg][end], (0, 0, up))], abs=1e-3)
    assert last["table/top"]["low"][2] > gone["table/top"]["low"][2] + 0.1
    ground = got["floor"] / got["metre"]
    assert last["table/left"]["low"][2] == pytest.approx(ground, abs=0.01)
    assert last["table/right"]["low"][2] == pytest.approx(ground, abs=0.01)
    assert got["whole"] == 3  # an effect on the node they were under still takes them in


@pytest.mark.blender
def test_blender_a_part_a_clip_moves_is_let_go_where_the_clip_has_it_and_the_others_stay(tmp_path, drawn):
    root, _ = _shot(tmp_path, [])
    _animated_cube(root / "a" / "table.gltf", xs=(0.0, 3.0))
    motion = [{"asset": "lift", "play": "Rise", "from": "start", "to": "end"},
              {**FALL, "asset": "lift", "parts": ["cube0"], "from": "open"}]
    got, _ = drawn(_shot(tmp_path, motion, assets={"lift": {"file": "a/table.gltf"}}),
                   [0.0, 0.4, 0.5, 0.6, 3.5], at={"open": 0.5})
    ups = [f["lift/cube0"]["low"][2] - got["frames"][0]["lift/cube0"]["low"][2] for f in got["frames"]]
    speed = (ups[2] - ups[1]) / 0.1  # the clip lifts it 2 in a second
    assert speed == pytest.approx(2, abs=0.05) and ups[3] == pytest.approx(ups[2] + 0.2 - 9.81 * 0.005, abs=0.03)
    assert ups[4] == pytest.approx(0, abs=0.01)
    others = [f["lift/cube1"]["middle"] for f in got["frames"]]
    assert all(o == pytest.approx(others[0], abs=1e-3) for o in others)


def _bowl(path):
    """A bowl 1 across and 0.5 deep, 0.05 thick."""
    n, m, ring, tris = 32, 10, [], []
    turns = [math.pi / 2 * i / m for i in range(m + 1)]
    for r, a in [(0.5, a) for a in turns] + [(0.45, a) for a in reversed(turns)]:
        ring.append([(r * math.sin(a) * math.cos(2 * math.pi * j / n), 0.5 - r * math.cos(a),
                      r * math.sin(a) * math.sin(2 * math.pi * j / n)) for j in range(n)])
    for i in range(len(ring) - 1):
        for j in range(n):
            a, b = i * n + j, i * n + (j + 1) % n
            tris += [a, a + n, b, b, a + n, b + n]
    _solids(path, {"bowl": ((0, 0, 0), [p for r in ring for p in r])}, {"bowl": tris})


@pytest.mark.blender
def test_blender_a_hollow_model_that_stands_catches_what_falls_and_one_that_moves_carries_it(tmp_path, drawn):
    root, _ = _shot(tmp_path, [])
    _bowl(root / "a" / "bowl.gltf")
    assets = {"crate": {"file": "a/crate.gltf", "at": [0, 1, 0], "size": 0.2},
              "bowl": {"file": "a/bowl.gltf", "at": [0, 0, 0]}}
    move = {"asset": "bowl", "move": [1, 0, 0], "from": "open", "to": "close"}
    got, _ = drawn(_shot(tmp_path, [FALL, move], assets=assets), [0.0, 0.95, 3.9], at={"close": 3.0})
    ground = got["floor"] / got["metre"]
    start, caught, carried = got["frames"]
    assert 0.03 < caught["crate/c"]["low"][2] - ground < 0.2  # inside, on the bottom, not on a lid over it
    went = carried["bowl/bowl"]["middle"][0] - start["bowl/bowl"]["middle"][0]
    assert went > 0.4 and carried["crate/c"]["middle"][0] == pytest.approx(went, abs=0.2)
    assert carried["crate/c"]["low"][2] - ground < 0.3


@pytest.mark.blender
@pytest.mark.parametrize("model", [_animated_cube, _two_bones])
def test_blender_what_a_clip_moves_is_in_the_way_and_a_model_let_go_from_one_stays_in_its_pose(tmp_path, drawn, model):
    root, _ = _shot(tmp_path, [])
    model(root / "a" / "table.gltf")
    name, clip = ("cube0", "Rise") if model is _animated_cube else ("body", "Left")
    assets = {"crate": {"file": "a/crate.gltf", "at": [0, 1.05, 0]}, "lift": {"file": "a/table.gltf", "at": [0, 0, 0]}}
    if model is _two_bones:  # the bone that rises is the left one, 1 off the model's middle
        assets["crate"]["at"] = [-1, 1.05, 0]
    play = {"asset": "lift", "play": clip, "from": "open", "to": "end"}
    got, _ = drawn(_shot(tmp_path, [FALL, play], assets=assets), [0.95, 3.9])
    before, after = (f["crate/c"]["low"][2] for f in got["frames"])
    top = got["frames"][1][f"lift/{name}"]["high"][2]
    assert after - before > 1.8 and after == pytest.approx(top, abs=0.05)  # lifted 2, on top of it
    # let go itself half way up, it goes on up at the clip's speed, and falls
    alone = {"lift": {"file": "a/table.gltf", "at": [0, 0, 0]}}
    got, _ = drawn(_shot(tmp_path, [{**play, "from": "start", "to": "close"}, {**FALL, "asset": "lift",
                                                                                  "from": "open"}], assets=alone),
                   [0.49, 0.5, 0.6, 3.5], at={"open": 0.5})
    was, gone, later, last = (f[f"lift/{name}"] for f in got["frames"])
    speed = (gone["middle"][2] - was["middle"][2]) / 0.01
    assert speed > 0.9 and later["middle"][2] - gone["middle"][2] == pytest.approx(speed * 0.1 - 9.81 * 0.005, abs=0.03)
    assert last["low"][2] == pytest.approx(got["floor"] / got["metre"], abs=0.02)
    if model is _two_bones:  # as stiff as a statue: its cubes are as far apart as when it was let go
        size = lambda p: sum((a - b) ** 2 for a, b in zip(p["low"], p["high"])) ** 0.5
        assert size(last) > 2


@pytest.mark.blender
def test_blender_a_stack_let_go_stands_until_it_is_hit(tmp_path, drawn):
    root, _ = _shot(tmp_path, [])
    _solids(root / "a" / "table.gltf", {f"b{k}": ((0, 0.1 + 0.2 * k, 0), (0.3, 0.2, 0.3)) for k in range(8)})
    names = [f"b{k}" for k in range(8)]
    assets = {"table": {"file": "a/table.gltf", "at": [0, 0, 0]},
              "crate": {"file": "a/crate.gltf", "at": [-1.5, 0.6, 0]}}
    motion = [{**FALL, "asset": "table", "parts": names},
              {"asset": "crate", "move": [1.5, 0, 0], "from": "open", "to": "close"}]
    got, job = drawn(_shot(tmp_path, motion, assets=assets), [0.0, 1.0, 3.9])
    start, still, hit = got["frames"]
    away = lambda f: max(math.dist(f[f"table/{n}"]["middle"], start[f"table/{n}"]["middle"]) for n in names)
    assert away(still) < 0.01 and away(hit) > 0.5
    # and the very same every time
    root, (folder,) = tmp_path / "proj", job.sims
    first = (root / folder / physics.STEPS).read_bytes()
    for _ in range(3):
        (root / folder / physics.DONE).unlink()
        get_engine("blender").prepare(job, root, [1])
        assert (root / folder / physics.STEPS).read_bytes() == first


@pytest.mark.blender
def test_blender_a_wall_that_bounces_does_not_burst_when_it_is_hit(tmp_path, drawn):
    root, _ = _shot(tmp_path, [])
    names = [f"b{x}{y}" for x in range(4) for y in range(6)]
    _solids(root / "a" / "table.gltf", {f"b{x}{y}": ((x * 0.4 + (y % 2) * 0.2, 0.1 + y * 0.2, 0), (0.39, 0.2, 0.2))
                                        for x in range(4) for y in range(6)})
    assets = {"table": {"file": "a/table.gltf"}, "crate": {"file": "a/crate.gltf", "at": [0.6, 0.3, 1.6]}}
    motion = [{**FALL, "asset": "table", "parts": names, "bounce": 0.8},
              {"asset": "crate", "move": [0, 0, -2], "from": "open", "to": "close"}]
    got, _ = drawn(_shot(tmp_path, motion, assets=assets), [0.0, 1.5, 2.0, 3.9])
    start = got["frames"][0]
    away = [math.dist(f[f"table/{n}"]["middle"], start[f"table/{n}"]["middle"]) for f in got["frames"] for n in names]
    # what hits it goes at about 4 metres a second: a brick may slide and roll some way, not fly off
    assert 0.5 < max(away) < 10


@pytest.mark.blender
@pytest.mark.parametrize(("across", "high", "up"), [(1, 5, 2), (3, 3, 2), (1, 8, 1)])
def test_blender_a_stack_that_drops_falls_over_and_does_not_burst(tmp_path, drawn, across, high, up):
    root, _ = _shot(tmp_path, [])
    parts = {f"p{x}{z}{k}": ((x * 0.21 + k % 2 * 0.02, 0.1 + 0.21 * k, z * 0.21), (0.2, 0.2, 0.2))
             for x in range(across) for z in range(across) for k in range(high)}
    _solids(root / "a" / "table.gltf", parts)
    assets = {"table": {"file": "a/table.gltf", "at": [0, up, 0]}}
    motion = [{**FALL, "asset": "table", "parts": list(parts)}]  # with the bounce it has when none is given
    got, _ = drawn(_shot(tmp_path, motion, assets=assets), [k / 30 for k in range(90)])
    for n in parts:
        lows = [f[f"table/{n}"]["low"][2] for f in got["frames"]]
        landed = lows.index(min(lows))
        assert max(lows[landed:]) - lows[landed] < 0.3
        assert max(b - a for a, b in pairwise(lows)) * 30 < 3


@pytest.mark.blender
@pytest.mark.parametrize("turn", [0, 45])
def test_blender_a_flat_sheet_falls_however_it_stands(tmp_path, drawn, turn):
    root, _ = _shot(tmp_path, [])
    _solids(root / "a" / "crate.gltf", {"c": ((0, 0, 0), (0.4, 0.4, 0))})
    got, _ = drawn(_shot(tmp_path, [{**FALL, "push": [0, 0, 0.3]}],
                         assets={"crate": {"file": "a/crate.gltf", "at": [0, 1, 0], "turn": turn}}), [0.0, 0.3, 3.9])
    first, falls, last = (f["crate/c"] for f in got["frames"])
    assert first["middle"][2] - falls["middle"][2] == pytest.approx(9.81 * 0.045, abs=0.02)
    ground = got["floor"] / got["metre"]
    assert last["low"][2] == pytest.approx(ground, abs=0.01) and last["high"][2] < ground + 0.05  # it lies flat


@pytest.mark.blender
def test_blender_a_model_let_go_from_a_clip_goes_on_turning_and_from_a_loop_that_starts_over_rising(tmp_path, drawn):
    root, _ = _shot(tmp_path, [])
    _animated_cube(root / "a" / "crate.gltf", lift=0.5)
    assets = {"crate": {"file": "a/crate.gltf", "at": [0, 3, 0]}}
    loop = {"asset": "crate", "play": "Rise", "loop": True, "from": "start", "to": "end"}
    turn = {"asset": "crate", "turn": 360, "from": "start", "to": "close"}
    got, _ = drawn(_shot(tmp_path, [loop, turn, {**FALL, "from": "open"}], assets=assets), [1.0, 1.1, 1.2])
    at = [f["crate/cube0"] for f in got["frames"]]
    # it is let go just as its clip starts over, half way through its turn: 27 degrees in each tenth of a second
    assert at[1]["middle"][2] - at[0]["middle"][2] == pytest.approx(0.05 - 9.81 * 0.005, abs=0.01)
    for f, a in zip(at, (0, 27, 54)):
        a = math.radians(a)
        assert f["high"][0] - f["low"][0] == pytest.approx(math.cos(a) + math.sin(a), abs=0.03)


@pytest.mark.blender
def test_blender_what_falls_lands_on_the_ground_as_the_shot_opens_though_another_model_sinks(tmp_path, drawn):
    sink = {"asset": "table", "move": [0, -2, 0], "from": "start", "to": "open"}
    got, _ = drawn(_shot(tmp_path, [FALL, sink]), [0.0, 3.9])
    low = [f["crate/c"]["low"][2] for f in got["frames"]]
    assert low[0] - low[1] == pytest.approx(2, abs=0.01)


@pytest.mark.blender
@pytest.mark.parametrize("moves", [False, True])
def test_blender_a_cut_stays_on_what_stands_and_goes_with_each_part_that_falls(tmp_path, drawn, moves):
    cut = {"asset": "table", "cut": "right", "amount": 0.5, "from": "start", "to": "open"}
    motion = [{**FALL, "asset": "table", "parts": ["left"], "push": [-6, 0, 0], "from": "close"}]
    if moves:
        motion.append({"asset": "table", "move": [0, 0, 1], "turn": 40, "from": "start", "to": "end"})
    shot = _shot(tmp_path, motion, effects=[cut], assets={"table": {"file": "a/table.gltf"}})
    times = [1.0, 1.9, 2.3, 2.6, 3.9]
    got, _ = drawn(shot, times)
    along = []
    for f in got["frames"]:
        (stands, falls), off = f["cuts"], lambda cut, part, f=f: sum(
            (a - b) * w for a, b, w in zip(f[part]["middle"], cut[0], cut[1]))
        along.append((off(stands, "table/top"), off(falls, "table/left")))
    for stands, falls in along:
        assert stands == pytest.approx(0, abs=0.01)  # half of the table is gone, and stays so
        assert falls == pytest.approx(-0.9, abs=0.01)  # and the leg is as far from its own cut wherever it lies
    assert got["frames"][-1]["table/left"]["middle"][0] < got["frames"][0]["table/left"]["middle"][0] - 0.3
    # a frame drawn alone is cut alike
    alone, _ = drawn(shot, [2.6])
    for a, b in zip(alone["frames"][0]["cuts"], got["frames"][3]["cuts"]):
        assert a[0] == pytest.approx(b[0], abs=1e-3) and a[1] == pytest.approx(b[1], abs=1e-3)


def _bench(path):
    """A bench 2 across and 1 high in one mesh: its top and both its legs are one outline, swept along Z."""
    rim = [(-1, 0), (-0.9, 0), (-0.9, 0.9), (0.9, 0.9), (0.9, 0), (1, 0), (1, 1), (-1, 1)]
    ends = [(0, 1, 2), (0, 2, 7), (7, 2, 3), (7, 3, 6), (6, 3, 4), (6, 4, 5)]
    tris = [k for a in range(8) for b in [(a + 1) % 8] for k in (a, b, a + 8, b, b + 8, a + 8)]
    tris += [k for t in ends for k in t] + [k + 8 for t in ends for k in reversed(t)]
    _solids(path, {"bench": ((0, 0, 0), [(x, y, z) for z in (-1, 1) for x, y in rim])}, {"bench": tris})


@pytest.mark.blender
@pytest.mark.parametrize("bench", [False, True])
def test_blender_a_box_that_lands_flat_on_a_model_stays_there(tmp_path, drawn, bench):
    root, _ = _shot(tmp_path, [])
    if bench:
        _bench(root / "a" / "table.gltf")
    else:
        _solids(root / "a" / "table.gltf", {"bench": ((0, 0.5, 0), (2, 1, 2))})
    assets = {"crate": {"file": "a/crate.gltf", "at": [0.3, 4, 0.4], "turn": 30},
              "table": {"file": "a/table.gltf", "at": [0, 0, 0]}}
    got, _ = drawn(_shot(tmp_path, [{**FALL, "bounce": 0}], assets=assets), [0.0, 3.9])
    first, last = (f["crate/c"]["middle"] for f in got["frames"])
    assert math.dist(first[:2], last[:2]) < 0.05 and first[2] - last[2] == pytest.approx(3, abs=0.02)


@pytest.mark.blender
@pytest.mark.parametrize("way", [1, -1])
def test_blender_what_falls_into_an_open_crate_reaches_its_floor(tmp_path, drawn, way):
    root, _ = _shot(tmp_path, [])
    corners = [(x / 2, y * 0.6, z / 2) for y in (0, 1) for x, z in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    walls = [(0, 1, 2, 3), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)]  # in one sheet, with no lid
    tris = [k for a, b, c, d in walls for t in ((a, b, c), (a, c, d)) for k in t[::way]]  # seen from outside, or inside
    _solids(root / "a" / "table.gltf", {"tub": ((0, 0, 0), corners)}, {"tub": tris})
    _solids(root / "a" / "crate.gltf", {"c": ((0, 0, 0), (0.96, 0.2, 0.96))})
    assets = {"crate": {"file": "a/crate.gltf", "at": [0, 0.8, 0]}, "table": {"file": "a/table.gltf", "at": [0, 0, 0]}}
    got, _ = drawn(_shot(tmp_path, [FALL], assets=assets), [3.9])
    assert got["frames"][0]["crate/c"]["low"][2] == pytest.approx(got["floor"] / got["metre"], abs=0.02)


@pytest.mark.blender
def test_blender_a_hole_stays_open_and_a_mirrored_shelf_is_where_it_is_drawn(tmp_path, drawn):
    root, _ = _shot(tmp_path, [])
    rim = [(x * s, z * s) for s in (2.5, 0.25) for x, z in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    tris = [k for a in range(4) for b in [(a + 1) % 4] for k in (a, 4 + b, b, a, 4 + a, 4 + b)]
    _solids(root / "a" / "table.gltf", {"plate": ((0, 0, 0), [(x, 1, z) for x, z in rim])}, {"plate": tris})
    _solids(root / "a" / "shelf.gltf", {"low": ((0, 0.25, 0), (1, 0.5, 1)), "back": ((0, 1.2, 0.45), (1, 1.4, 0.1))})
    doc = json.loads((root / "a" / "shelf.gltf").read_text())
    doc["nodes"][-1]["scale"] = [-1, 1, 1]
    (root / "a" / "shelf.gltf").write_text(json.dumps(doc))
    small = {"file": "a/crate.gltf", "size": 0.2}
    assets = {"table": {"file": "a/table.gltf"}, "shelf": {"file": "a/shelf.gltf", "at": [5, 0, 0]},
              "crate": {**small, "at": [0, 1.5, 0]}, "other": {**small, "at": [5, 1, -0.1]}}
    got, _ = drawn(_shot(tmp_path, [FALL, {**FALL, "asset": "other"}], assets=assets), [3.9])
    ground, (end,) = got["floor"] / got["metre"], got["frames"]
    assert end["crate/c"]["low"][2] == pytest.approx(ground, abs=0.01)  # through the hole
    assert end["other/c"]["low"][2] == pytest.approx(ground + 0.5, abs=0.01)


@pytest.mark.blender
@pytest.mark.parametrize("sheet", [False, True])
def test_blender_a_card_stays_on_what_it_falls_on(tmp_path, drawn, sheet):
    root, _ = _shot(tmp_path, [])
    _solids(root / "a" / "crate.gltf", {"c": ((0, 0, 0), (0.3, 0.0004, 0.2))})
    if sheet:
        _solids(root / "a" / "table.gltf", {"t": ((0, 1, 0), [(-1, 0, -1), (1, 0, -1), (1, 0, 1), (-1, 0, 1)])},
                {"t": [0, 2, 1, 0, 3, 2]})
    else:
        _solids(root / "a" / "table.gltf", {"t": ((0, 0.99, 0), (2, 0.02, 2))})
    for up in (2, 5):
        assets = {"crate": {"file": "a/crate.gltf", "at": [0, up, 0]}, "table": {"file": "a/table.gltf"}}
        got, _ = drawn(_shot(tmp_path, [FALL], assets=assets), [3.9])
        (end,) = got["frames"]
        assert end["crate/c"]["low"][2] == pytest.approx(end["table/t"]["high"][2], abs=0.02)


@pytest.mark.blender
def test_blender_a_model_that_falls_later_is_in_the_way_as_it_is_until_then(tmp_path, drawn):
    root, _ = _shot(tmp_path, [])
    _bowl(root / "a" / "bowl.gltf")
    small = {"file": "a/crate.gltf", "size": 0.2}
    assets = {"table": {"file": "a/table.gltf", "at": [0, 0, 0]}, "under": {**small, "at": [0, 0.2, 0]},
              "bowl": {"file": "a/bowl.gltf", "at": [3, 0, 0]}, "crate": {**small, "at": [3, 1, 0]}}
    motion = [{**FALL, "asset": "under"}, FALL, *({**FALL, "asset": a, "from": "close"} for a in ("table", "bowl"))]
    got, _ = drawn(_shot(tmp_path, motion, assets=assets), [0.0, 1.9, 2.1, 2.3, 3.9])
    ground, (start, before, *after) = got["floor"] / got["metre"], got["frames"]
    assert before["under/c"]["low"][2] == pytest.approx(ground, abs=0.01)  # the table is no block around it
    assert 0.03 < before["crate/c"]["low"][2] - ground < 0.2  # and the bowl has no lid
    for f in after:  # let go around them, they push each other apart, but nothing is shot away
        assert all(f[k]["high"][2] < start[k]["high"][2] + 1 for k in ("under/c", "crate/c", "table/top", "bowl/bowl"))


@pytest.mark.blender
def test_blender_what_falls_goes_on_as_it_did_when_something_else_is_let_go(tmp_path, drawn):
    assets = {"crate": {"file": "a/crate.gltf", "at": [0, 3, 0], "size": 0.5},
              "table": {"file": "a/table.gltf", "at": [4, 0, 0]}}
    turn = {"asset": "crate", "turn": 180, "from": "start", "to": "close"}
    ends = []
    for more in ([], [{**FALL, "asset": "table", "from": "close"}]):
        got, _ = drawn(_shot(tmp_path, [turn, {**FALL, "push": [1, 4, 0], "from": "open"}, *more], assets=assets),
                       [1.3, 1.5, 1.7], at={"open": 1.0, "close": 1.35})
        ends.append([f["crate/c"][k] for f in got["frames"] for k in ("low", "high")])
    for a, b in zip(*ends):
        assert a == pytest.approx(b, abs=0.01)


@pytest.mark.blender
@pytest.mark.parametrize("hit", [0.638, 0.64, 0.642])
def test_blender_what_lands_as_something_else_is_let_go_bounces_as_it_should(tmp_path, drawn, hit):
    motion = [FALL, {**FALL, "asset": "table", "from": "open"}]
    got, _ = drawn(_shot(tmp_path, motion), [0.7 + k / 20 for k in range(30)], at={"open": hit})
    assert max(f["crate/c"]["low"][2] for f in got["frames"]) - got["floor"] / got["metre"] < 0.15


@pytest.mark.blender
@pytest.mark.parametrize("marks", [(0.2, 0.205), (0.6, 0.606)])
def test_blender_what_falls_goes_on_through_two_marks_close_together(tmp_path, drawn, marks):
    assets = {k: {"file": "a/crate.gltf", "at": at} for k, at in
              (("crate", [0, 5, 0]), ("one", [-4, 0, 0]), ("two", [-6, 0, 0]))}
    motion = [{**FALL, "push": [3, 0, 0]}, {**FALL, "asset": "one", "from": "open"},
              {**FALL, "asset": "two", "from": "close"}]
    got, _ = drawn(_shot(tmp_path, motion, assets=assets), [0.0, 0.9], at=dict(zip(("open", "close"), marks)))
    a, b = (f["crate/c"]["middle"] for f in got["frames"])
    assert b[0] - a[0] == pytest.approx(2.7, abs=0.05) and a[2] - b[2] == pytest.approx(9.81 / 2 * 0.81, abs=0.05)


@pytest.mark.blender
def test_blender_what_came_to_rest_is_not_thrown_again_when_what_is_around_it_is_let_go(tmp_path, drawn):
    root, _ = _shot(tmp_path, [])
    _solids(root / "a" / "legs.gltf", {"top": ((0, 0.85, 0), (1.4, 0.1, 1)), **{
        f"{x}{z}": ((x * 0.65, 0.4, z * 0.45), (0.1, 0.8, 0.1)) for x in (-1, 1) for z in (-1, 1)}})
    assets = {"crate": {"file": "a/crate.gltf", "size": 0.3, "at": [-1.8, 0, 0]},
              "table": {"file": "a/legs.gltf", "at": [0, 0, 0]}}
    motion = [{**FALL, "push": [3.6, 0, 0]}, {**FALL, "asset": "table", "from": "close"}]
    got, _ = drawn(_shot(tmp_path, motion, assets=assets), [1.9, 2.2, 2.6, 3.0, 3.9])
    lay, *after = (f["crate/c"]["middle"] for f in got["frames"])
    top = got["frames"][0]["table/top"]
    assert top["low"][0] + 0.2 < lay[0] < top["high"][0] - 0.2  # under the table
    assert all(math.dist(p, lay) < 0.5 for p in after)


@pytest.mark.blender
def test_blender_a_thin_model_stays_on_a_thick_top_and_a_ball_on_the_floor_of_a_glass_box(tmp_path, drawn):
    root, _ = _shot(tmp_path, [])
    _solids(root / "a" / "phone.gltf", {"c": ((0, 0, 0), (0.15, 0.008, 0.07))})
    _solids(root / "a" / "block.gltf", {"t": ((0, 0, 0), (2, 0.05, 2))})
    _solids(root / "a" / "glass.gltf", {"g": ((0, 0, 0), (2, 2, 2))})  # one closed shell, solid but for what is in it
    got, _ = drawn(_shot(tmp_path, [FALL], assets={"crate": {"file": "a/phone.gltf", "at": [0, 3, 0]},
                                                   "table": {"file": "a/block.gltf", "at": [0, 1, 0]}}), [3.9])
    (end,) = got["frames"]
    assert end["crate/c"]["low"][2] == pytest.approx(end["table/t"]["high"][2], abs=0.01)
    got, _ = drawn(_shot(tmp_path, [FALL], assets={"crate": {"file": "a/crate.gltf", "size": 0.3, "at": [0, 1, 0]},
                                                   "table": {"file": "a/glass.gltf", "at": [0, 0, 0]}}), [3.9])
    (end,) = got["frames"]
    assert end["crate/c"]["low"][2] == pytest.approx(end["table/g"]["low"][2], abs=0.01)


@pytest.mark.blender
def test_blender_models_that_overlap_a_little_part_and_are_not_shot_apart(tmp_path, drawn):
    small = {"file": "a/crate.gltf", "size": 0.2}
    assets = {"crate": {**small, "at": [0, 0.5, 0]}, "other": {**small, "at": [0.15, 0.5, 0]}}
    got, _ = drawn(_shot(tmp_path, [FALL, {**FALL, "asset": "other"}], assets=assets), [k / 10 for k in range(40)])
    for name in ("crate/c", "other/c"):
        way = [f[name]["middle"] for f in got["frames"]]
        assert max(math.dist(w, way[0]) for w in way) < 1.2 and max(w[2] for w in way) < way[0][2] + 0.2


@pytest.mark.blender
@pytest.mark.parametrize(("at", "most"), [([0, 0.45, 0], 0.4), ([0.3, 0, 0], 0.3)])
def test_blender_boxes_in_line_that_start_in_each_other_part_gently(tmp_path, drawn, at, most):
    """All the corners of one are on a side of the other then, or outside it: none is in it."""
    assets = {"crate": {"file": "a/crate.gltf", "at": [0, 0, 0]}, "other": {"file": "a/crate.gltf", "at": at}}
    got, _ = drawn(_shot(tmp_path, [{**FALL, "bounce": 0.5}, {**FALL, "asset": "other", "bounce": 0.5}],
                         assets=assets), [k / 10 for k in range(40)])
    for name in ("crate/c", "other/c"):
        way = [f[name]["middle"] for f in got["frames"]]
        assert max(math.dist(w, way[0]) for w in way) < most


@pytest.mark.blender
def test_blender_what_a_clip_moves_on_a_falling_part_stops_with_it(tmp_path, drawn):
    root, _ = _shot(tmp_path, [])
    model = _animated_cube(root / "a" / "table.gltf", xs=(0.0, 3.0), clips=(("Rise", 1),))
    doc = json.loads(model.read_text())  # the second cube, which the clip lifts, hangs on the first
    doc["nodes"][0]["children"], doc["scenes"][0]["nodes"] = [1], [0]
    model.write_text(json.dumps(doc))
    assets = {"lift": {"file": "a/table.gltf", "at": [0, 3, 0]}}
    motion = [{"asset": "lift", "play": "Rise", "from": "start", "to": "close"},
              {**FALL, "asset": "lift", "parts": ["cube0"], "from": "open"}]
    got, _ = drawn(_shot(tmp_path, motion, assets=assets), [0.4, 0.5, 0.7, 2.0], at={"open": 0.5, "close": 1.0})
    apart = [math.dist(f["lift/cube0"]["middle"], f["lift/cube1"]["middle"]) for f in got["frames"]]
    assert apart[1] > apart[0] + 0.02 and apart[1:] == pytest.approx([apart[1]] * 3, abs=1e-3)


@pytest.mark.blender
def test_blender_a_model_that_grows_from_nothing_is_no_fault(tmp_path, drawn):
    root, _ = _shot(tmp_path, [])
    model = _animated_cube(root / "a" / "table.gltf")
    doc = json.loads(model.read_text())  # its clip grows it instead of lifting it
    doc["animations"][0]["channels"][0]["target"]["path"] = "scale"
    data = base64.b64decode(doc["buffers"][0]["uri"].split(",")[1])[:-24] + struct.pack("<6f", 0, 0, 0, 1, 1, 1)
    doc["buffers"][0]["uri"] = "data:application/octet-stream;base64," + base64.b64encode(data).decode()
    model.write_text(json.dumps(doc))
    assets = {"crate": {"file": "a/crate.gltf", "at": [0, 0, 0]}, "pop": {"file": "a/table.gltf", "at": [3, 0, 0]}}
    pop = {"asset": "pop", "play": "Rise", "from": "open", "to": "close"}
    got, _ = drawn(_shot(tmp_path, [FALL, pop], assets=assets), [0.5, 3.9])
    small, large = (f["pop/cube0"] for f in got["frames"])
    assert small["high"][0] - small["low"][0] < 0.01 and large["high"][0] - large["low"][0] == pytest.approx(1, abs=0.01)


@pytest.mark.blender
def test_blender_particles_off_a_part_of_many_meshes_are_the_same_each_time_blender_starts(tmp_path):
    from PIL import Image, ImageChops

    from .test_shots import _blender

    _blender()
    root, _ = _shot(tmp_path, [])
    _solids(root / "a" / "table.gltf", {f"b{k}": ((k * 0.4, 0.2, 0), (0.3, 0.3 + 0.05 * k, 0.3)) for k in range(8)})
    _, shot = _shot(tmp_path, [], assets={"table": {"file": "a/table.gltf"}},
                    effects=[{"asset": "table", "parts": ["all"], "emit": "sparks", "from": "start", "to": "end"}])
    pictures = []
    for k in range(3):
        job = _job(root, shot, [1.0])
        get_engine("blender").run(job, root, tmp_path / str(k), [1])
        pictures.append(Image.open(tmp_path / str(k) / "00001.png").convert("RGB"))
    assert all(ImageChops.difference(pictures[0], p).getbbox() is None for p in pictures[1:])


@pytest.mark.blender
def test_blender_a_model_that_grows_lifts_what_lies_on_it(tmp_path, drawn):
    assets = {"crate": {"file": "a/crate.gltf", "at": [0, 0.65, 0]}, "table": {"file": "a/table.gltf", "at": [0, 0, 0]}}
    grow = {"asset": "table", "scale": 1.5, "from": "open", "to": "close"}
    got, _ = drawn(_shot(tmp_path, [FALL, grow], assets=assets), [0.9, 3.9])
    for f in got["frames"]:
        assert f["crate/c"]["low"][2] == pytest.approx(f["table/top"]["high"][2], abs=0.02)
    assert got["frames"][1]["table/top"]["high"][2] > got["frames"][0]["table/top"]["high"][2] + 0.1


@pytest.mark.blender
def test_blender_a_frame_drawn_alone_is_the_renders_with_what_the_falling_model_gives_off(tmp_path, drawn):
    from PIL import Image, ImageChops, ImageStat

    effects = [{"asset": "crate", "emit": "sparks", "from": "start", "to": "end"},
               {"asset": "table", "parts": ["all"], "cut": "front", "amount": 0.4, "from": "start", "to": "open"}]
    motion = [{**FALL, "push": [1, 0, 0]}, {**FALL, "asset": "table", "parts": ["left"], "push": [-1, 1, 0]}]
    root, shot = _shot(tmp_path, motion, effects=effects)
    engine, pictures = get_engine("blender"), []
    for name, times in (("all", [0.1, 0.4, 0.7, 1.0]), ("one", [0.7])):
        job = _job(root, shot, times)
        engine.prepare(job, root, [1])
        engine.run(job, root, tmp_path / name, list(range(1, len(times) + 1)))
        pictures.append(Image.open(tmp_path / name / f"{times.index(0.7) + 1:05d}.png").convert("RGB"))
    assert max(ImageStat.Stat(ImageChops.difference(*pictures)).mean) < 0.05
    earlier = Image.open(tmp_path / "all" / "00002.png").convert("RGB")
    assert max(ImageStat.Stat(ImageChops.difference(pictures[0], earlier)).mean) > 0.2
