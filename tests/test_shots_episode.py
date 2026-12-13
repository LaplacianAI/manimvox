"""Realistic 3D shots, phase 2 (issue #91): shots on the narration clock. An episode's self.shot() records when a
shot shows, hides and reaches its marks; the runner renders each shot for its span and the compositor lays its
frames under Manim's picture, over the whole frame or in a box."""
import json
import shutil
from pathlib import Path

import numpy as np
import pytest

from manimvox.gpu.timeline import Event
from manimvox.shots import timeline as stl
from manimvox.shots.timeline import ShotUse

FIXTURE = Path(__file__).parent / "fixtures" / "hello"
SHOT = {"assets": {"thing": {"file": "research/assets/m.glb"}},
        "camera": {"moves": [{"from": "open", "to": "close", "move": "orbit", "amount": 90}]},
        "marks": ["open", "close"]}


def _use(**kw):
    return ShotUse(**{"name": "demo", "t0": 2.0, **kw})


def test_a_shot_ends_when_its_last_hide_is_done_or_with_the_episode():
    assert _use().end(10.0) == 10.0 and _use().length(10.0) == 8.0
    hidden = _use(events=[Event(6.0, 1.0, "hide")])
    assert hidden.end(10.0) == 7.0 and hidden.length(10.0) == 5.0
    again = _use(events=[Event(6.0, 1.0, "hide"), Event(8.0, 1.0, "show")])
    assert again.end(10.0) == 10.0  # shown again: on to the end
    assert _use(shown=False).end(10.0) == 2.0  # never shown


def test_marks_are_on_the_shots_own_clock_and_placed_once():
    use = _use(events=[Event(3.5, 0.0, "mark", {"mark": "open"}), Event(5.0, 0.0, "mark", {"mark": "close"})])
    assert use.marks() == {"open": 1.5, "close": 3.0}
    use.events.append(Event(6.0, 0.0, "mark", {"mark": "open"}))
    with pytest.raises(ValueError, match="mark 'open' is placed twice"):
        use.marks()


def test_the_frame_at_a_time_holds_at_both_ends_and_opacity_follows_show_and_hide():
    use = _use(shown=False, events=[Event(2.0, 1.0, "show"), Event(4.0, 0.0, "mark", {"mark": "open"})])
    assert [use.frame(t, 10, 30) for t in (0.0, 2.0, 2.05, 2.1, 9.0)] == [1, 1, 1, 2, 30]
    assert use.opacity(1.0) == 0 and 0 < use.opacity(2.5) < 1 and use.opacity(3.5) == 1  # a mark is no fade


def test_the_timeline_round_trips_and_refuses_another_version(tmp_path):
    uses = [_use(place="framed", box=[0.1, 0.2, 0.3, 0.4], events=[Event(3.0, 0.0, "mark", {"mark": "open"})])]
    (tmp_path / "shots.json").write_text(stl.dump(uses))
    assert stl.load(tmp_path / "shots.json") == uses
    assert stl.load(tmp_path / "none.json") == []
    (tmp_path / "old.json").write_text(json.dumps({"version": 0, "shots": []}))
    with pytest.raises(ValueError, match="not a shot timeline"):
        stl.load(tmp_path / "old.json")


class _Scene:
    time = 1.25


def _shot_project(root: Path, **series) -> Path:
    (root / "research" / "assets").mkdir(parents=True, exist_ok=True)
    (root / "research" / "assets" / "m.glb").write_bytes(b"glTF model bytes")
    (root / "shots").mkdir(exist_ok=True)
    (root / "shots" / "demo.json").write_text(json.dumps(SHOT))
    return root


@pytest.fixture
def kit(tmp_path, monkeypatch):
    from manimvox.kit import _context
    from manimvox.project import Project

    monkeypatch.setenv("MANIMVOX_SHOTS", "1")
    monkeypatch.setattr(_context, "PROJECT", Project(root=_shot_project(tmp_path), series="x"))
    return tmp_path


def test_a_shot_needs_the_compositor(monkeypatch):
    from manimvox.kit.shots import new_shot

    monkeypatch.delenv("MANIMVOX_SHOTS", raising=False)
    with pytest.raises(ValueError, match="manimvox render"):
        new_shot(_Scene(), "demo")


