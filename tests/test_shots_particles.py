"""Particles in a shot, phase 6b (issue #91): an effect's `emit` gives off sparks, dust, bubbles or snow."""
import json

import pytest

from manimvox.shots.engines import QUALITIES, get_engine
from manimvox.shots.presets import DESCRIBE_PARTICLES, FLUIDS, PARTICLES, PARTICLES_LIVES, PARTICLES_MOST
from manimvox.shots.shot import ShotError, load_shot, timing

from .test_shots_effects import MODEL, _boxes
from .test_shots_motion import _project


def _shot(tmp_path, effects, **more):
    root = _project(tmp_path, {"assets": MODEL, "marks": ["open", "close"], "effects": effects, **more},
                    m={"clips": {}})
    _boxes(root / "research" / "assets" / "m.gltf")
    return root, load_shot(root, "demo")


def _jobs(root, shot, times, length=6.0, quality="draft"):
    when = timing(shot, length=length)
    return get_engine("blender").compile(shot, when, QUALITIES[quality], times, root).input["effects"]


def test_an_emit_says_what_when_and_how_many(tmp_path):
    root, shot = _shot(tmp_path, [
        {"asset": "box", "emit": "sparks", "parts": ["core"], "amount": 2, "color": "#ffffff", "from": "open",
         "to": "close"},
        {"asset": "box", "emit": "dust", "from": "start", "to": "end"},
        {"asset": "box", "cut": "front", "amount": 0.5, "from": "open", "to": "close"}])
    assert [e.text() for e in shot.effects] == ["box emit sparks 2 [core] open->close", "box emit dust 1 start->end",
                                                "box cut front 0.5 open->close"]
    cut, sparks, dust = _jobs(root, shot, [0.0, 3.0])
    assert cut["kind"] == "cut" and sparks["parts"] == ["core"] and sparks["window"] == [2.0, 4.0]
    assert sparks["look"] == {**PARTICLES["sparks"], "rate": 2 * PARTICLES["sparks"]["rate"], "color": [1.0] * 3,
                              "lives": list(PARTICLES_LIVES)}
    assert sparks["clock"] == [0.0, 3.0] and sparks["seed"] != dust["seed"]
    assert dust["window"] == [-PARTICLES["dust"]["life"] * PARTICLES_LIVES[1], 6.0]  # already in the air as the shot opens
    assert set(DESCRIBE_PARTICLES) == set(PARTICLES)


def test_only_the_clock_depends_on_the_frames_drawn(tmp_path):
    root, shot = _shot(tmp_path, [{"asset": "box", "emit": "snow", "from": "open", "to": "end"}])
    (one,), (many,) = _jobs(root, shot, [3.0]), _jobs(root, shot, [2.9, 3.0, 3.1], quality="final")
    assert {k: v for k, v in one.items() if k != "clock"} == {k: v for k, v in many.items() if k != "clock"}


def test_a_moving_model_is_read_often_and_at_the_same_times_whatever_is_drawn(tmp_path):
    fx = [{"asset": "box", "emit": "sparks", "from": "open", "to": "end"}]
    root, shot = _shot(tmp_path, fx, motion=[{"asset": "box", "turn": 1800, "from": "start", "to": "end"}])
    when = timing(shot, length=6.0)

    def job(times):
        return get_engine("blender").compile(shot, when, QUALITIES["draft"], times, root).input
    one, many = job([4.0]), job([k / 10 for k in range(60)])
    assert set(one["births"]) < set(many["births"]) and min(many["births"]) == 2.0  # from the first mark on
    assert max(b - a for a, b in zip(one["births"], one["births"][1:])) < 0.07
    assert one["births"][0] < 4 - 1.3 * PARTICLES["sparks"]["life"] and one["births"][-1] > 4
    assert len(one["placed"]["box"]) == 1 + 24 + len(one["births"])
    # a move between two marks at one time is a jump: read just before it and just after, so none is born half way
    root, shot = _shot(tmp_path / "jump", [{**fx[0], "from": "start"}],
                       motion=[{"asset": "box", "move": [5, 0, 0], "from": "open", "to": "close"}])
    when = timing(shot, times={"open": 2.01, "close": 2.01}, length=6.0)
    job = get_engine("blender").compile(shot, when, QUALITIES["draft"], [2.5], root).input
    at = dict(zip(job["births"], (p[1] for p in job["placed"]["box"][-len(job["births"]):])))
    assert at[2.0099] == 0 and at[2.0101] == 5
    # nothing more to read when what gives them off stands still, or nothing does
    assert "births" not in _still(root, fx) and "births" not in _still(root, [])


