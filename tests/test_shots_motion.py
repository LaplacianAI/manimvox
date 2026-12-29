"""Motion in a shot, phase 5a (issue #91): any asset plays its model's own animations, wears a BVH motion capture
on its skeleton, or turns, moves and scales as a whole, between two marks."""
import base64
import itertools
import json
import struct
from pathlib import Path

import pytest

from manimvox.shots.engines import FRAMING, QUALITIES, _framing, _jumps, get_engine
from manimvox.shots.shot import ShotError, bvh_header, clip_at, gltf_json, load_shot, placed_at, timing


def _gltf(path: Path, clips: dict | None = None, joints: list[str] | None = None) -> Path:
    """A glTF's JSON with `clips` (name -> (first, last) seconds; a name of None is unnamed) and a skin of
    `joints`: what manimvox reads of a model. Its buffers are not needed for that."""
    accessors, animations = [], []
    for name, (lo, hi) in (clips or {}).items():
        accessors.append({"count": 2, "type": "SCALAR", "componentType": 5126, "min": [lo], "max": [hi]})
        anim = {"samplers": [{"input": len(accessors) - 1, "output": 0}], "channels": []}
        if name is not None:
            anim["name"] = name
        animations.append(anim)
    doc = {"asset": {"version": "2.0"}, "accessors": accessors, "animations": animations,
           "nodes": [{"name": j} for j in joints or []]}
    if joints:
        doc["skins"] = [{"joints": list(range(len(joints)))}]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc))
    return path


BVH = """HIERARCHY
ROOT Hips
{
  OFFSET 0 0 0
  CHANNELS 6 Xposition Yposition Zposition Zrotation Xrotation Yrotation
  JOINT LeftUpLeg
  {
    OFFSET 1 0 0
    CHANNELS 3 Zrotation Xrotation Yrotation
    End Site
    {
      OFFSET 0 -1 0
    }
  }
}
MOTION
Frames: 5
Frame Time: 0.25
""" + "0 0 0 0 0 0 0 0 0\n" * 5


def _project(tmp_path: Path, shot: dict, **models) -> Path:
    root = tmp_path / "proj"
    (root / "shots").mkdir(parents=True, exist_ok=True)
    for name, spec in (models or {"m": {"clips": {"Walk": (0.0, 2.0), "Wave": (0.5, 1.5)}}}).items():
        _gltf(root / "research" / "assets" / f"{name}.gltf", **spec)
    (root / "research" / "assets" / "walk.bvh").write_text(BVH)
    (root / "series.json").write_text(json.dumps({"series": "T", "experimental": ["shots"]}))
    (root / "shots" / "demo.json").write_text(json.dumps(shot))
    return root


MODEL = {"thing": {"file": "research/assets/m.gltf"}}


def _shot(tmp_path, motion, marks=("open", "close"), **models):
    return load_shot(_project(tmp_path, {"assets": MODEL, "marks": list(marks), "motion": motion}, **models), "demo")


def _errors(tmp_path, motion, **models) -> str:
    with pytest.raises(ShotError) as e:
        _shot(tmp_path, motion, **models)
    return str(e.value)


def test_a_model_plays_its_own_animation_by_name_between_two_marks(tmp_path):
    shot = _shot(tmp_path, [{"asset": "thing", "play": "Wave", "from": "open", "to": "close", "speed": 2,
                             "loop": True}])
    (m,) = shot.motion
    assert (m.asset, m.start, m.end, m.speed, m.loop) == ("thing", "open", "close", 2.0, True)
    assert (m.clip.index, m.clip.name, m.clip.start, m.clip.length) == (1, "Wave", 0.5, 1.0)
    assert ["thing", "open", "close", [1, "Wave", 0.5, 1.0, None, [], 0.0, 0.0], 2.0, True, 0.0, [0, 0, 0], 1.0] in \
        json.loads(json.dumps(shot.data(tmp_path / "proj")))["motion"]


@pytest.mark.parametrize(("clips", "play", "match"), [
    ({"Walk": (0, 1), "Wave": (0, 1)}, True, "must be one of m.gltf's animations: Walk, Wave \\(it has more than one"),
    ({"Walk": (0, 1)}, "Run", "must be one of m.gltf's animations: Walk; got 'Run'"),
    ({None: (0, 1), "Wave": (0, 1)}, "Anim_0", "animations: #0, Wave"),
    ({}, True, "m.gltf has no animations to play; turn, move or scale move a model that has none"),
])
def test_a_clip_that_is_not_the_models_is_named_with_the_ones_it_has(tmp_path, clips, play, match):
    assert len(__import__("re").findall(match, _errors(
        tmp_path, [{"asset": "thing", "play": play, "from": "start", "to": "end"}], m={"clips": clips}))) == 1