def test_verbs_record_when_their_play_begins(kit):
    from manimvox.kit.gpu import stamp
    from manimvox.kit.shots import new_shot

    h = new_shot(_Scene(), "demo", shown=False)
    assert (h.layer.t0, h.layer.shown, h.layer.place) == (1.25, False, "full")
    show, mark = h.show(run_time=0.5), h.mark("open")
    stamp(show, 2.0)
    stamp(mark, 3.0)
    assert [(e.verb, e.t, e.dur, e.values) for e in h.layer.events] == [("show", 2.0, 0.5, {}),
                                                                        ("mark", 3.0, 0.0, {"mark": "open"})]


def test_a_shot_refuses_what_it_cannot_show(kit):
    from manim import Rectangle

    from manimvox.kit.shots import new_shot
    from manimvox.shots.shot import ShotError

    with pytest.raises(ValueError, match="has no mark 'beat'"):
        new_shot(_Scene(), "demo").mark("beat")
    with pytest.raises(ShotError, match="no shot shots/nope.json"):
        new_shot(_Scene(), "nope")
    with pytest.raises(ValueError, match="place must be one of full, framed"):
        new_shot(_Scene(), "demo", place="corner")
    with pytest.raises(ValueError, match='place="framed" needs box='):
        new_shot(_Scene(), "demo", place="framed")
    with pytest.raises(ValueError, match="inside the frame"):
        new_shot(_Scene(), "demo", place="framed", box=Rectangle(width=30, height=2))


def test_a_framed_shot_takes_its_boxs_bounds(kit):
    from manim import LEFT, Rectangle, config

    from manimvox.kit.shots import new_shot

    box = Rectangle(width=config.frame_width / 2, height=config.frame_height / 2).to_edge(LEFT, buff=0)
    left, top, w, h = new_shot(_Scene(), "demo", place="framed", box=box).layer.box
    assert (left, w, h) == (0.0, 0.5, 0.5) and top == pytest.approx(0.25)


def test_the_compositor_lays_a_shot_under_manim_in_its_place(tmp_path):
    from PIL import Image

    from manimvox.gpu.compose import Drawing, ShotFrames
    from manimvox.kit.theme import Theme

    (tmp_path / "f").mkdir()
    for n, colour in ((1, (200, 0, 0)), (2, (0, 200, 0))):
        Image.new("RGB", (20, 10), colour).save(tmp_path / "f" / f"{n:05d}.png")
    use = _use(t0=0.0, place="framed", box=[0.5, 0.0, 0.5, 0.5])
    d = Drawing([], Theme.from_dict({"bg": "#000000"}), None, [], (40, 20),
                shots=[ShotFrames(use, tmp_path / "f", 10, 2, (20, 0, 20, 10))])
    first, second = d.frame(0.0, 0.1), d.frame(0.1, 0.1)
    assert tuple(first[5, 30]) == (200, 0, 0) and tuple(second[5, 30]) == (0, 200, 0)  # its frame at each time
    assert tuple(first[15, 30]) == (0, 0, 0) and tuple(first[5, 10]) == (0, 0, 0)  # the ground outside its box
    manim = np.zeros((20, 40, 4), np.uint8)
    manim[5, 30] = (255, 255, 255, 255)  # Manim's picture stays on top
    assert tuple(d.frame(0.0, 0.1, manim)[5, 30]) == (255, 255, 255)


EPISODE = '''from manimvox.kit import *


class Ep01(Episode):
    def build(self):
        {make}
        self.play(s.show(run_time=0.5))
        self.play(s.mark("open"))
        self.wait(1)
        self.play(s.mark("close"))
        self.wait(0.5)
        self.play(s.hide(run_time=0.5))
        self.wait(0.5)
'''


def _episode(tmp_path, make: str, experimental=("shots",)):
    from manimvox.project import load_project

    d = tmp_path / "hello"
    shutil.copytree(FIXTURE, d)
    conf = json.loads((d / "series.json").read_text())
    conf |= {"experimental": list(experimental), "shots": {"engine": "fake"}}
    (d / "series.json").write_text(json.dumps(conf))
    _shot_project(d)
    (d / "episodes" / "ep01_hello.py").write_text(EPISODE.replace("{make}", make), encoding="utf-8")
    return load_project(d)