def _still(root, effects):
    (root / "shots" / "demo.json").write_text(json.dumps({"assets": {**MODEL, "other": MODEL["box"]}, "marks": ["open"],
        "effects": effects, "motion": [{"asset": "other", "turn": 90, "from": "start", "to": "end"}]}))
    shot = load_shot(root, "demo")
    return get_engine("blender").compile(shot, timing(shot), QUALITIES["draft"], [1.0], root).input


def test_an_emit_is_told_how_far_the_cuts_on_its_asset_have_come(tmp_path):
    fx = [{"asset": "box", "emit": "sparks", "from": "start", "to": "end"}]
    root, shot = _shot(tmp_path, [*fx, {"asset": "box", "parts": ["skin"], "cut": "front", "amount": 0.5,
                                        "from": "open", "to": "close"}])
    one, many = _jobs(root, shot, [3.0])[-1], _jobs(root, shot, [0.0, 3.0])[-1]
    (cut,) = one["cuts"]
    assert cut["parts"] == ["skin"] and cut["side"] == "front" and one["cuts"] == many["cuts"]
    at = dict(zip(cut["times"], cut["track"]))
    assert at[0.0] == at[2.0] == 0 and at[3.0] == pytest.approx(0.25) and at[4.0] == at[6.0] == 0.5
    # one made at once, between two marks at one time, is made at once for the particles too
    when = timing(shot, times={"open": 2.03, "close": 2.03}, length=6.0)
    (cut,) = get_engine("blender").compile(shot, when, QUALITIES["draft"], [3.0], root).input["effects"][-1]["cuts"]
    assert [round(v, 6) for t, v in zip(cut["times"], cut["track"]) if 2.0 < t < 2.06] == [0, 0.5]
    root, shot = _shot(tmp_path / "whole", fx)  # a cut on another asset, or none, is nothing to it
    assert "cuts" not in _jobs(root, shot, [3.0])[0]


def test_a_long_emit_gives_off_no_more_than_the_most(tmp_path):
    root, shot = _shot(tmp_path, [{"asset": "box", "emit": "sparks", "amount": 4, "from": "open", "to": "end"}])
    (fx,) = _jobs(root, shot, [3.0], length=500.0)
    a, b = fx["window"]
    assert fx["look"]["rate"] * (b - a) == pytest.approx(PARTICLES_MOST)


@pytest.mark.parametrize(("effect", "match"), [
    ({"emit": "lava"}, r"effects\[0\].emit must be one of sparks, dust, bubbles, snow, smoke, fire, got 'lava'"),
    ({"emit": ["snow"]}, r"emit must be one of"),
    ({"emit": "snow", "amount": 5}, r"effects\[0\].amount must be a number from 0 to 4"),
    ({"emit": "snow", "fill": True}, r"fill is only for cut"),
    ({"emit": "snow", "color": "white"}, r"color must be #rrggbb"),
    ({"emit": "snow", "xray": 1}, r"must do one thing"),
    ({"emit": "sparks", "parts": ["wheel"]}, r"'wheel' \(no node has it\)"),
])
def test_an_emit_says_what_is_wrong_with_it(tmp_path, effect, match):
    with pytest.raises(ShotError, match=match):
        _shot(tmp_path, [{"asset": "box", "from": "open", "to": "close", **effect}])