def test_an_unnamed_clip_is_played_as_hash_n_and_a_models_only_clip_as_true(tmp_path):
    shot = _shot(tmp_path, [{"asset": "thing", "play": "#1", "from": "start", "to": "open"},
                            {"asset": "thing", "play": True, "from": "open", "to": "end"}][:1],
                 m={"clips": {"Walk": (0, 1), None: (0, 3)}})
    assert (shot.motion[0].clip.index, shot.motion[0].clip.name, shot.motion[0].clip.length) == (1, None, 3.0)
    one = _shot(tmp_path / "b", [{"asset": "thing", "play": True, "from": "start", "to": "end"}],
                m={"clips": {None: (0, 3)}})
    assert one.motion[0].clip.index == 0


def test_the_clip_holds_its_first_pose_before_it_starts_and_its_last_after_it_ends(tmp_path):
    shot = _shot(tmp_path, [{"asset": "thing", "play": "Walk", "from": "open", "to": "close"}])
    when = timing(shot, {"open": 1.0, "close": 4.0}, 5.0)  # the clip is 2 s long, played once
    assert [clip_at(shot, when, "thing", t) for t in (0, 1, 2, 3, 3.5, 5)] == [
        (0, 0.0), (0, 0.0), (0, 1.0), (0, 2.0), (0, 2.0), (0, 2.0)]
    loop = _shot(tmp_path / "b", [{"asset": "thing", "play": "Wave", "from": "open", "to": "close", "loop": True,
                                   "speed": 0.5}])
    when = timing(loop, {"open": 1.0, "close": 4.0}, 5.0)  # 1 s long from 0.5 s, at half speed: once in 2 s
    assert [clip_at(loop, when, "thing", t) for t in (1, 2, 3, 3.5)] == [(0, 0.5), (0, 1.0), (0, 0.5), (0, 0.75)]
    assert clip_at(loop, when, "other", 1) is None


def test_a_loop_that_ends_on_a_whole_loop_holds_its_last_pose(tmp_path):
    shot = _shot(tmp_path, [{"asset": "thing", "play": "Walk", "from": "open", "to": "close", "loop": True}])
    when = timing(shot, {"open": 1.0, "close": 5.0}, 6.0)  # 2 s long: twice round, ending where a loop ends
    assert [clip_at(shot, when, "thing", t) for t in (1, 3, 4, 5, 6)] == [
        (0, 0.0), (0, 0.0), (0, 1.0), (0, 2.0), (0, 2.0)]  # round again mid-way, but not on the last frame


def test_two_animations_of_one_name_cannot_be_played(tmp_path):
    root = _project(tmp_path, {"assets": MODEL, "motion": [{"asset": "thing", "play": "Walk", "from": "start",
                                                            "to": "end"}]})
    model = root / "research" / "assets" / "m.gltf"
    doc = json.loads(model.read_text())
    doc["animations"][1]["name"] = "Walk"  # Blender finds an animation by its name, and these two share one
    model.write_text(json.dumps(doc))
    with pytest.raises(ShotError, match="m.gltf has animations Walk, Walk, which Blender cannot tell apart"):
        load_shot(root, "demo")
    doc["animations"][1]["name"] = "Walk.001"  # Blender numbers a taken name so: Walk could become Walk.001 too
    model.write_text(json.dumps(doc))
    with pytest.raises(ShotError, match="animations Walk, Walk.001, which Blender cannot tell apart"):
        load_shot(root, "demo")


def test_clips_at_one_time_go_in_the_order_of_their_marks(tmp_path):
    shot = _shot(tmp_path, [{"asset": "thing", "play": "Walk", "from": "close", "to": "end"},
                            {"asset": "thing", "play": "Wave", "from": "open", "to": "close"}])
    when = timing(shot, {"open": 1.0, "close": 1.0}, 3.0)  # Wave lasts no time: Walk plays after it, from 1 s
    assert clip_at(shot, when, "thing", 1.5) == (1, 0.5)
    job = get_engine("blender").compile(shot, when, QUALITIES["draft"], [1.5], tmp_path / "proj")
    assert [c["name"] for c in job.input["motion"]["thing"]["clips"]] == ["Wave", "Walk"]


def test_clips_follow_each_other_but_never_overlap_on_one_model(tmp_path):
    two = [{"asset": "thing", "play": "Walk", "from": "start", "to": "open"},
           {"asset": "thing", "play": "Wave", "from": "open", "to": "end"}]
    shot = _shot(tmp_path, two)
    when = timing(shot, {"open": 1.0, "close": 2.0}, 3.0)
    assert clip_at(shot, when, "thing", 0.5) == (0, 0.5) and clip_at(shot, when, "thing", 2.5) == (1, 1.5)
    two[0]["to"] = "close"
    assert "two clips play on thing at once (start to close and open to end)" in _errors(tmp_path / "b", two)