def test_an_episode_with_a_shot_needs_the_feature(tmp_path, monkeypatch):
    from manimvox.runner import RenderError, render_episode

    monkeypatch.delenv("MANIMVOX_EXPERIMENTAL", raising=False)
    pr = _episode(tmp_path, 's = self.shot("demo", shown=False)', experimental=())
    with pytest.raises(RenderError, match=r"shows a 3D shot \(self.shot\).*experimental and off"):
        render_episode(pr, pr.episode("ep01"), "draft", None, note=lambda s: None)


def _frame_at(mp4: Path, t: float) -> np.ndarray:
    from manimvox.post.encode import frames

    return min(frames(mp4), key=lambda f: abs(f[0] - t))[1]


@pytest.mark.slow
@pytest.mark.parametrize("framed", [False, True])
def test_an_episode_shows_its_shot_on_the_narration_clock(tmp_path, framed):
    from PIL import Image

    from manimvox.runner import render_episode

    make = ('s = self.shot("demo", shown=False, place="framed", '
            'box=Rectangle(width=config.frame_width / 2, height=config.frame_height).to_edge(LEFT, buff=0))'
            if framed else 's = self.shot("demo", shown=False)')
    pr = _episode(tmp_path, make)
    notes = []
    mp4 = render_episode(pr, pr.episode("ep01"), "draft", None, note=notes.append)
    uses = stl.load(pr.build_dir / "ep01_hello" / "shots.json")
    assert len(uses) == 1 and set(uses[0].marks()) == {"open", "close"}
    (folder,) = (pr.root / "build" / "shots" / "demo").glob("draft-fake-ep01_hello.0-*")
    shot = np.asarray(Image.open(folder / "00001.png").convert("RGB"), np.int32)
    assert shot.shape[:2] == ((480, 427) if framed else (480, 854))  # the box's own size and shape
    on = _frame_at(mp4, 1.5).astype(np.int32)
    ref = shot[5, 5]  # the fake engine's background
    assert np.abs(on[5, 5] - ref).max() < 12  # shown: the shot's picture
    assert np.abs(on[5, 840] - ref).max() < 12 if not framed else np.abs(on[5, 840] - ref).max() > 15
    before = _frame_at(mp4, 0.0).astype(np.int32)
    assert np.abs(before[5, 5] - ref).max() > 15  # not shown yet: the ground (the colours differ by 24)
    rendered = sorted(folder.glob("*.png"))
    again = render_episode(pr, pr.episode("ep01"), "draft", None, note=notes.append)
    assert again == mp4 and sorted(folder.glob("*.png")) == rendered  # the shot's frames came from its cache


def test_a_framed_shot_stays_inside_the_frame_and_is_never_too_small():
    from manimvox.runner import _shot_rect

    assert _shot_rect(_use(), 854, 480) == (0, 0, 854, 480)
    assert _shot_rect(_use(place="framed", box=[0.5, 0.25, 0.5, 0.5]), 854, 480) == (427, 120, 427, 240)
    edge = _use(place="framed", box=[0.985, 0.99, 0.015, 0.01])  # narrower than 16 px against the corner
    x, y, w, h = _shot_rect(edge, 854, 480)
    assert (w, h) == (16, 16) and x + w <= 854 and y + h <= 480


def test_a_shot_that_never_ran_or_an_episode_without_shots_is_no_error(tmp_path):
    from manimvox.runner import _shot_frames

    pr = _episode(tmp_path, 'if False:\n            s = self.shot("demo")')
    ep = pr.episode("ep01")
    empty = pr.build_dir / "ep01_hello" / "shots.json"
    empty.parent.mkdir(parents=True)
    empty.write_text(stl.dump([]))
    assert _shot_frames(pr, ep, tmp_path / "none.mov", empty, "draft", lambda s: None) == []
    (ep.path).write_text("from manimvox.kit import *\n\nclass Ep01(Episode):\n    def build(self):\n"
                         "        self.wait(1)\n")
    assert _shot_frames(pr, ep, tmp_path / "none.mov", tmp_path / "gone.json", "draft", lambda s: None) == []