def test_the_particles_are_listed_and_checked(tmp_path, monkeypatch, capsys):
    from manimvox import tools
    from manimvox.cli import main

    root, _ = _shot(tmp_path, [{"asset": "box", "emit": "snow", "from": "open", "to": "close"}])
    assert [p.name for p in tools.list_presets(str(root)).particles] == [*PARTICLES, *FLUIDS]
    assert tools.check_shot(str(root), "demo").effects == ["box emit snow 1 open->close"]
    monkeypatch.chdir(root)
    assert main(["shots", "presets"]) == 0
    assert "particles, smoke and fire:\n  sparks" in capsys.readouterr().out


def _look(root, effects, times, out, marks=None, **more):
    """The frames at `times` of a 4 s shot, drawn in one go, small; `marks` gives its marks' times."""
    import dataclasses

    from PIL import Image

    (root / "shots" / "demo.json").write_text(json.dumps({
        "assets": MODEL, "world": {"light": "dramatic"}, "marks": list(marks or {}), "effects": effects, **more}))
    shot = load_shot(root, "demo")
    engine, quality = get_engine("blender"), dataclasses.replace(QUALITIES["draft"], size=(480, 270))
    job = engine.compile(shot, timing(shot, times=marks, length=4.0), quality, times, root)
    engine.run(job, root, out, list(range(1, len(times) + 1)))
    return [Image.open(out / f"{n:05d}.png").convert("RGB") for n in range(1, len(times) + 1)]


def _apart(a, b):
    from PIL import ImageChops, ImageStat

    return max(ImageStat.Stat(ImageChops.difference(a, b)).mean)


@pytest.mark.blender
def test_blender_draws_a_frame_alone_as_in_the_render_and_a_moving_model_leaves_its_sparks(tmp_path):
    from .test_shots import _blender

    _blender()
    root, _ = _shot(tmp_path, [])
    motion = [{"asset": "box", "move": [3, 0, 0], "from": "start", "to": "end"}]
    fx = [{"asset": "box", "emit": "sparks", "from": "start", "to": "end"}]
    many = _look(root, fx, [1.0, 1.9, 2.0, 2.1], tmp_path / "many", motion=motion)
    (alone,) = _look(root, fx, [2.0], tmp_path / "alone", motion=motion)
    assert _apart(alone, many[2]) < 0.05
    assert _apart(many[1], many[2]) > 0.5
    # sparks behind the box, which moves right: they stay where it was
    (bare,) = _look(root, [], [2.0], tmp_path / "bare", motion=motion)
    left = (0, 0, 200, 270)
    assert _apart(alone.crop(left), bare.crop(left)) > 0.1


@pytest.mark.blender
def test_blender_gives_off_particles_only_from_the_first_mark_and_until_they_end(tmp_path):
    from .test_shots import _blender

    _blender()
    root, _ = _shot(tmp_path, [])
    marks, times = {"open": 1.0, "close": 2.0}, [0.5, 2.0, 3.9]
    bare = _look(root, [], times, tmp_path / "bare", marks)

    def shown(what):
        fx = [{"asset": "box", "emit": what, "from": "open", "to": "close"}]
        return [_apart(a, b) for a, b in zip(_look(root, fx, times, tmp_path / what, marks), bare)]

    before, during, after = shown("sparks")
    assert before < 0.05 and during > 0.2 and after < 0.05, (before, during, after)
    before, during, after = shown("snow")  # its flakes live longer: they are still falling
    assert before < 0.05 and during > 0.2 and after > 0.2, (before, during, after)


@pytest.mark.blender
def test_blender_poses_a_frame_alone_as_in_the_render_when_two_clips_move_different_parts(tmp_path):
    """A model that turns too, and gives off sparks: what one clip moved stays there while the other plays."""
    from .test_shots import _blender
    from .test_shots_motion import _animated_cube

    _blender()
    root, _ = _shot(tmp_path, [])
    _animated_cube(root / "research" / "assets" / "m.gltf", xs=(0.0, 2.0), clips=(("One", 0), ("Two", 1)), lift=2)
    more = {"marks": {"swap": 1.0}, "motion": [
        {"asset": "box", "play": "One", "from": "start", "to": "swap"},
        {"asset": "box", "play": "Two", "from": "swap", "to": "end"},
        {"asset": "box", "turn": 60, "from": "start", "to": "end"}]}
    fx = [{"asset": "box", "emit": "sparks", "from": "start", "to": "end"}]
    many = _look(root, fx, [0.0, 0.5, 1.5, 2.0], tmp_path / "many", **more)
    (alone,) = _look(root, fx, [2.0], tmp_path / "alone", **more)
    assert _apart(alone, many[3]) < 0.05