def test_any_model_turns_moves_and_scales_eased_between_marks(tmp_path):
    shot = _shot(tmp_path, [{"asset": "thing", "turn": 90, "move": [1, 0, -0.5], "from": "open", "to": "close"},
                            {"asset": "thing", "scale": 2, "from": "start", "to": "close"},
                            {"asset": "thing", "scale": 0.5, "from": "close", "to": "end"}],
                 m={"clips": {}})  # a model with no animations moves as well
    when = timing(shot, {"open": 1.0, "close": 3.0}, 4.0)
    assert placed_at(shot, when, "thing", 0) == [0, 0, 0, 0, 1]
    assert placed_at(shot, when, "thing", 2) == [45, 0.5, 0, -0.25, 1.671034]  # halfway; 2 ** eased
    assert placed_at(shot, when, "thing", 4) == [90, 1, 0, -0.5, 1]  # doubled, then halved
    cut = timing(shot, {"open": 2.0, "close": 2.0}, 4.0)  # two marks at one time: the turn and move happen at once
    assert placed_at(shot, cut, "thing", 1.9)[:2] == [0, 0] and placed_at(shot, cut, "thing", 2.0)[:2] == [90, 1]


@pytest.mark.parametrize(("item", "match"), [
    ({"asset": "nope", "turn": 9}, "motion\\[0\\].asset must name an asset \\(thing\\), got 'nope'"),
    ({"asset": "thing", "turn": 9, "from": "close", "to": "open"}, "'to' \\(open\\) must come after 'from'"),
    ({"asset": "thing", "turn": 9, "to": "later"}, "motion\\[0\\].to must be a mark \\(start, open, close, end\\)"),
    ({"asset": "thing", "play": "Walk", "turn": 9}, "must do one thing: play"),
    ({"asset": "thing"}, "must do one thing: play"),
    ({"asset": "thing", "play": "Walk", "move": [1, 0, 0]}, "to play a clip and move the model too, give each its own"),
    ({"asset": "thing", "turn": 9, "speed": 2}, "speed is only for play or bvh"),
    ({"asset": "thing", "play": "Walk", "bones": {}}, "bones is only for bvh"),
    ({"asset": "thing", "move": [1, 2]}, "move must be \\[right, up, toward the camera\\]"),
    ({"asset": "thing", "scale": 0}, "scale must be a number from 0.01 to 100"),
    ({"asset": "thing", "play": "Walk", "loop": "yes"}, "loop must be true or false"),
    ({"asset": "thing", "play": "Walk", "speed": 0}, "speed must be a number from 0.05 to 20"),
    ({"asset": "thing", "turn": 9, "spin": 1}, "'spin' not in shot version 1"),
])
def test_a_motion_says_what_is_wrong_with_it(tmp_path, item, match):
    import re

    item = {"from": "start", "to": "end", **item}
    assert re.search(match, _errors(tmp_path, [item])), _errors(tmp_path, [item])
    assert "motion must be a list" in _errors(tmp_path / "b", {"asset": "thing"})


SKELETON = {"m": {"joints": ["mixamorig:Hips", "mixamorig:LeftUpLeg", "Spine"]}}


def test_a_bvh_goes_on_the_models_skeleton_paired_by_name_or_by_bones(tmp_path):
    assert bvh_header(_project(tmp_path / "h", {}) / "research/assets/walk.bvh") == (["Hips", "LeftUpLeg"], 5, 0.25)
    shot = _shot(tmp_path, [{"asset": "thing", "bvh": "research/assets/walk.bvh", "from": "start", "to": "end",
                             "face": 180}], **SKELETON)
    c = shot.motion[0].clip
    assert c.bones == (("Hips", "mixamorig:Hips"), ("LeftUpLeg", "mixamorig:LeftUpLeg"))  # mixamorig: aside
    assert (c.length, c.frame_time, c.face) == (1.0, 0.25, 180.0)
    root = tmp_path / "proj"
    assert (root / "research/assets/walk.bvh").resolve() in shot.files()  # its licence is checked like a model's
    given = _shot(tmp_path / "b", [{"asset": "thing", "bvh": "research/assets/walk.bvh", "from": "start",
                                    "to": "end", "bones": {"Hips": "Spine"}}], **SKELETON)
    assert given.motion[0].clip.bones == (("Hips", "Spine"),)
    job = get_engine("blender").compile(given, timing(given, length=1.0), QUALITIES["draft"], [0.0, 0.5],
                                        tmp_path / "b" / "proj")
    assert job.input["motion"]["thing"]["clips"] == [
        {"bvh": "research/assets/walk.bvh", "bones": [["Hips", "Spine"]], "face": 0.0, "frame_time": 0.25}]
    assert job.input["motion"]["thing"]["track"][:2] == [[0, 0.0], [0, 0.5]]
    assert (tmp_path / "b/proj/research/assets/walk.bvh").resolve() in job.files


