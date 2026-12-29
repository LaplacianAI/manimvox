"""Effects in a shot, phase 6a (issue #91): X-ray and cutaway show the inside of any asset, or of the parts of its
model named, between two marks."""
import base64
import json
import struct

import pytest

from manimvox.shots.engines import QUALITIES, get_engine
from manimvox.shots.shot import ShotError, effect_at, load_shot, timing

from .test_shots_motion import _project


def _boxes(path):
    """A real glTF: a node `body` holding a grey box `skin` 2 units across and a red box `core` 0.8 across inside
    it; and a node `label` with no mesh."""
    def box(h):
        pos = [(x, y, z) for x in (-h, h) for y in (-h, h) for z in (-h, h)]
        return b"".join(struct.pack("<3f", *p) for p in pos)
    tris = [0, 1, 3, 0, 3, 2, 4, 6, 7, 4, 7, 5, 0, 4, 5, 0, 5, 1, 2, 3, 7, 2, 7, 6, 0, 2, 6, 0, 6, 4, 1, 5, 7, 1, 7, 3]
    idx = struct.pack(f"<{len(tris)}H", *tris)
    blob = box(1.0) + box(0.4) + idx
    views = [{"buffer": 0, "byteOffset": 0, "byteLength": 96}, {"buffer": 0, "byteOffset": 96, "byteLength": 96},
             {"buffer": 0, "byteOffset": 192, "byteLength": len(idx)}]
    accessors = [{"bufferView": 0, "componentType": 5126, "count": 8, "type": "VEC3", "min": [-1] * 3, "max": [1] * 3},
                 {"bufferView": 1, "componentType": 5126, "count": 8, "type": "VEC3", "min": [-0.4] * 3,
                  "max": [0.4] * 3},
                 {"bufferView": 2, "componentType": 5123, "count": len(tris), "type": "SCALAR"}]
    doc = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0, 3]}],
           "nodes": [{"name": "body", "children": [1, 2]}, {"name": "skin", "mesh": 0}, {"name": "core", "mesh": 1},
                     {"name": "label"}],
           "materials": [{"pbrMetallicRoughness": {"baseColorFactor": [0.6, 0.6, 0.6, 1], "metallicFactor": 0}},
                         {"pbrMetallicRoughness": {"baseColorFactor": [0.9, 0.02, 0.02, 1], "metallicFactor": 0},
                          "emissiveFactor": [0.6, 0, 0]}],
           "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 2, "material": 0}]},
                      {"primitives": [{"attributes": {"POSITION": 1}, "indices": 2, "material": 1}]}],
           "accessors": accessors, "bufferViews": views,
           "buffers": [{"byteLength": len(blob),
                        "uri": "data:application/octet-stream;base64," + base64.b64encode(blob).decode()}]}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc))
    return path


MODEL = {"box": {"file": "research/assets/m.gltf"}}


def _shot(tmp_path, effects, marks=("open", "close")):
    root = _project(tmp_path, {"assets": MODEL, "marks": list(marks), "effects": effects}, m={"clips": {}})
    _boxes(root / "research" / "assets" / "m.gltf")
    return load_shot(root, "demo")


def test_an_effect_goes_from_where_the_last_left_it_eased_between_its_marks(tmp_path):
    shot = _shot(tmp_path, [{"asset": "box", "parts": ["skin"], "xray": 1, "from": "open", "to": "close"},
                            {"asset": "box", "parts": ["skin"], "xray": 0.5, "from": "close", "to": "end"},
                            {"asset": "box", "cut": "front", "amount": 0.6, "from": "start", "to": "open"}])
    assert [e.text() for e in shot.effects] == ["box xray 1 [skin] open->close", "box xray 0.5 [skin] close->end",
                                                "box cut front 0.6 start->open"]
    when = timing(shot, length=3.0)  # open at 1 s, close at 2 s
    skin = ("box", "xray", ("skin",))
    assert [effect_at(shot, when, skin, t) for t in (0.5, 1.0, 1.5, 2.0, 2.5, 3.0)] == [0, 0, 0.5, 1, 0.75, 0.5]
    assert effect_at(shot, when, ("box", "cut", ()), 0.5) == 0.3
    job = get_engine("blender").compile(shot, when, QUALITIES["draft"], [0.0, 1.5, 3.0], tmp_path / "proj")
    assert job.input["effects"] == [
        {"asset": "box", "kind": "xray", "parts": ["skin"], "track": [0, 0.5, 0.5], "color": [0.35, 0.75, 1.0],
         "strength": 2.0},
        {"asset": "box", "kind": "cut", "parts": [], "track": [0, 0.6, 0.6], "side": "front", "fill": False}]