@pytest.mark.blender
def test_blender_snow_falls_around_a_model_wherever_it_goes(tmp_path):
    from .test_shots import _blender

    _blender()
    root, _ = _shot(tmp_path, [])
    motion = [{"asset": "box", "move": [6, 0, 0], "from": "start", "to": "end"}]
    fx = [{"asset": "box", "emit": "snow", "amount": 4, "from": "start", "to": "end"}]
    (snow,) = _look(root, fx, [4.0], tmp_path / "snow", motion=motion)
    (bare,) = _look(root, [], [4.0], tmp_path / "bare", motion=motion)
    ahead = (360, 0, 480, 270)  # around the box, which has gone far to the right of where it started to snow
    assert _apart(snow.crop(ahead), bare.crop(ahead)) > 0.1


def _two_bones(path, lift=2):
    """A real glTF: two cubes, 2 apart, each on a bone of its own of one skin, and a clip for each bone (Left, Right)
    that lifts it `lift` in 1 s."""
    import base64
    import struct

    pos = [(x + d, y, z) for d in (0, 2) for x in (-0.5, 0.5) for y in (-0.5, 0.5) for z in (-0.5, 0.5)]
    one = [0, 1, 3, 0, 3, 2, 4, 6, 7, 4, 7, 5, 0, 4, 5, 0, 5, 1, 2, 3, 7, 2, 7, 6, 0, 2, 6, 0, 6, 4, 1, 5, 7, 1, 7, 3]
    tris = one + [k + 8 for k in one]
    parts = [b"".join(struct.pack("<3f", *p) for p in pos), struct.pack(f"<{len(tris)}H", *tris),
             b"".join(struct.pack("<4B", 1 + k // 8, 0, 0, 0) for k in range(16)), struct.pack("<4f", 1, 0, 0, 0) * 16,
             struct.pack("<2f", 0, 1), struct.pack("<6f", 0, 0, 0, 0, lift, 0)]
    kinds = [(5126, 16, "VEC3", {"min": [-0.5] * 3, "max": [2.5, 0.5, 0.5]}), (5123, len(tris), "SCALAR", {}),
             (5121, 16, "VEC4", {}), (5126, 16, "VEC4", {}), (5126, 2, "SCALAR", {"min": [0], "max": [1]}),
             (5126, 2, "VEC3", {})]
    starts = [sum(map(len, parts[:k])) for k in range(len(parts))]
    blob = b"".join(parts)
    path.write_text(json.dumps({
        "asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0, 3]}],
        "nodes": [{"name": "root", "children": [1, 2]}, {"name": "left"}, {"name": "right"},
                  {"name": "body", "mesh": 0, "skin": 0}],
        "skins": [{"joints": [0, 1, 2]}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "JOINTS_0": 2, "WEIGHTS_0": 3}, "indices": 1}]}],
        "accessors": [{"bufferView": k, "componentType": c, "count": n, "type": t, **more}
                      for k, (c, n, t, more) in enumerate(kinds)],
        "bufferViews": [{"buffer": 0, "byteOffset": a, "byteLength": len(p)} for a, p in zip(starts, parts)],
        "animations": [{"name": name, "samplers": [{"input": 4, "output": 5}],
                        "channels": [{"sampler": 0, "target": {"node": node, "path": "translation"}}]}
                       for name, node in (("Left", 1), ("Right", 2))],
        "buffers": [{"byteLength": len(blob),
                     "uri": "data:application/octet-stream;base64," + base64.b64encode(blob).decode()}]}))