@pytest.mark.parametrize(("extra", "models", "match"), [
    ({}, {"m": {"joints": ["a", "b"]}}, ("no joint of walk.bvh has the name of a bone of m.gltf; pair them in "
                                         "bones, such as {\"Hips\": \"a\"}")),
    ({}, {"m": {"clips": {}}}, "m.gltf has no skeleton \\(a glTF skin\\)"),
    ({"bones": {"Neck": "Spine"}}, SKELETON, "'Neck' is not a joint of walk.bvh \\(Hips, LeftUpLeg\\)"),
    ({"bones": {"Hips": "Tail"}}, SKELETON, "bones.Hips must be a bone of m.gltf"),
    ({"bones": {"Hips": "Spine", "LeftUpLeg": "Spine"}}, SKELETON, "Spine is given two joints"),
    ({"bones": []}, SKELETON, "bones must pair BVH joints with the model's bones"),
    ({"bvh": "research/assets/m.gltf"}, SKELETON, "must be a .bvh file"),
])
def test_a_bvh_that_does_not_fit_the_model_says_why(tmp_path, extra, models, match):
    import re

    item = {"asset": "thing", "bvh": "research/assets/walk.bvh", "from": "start", "to": "end", **extra}
    assert re.search(match, _errors(tmp_path, [item], **models)), _errors(tmp_path, [item], **models)


def test_a_bone_blender_renames_or_a_loose_name_two_bones_share_is_never_paired_by_guess(tmp_path):
    long = "B" * 64
    models = {"m": {"joints": ["Hips", "Left_Up_Leg", "LeftUpLeg", "Spine", "Spine", long]}}
    item = {"asset": "thing", "bvh": "research/assets/walk.bvh", "from": "start", "to": "end"}
    c = _shot(tmp_path, [item], **models).motion[0].clip
    assert c.bones == (("Hips", "Hips"),) and c.unpaired == ("LeftUpLeg",)  # two bones of its loose name: neither
    for bone, why in (("Spine", "another bone has its name"), (long, "its name is over 63 bytes")):
        msg = _errors(tmp_path / bone[:5], [{**item, "bones": {"Hips": bone}}], **models)
        assert f"Blender renames the bone {bone} of m.gltf ({why}), so it cannot be paired" in msg


def test_two_joints_of_one_loose_name_pair_with_neither(tmp_path):
    root = _project(tmp_path, {"assets": MODEL, "motion": [{"asset": "thing", "bvh": "research/assets/walk.bvh",
                                                            "from": "start", "to": "end"}]}, **SKELETON)
    bvh = root / "research" / "assets" / "walk.bvh"
    bvh.write_text(BVH.replace("    End Site", "    JOINT left_up_leg\n    {\n      OFFSET 0 -1 0\n      CHANNELS 3 "
                               "Zrotation Xrotation Yrotation\n      End Site\n      {\n        OFFSET 0 -1 0\n      "
                               "}\n    }\n    End Site", 1).replace("0 0 0 0 0 0 0 0 0\n", "0 " * 12 + "\n"))
    c = load_shot(root, "demo").motion[0].clip
    assert c.bones == (("Hips", "mixamorig:Hips"),) and c.unpaired == ("LeftUpLeg", "left_up_leg")


def test_a_gltf_with_animations_of_the_wrong_kind_has_none(tmp_path):
    root = _project(tmp_path, {"assets": MODEL})
    model = root / "research" / "assets" / "m.gltf"
    for bad in ({}, "x", [5]):
        model.write_text(json.dumps({"asset": {"version": "2.0"}, "animations": bad}))
        shot = load_shot(root, "demo")  # a model nothing plays: no clip to stand in, and no crash
        assert get_engine("blender").compile(shot, timing(shot, length=1.0), QUALITIES["draft"], [0.0],
                                             root).input["still"] == {}
    (root / "shots" / "demo.json").write_text(json.dumps({"assets": MODEL, "motion": [
        {"asset": "thing", "play": True, "from": "start", "to": "end"}]}))
    model.write_text(json.dumps({"asset": {"version": "2.0"}, "animations": {}}))
    with pytest.raises(ShotError, match="m.gltf has no animations to play"):
        load_shot(root, "demo")


def test_playing_a_models_animations_needs_blender_4_4(tmp_path, monkeypatch):
    engine = get_engine("blender")
    shot = _shot(tmp_path, [{"asset": "thing", "play": "Walk", "from": "start", "to": "end"},
                            {"asset": "thing", "turn": 30, "from": "start", "to": "end"}])
    monkeypatch.setattr(type(engine), "_lookup", lambda self: (Path("/blender"), "4.3.2"))
    assert engine.check(shot) == [("motion thing play Walk start->end: playing a model's own animations needs "
                                  "Blender 4.4 or later (this is 4.3.2)")]
    monkeypatch.setattr(type(engine), "_lookup", lambda self: (Path("/blender"), "4.4.0"))
    assert engine.check(shot) == []