def test_an_xray_takes_its_own_colour(tmp_path):
    shot = _shot(tmp_path, [{"asset": "box", "xray": 1, "color": "#ffffff", "from": "open", "to": "close"}])
    job = get_engine("blender").compile(shot, timing(shot, length=3.0), QUALITIES["draft"], [0.0], tmp_path / "proj")
    assert job.input["effects"][0]["color"] == [1.0, 1.0, 1.0]


@pytest.mark.parametrize(("effects", "match"), [
    ([{"asset": "nope", "xray": 1, "from": "open", "to": "close"}], r"effects\[0\].asset must name an asset \(box\)"),
    ([{"asset": "box", "xray": 1, "from": "close", "to": "open"}], r"'to' \(open\) must come after 'from' \(close\)"),
    ([{"asset": "box", "from": "open", "to": "close"}], r"effects\[0\] must do one thing: xray .* cut .* or emit \(sparks, "),
    ([{"asset": "box", "xray": 1, "cut": "front", "from": "open", "to": "close"}], "must do one thing"),
    ([{"asset": "box", "xray": 2, "from": "open", "to": "close"}], r"effects\[0\].xray must be a number from 0 to 1"),
    ([{"asset": "box", "xray": 1, "amount": 1, "from": "open", "to": "close"}], r"amount is only for cut"),
    ([{"asset": "box", "cut": "front", "color": "#ffffff", "amount": 1, "from": "open", "to": "close"}],
     r"color is only for xray"),
    ([{"asset": "box", "cut": "inside", "amount": 1, "from": "open", "to": "close"}],
     r"effects\[0\].cut must be the side cut from, one of front, back, left, right, top, bottom"),
    ([{"asset": "box", "cut": "front", "from": "open", "to": "close"}], r"cut needs amount"),
    ([{"asset": "box", "xray": 1, "color": "blue", "from": "open", "to": "close"}], r"color must be #rrggbb"),
    ([{"asset": "box", "xray": 1, "parts": "skin", "from": "open", "to": "close"}],
     r"parts must be a list of node names in the model"),
    ([{"asset": "box", "xray": 1, "parts": ["ribs", "label"], "from": "open", "to": "close"}],
     r"'ribs' \(no node has it\), 'label' \(no mesh is at or under it\); parts of m.gltf: body, core, skin"),
    ([{"asset": "box", "xray": 1, "parts": ["skin"], "from": "open", "to": "close"},
      {"asset": "box", "xray": 0, "parts": ["skin"], "from": "start", "to": "end"}],
     r"two xray items on box \[skin\] at once \(open to close and start to end\)"),
    ([{"asset": "box", "xray": 1, "parts": ["skin"], "from": "open", "to": "close"},
      {"asset": "box", "xray": 1, "parts": ["body"], "from": "start", "to": "open"}],
     r"xray on box names parts that share meshes \(\[skin\] and \[body\]\)"),
    ([{"asset": "box", "cut": "front", "amount": 1, "from": "start", "to": "open"},
      {"asset": "box", "cut": "top", "amount": 0, "from": "open", "to": "close"}],
     r"cuts on box come from one side and fill or not alike; got front and top"),
    ([{"asset": "box", "cut": "front", "amount": 1, "fill": "yes", "from": "open", "to": "close"}],
     r"effects\[0\].fill must be true or false"),
    ([{"asset": "box", "xray": 1, "fill": True, "from": "open", "to": "close"}], r"fill is only for cut"),
    ([{"asset": "box", "xray": 1, "from": "open", "to": "close", "glow": 1}], r"'glow' not in shot version 1"),
    ([{"asset": "box", "xray": 1, "color": "#66ccff", "from": "start", "to": "open"},
      {"asset": "box", "xray": 0, "color": "#ff0000", "from": "open", "to": "close"}],
     r"an X-ray on box glows in one colour"),
])
def test_an_effect_says_what_is_wrong_with_it(tmp_path, effects, match):
    with pytest.raises(ShotError, match=match):
        _shot(tmp_path, effects)


