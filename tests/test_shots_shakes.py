"""The handheld move's recorded camera shakes (issue #107)."""
import json

import pytest

from manimvox.shots import engines, shakes
from manimvox.shots.shot import ShotError, load_shot, shaken, timing, view

from .test_shots_motion import _project

MODEL = {"thing": {"file": "research/assets/m.gltf"}}


def _shot(tmp_path, *moves, **more):
    camera = {"moves": [{"from": "start", "to": "end", **m} for m in moves]}
    root = _project(tmp_path, {"assets": MODEL, "camera": camera, **more}, m={"clips": {}})
    return root, load_shot(root, "demo")


def test_every_shake_is_a_recording_about_its_own_middle_that_loops():
    data = json.loads(shakes.DATA.read_text(encoding="utf-8"))
    assert set(data["shakes"]) == set(shakes.SHAKES) and shakes.DEFAULT in shakes.SHAKES
    assert data["licence"] == "CC0-1.0" and "camera_shakify" in data["source"]
    for name, shake in data["shakes"].items():
        length = max(map(len, shake["channels"]))
        assert len(shake["channels"]) == 6 and any(shake["channels"])
        for ch in filter(None, shake["channels"]):
            assert len(ch) == length and abs(sum(ch) / length) < 1, name  # no drift of the framing, in units
        again = shakes.shake_at(name, 1.01 + length / data["fps"])
        assert again == pytest.approx(shakes.shake_at(name, 1.01), abs=1e-9)
    fifth = data["shakes"]["walk"]["channels"][3][5] * data["unit"]
    assert shakes.shake_at("walk", 5 / 24)[3] == pytest.approx(fifth * 180 / 3.141592653589793)


def test_handheld_shakes_the_camera_by_time_and_leaves_its_view(tmp_path):
    root, shot = _shot(tmp_path, {"move": "handheld"}, {"move": "push_in", "amount": 0.5})
    assert shot.moves[0].shake == "closeup" and shot.moves[0].amount == 1  # the defaults
    assert shot.moves[0].text() == "handheld closeup start->end"
    when = timing(shot, length=4.0)
    assert shaken(shot, when, 0.0) == [0] * 6 == shaken(shot, when, 4.0)  # it grows from still and settles
    assert shaken(shot, when, 2.0) == pytest.approx(shakes.shake_at("closeup", 2.0), abs=1e-6)
    assert view(shot, when, 2.0).azimuth == 0 and view(shot, when, 2.0).distance == 0.75

    def job(quality, times):
        return engines.BlenderEngine().compile(shot, when, engines.QUALITIES[quality], times, root).input["shake"]
    assert job("draft", [1.0, 2.0])[1] == job("final", [1.9, 2.0, 2.1])[1]  # the same moment, the same shake
    # moves that overlap add up, each by its amount
    _, two = _shot(tmp_path / "two", {"move": "handheld", "shake": "walk", "amount": 0.5},
                   {"move": "handheld", "shake": "walk", "amount": 1.5})
    assert shaken(two, when, 2.0) == pytest.approx([2 * v for v in shakes.shake_at("walk", 2.0)], abs=2e-6)


def test_a_shot_without_handheld_keeps_its_data_and_job(tmp_path):
    root, shot = _shot(tmp_path, {"move": "orbit"})
    assert shot.data(root)["moves"] == [["start", "end", "orbit", 90.0, None]]
    job = engines.BlenderEngine().compile(shot, timing(shot), engines.QUALITIES["draft"], [0.0], root)
    assert "shake" not in job.input


@pytest.mark.parametrize(("move", "match"), [
    ({"move": "handheld", "shake": "earthquake"}, r"moves\[0\].shake must be one of faint, .*bike, got 'earthquake'"),
    ({"move": "handheld", "shake": ["walk"]}, r"shake must be one of"),
    ({"move": "orbit", "shake": "walk"}, r"moves\[0\]: only handheld takes shake"),
    ({"move": "handheld", "amount": 2.5}, r"amount must be a number from 0 to 2"),
])
def test_a_shake_says_what_is_wrong_with_it(tmp_path, move, match):
    with pytest.raises(ShotError, match=match):
        _shot(tmp_path, move)


def test_the_shakes_are_listed_and_checked(tmp_path, monkeypatch, capsys):
    from manimvox import tools
    from manimvox.cli import main

    root, _ = _shot(tmp_path, {"move": "handheld", "shake": "walk", "amount": 0.5})
    listed = tools.list_presets(str(root)).shakes
    assert [s.name for s in listed] == list(shakes.SHAKES)
    assert [s.name for s in listed if "the default" in s.description] == ["closeup"]
    assert tools.check_shot(str(root), "demo").moves == ["handheld walk start->end 0.5"]
    monkeypatch.chdir(root)
    assert main(["shots", "presets"]) == 0
    assert "handheld shakes:" in capsys.readouterr().out
    assert main(["shots", "check", "demo"]) == 0
    assert "camera moves handheld walk start->end" in capsys.readouterr().out


@pytest.mark.blender
def test_blender_rolls_the_camera_and_moves_it_off_its_aim(tmp_path, monkeypatch):
    """The bridge draws the shake it is given: a push to the right moves the cube left, and a roll tilts it."""
    from PIL import Image, ImageChops

    from manimvox.shots import engines as eng
    from manimvox.shots.render import preview_shot

    from .test_shots import _blender
    from .test_shots_motion import _animated_cube

    _blender()
    root, _ = _shot(tmp_path, {"move": "handheld"}, world={"ground": False, "light": "clinical"})
    _animated_cube(root / "research" / "assets" / "m.gltf")

    def box(shake):
        monkeypatch.setattr(eng, "shaken", lambda *_: shake)
        im = Image.open(preview_shot(root, "demo", "start").path).convert("L")
        plain = Image.new("L", im.size, im.getpixel((0, 0)))
        return ImageChops.difference(im, plain).point(lambda v: 255 if v > 8 else 0).getbbox()

    still, right, rolled = box([0.0] * 6), box([0.1, 0, 0, 0, 0, 0]), box([0, 0, 0, 0, 0, 30.0])
    w = still[2] - still[0]
    assert right[0] < still[0] - 10 and abs((right[2] - right[0]) - w) < 0.2 * w, (still, right)
    assert rolled[2] - rolled[0] > 1.15 * w, (still, rolled)  # a square on its corner is wider
    assert abs(rolled[0] + rolled[2] - still[0] - still[2]) < 0.2 * w, (still, rolled)  # and stays in the middle