def test_bvh_pairs_stay_on_one_skeleton(tmp_path):
    root = _project(tmp_path, {"assets": MODEL, "motion": [{"asset": "thing", "bvh": "research/assets/walk.bvh",
                                                            "from": "start", "to": "end"}]}, **SKELETON)
    model = root / "research" / "assets" / "m.gltf"
    doc = json.loads(model.read_text())
    doc["nodes"].append({"name": "LeftUpLeg"})  # a prop's rig, with a bone of a joint's name
    doc["skins"] = [{"joints": [0, 2]}, {"joints": [3]}]
    model.write_text(json.dumps(doc))
    c = load_shot(root, "demo").motion[0].clip  # by name: the skin most of the joints pair with
    assert c.bones == (("Hips", "mixamorig:Hips"),) and c.unpaired == ("LeftUpLeg",)
    shot = json.loads((root / "shots" / "demo.json").read_text())
    shot["motion"][0]["bones"] = {"Hips": "Spine", "LeftUpLeg": "LeftUpLeg"}
    (root / "shots" / "demo.json").write_text(json.dumps(shot))
    with pytest.raises(ShotError, match="the bones are of more than one skeleton"):
        load_shot(root, "demo")


def test_a_gltf_is_read_with_a_byte_order_mark_and_again_when_it_changes(tmp_path):
    path = tmp_path / "m.gltf"
    path.write_bytes(b"\xef\xbb\xbf" + json.dumps({"animations": [{"name": "#Walk"}]}).encode())
    assert gltf_json(path)["animations"][0]["name"] == "#Walk"
    path.write_text(json.dumps({"animations": []}))
    assert gltf_json(path)["animations"] == []


def test_an_animation_named_with_a_hash_is_named(tmp_path):
    shot = _shot(tmp_path, [{"asset": "thing", "play": "#Walk", "from": "start", "to": "end"}],
                 m={"clips": {"#Walk": (0, 1)}})
    assert (shot.motion[0].clip.index, shot.motion[0].clip.name) == (0, "#Walk")  # Blender finds it by that name


def test_a_motion_changes_the_render_and_is_in_the_job(tmp_path):
    from manimvox.shots.render import render_shot

    shot = _shot(tmp_path, [{"asset": "thing", "play": "Walk", "from": "open", "to": "close"},
                            {"asset": "thing", "turn": 30, "from": "start", "to": "end"}])
    root = tmp_path / "proj"
    when = timing(shot, length=3.0)
    job = get_engine("blender").compile(shot, when, QUALITIES["draft"], [0.0, 1.5, 3.0], root)
    assert job.input["motion"]["thing"]["clips"] == [{"play": 0, "name": "Walk", "start": 0.0, "end": 2.0}]
    track, placed = job.input["motion"]["thing"]["track"], job.input["placed"]["thing"]
    assert track[:3] == [[0, 0.0], [0, 0.5], [0, 1.0]]
    assert placed[:3] == [[0, 0, 0, 0, 1], [15, 0, 0, 0, 1], [30, 0, 0, 0, 1]]
    # then the framing times over the whole shot, the same whichever frames a job draws: a preview frames as a render
    assert job.input["framing_from"] == 3 and len(track) == len(placed) == 3 + len(_framing(shot, when))
    one = get_engine("blender").compile(shot, when, QUALITIES["draft"], [1.5], root)
    assert one.input["motion"]["thing"]["track"][1:] == track[3:] and one.input["placed"]["thing"][1:] == placed[3:]
    still = get_engine("blender").compile(_shot(tmp_path / "b", []), when, QUALITIES["draft"], [0.0],
                                          tmp_path / "b" / "proj")
    assert still.input["motion"] == {} and still.input["placed"] == {}
    a = render_shot(root, "demo", "draft", engine="fake", length=0.2)
    shot_file = root / "shots" / "demo.json"
    data = json.loads(shot_file.read_text())
    data["motion"][1]["turn"] = 60
    shot_file.write_text(json.dumps(data))
    assert render_shot(root, "demo", "draft", engine="fake", length=0.2).path != a.path  # a new cache key