def test_parts_apart_take_effects_of_their_own_and_a_shot_without_effects_keeps_its_data(tmp_path):
    root = _project(tmp_path, {"assets": MODEL, "marks": ["open"]}, m={"clips": {}})
    _boxes(root / "research" / "assets" / "m.gltf")
    assert "effects" not in load_shot(root, "demo").data(root)
    (root / "shots" / "demo.json").write_text(json.dumps({"assets": MODEL, "marks": ["open"], "effects": [
        {"asset": "box", "xray": 1, "parts": ["skin"], "from": "start", "to": "open"},
        {"asset": "box", "xray": 1, "parts": ["core"], "from": "start", "to": "open"},
        {"asset": "box", "cut": "left", "fill": True, "amount": 0.5, "parts": ["core"], "from": "start",
         "to": "open"}]}))
    shot = load_shot(root, "demo")
    assert [e.text() for e in shot.effects][-1] == "box cut left 0.5 filled [core] start->open"


def test_a_part_named_as_blender_numbers_a_twin_is_refused(tmp_path):
    root = _project(tmp_path, {"assets": MODEL, "marks": ["open"], "effects": [
        {"asset": "box", "xray": 1, "parts": ["core.001"], "from": "start", "to": "open"}]}, m={"clips": {}})
    path = _boxes(root / "research" / "assets" / "m.gltf")
    doc = json.loads(path.read_text())
    doc["nodes"] += [{"name": "core", "mesh": 1}, {"name": "core.001", "mesh": 1}]
    path.write_text(json.dumps(doc))
    with pytest.raises(ShotError, match=r"'core.001' \(two nodes are named 'core', and Blender numbers one"):
        load_shot(root, "demo")


def test_a_skinned_mesh_is_named_itself_as_blender_moves_it_to_its_skeleton(tmp_path):
    root = _project(tmp_path, {"assets": MODEL, "marks": ["open"]}, m={"clips": {}})
    path = _boxes(root / "research" / "assets" / "m.gltf")
    doc = json.loads(path.read_text())
    doc["nodes"] += [{"name": "outfit", "children": [6, 7]}, {"name": "Hips"},
                     {"name": "suit", "mesh": 0, "skin": 0}, {"name": "hat", "mesh": 1, "skin": 0, "children": [8]},
                     {"name": "brim"}]
    doc["skins"] = [{"joints": [5]}]
    doc["scenes"][0]["nodes"] += [4, 5]
    path.write_text(json.dumps(doc))

    def errors(parts):
        (root / "shots" / "demo.json").write_text(json.dumps({"assets": MODEL, "marks": ["open"], "effects": [
            {"asset": "box", "xray": 1, "parts": parts, "from": "start", "to": "open"}]}))
        try:
            load_shot(root, "demo")
        except ShotError as e:
            return str(e)
        return ""

    assert errors(["suit"]) == ""
    assert "'outfit' (skinned meshes under it, which Blender moves to their skeleton: name each itself: hat, suit)" \
        in errors(["outfit"])
    assert "'hat' (a skinned mesh with nodes under it, which Blender splits from its node)" in errors(["hat"])