def test_an_episode_with_a_hyphen_in_its_name_renders_its_shot(tmp_path):
    from manimvox.shots.render import render_shot

    root = _shot_project(tmp_path)
    (root / "series.json").write_text(json.dumps({"series": "x", "experimental": ["shots"]}))
    r = render_shot(root, "demo", engine="fake", length=0.2, use="ep01-intro.0")
    assert r.path.name.startswith("draft-fake-ep01-intro.0-") and r.frames == 2


def test_bloom_is_not_mentioned_for_a_shot_when_post_gpu_is_off(tmp_path, monkeypatch):
    from manimvox import runner
    from manimvox.project import load_project

    pr = _episode(tmp_path, 's = self.shot("demo", shown=False)')
    conf = json.loads((pr.root / "series.json").read_text())
    (pr.root / "series.json").write_text(json.dumps(conf | {"post": {"gpu": {"bloom": 0.5}}}))
    pr = load_project(pr.root)
    monkeypatch.setattr(runner, "_render", lambda *a, **k: "rendered")
    notes = []
    assert runner.render_episode(pr, pr.episode("ep01"), "draft", None, note=notes.append) == "rendered"
    assert not any("glow" in n for n in notes) and any("not \"enabled\"" in n for n in notes)


def test_a_hidden_shots_clock_starts_when_it_is_first_shown():
    use = _use(shown=False, events=[Event(5.0, 1.0, "show"), Event(7.0, 0.0, "mark", {"mark": "open"}),
                                    Event(9.0, 1.0, "hide")])
    assert use.start() == 5.0 and use.marks() == {"open": 2.0} and use.length(20.0) == 5.0
    assert use.frame(5.0, 10, 50) == 1 and use.frame(6.0, 10, 50) == 11  # nothing drawn for 2 s to 5 s
    assert _use(shown=False).start() is None and _use().start() == 2.0


def test_a_mark_placed_twice_or_out_of_order_stops_at_its_line(kit):
    from manimvox.kit.gpu import stamp
    from manimvox.kit.shots import new_shot

    h = new_shot(_Scene(), "demo")
    stamp(h.mark("close"), 2.0)
    with pytest.raises(ValueError, match="'open' is placed after 'close', which the shot lists later"):
        stamp(h.mark("open"), 3.0)
    h = new_shot(_Scene(), "demo")
    stamp(h.mark("open"), 2.0)
    with pytest.raises(ValueError, match="'open' is placed twice"):
        stamp(h.mark("open"), 3.0)


def test_a_final_whose_shot_engine_cannot_render_stops_before_manim(tmp_path, monkeypatch):
    from manimvox import runner
    from manimvox.shots import engines

    pr = _episode(tmp_path, 's = self.shot("demo")')
    monkeypatch.setattr(engines.FakeEngine, "status", lambda self: engines.EngineStatus(False, "no GPU today"))
    monkeypatch.setattr(runner, "_render", lambda *a, **k: pytest.fail("Manim ran"))
    with pytest.raises(runner.RenderError, match="its engine cannot render here: no GPU today"):
        runner.render_episode(pr, pr.episode("ep01"), "final", None, note=lambda s: None)


def test_another_engines_frames_are_kept(tmp_path):
    from manimvox.shots import engines
    from manimvox.shots.render import render_shot

    root = _shot_project(tmp_path)
    (root / "series.json").write_text(json.dumps({"series": "x", "experimental": ["shots"]}))

    class Other(engines.FakeEngine):
        name = "other"

    engines.register("other", Other)
    try:
        a = render_shot(root, "demo", engine="fake", length=0.2, use="ep01.0")
        b = render_shot(root, "demo", engine="other", length=0.2, use="ep01.0")
        assert a.path.is_dir() and b.path.is_dir() and a.path != b.path  # a fallback never replaces the real frames
    finally:
        engines._FACTORIES.pop("other")
        engines._LIVE.pop("other", None)