def test_the_framing_times_see_a_whole_cycle_of_every_clip(tmp_path):
    def seen(motion, length, marks):
        shot = _shot(tmp_path, motion, marks=tuple(marks))
        when = timing(shot, times=marks, length=length)
        times = _framing(shot, when)
        assert times[0] == 0 and times[-1] == length and times == sorted(times)
        return [clip_at(shot, when, "thing", t)[1] for t in times], len(times)

    def gap(at, lo, hi):  # the longest stretch of the clip none of them sees
        at = sorted({lo, hi, *at})
        return max(b - a for a, b in itertools.pairwise(at))
    # a loop of 1 s in a 23 s shot, in step with FRAMING times over it: they alone would all see one moment of it
    loop = {"asset": "thing", "play": "Wave", "loop": True, "from": "go", "to": "end"}
    at, _ = seen([loop], 23.0, {"go": 0.9})
    assert gap(at, 0.5, 1.5) < 0.05 and max(at) > 1.499
    # a clip played once, shorter than the time between two of those, at any speed
    at, _ = seen([{**loop, "loop": False, "speed": 2.0}], 60.0, {"go": 10.6})
    assert gap(at, 0.5, 1.5) < 0.05
    # not many more for a long one, and none for what only turns
    assert seen([{**loop, "speed": 0.05}], 60.0, {"go": 0.0})[1] <= FRAMING * 4 + 1
    turning = _shot(tmp_path, [{"asset": "thing", "turn": 30, "from": "start", "to": "end"}])
    assert len(_framing(turning, timing(turning, length=23.0))) == FRAMING
    # and the mark where a model that moves out and back is furthest, wherever that falls
    away = _shot(tmp_path, [{"asset": "thing", "move": [3, 0, 0], "from": "start", "to": "out"},
                            {"asset": "thing", "move": [-3, 0, 0], "from": "out", "to": "back"}], marks=("out", "back"))
    when = timing(away, times={"out": 0.1, "back": 0.2}, length=60.0)
    assert max(placed_at(away, when, "thing", t)[1] for t in _framing(away, when)) == 3
    # nor many more for several clips, as every model is posed at each, yet some across each one of them
    marks = {f"m{k}": 7.0 * k for k in range(6)}
    clips = [{**loop, "speed": 0.2, "from": f"m{k}", "to": f"m{k + 1}" if k < 5 else "end"} for k in range(6)]
    assert seen(clips, 42.0, marks)[1] <= FRAMING * 4 + 6
    shot = _shot(tmp_path, clips, marks=tuple(marks))
    times = _framing(shot, timing(shot, times=marks, length=42.0))
    assert all(sum(a <= t < a + 5 for t in times) >= 8 for a in marks.values())


def test_a_loop_too_short_to_follow_adds_no_readings_for_particles(tmp_path):
    def restarts(speed):
        shot = _shot(tmp_path, [{"asset": "thing", "play": "Wave", "loop": True, "speed": speed, "from": "start",
                                 "to": "end"}])
        return _jumps(shot, timing(shot, length=60.0), "thing")
    assert len(restarts(1.0)) == 60 and restarts(20.0) == [0.0]


def test_gltf_json_reads_a_glb_too(tmp_path):
    doc = json.dumps({"asset": {"version": "2.0"}, "animations": []}).encode()
    doc += b" " * (-len(doc) % 4)
    glb = b"glTF" + struct.pack("<II", 2, 20 + len(doc)) + struct.pack("<I", len(doc)) + b"JSON" + doc
    (tmp_path / "m.glb").write_bytes(glb)
    assert gltf_json(tmp_path / "m.glb")["asset"] == {"version": "2.0"}
    (tmp_path / "bad.glb").write_bytes(b"glTF" + struct.pack("<II", 2, 20) + struct.pack("<I", 0) + b"BIN\0")
    with pytest.raises(ValueError, match="first chunk is not JSON"):
        gltf_json(tmp_path / "bad.glb")


# ---- in Blender ------------------------------------------------------------------------------------------------


def _animated_cube(path: Path, xs=(0.0,), clips=(("Rise", 0),), lift=2) -> Path:
    """A real glTF: a cube at each of `xs` along X, and for each (name, cube) in `clips` an animation of that name
    that slides the cube `lift` units up its Y axis in 1 s."""
    pos = [(x, y, z) for x in (-0.5, 0.5) for y in (-0.5, 0.5) for z in (-0.5, 0.5)]
    tris = [0, 1, 3, 0, 3, 2, 4, 6, 7, 4, 7, 5, 0, 4, 5, 0, 5, 1, 2, 3, 7, 2, 7, 6, 0, 2, 6, 0, 6, 4, 1, 5, 7, 1, 7, 3]
    blob = b"".join(struct.pack("<3f", *p) for p in pos) + struct.pack(f"<{len(tris)}H", *tris)
    views = [{"buffer": 0, "byteOffset": 0, "byteLength": 96},
             {"buffer": 0, "byteOffset": 96, "byteLength": len(tris) * 2}]
    accessors = [{"bufferView": 0, "componentType": 5126, "count": 8, "type": "VEC3", "min": [-0.5] * 3,
                  "max": [0.5] * 3},
                 {"bufferView": 1, "componentType": 5123, "count": len(tris), "type": "SCALAR"}]
    animations = []
    for name, node in clips:
        x = xs[node]
        for data, kind, extra in ((struct.pack("<2f", 0.0, 1.0), "SCALAR", {"min": [0], "max": [1]}),
                                  (struct.pack("<6f", x, 0, 0, x, lift, 0), "VEC3", {})):
            views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(data)})
            accessors.append({"bufferView": len(views) - 1, "componentType": 5126, "count": 2, "type": kind, **extra})
            blob += data
        animations.append({"name": name, "samplers": [{"input": len(accessors) - 2, "output": len(accessors) - 1}],
                           "channels": [{"sampler": 0, "target": {"node": node, "path": "translation"}}]})
    doc = {
        "asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": list(range(len(xs)))}],
        "nodes": [{"name": f"cube{k}", "mesh": 0, "translation": [x, 0, 0]} for k, x in enumerate(xs)],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
        "buffers": [{"byteLength": len(blob),
                     "uri": "data:application/octet-stream;base64," + base64.b64encode(blob).decode()}],
        "bufferViews": views, "accessors": accessors, "animations": animations,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc))
    return path


