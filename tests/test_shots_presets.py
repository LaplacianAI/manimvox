"""Realistic 3D shots, phase 3a (issue #91): presets for materials, lights and camera moves, all optional, and a
project's own in shots/presets.json."""
import json

import pytest

from manimvox.shots import engines, presets
from manimvox.shots.shot import ShotError, focus_at, load_shot, parse_shot, timing, view
from tests.test_shots import _project

TWO = {"a": {"file": "research/assets/m.glb"}, "b": {"file": "research/assets/n.glb"}}


def _two(tmp_path, shot: dict, own: dict | None = None):
    root = _project(tmp_path)
    (root / "research" / "assets" / "n.glb").write_bytes(b"another model")
    if own is not None:
        (root / "shots" / "presets.json").write_text(json.dumps(own))
    return root, parse_shot({"assets": TWO, **shot}, root, "x")


def test_presets_are_optional(tmp_path):
    shot = load_shot(_project(tmp_path), "demo")
    assert shot.materials == {} and shot.light is None and shot.hdri == "studio"


def test_a_material_and_a_tint(tmp_path):
    _, shot = _two(tmp_path, {"assets": {"a": {**TWO["a"], "material": "metal"},
                                         "b": {**TWO["b"], "material": "xray", "color": "#ffffff"}}})
    assert shot.materials["a"]["Metallic"] == 1.0 and shot.materials["b"]["Color"] == [1.0, 1.0, 1.0]
    assert presets.hex_linear("#808080") == [0.21586] * 3


def test_a_light_brings_its_hdri_and_strength_unless_given(tmp_path):
    _, shot = _two(tmp_path, {"world": {"light": "sunset"}})
    assert (shot.hdri, shot.strength, shot.light_name) == ("sunset", 1.0, "sunset") and shot.light["lamps"]
    _, shot = _two(tmp_path, {"world": {"light": "night", "hdri": "forest", "strength": 2}})
    assert (shot.hdri, shot.strength) == ("forest", 2.0) and shot.light["background"] is not None


@pytest.mark.parametrize(("shot", "says"), [
    ({"assets": {"a": {**TWO["a"], "material": "wood"}}}, "material must be one of skin, bone"),
    ({"assets": {"a": {**TWO["a"], "color": "#ffffff"}}}, "color tints a material"),
    ({"assets": {"a": {**TWO["a"], "material": "metal", "color": "red"}}}, "color must be #rrggbb"),
    ({"world": {"light": "moon"}}, "world.light must be one of studio, clinical"),
    ({"marks": ["m"], "camera": {"moves": [{"from": "start", "to": "m", "move": "rack_focus", "focus": "b"}]}},
     "rack_focus needs camera.dof"),
    ({"camera": {"dof": {"focus": "a"}, "moves": [{"from": "start", "to": "end", "move": "rack_focus"}]}},
     "focus must name an asset (a, b)"),
    ({"camera": {"dof": {"focus": "a"}, "moves": [{"from": "start", "to": "end", "move": "rack_focus",
                                                   "focus": "b", "amount": 1}]}}, "rack_focus takes focus"),
    ({"camera": {"moves": [{"from": "start", "to": "end", "move": "orbit", "focus": "b"}]}}, "only rack_focus"),
    ({"camera": {"moves": [{"from": "start", "to": "end", "move": "handheld", "amount": 2}]}},
     "amount must be a number from 0 to 1"),
])
def test_a_bad_preset_says_what_is_wrong(tmp_path, shot, says):
    with pytest.raises(ShotError, match=says.replace("(", r"\(").replace(")", r"\)")):
        _two(tmp_path, shot)


def test_a_project_adds_its_own_materials_and_lights(tmp_path):
    own = {"materials": {"enamel": {"like": "bone", "color": "#ffffff", "roughness": 0.15, "emission": "#000000"}},
           "lights": {"lab": {"like": "clinical", "background": "#ffffff", "strength": 0.5,
                              "lamps": [{"kind": "sun", "azimuth": 30, "power": 2, "kelvin": 6500}]}}}
    _, shot = _two(tmp_path, {"assets": {"a": {**TWO["a"], "material": "enamel"}, "b": TWO["b"]},
                              "world": {"light": "lab"}}, own)
    m = shot.materials["a"]
    assert m["Roughness"] == 0.15 and m["Base Color"] == [1.0, 1.0, 1.0] and m["Subsurface Weight"] == 0.08
    assert shot.strength == 0.5 and shot.light["background"] == [1.0, 1.0, 1.0]
    (lamp,) = shot.light["lamps"]
    assert (lamp["kind"], lamp["azimuth"], lamp["power"]) == ("sun", 30.0, 2.0)


