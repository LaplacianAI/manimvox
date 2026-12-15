"""Placing assets in a shot (issue #91): each asset may say where it stands (`at`, metres), which way it faces
(`turn`) and how big it is (`size`, its longest side in metres), so models made apart stand side by side."""
import json

import pytest

from manimvox.shots.engines import QUALITIES, get_engine
from manimvox.shots.shot import Place, ShotError, load_shot, timing

from .test_shots_motion import _animated_cube, _project


def _shot(tmp_path, assets):
    return load_shot(_project(tmp_path, {"assets": assets}, m={"clips": {}}), "demo")


def test_an_asset_stands_where_it_says_facing_its_way_at_its_size(tmp_path):
    shot = _shot(tmp_path, {"gear": {"file": "research/assets/m.gltf", "at": [1.5, 0, -2], "turn": 30, "size": 0.4},
                            "lid": {"file": "research/assets/m.gltf", "turn": 90},
                            "base": {"file": "research/assets/m.gltf"}})
    assert shot.places == {"gear": Place((1.5, 0.0, -2.0), 30.0, 0.4), "lid": Place(None, 90.0, None)}
    assert shot.places["gear"].text("gear") == "gear at [1.5, 0, -2] turn 30 size 0.4"
    assert Place().text("base") == "base as its file places it"
    job = get_engine("blender").compile(shot, timing(shot, length=1.0), QUALITIES["draft"], [0.0], tmp_path / "proj")
    assert job.input["places"] == {"gear": {"at": [1.5, 0.0, -2.0], "turn": 30.0, "size": 0.4},
                                   "lid": {"at": None, "turn": 90.0, "size": None}}


def test_a_place_that_changes_nothing_is_no_place_and_leaves_the_job_as_it_was(tmp_path):
    shot = _shot(tmp_path, {"gear": {"file": "research/assets/m.gltf", "at": None, "turn": 0},
                            "lid": {"file": "research/assets/m.gltf", "size": None}})
    assert shot.places == {}
    job = get_engine("blender").compile(shot, timing(shot, length=1.0), QUALITIES["draft"], [0.0], tmp_path / "proj")
    assert "places" not in job.input and "places" not in shot.data(tmp_path / "proj")


def _mesh(path, side):
    """A glTF whose one mesh's bounds, as the file records them, are a cube `side` units across."""
    doc = {"asset": {"version": "2.0"}, "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
           "accessors": [{"count": 8, "type": "VEC3", "componentType": 5126, "min": [0, 0, 0],
                          "max": [side, side / 2, side]}]}
    path.write_text(json.dumps(doc))


def test_shots_check_warns_when_two_models_are_likely_in_different_units(tmp_path):
    from manimvox.shots.render import check_shot
    from manimvox.shots.shot import model_size

    root = _project(tmp_path, {"assets": {"gear": {"file": "research/assets/gear.gltf", "at": [1, 0, 0]},
                                          "ana": {"file": "research/assets/ana.gltf"}}}, m={"clips": {}})
    _mesh(root / "research" / "assets" / "gear.gltf", 120)  # millimetres
    _mesh(root / "research" / "assets" / "ana.gltf", 1.7)  # metres
    assert model_size(root / "research" / "assets" / "gear.gltf") == 120
    assert model_size(root / "research" / "assets" / "m.gltf") is None  # no meshes: nothing to tell
    assert not [w for w in check_shot(root, "demo")[1] if "different units" in w]  # 71 times: under the line
    _mesh(root / "research" / "assets" / "gear.gltf", 1700)
    assert [w for w in check_shot(root, "demo")[1] if "different units" in w] == [
        ("assets ana and gear differ about 1,000 times in size in their files (1.7 and 1700 along the longest "
         "side), likely different units; give each a size in metres (assets.ID.size) unless that is meant")]
    shot_file = root / "shots" / "demo.json"
    data = json.loads(shot_file.read_text())
    data["assets"]["gear"]["size"] = 0.12  # scaled: its file's units no longer matter
    shot_file.write_text(json.dumps(data))
    assert not [w for w in check_shot(root, "demo")[1] if "different units" in w]