def test_a_part_is_found_by_its_node_whatever_is_unnamed_and_bones_have_no_object(tmp_path):
    root = _project(tmp_path, {"assets": MODEL, "marks": ["open"]}, m={"clips": {}})
    path = _boxes(root / "research" / "assets" / "m.gltf")
    doc = json.loads(path.read_text())
    doc["nodes"] = [{"mesh": 1}, {"name": "skel", "children": [3]}, {"name": "sk", "mesh": 0, "skin": 0},
                    {"name": "hand", "mesh": 1}, {"name": "spare", "mesh": 1}]  # an unnamed node first
    doc["scenes"] = [{"nodes": [0, 1, 2]}]
    doc["skins"] = [{"joints": [1, 3]}]
    path.write_text(json.dumps(doc))

    def errors(parts):
        (root / "shots" / "demo.json").write_text(json.dumps({"assets": MODEL, "marks": ["open"], "effects": [
            {"asset": "box", "xray": 1, "parts": parts, "from": "start", "to": "open"}]}))
        try:
            load_shot(root, "demo")
        except ShotError as e:
            return str(e)
        return ""

    assert errors(["sk"]) == ""  # the skinned mesh named itself, after a node with no name
    assert "'hand' (meshes on bones, which Blender moves off their node: hand)" in errors(["hand"])
    assert "'skel' (a bone, or the skeleton, of which Blender makes no object)" in errors(["skel"])
    assert errors(["spare"]) == ""  # in no scene: Blender brings it in all the same
    doc["scenes"].append({"nodes": [4]})
    path.write_text(json.dumps(doc))
    assert "'spare' (only in another of the model's scenes, which Blender does not bring in)" in errors(["spare"])
    # a node above the skeleton is an ordinary one: a wrapper of static meshes is a part like any
    doc["nodes"] += [{"name": "root", "children": [6, 7]}, {"name": "prop", "mesh": 1},
                     {"name": "rig", "children": [1]}]  # root holds a prop and the rig, which holds the bones
    doc["scenes"] = [{"nodes": [0, 2, 5]}]
    path.write_text(json.dumps(doc))
    assert errors(["prop"]) == ""
    assert "'root' (meshes on bones, which Blender moves off their node: hand)" in errors(["root"])  # not a bone
    assert "'rig' (a bone, or the skeleton" in errors(["rig"])


def test_shots_check_and_the_agent_tool_say_what_each_effect_does(tmp_path, capsys, monkeypatch):
    from manimvox import tools
    from manimvox.cli import main

    _shot(tmp_path, [{"asset": "box", "parts": ["skin"], "cut": "front", "amount": 0.5, "from": "open",
                      "to": "close"}])
    root = tmp_path / "proj"
    assert tools.check_shot(str(root), "demo").effects == ["box cut front 0.5 [skin] open->close"]
    monkeypatch.chdir(root)
    assert main(["shots", "check", "demo"]) == 0
    assert "effects box cut front 0.5 [skin] open->close" in capsys.readouterr().out


@pytest.mark.blender
def test_blender_shows_the_inside_with_an_xray_or_a_cut(tmp_path):
    from PIL import Image

    from manimvox.shots.render import render_shot

    from .test_shots import _blender

    _blender()
    root = _project(tmp_path, {"assets": MODEL}, m={"clips": {}})
    _boxes(root / "research" / "assets" / "m.gltf")

    def red(effects):
        """The share of the last frame's pixels that are the core's red: it shows only when the skin lets it."""
        (root / "shots" / "demo.json").write_text(json.dumps({"assets": MODEL, "effects": effects,
                                                              "world": {"ground": False}}))
        d = render_shot(root, "demo", "draft", engine="blender", length=0.5)
        im = Image.open(d.path / f"{d.frames:05d}.png").convert("RGB")
        px = list(im.getdata())
        return sum(r > 120 and r > 2 * g and r > 2 * b for r, g, b in px) / len(px)

    assert red([]) < 0.001  # the skin hides the core
    xray = red([{"asset": "box", "parts": ["skin"], "xray": 1, "from": "start", "to": "end"}])
    cut = red([{"asset": "box", "parts": ["skin"], "cut": "front", "amount": 0.3, "from": "start", "to": "end"}])
    assert xray > 0.005 and cut > 0.005, (xray, cut)
    # filled, the cut closes the skin's face short of the core, so nothing of it shows
    filled = red([{"asset": "box", "cut": "front", "fill": True, "amount": 0.3, "from": "start", "to": "end"}])
    assert filled < 0.001, filled

    # an asset named as a node of its model ("skin"): the asset and the node are told apart
    (root / "shots" / "demo.json").write_text(json.dumps({"assets": {"skin": MODEL["box"]}, "effects": [
        {"asset": "skin", "parts": ["skin"], "xray": 1, "from": "start", "to": "end"}], "world": {"ground": False}}))
    d = render_shot(root, "demo", "draft", engine="blender", length=0.5)
    px = list(Image.open(d.path / f"{d.frames:05d}.png").convert("RGB").getdata())
    assert sum(r > 120 and r > 2 * g and r > 2 * b for r, g, b in px) / len(px) > 0.005