@pytest.mark.blender
def test_blender_keeps_a_bone_where_the_last_clip_left_it_in_a_frame_drawn_alone_too(tmp_path):
    from .test_shots import _blender

    _blender()
    root, _ = _shot(tmp_path, [])
    _two_bones(root / "research" / "assets" / "m.gltf")
    more = {"marks": {"swap": 1.0}, "motion": [{"asset": "box", "play": "Left", "from": "start", "to": "swap"},
                                               {"asset": "box", "play": "Right", "from": "swap", "to": "end"}]}
    many = _look(root, [], [0.0, 0.5, 1.0, 1.5, 3.0], tmp_path / "many", **more)
    (alone,) = _look(root, [], [3.0], tmp_path / "alone", **more)
    assert _apart(alone, many[4]) < 0.05 and _apart(many[0], many[4]) > 0.5


PROBE = """
import json, sys
bridge, job = sys.argv[-2:]
source = open(bridge).read()
sys.argv = [sys.argv[0], "--", job]
g = {"__name__": "bridge"}
exec(compile(source[:source.rindex("\\ntry:\\n    main()")], bridge, "exec"), g)
seen, drift, pose_as = {"poses": 0, "born": [], "lands": [], "life": [], "low": 0.0, "plane": [], "model": []}, g["drift"], g["pose_as"]
framed = g["framed"]

def posed(pose):
    seen["poses"] += 1
    pose_as(pose)

def drifted(fx, radius, floor, start, speed, birth, life, size, phase):
    asset = g["bpy"].data.objects[fx["asset"]].matrix_world.inverted()
    seen["born"] = [[b, *(asset @ g["Vector"](p))] for b, p in zip(birth.tolist(), start.tolist())]
    drift(fx, radius, floor, start, speed, birth, life, size, phase)
    o = g["bpy"].data.objects["particles"]
    each = len(o.data.vertices) // len(life)
    seen["lands"] = [v.value for v in o.data.attributes["lands"].data][::each]
    seen["life"], seen["floor"] = life.tolist(), floor
    for n in range(1, len(fx["clock"]) + 1):
        g["bpy"].context.scene.frame_set(n)
        seen["low"] = min(seen["low"], float(g["points"]([o])[:, 2].min()) - floor)

def framing(center, radius, parts, poses, *more):
    seen["view"] = framed(center, radius, parts, poses)
    seen["meshes"] = [m for ms in parts.values() for m in ms]
    return seen["view"]

def ready(job):  # all but the drawing
    middle, reach, _ = seen["view"]
    seen["view"] = [*middle, reach]
    meshes, asset = seen.pop("meshes"), g["bpy"].data.objects["box"]
    plane = g["bpy"].data.objects.get("box cut")
    for n in range(1, len(job["track"]) + 1 if plane else 0):
        g["bpy"].context.scene.frame_set(n)
        seen["plane"].append(list(plane.location))
        z, out = g["in_asset"](asset, meshes)[:, 2], g["points"](meshes) - g["numpy"].array(middle)
        seen["model"].append([float(z.min()), float(z.max()), float((out ** 2).sum(axis=1).max() ** 0.5 / reach)])
    print("PROBE " + json.dumps(seen), flush=True)
    raise SystemExit

g.update(pose_as=posed, drift=drifted, framed=framing, use_engine=ready)
g["main"]()
"""