@pytest.mark.parametrize(("spec", "match"), [
    ({"at": [1, 0]}, r"assets.gear.at must be \[right, up, toward the camera\] in metres"),
    ({"at": "left"}, r"assets.gear.at must be \[right, up, toward the camera\]"),
    ({"at": [1, "up", 0]}, r"assets.gear.at\[1\] must be a number"),
    ({"turn": 400}, r"assets.gear.turn must be a number from -360 to 360"),
    ({"size": 0}, r"assets.gear.size must be a number from 0.0001 to 100000"),
    ({"size": True}, r"assets.gear.size must be a number"),
    ({"place": [0, 0, 0]}, r"'place' not in shot version 1 \(it knows at, color, file, material, size, turn\)"),
])
def test_a_place_says_what_is_wrong_with_it(tmp_path, spec, match):
    with pytest.raises(ShotError, match=match):
        _shot(tmp_path, {"gear": {"file": "research/assets/m.gltf", **spec}})


def test_a_place_changes_the_render_and_a_shot_without_one_keeps_its_cache_key(tmp_path):
    from manimvox.shots.render import render_shot

    plain = _shot(tmp_path, {"gear": {"file": "research/assets/m.gltf"}})
    assert "places" not in plain.data(tmp_path / "proj")  # renders cached before places are still found
    root = tmp_path / "proj"
    a = render_shot(root, "demo", "draft", engine="fake", length=0.2)
    shot_file = root / "shots" / "demo.json"
    shot_file.write_text(json.dumps({"assets": {"gear": {"file": "research/assets/m.gltf", "at": [1, 0, 0]}}}))
    b = render_shot(root, "demo", "draft", engine="fake", length=0.2)
    assert b.path != a.path


def test_shots_check_and_the_agent_tool_say_where_assets_stand(tmp_path, capsys, monkeypatch):
    from manimvox import tools
    from manimvox.cli import main

    root = _project(tmp_path, {"assets": {"gear": {"file": "research/assets/m.gltf", "at": [1, 0, 0], "size": 2},
                                          "base": {"file": "research/assets/m.gltf"}}}, m={"clips": {}})
    assert tools.check_shot(str(root), "demo").places == ["gear at [1, 0, 0] size 2"]
    monkeypatch.chdir(root)
    assert main(["shots", "check", "demo"]) == 0
    assert "placed gear at [1, 0, 0] size 2" in capsys.readouterr().out


@pytest.mark.blender
def test_blender_stands_models_made_apart_side_by_side_at_their_sizes(tmp_path):
    from PIL import Image

    from manimvox.shots.render import render_shot

    from .test_shots import _blender

    _blender()
    root = _project(tmp_path, {"assets": {}}, m={"clips": {}})
    _animated_cube(root / "research" / "assets" / "m.gltf", clips=())
    cube = "research/assets/m.gltf"

    def columns(assets):
        """Which columns of the first frame show a model: those with a pixel far from the backdrop's grey."""
        (root / "shots" / "demo.json").write_text(json.dumps({"assets": assets, "world": {"ground": False}}))
        im = Image.open(render_shot(root, "demo", "draft", engine="blender", length=0.1).path / "00001.png")
        im = im.convert("L")
        w, h = im.size
        middle = sorted(im.getdata())[w * h // 2]
        px = im.load()
        return [any(abs(px[x, y] - middle) > 30 for y in range(h)) for x in range(w)]

    def runs(cols):  # the spans of columns that show a model, left to right, as (first, last)
        out, start = [], None
        for x, on in enumerate([*cols, False]):
            if on and start is None:
                start = x
            elif not on and start is not None:
                out.append((start, x - 1))
                start = None
        return out

    assert len(runs(columns({"a": {"file": cube}, "b": {"file": cube}}))) == 1  # made apart: one over the other
    apart = runs(columns({"a": {"file": cube, "at": [-1.5, 0, 0]}, "b": {"file": cube, "at": [1.5, 0, 0]}}))
    assert len(apart) == 2
    sized = runs(columns({"a": {"file": cube, "at": [-1.5, 0, 0], "size": 0.5},
                          "b": {"file": cube, "at": [1.5, 0, 0], "size": 2}}))
    assert len(sized) == 2
    small, big = (b - a for a, b in sized)
    assert big > 2.5 * small  # four times the size, seen in perspective