@pytest.mark.blender
def test_blender_cut_rides_along_with_what_a_clip_carries(tmp_path):
    from PIL import Image

    from manimvox.shots.render import render_shot

    from .test_shots import _blender
    from .test_shots_motion import _animated_cube

    _blender()
    root = _project(tmp_path, {"assets": {}}, m={"clips": {}})
    _animated_cube(root / "research" / "assets" / "m.gltf", lift=2)  # Rise carries the cube 2 up in 1 s
    (root / "shots" / "demo.json").write_text(json.dumps({
        "assets": {"cube": {"file": "research/assets/m.gltf"}}, "world": {"ground": False},
        "motion": [{"asset": "cube", "play": "Rise", "from": "start", "to": "end"}],
        "effects": [{"asset": "cube", "cut": "top", "amount": 0.5, "from": "start", "to": "end"}]}))
    d = render_shot(root, "demo", "draft", engine="blender", length=1.0)
    im = Image.open(d.path / f"{d.frames:05d}.png").convert("L")
    w, h = im.size
    middle = sorted(im.getdata())[w * h // 2]
    shown = sum(abs(v - middle) > 30 for v in im.getdata()) / (w * h)
    assert shown > 0.002, f"the risen cube is cut away whole ({shown:.2%} of the frame shows it)"


@pytest.mark.blender
def test_blender_filled_cut_reaches_what_a_clip_carries_far(tmp_path):
    from PIL import Image, ImageChops

    from manimvox.shots.render import render_shot

    from .test_shots import _blender
    from .test_shots_motion import _animated_cube

    _blender()
    root = _project(tmp_path, {"assets": {}}, m={"clips": {}})
    _animated_cube(root / "research" / "assets" / "m.gltf", lift=16)  # many times its own size

    def wide(effects):
        """How many pixels wide the risen cube is on the last frame."""
        (root / "shots" / "demo.json").write_text(json.dumps({
            "assets": {"cube": {"file": "research/assets/m.gltf"}}, "world": {"ground": False, "light": "clinical"},
            "motion": [{"asset": "cube", "play": "Rise", "from": "start", "to": "end"}], "effects": effects}))
        d = render_shot(root, "demo", "draft", engine="blender", length=1.0)
        im = Image.open(d.path / f"{d.frames:05d}.png").convert("L")
        plain = Image.new("L", im.size, im.getpixel((0, 0)))  # the light's one background colour
        box = ImageChops.difference(im, plain).point(lambda v: 255 if v > 8 else 0).getbbox()
        return box[2] - box[0] if box else 0

    whole = wide([])
    cut = wide([{"asset": "cube", "cut": "left", "fill": True, "amount": 0.5, "from": "start", "to": "end"}])
    assert whole > 10 and 0 < cut < 0.75 * whole, (whole, cut)


@pytest.mark.blender
def test_blender_tells_an_asset_called_subject_from_the_scenes_own_objects(tmp_path):
    from PIL import Image, ImageChops, ImageStat

    from manimvox.shots.render import render_shot

    from .test_shots import _blender

    _blender()
    root = _project(tmp_path, {"assets": MODEL}, m={"clips": {}})
    _boxes(root / "research" / "assets" / "m.gltf")

    def last(aid):
        (root / "shots" / "demo.json").write_text(json.dumps({
            "assets": {aid: {**MODEL["box"], "at": [-2, 0, 0]}, "other": {**MODEL["box"], "at": [2, 0, 0]}},
            "world": {"ground": False},
            "motion": [{"asset": aid, "turn": 40, "move": [0, 0.5, 0], "from": "start", "to": "end"}],
            "effects": [{"asset": aid, "cut": "left", "amount": 0.4, "from": "start", "to": "end"}]}))
        d = render_shot(root, "demo", "draft", engine="blender", length=0.5)
        return Image.open(d.path / f"{d.frames:05d}.png").convert("L")

    apart = ImageStat.Stat(ImageChops.difference(last("subject"), last("box"))).mean[0]
    assert apart < 0.5, apart  # the same picture whatever the asset is called, but for noise