def _probe(tmp_path, effects, times, frames, model=_boxes, length=6.0, at=None, **more):
    """What the bridge makes of a shot's particles when it draws only `frames`: how many poses it stood the model
    in, each one's birth and where on the asset it was, when each lands, its life, how far under the ground any
    goes; and with an open cut, on each frame, where its plane is on the asset, and the model's lowest and highest
    there and how far out in the sphere the camera frames it gets (1 is its edge); and that sphere's middle and
    radius. `model` writes the model, and `at` gives the marks' times."""
    import subprocess

    from manimvox.shots.blender_app import BRIDGE

    root = _project(tmp_path, {"assets": MODEL, "marks": ["open", "close"], "effects": effects, **more},
                    m={"clips": {}})
    model(root / "research" / "assets" / "m.gltf")
    shot = load_shot(root, "demo")
    engine = get_engine("blender")
    job = engine.compile(shot, timing(shot, times=at, length=length), QUALITIES["draft"], times, root)
    (tmp_path / "probe.py").write_text(PROBE)
    (tmp_path / "job.json").write_text(json.dumps({**job.input, "root": str(root), "out": str(tmp_path / "out"),
                                                   "frames": frames}))
    ran = subprocess.run([str(engine._app()), "-b", "--factory-startup", "--python", str(tmp_path / "probe.py"), "--",
                          str(BRIDGE), str(tmp_path / "job.json")], check=False, capture_output=True, text=True,
                         timeout=300)
    (line,) = [k for k in ran.stdout.splitlines() if k.startswith("PROBE ")] or [ran.stdout + ran.stderr]
    return json.loads(line.removeprefix("PROBE "))


@pytest.mark.blender
@pytest.mark.parametrize("kind", ["bubbles", "dust"])
def test_blender_what_rises_never_stops_on_the_ground_nor_goes_into_it(tmp_path, kind):
    from .test_shots import _blender

    _blender()
    got = _probe(tmp_path, [{"asset": "box", "emit": kind, "amount": 4, "from": "start", "to": "end"}],
                 [k / 5 for k in range(31)], list(range(1, 32)))
    assert len(got["life"]) > 100 and all(a > b for a, b in zip(got["lands"], got["life"]))
    assert got["low"] > -1e-4


@pytest.mark.blender
def test_blender_reads_a_moving_model_only_when_the_particles_it_draws_are_born(tmp_path):
    from .test_shots import _blender

    _blender()
    times = [k / 10 for k in range(61)]
    fx = [{"asset": "box", "emit": "sparks", "from": "start", "to": "end"}]
    motion = [{"asset": "box", "turn": 360, "from": "start", "to": "end"}]
    every = _probe(tmp_path / "all", fx, times, list(range(1, 62)), motion=motion)
    few = _probe(tmp_path / "few", fx, times, [31, 32], motion=motion)
    assert few["poses"] < every["poses"] / 2
    # and those it makes are the very ones the whole render has then
    whole = {round(b, 6): at for b, *at in every["born"]}
    assert 100 < len(few["born"]) < len(whole) / 2
    assert all(whole[round(b, 6)] == pytest.approx(at, abs=1e-5) for b, *at in few["born"])


@pytest.mark.blender
def test_blender_gives_nothing_off_what_a_cut_has_taken_away(tmp_path):
    from .test_shots import _blender

    _blender()
    fx = [{"asset": "box", "emit": "sparks", "parts": ["skin"], "from": "start", "to": "end"},
          {"asset": "box", "parts": ["skin"], "cut": "front", "amount": 0.5, "from": "open", "to": "open2"}]
    got = _probe(tmp_path, fx, [k / 10 for k in range(61)], list(range(1, 62)), marks=["open", "open2"])
    before, after = [[y for b, _, y, _ in got["born"] if when(b)] for when in (lambda b: b < 2, lambda b: b > 4)]
    assert min(before) < -0.9 and max(before) > 0.9  # off its front and its back
    assert len(after) > 100 and min(after) > -0.05 and max(after) > 0.9  # off what is left only