@pytest.mark.parametrize(("own", "says"), [
    ({"materials": {"metal": {"like": "metal"}}}, "'metal' is a built-in material"),
    ({"materials": {"wood": {"like": "oak"}}}, "like must be a built-in material"),
    ({"materials": {"wood": {"roughness": 3}}}, "wood.roughness must be a number from 0 to 1"),
    ({"materials": {"wood": {"grain": 1}}}, "'grain' not known"),
    ({"materials": {"ghost": {"like": "xray", "roughness": 0.5}}}, "an xray material takes only color"),
    ({"lights": {"lab": {"background": "white"}}}, "background: a colour is #rrggbb"),
    ({"lights": {"lab": {"lamps": [{"kind": "spot"}]}}}, "kind must be area or sun"),
    ({"lights": {"lab": {"hdri": "../sky.exr"}}}, "outside the project"),
    ({"textures": {}}, "must be an object with"),
])
def test_a_bad_project_preset_says_what_is_wrong(tmp_path, own, says):
    with pytest.raises(ShotError, match=says):
        _two(tmp_path, {}, own)


def test_dolly_and_handheld_move_the_camera_and_rack_focus_moves_the_focus(tmp_path):
    _, shot = _two(tmp_path, {"marks": ["m"], "camera": {"dof": {"focus": "a"}, "moves": [
        {"from": "start", "to": "m", "move": "dolly", "amount": 1.0},
        {"from": "m", "to": "end", "move": "handheld", "amount": 1.0},
        {"from": "m", "to": "end", "move": "rack_focus", "focus": "b"}]}})
    when = timing(shot)  # m at 2 s, end at 4 s
    assert view(shot, when, 0).slide == 0 and view(shot, when, 2).slide == 1.0
    still, shaken = view(shot, when, 2.0), view(shot, when, 3.0)
    assert still.azimuth == 0 and shaken.azimuth != 0 and abs(shaken.azimuth) <= 1.2
    assert view(shot, when, 3.0) == view(shot, when, 3.0)  # the same shake on every render
    assert focus_at(shot, when, 1.0) == ("a", "a", 0.0) and focus_at(shot, when, 3.0) == ("a", "b", 0.5)
    assert focus_at(shot, when, 4.0) == ("b", "b", 0.0)


def test_the_blender_job_carries_the_presets(tmp_path):
    root, shot = _two(tmp_path, {"assets": {"a": {**TWO["a"], "material": "glass"}, "b": TWO["b"]},
                                 "world": {"light": "dramatic"},
                                 "camera": {"dof": {"focus": "a"}, "moves": [
                                     {"from": "start", "to": "end", "move": "rack_focus", "focus": "b"}]}})
    when = timing(shot)
    final = engines.BlenderEngine().compile(shot, when, engines.QUALITIES["final"], [0.0, 1.0], root).input
    assert final["materials"]["a"]["Transmission Weight"] == 1.0 and len(final["lamps"]) == 2
    assert final["background"] == presets.LIGHTS["dramatic"]["background"]
    assert final["focus_track"] == [["a", "a", 0.0], ["a", "b", 0.5]] and len(final["track"][0]) == 4
    draft = engines.BlenderEngine().compile(shot, when, engines.QUALITIES["draft"], [0.0], root).input
    assert draft["focus_track"] is None  # no depth of field in a draft


def test_the_presets_are_listed_with_the_projects_own(tmp_path, monkeypatch, capsys):
    from manimvox import tools
    from manimvox.cli import main

    root, _ = _two(tmp_path, {}, {"materials": {"enamel": {"like": "bone"}}})
    r = tools.list_presets(str(root))
    assert [m.name for m in r.materials][-1] == "enamel" and r.materials[-1].own
    assert {m.name for m in r.moves} >= {"dolly", "handheld", "rack_focus"}
    monkeypatch.chdir(root)
    assert main(["shots", "presets"]) == 0
    assert "enamel" in capsys.readouterr().out
    (root / "shots" / "presets.json").write_text("{not json")
    with pytest.raises(tools.ToolError, match="not readable as JSON"):
        tools.list_presets(str(root))


def test_kelvin_runs_warm_to_cool():
    warm, white, cool = presets.kelvin(2300), presets.kelvin(6500), presets.kelvin(9500)
    assert warm[0] == 1 and warm[2] < 0.1 and min(white) > 0.9 and cool[2] == 1 and cool[0] < 0.7


def _blender():
    from manimvox.shots.blender_app import BlenderError, require_blender

    try:
        require_blender()
    except BlenderError as e:
        pytest.skip(str(e))


@pytest.mark.blender
def test_blender_draws_the_presets(tmp_path):
    _blender()
    trimesh = pytest.importorskip("trimesh")
    from PIL import Image

    root = _project(tmp_path, {"assets": {"box": {"file": "research/assets/m.glb", "material": "plastic",
                                                   "color": "#d01010"}},
                               "world": {"light": "dramatic"},
                               "camera": {"moves": [{"from": "start", "to": "end", "move": "dolly", "amount": 1}]}})
    trimesh.creation.box(extents=(1, 1, 1)).export(root / "research" / "assets" / "m.glb")
    from manimvox.shots.render import preview_shot

    img = Image.open(preview_shot(root, "demo", "start", engine="blender").path).convert("RGB")
    r, g, b = img.getpixel((img.width // 2, img.height // 2))
    assert r > 20 and r > 3 * max(g, b)  # the plastic's red, lit (dimly: it is the dramatic light)
    corner = img.getpixel((5, 5))
    assert max(corner) < 30  # the dramatic light's dark background
