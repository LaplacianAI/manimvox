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
    ({"move": "handheld", "shake": ""}, r"shake must be one of"),
    ({"move": "orbit", "shake": "walk"}, r"moves\[0\]: only handheld takes shake"),
    ({"move": "rack_focus", "focus": "thing", "shake": "walk"}, r"moves\[0\]: only handheld takes shake"),
    ({"move": "handheld", "amount": 2.5}, r"amount must be a number from 0 to 2"),
])
def test_a_shake_says_what_is_wrong_with_it(tmp_path, move, match):
    with pytest.raises(ShotError, match=match):
        _shot(tmp_path, move)


def test_a_null_shake_is_the_default_as_a_null_amount_is(tmp_path):
    _, shot = _shot(tmp_path, {"move": "handheld", "shake": None, "amount": None}, {"move": "orbit", "shake": None})
    assert [(m.shake, m.amount) for m in shot.moves] == [("closeup", 1.0), (None, 90.0)]


def test_the_fake_engine_shows_a_shake_too(tmp_path, monkeypatch):
    from PIL import Image

    from manimvox.shots.render import preview_shot, render_shot

    root, _ = _shot(tmp_path, {"move": "handheld", "shake": "bike"})
    d = render_shot(root, "demo", "draft", engine="fake", length=2.0)
    assert len({p.read_bytes() for p in d.path.glob("0*.png")}) > d.frames / 2

    def bar(tilt, pan):  # its left and top edges
        monkeypatch.setattr(engines, "shaken", lambda *_: [0, 0, 0, tilt, pan, 0])
        im = Image.open(preview_shot(root, "demo", "start", engine="fake").path).convert("L")
        return im.point(lambda v: 255 if v == 240 else 0).getbbox()[:2]
    (x, y), (left, _), (right, _), (_, tilted) = bar(0, 0), bar(0, 1), bar(0, -1), bar(10, 0)
    assert x < right + 5 < x + 5 < left + 5 < x + 10  # a small pan moves it a little: right as the camera pans left
    assert tilted > y  # and down as it tilts up, as in Blender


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
def test_blender_moves_and_turns_the_camera_each_way_a_shake_does(tmp_path, monkeypatch):
    """The bridge draws the shake it is given: the cube goes the other way from each shift and turn of the camera,
    gets smaller as the camera backs off, and tilts as it rolls."""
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

    def moved(axis, by):
        """How far the cube's middle goes (to the right, down) and how much wider it is, in widths of the cube."""
        x0, y0, x1, y1 = box([by if k == axis else 0.0 for k in range(6)])
        return ((x0 + x1 - sx) / 2 / w, (y0 + y1 - sy) / 2 / w, (x1 - x0) / w)

    x0, y0, x1, y1 = box([0.0] * 6)
    sx, sy, w = x0 + x1, y0 + y1, x1 - x0
    near = lambda v, goal=0.0: abs(v - goal) < 0.1
    right, up, back = moved(0, 0.05), moved(1, 0.05), moved(2, 0.5)
    assert right[0] < -0.1 and near(right[1]) and near(right[2], 1), right
    assert up[1] > 0.1 and near(up[0]) and near(up[2], 1), up
    assert back[2] < 0.8 and near(back[0]), back
    tilt, pan, roll = moved(3, 4.0), moved(4, 4.0), moved(5, 30.0)
    assert tilt[1] > 0.1 and near(tilt[0]), tilt  # it looks up, so the cube goes down
    assert pan[0] > 0.1 and near(pan[1]), pan  # it looks left, so the cube goes right
    assert roll[2] > 1.15 and near(roll[0]), roll  # a square on its corner is wider, and stays in the middle


@pytest.mark.blender
def test_blender_never_shakes_the_camera_through_the_ground(tmp_path, monkeypatch):
    """A flat model seen level: a shake down stops just over the ground, however far down it would go; from under the
    ground a shake up stops just below it."""
    from PIL import Image, ImageChops, ImageStat

    from manimvox.shots import engines as eng
    from manimvox.shots.render import preview_shot

    from .test_shots import _blender
    from .test_shots_effects import _boxes

    _blender()
    root, _ = _shot(tmp_path, {"move": "handheld"})
    path = _boxes(root / "research" / "assets" / "m.gltf")
    doc = json.loads(path.read_text())
    doc["nodes"][0]["scale"] = [1, 0.05, 1]
    path.write_text(json.dumps(doc))

    def look(up, ground=True, elevation=0):  # up: the shake's shift, None for no handheld move
        (root / "shots" / "demo.json").write_text(json.dumps({
            "assets": MODEL, "world": {"ground": ground}, "camera": {"elevation": elevation, "moves": [
                {"from": "start", "to": "end", "move": "handheld"}] if up is not None else []}}))
        monkeypatch.setattr(eng, "shaken", lambda *_: [0, up, 0, 0, 0, 0])
        return Image.open(preview_shot(root, "demo", "start").path).convert("L")

    def apart(a, b):
        return ImageStat.Stat(ImageChops.difference(a, b)).mean[0]

    held = apart(look(-0.1), look(-0.3))  # both stop at the same height
    free = apart(look(-0.1, ground=False), look(-0.3, ground=False))  # with no ground nothing stops them
    # put just under the ground by its own elevation, it stays there (up through it changes 25 or more)
    under = apart(look(None, elevation=-1), look(0.1, elevation=-1))
    high = apart(look(None, elevation=30), look(-0.05, elevation=30))  # high up, the shake is free
    assert held < 0.05 and free > 0.2 and under < 1 and high > 1, (held, free, under, high)