@pytest.mark.blender
def test_blender_plays_a_clip_only_when_asked_and_turns_a_model(tmp_path):
    from PIL import Image

    from manimvox.shots.render import render_shot

    from .test_shots import _blender

    _blender()
    root = _project(tmp_path, {"assets": MODEL, "world": {"ground": False}, "motion": []}, m={"clips": {}})
    _animated_cube(root / "research" / "assets" / "m.gltf")

    def frames(motion, marks=()):
        (root / "shots" / "demo.json").write_text(json.dumps({"assets": MODEL, "marks": list(marks),
                                                              "motion": motion}))
        d = render_shot(root, "demo", "draft", engine="blender", length=1.0)
        return [Image.open(d.path / f"{n:05d}.png").convert("L") for n in (1, d.frames)]

    def apart(a, b) -> float:  # how much two frames differ, 0 to 255: renders of one scene differ by noise only
        from PIL import ImageChops, ImageStat

        return ImageStat.Stat(ImageChops.difference(a, b)).mean[0]

    still = frames([])
    assert apart(*still) < 0.5  # the model has an animation, but no play: it stands still
    rise = frames([{"asset": "thing", "play": "Rise", "from": "start", "to": "end"}])
    assert apart(*rise) > 2
    # it starts in the clip's first pose: as when the clip starts later (and goes as far, so the framing is the same)
    late = frames([{"asset": "thing", "play": "Rise", "from": "half", "to": "end", "speed": 2}], marks=["half"])
    assert apart(rise[0], late[0]) < 0.5
    turn = frames([{"asset": "thing", "turn": 45, "from": "start", "to": "end"}])
    assert apart(turn[0], still[0]) < 0.5 and apart(*turn) > 2


def test_shots_check_and_the_agent_tool_say_what_moves(tmp_path, capsys, monkeypatch):
    from manimvox import tools
    from manimvox.cli import main

    motion = [{"asset": "thing", "play": "Walk", "from": "start", "to": "open"},
              {"asset": "thing", "bvh": "research/assets/walk.bvh", "from": "open", "to": "end"},
              {"asset": "thing", "turn": 30, "move": [0, 0.5, 0], "from": "start", "to": "end"},
              {"asset": "thing", "scale": 2, "from": "close", "to": "end"}]
    models = {"m": {"clips": {"Walk": (0, 1)}, "joints": ["Hips"]}}
    root = _project(tmp_path, {"assets": MODEL, "marks": ["open", "close"], "motion": motion}, **models)
    said = ["thing play Walk start->open", "thing bvh walk.bvh open->end",
            "thing turn 30 move [0, 0.5, 0] start->end", "thing scale 2 close->end"]
    r = tools.check_shot(str(root), "demo")
    assert r.motion == said
    assert ("motion thing bvh walk.bvh open->end: 1 joint(s) of walk.bvh pair with no one bone of the model by name, so "
            "they stay still (LeftUpLeg); pair them in bones if they should move") in r.warnings
    monkeypatch.chdir(root)
    assert main(["shots", "check", "demo"]) == 0
    assert f"motion {', '.join(said)}" in capsys.readouterr().out