@pytest.mark.blender
def test_blender_a_cut_on_a_model_a_clip_moves_takes_the_particles_off_the_very_part_it_removes(tmp_path):
    from .test_shots import _blender
    from .test_shots_motion import _animated_cube

    _blender()

    def lifted(path):  # two cubes, one of which a clip lifts by a cube's height and more
        _animated_cube(path, xs=(0.0, 2.0), clips=(("One", 0),), lift=2)
    times, all_ = [k / 30 for k in range(181)], list(range(1, 182))
    fx = [{"asset": "box", "emit": "sparks", "from": "start", "to": "end"}]
    cut = {"asset": "box", "cut": "top", "amount": 0.5, "from": "start", "to": "open"}
    more = {"model": lifted, "motion": [{"asset": "box", "play": "One", "from": "start", "to": "end"}]}
    bare = _probe(tmp_path / "bare", fx, times, all_, **more)
    got = _probe(tmp_path / "cut", [*fx, cut], times, all_, **more)
    kept = {round(b, 6) for b, *_ in got["born"]}
    wrong, removed, whole = 0, 0, [p for p in bare["born"] if p[0] > 0]
    for b, _, _, z in whole:
        k = min(int(b * 30), len(got["plane"]) - 2)
        edge = got["plane"][k][2] + (got["plane"][k + 1][2] - got["plane"][k][2]) * (b * 30 - k)
        removed += z > edge
        wrong += abs(z - edge) > 0.05 and (z > edge) == (round(b, 6) in kept)
    assert len(whole) > 500 and 0.2 < removed / len(whole) < 0.8 and wrong <= len(whole) * 0.01


@pytest.mark.blender
@pytest.mark.parametrize("at", [1.0, 3.5])  # before the cut starts, and half way through it
def test_blender_a_preview_cuts_a_model_a_clip_moves_and_its_particles_as_the_render_does(tmp_path, at):
    from .test_shots import _blender
    from .test_shots_motion import _animated_cube

    _blender()
    fx = [{"asset": "box", "emit": "sparks", "from": "start", "to": "end"},
          {"asset": "box", "cut": "top", "amount": 0.8, "from": "open", "to": "close"}]
    more = {"motion": [{"asset": "box", "play": "One", "loop": True, "from": "start", "to": "end"}],
            "model": lambda path: _animated_cube(path, xs=(0.0, 2.0), clips=(("One", 0),), lift=2)}
    times = [k / 10 for k in range(61)]
    render = _probe(tmp_path / "render", fx, times, [times.index(at) + 1], **more)
    preview = _probe(tmp_path / "preview", fx, [at], [1], **more)
    assert preview["plane"][0] == pytest.approx(render["plane"][times.index(at)], abs=1e-5)
    assert len(preview["born"]) > 100 and preview["born"] == render["born"]


@pytest.mark.blender
def test_blender_a_loop_in_step_with_the_shot_is_cut_from_nothing_to_all_and_stays_in_the_frame(tmp_path):
    from .test_shots import _blender
    from .test_shots_motion import _animated_cube

    _blender()
    fx = [{"asset": "box", "cut": "top", "amount": 1, "from": "open", "to": "close"}]
    got = _probe(tmp_path, fx, [k / 10 for k in range(231)], [1], length=23.0,
                 at={"go": 0.9, "open": 8.0, "close": 16.0}, marks=["go", "open", "close"],
                 motion=[{"asset": "box", "play": "One", "loop": True, "from": "go", "to": "end"}],
                 model=lambda path: _animated_cube(path, xs=(0.0, 2.0), clips=(("One", 0),), lift=2))
    share = [(plane[2] - low) / (high - low) for plane, (low, high, _) in zip(got["plane"], got["model"])]
    assert min(share[:81]) > 1 and max(share[160:]) < 0  # all of it until the cut starts, none once it has ended
    assert min(share[81:90]) > 0.95  # and it comes in from the edge, not all at once
    assert max(out for _, _, out in got["model"]) < 1.01


@pytest.mark.blender
def test_blender_a_preview_frames_the_models_exactly_as_the_render_does(tmp_path):
    from .test_shots import _blender

    _blender()
    more = {"motion": [{"asset": "box", "move": [3, 0, 0], "from": "a", "to": "c"},
                       {"asset": "box", "move": [-3, 0, 0], "from": "b", "to": "d"}],
            "marks": ["a", "b", "c", "d"], "at": {"a": 0.05, "b": 0.1, "c": 0.15, "d": 0.2}}
    # so quick that no framing time sees it out there, but the one frame of the preview does
    preview, render = (_probe(tmp_path / str(k), [], times, [1], **more)["view"]
                       for k, times in enumerate(([0.125], [k / 10 for k in range(61)])))
    assert preview == pytest.approx(render, abs=1e-6)