@pytest.mark.blender
def test_blender_holds_what_a_clip_leaves_alone_and_frames_where_a_model_goes(tmp_path):
    from PIL import Image, ImageChops, ImageStat

    from manimvox.shots.render import render_shot

    from .test_shots import _blender

    _blender()
    root = _project(tmp_path, {"assets": MODEL, "motion": []}, m={"clips": {}})
    _animated_cube(root / "research" / "assets" / "m.gltf", xs=(-1.5, 1.5), clips=(("Left", 0), ("Right", 1)))

    def render(shot, length=3.0):
        (root / "shots" / "demo.json").write_text(json.dumps({"world": {"ground": False}, **shot}))
        d = render_shot(root, "demo", "draft", engine="blender", length=length)
        return [Image.open(d.path / f"{n:05d}.png").convert("L") for n in range(1, d.frames + 1)]

    def apart(a, b) -> float:
        return ImageStat.Stat(ImageChops.difference(a, b)).mean[0]

    # Left plays, then Right, then Left again: while Right plays, the left cube holds where Left left it
    frames = render({"assets": MODEL, "marks": ["one", "two"], "motion": [
        {"asset": "thing", "play": "Left", "from": "start", "to": "one"},
        {"asset": "thing", "play": "Right", "from": "one", "to": "two"},
        {"asset": "thing", "play": "Left", "from": "two", "to": "end"}]})
    w, h = frames[0].size
    left = lambda im: im.crop((0, 0, w // 2, h))
    fps = (len(frames) - 1) / 3.0
    a, b = frames[round(1.0 * fps)], frames[round(1.9 * fps)]  # Right's first frame, and its last
    assert apart(left(a), left(b)) < 0.5 and apart(a, b) > 1

    # two assets of one model: the second's actions are Left.001 and Right.001 in Blender, and still found
    two = {"x": MODEL["thing"], "y": MODEL["thing"]}
    frames = render({"assets": two, "motion": [{"asset": "y", "play": "Right", "from": "start", "to": "end"}]}, 1.0)
    assert apart(frames[0], frames[-1]) > 1

    # a clip that carries a cube far up, and a move far out of the models' sphere: the camera frames where each goes
    _animated_cube(root / "research" / "assets" / "far.gltf", clips=(("Fly", 0),), lift=12)
    frames = render({"assets": {"thing": {"file": "research/assets/far.gltf"}}, "motion": [
        {"asset": "thing", "play": "Fly", "from": "start", "to": "end"}]}, 1.0)
    for im in (frames[0], frames[-1]):
        middle = sorted(im.getdata())[w * h // 2]
        shown = sum(abs(v - middle) > 30 for v in im.getdata()) / (w * h)
        assert shown > 0.001, f"the model is not in the frame ({shown:.2%} of it shows it)"
    frames = render({"assets": MODEL, "motion": [{"asset": "thing", "move": [3, 0, 0], "from": "start",
                                                  "to": "end"}]}, 1.0)
    for im in (frames[0], frames[-1]):  # the cube stands out of the backdrop: pixels far from the middle grey
        middle = sorted(im.getdata())[w * h // 2]
        shown = sum(abs(v - middle) > 30 for v in im.getdata()) / (w * h)
        assert shown > 0.003, f"the model is not in the frame ({shown:.2%} of it shows it)"  # 1.1% here; 0.03% unframed


@pytest.mark.blender
def test_blender_takes_morph_animation_off_so_a_morphing_model_stands_still(tmp_path):
    from PIL import Image, ImageChops, ImageStat

    from manimvox.shots.render import render_shot

    from .test_shots import _blender

    _blender()
    root = _project(tmp_path, {"assets": MODEL, "motion": []}, m={"clips": {}})
    model = _animated_cube(root / "research" / "assets" / "m.gltf", clips=())
    doc = json.loads(model.read_text())  # a morph target that stretches the cube up, and an animation of its weight
    blob = base64.b64decode(doc["buffers"][0]["uri"].split(",", 1)[1])
    data = b"".join(struct.pack("<3f", 0, 1 if y > 0 else 0, 0) for _x in (0, 1) for y in (-0.5, 0.5) for _z in (0, 1))
    data += struct.pack("<2f", 0.0, 1.0) + struct.pack("<2f", 0.0, 1.0)
    at = len(blob)
    doc["buffers"][0] = {"byteLength": at + len(data),
                         "uri": "data:application/octet-stream;base64," + base64.b64encode(blob + data).decode()}
    for off, size in ((0, 96), (96, 8), (104, 8)):
        doc["bufferViews"].append({"buffer": 0, "byteOffset": at + off, "byteLength": size})
    n = len(doc["bufferViews"])
    doc["accessors"] += [{"bufferView": n - 3, "componentType": 5126, "count": 8, "type": "VEC3",
                          "min": [0, 0, 0], "max": [0, 1, 0]},
                         {"bufferView": n - 2, "componentType": 5126, "count": 2, "type": "SCALAR", "min": [0],
                          "max": [1]},
                         {"bufferView": n - 1, "componentType": 5126, "count": 2, "type": "SCALAR"}]
    k = len(doc["accessors"])
    doc["meshes"][0]["primitives"][0]["targets"] = [{"POSITION": k - 3}]
    doc["meshes"][0]["weights"] = [0.0]
    doc["animations"] = [{"name": "Grow", "samplers": [{"input": k - 2, "output": k - 1}],
                          "channels": [{"sampler": 0, "target": {"node": 0, "path": "weights"}}]}]
    model.write_text(json.dumps(doc))
    (root / "shots" / "demo.json").write_text(json.dumps({"assets": MODEL, "world": {"ground": False}}))
    d = render_shot(root, "demo", "draft", engine="blender", length=1.0)
    first, last = (Image.open(d.path / f"{n:05d}.png").convert("L") for n in (1, d.frames))
    assert ImageStat.Stat(ImageChops.difference(first, last)).mean[0] < 0.5  # no play: it does not grow


@pytest.mark.blender
def test_blender_renders_a_model_whose_animation_it_cannot_find(tmp_path):
    from manimvox.shots.render import render_shot

    from .test_shots import _blender

    _blender()
    root = _project(tmp_path, {"assets": MODEL, "world": {"ground": False}}, m={"clips": {}})
    model = _animated_cube(root / "research" / "assets" / "m.gltf")
    doc = json.loads(model.read_text())
    doc["animations"][0]["channels"] = []  # an animation of nothing: Blender makes no action for it
    model.write_text(json.dumps(doc))
    d = render_shot(root, "demo", "draft", engine="blender", length=0.1)  # the still pose is skipped, not fatal
    assert (d.path / "00001.png").is_file()
