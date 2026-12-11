"""GPU layers in episodes (issue #77, phase 3a): post.gpu, the timeline, the handle, the compositor and the runner's
fallback. Everything but the last test runs without an adapter; that one is marked `gpu`."""
from fractions import Fraction
from pathlib import Path

import av
import numpy as np
import pytest

from manimvox import runner
from manimvox.blocks import blocks_path
from manimvox.experimental import ExperimentalOff
from manimvox.gpu import timeline as tl
from manimvox.gpu.backend import BackendUnavailable
from manimvox.gpu.compose import compose, ground_rgb
from manimvox.kit.theme import Theme
from manimvox.post.options import GpuOptions, PostOptions, parse_post

# ------------------------------------------------------------------ post.gpu


def test_post_gpu_defaults_off():
    assert parse_post(None).gpu == GpuOptions(False, "auto")
    assert parse_post({"gpu": {"enabled": True, "renderer": " wgpu:metal "}}).gpu == GpuOptions(True, "wgpu:metal")


@pytest.mark.parametrize("raw, words", [
    (1, "must be an object"),
    ({"glow": 0.3}, "unknown key 'glow'"),
    ({"enabled": "yes"}, "true or false"),
    ({"enabled": 1}, "true or false"),
    ({"renderer": ""}, "renderer"),
    ({"renderer": 3}, "renderer"),
])
def test_post_gpu_refuses_bad_values(raw, words):
    with pytest.raises(ValueError, match=words):
        parse_post({"gpu": raw})


def test_post_gpu_does_not_make_post_active():
    # `active` asks for the re-encode that adds music, captions and the end card; GPU layers are drawn in the render
    assert not PostOptions(gpu=GpuOptions(True)).active


# ------------------------------------------------------------------ timeline


def _layer(**kw):
    base = {"block": "nebula-bg", "t0": 1.0, "values": {"intensity": 0.6, "hue": "violet"}, "shown": True}
    base.update(kw)
    return tl.Layer(**base)


def test_a_layer_is_not_there_before_it_is_made():
    assert tl.state(_layer(), 0.5).opacity == 0
    assert tl.state(_layer(), 1.0).opacity == 1


def test_show_and_hide_ease_the_opacity():
    lay = _layer(shown=False, events=[tl.Event(2.0, 1.0, "show", rate="linear"), tl.Event(5.0, 2.0, "hide", rate="linear")])
    assert tl.state(lay, 1.5).opacity == 0
    assert tl.state(lay, 2.5).opacity == pytest.approx(0.5)
    assert tl.state(lay, 4.0).opacity == 1
    assert tl.state(lay, 6.0).opacity == pytest.approx(0.5)
    assert tl.state(lay, 9.0).opacity == 0


def test_hide_eases_from_where_a_show_left_off():
    lay = _layer(shown=False, events=[tl.Event(1.0, 2.0, "show", rate="linear"), tl.Event(2.0, 1.0, "hide", rate="linear")])
    # at 2.0 the show has reached 0.5; the hide takes it from there to 0 over one second
    assert tl.state(lay, 2.5).opacity == pytest.approx(0.25, abs=0.01)
    assert tl.state(lay, 3.5).opacity == 0


def test_a_pulse_brightens_then_settles():
    lay = _layer(events=[tl.Event(2.0, 1.0, "pulse", rate="there_and_back")])
    assert tl.state(lay, 1.9).gain == 1
    assert tl.state(lay, 2.5).gain == pytest.approx(1 + tl.PULSE)
    assert tl.state(lay, 3.0).gain == 1


def test_set_eases_numbers_and_switches_roles_at_once():
    lay = _layer(events=[tl.Event(2.0, 2.0, "set", {"intensity": 0.2, "hue": "accent"}, "linear")])
    mid = tl.state(lay, 3.0)
    assert mid.values["intensity"] == pytest.approx(0.4)
    assert mid.values["hue"] == "accent"
    assert tl.state(lay, 9.0).values["intensity"] == pytest.approx(0.2)
    assert tl.state(lay, 1.5).values == {"intensity": 0.6, "hue": "violet"}


def test_an_instant_event_takes_effect_at_its_time():
    lay = _layer(events=[tl.Event(2.0, 0.0, "set", {"intensity": 0.1})])
    assert tl.state(lay, 1.99).values["intensity"] == 0.6
    assert tl.state(lay, 2.0).values["intensity"] == pytest.approx(0.1)


def test_a_finished_set_is_exactly_the_value_set():
    big = 16777217  # not a float32, and float arithmetic could make it fractional
    lay = _layer(values={"count": 3}, events=[tl.Event(1.0, 0.0, "set", {"count": big})])
    v = tl.state(lay, 2.0).values["count"]
    assert v == big and isinstance(v, int)


def test_a_start_rounded_up_still_lands_on_its_own_frame():
    frame5 = 5 / 30  # 0.16666..., stored as 0.1667
    t0 = round(sum([1 / 30] * 5), 4)
    lay = _layer(t0=t0, shown=False, events=[tl.Event(t0, 0.0, "show"), tl.Event(t0, 0.0, "set", {"intensity": 0.2})])
    s = tl.state(lay, frame5)
    assert s.opacity == 1.0 and s.values["intensity"] == 0.2
    assert tl.state(lay, 4 / 30).opacity == 0.0  # and the frame before is still before


def test_rate_refuses_an_unknown_name():
    with pytest.raises(ValueError, match="rate must be one of"):
        tl.rate("bounce", 0.5)


def test_timeline_round_trips_and_refuses_another_version(tmp_path):
    p = tmp_path / "gpu.json"
    lay = _layer(events=[tl.Event(2.0, 1.0, "show")])
    p.write_text(tl.dump([lay]), encoding="utf-8")
    assert tl.load(p) == [lay]
    assert tl.load(tmp_path / "none.json") == []
    p.write_text('{"version": 99, "layers": []}', encoding="utf-8")
    with pytest.raises(ValueError, match="not a GPU timeline"):
        tl.load(p)


# ------------------------------------------------------------------ the handle


class _Scene:
    time = 0.0


def test_gpu_layers_need_the_compositor(monkeypatch):
    from manimvox.kit.gpu import new_layer

    monkeypatch.delenv("MANIMVOX_GPU", raising=False)
    with pytest.raises(ValueError, match='"post": {"gpu": {"enabled": true}}'):
        new_layer(_Scene(), "nebula-bg")


def test_new_layer_starts_from_the_block_defaults(monkeypatch):
    from manimvox.kit.gpu import new_layer

    monkeypatch.setenv("MANIMVOX_GPU", "1")
    scene = _Scene()
    scene.time = 3.25
    h = new_layer(scene, "nebula-bg", hue="accent")
    assert h.layer.t0 == 3.25
    assert h.layer.values == {"intensity": 0.6, "hue": "accent", "drift": 0.2}


@pytest.mark.parametrize("kw, words", [
    ({"glow": 1.0}, "no uniform 'glow'"),
    ({"intensity": 2.0}, "outside the allowed range"),
    ({"hue": "#ff0000"}, "role"),
    ({"seed": -1}, "seed must be"),
])
def test_new_layer_refuses_bad_values(monkeypatch, kw, words):
    from manimvox.kit.gpu import new_layer

    monkeypatch.setenv("MANIMVOX_GPU", "1")
    with pytest.raises(ValueError, match=words):
        new_layer(_Scene(), "nebula-bg", **kw)


def test_new_layer_refuses_a_manim_block_and_an_unknown_one(monkeypatch):
    from manimvox.kit.gpu import new_layer

    monkeypatch.setenv("MANIMVOX_GPU", "1")
    with pytest.raises(ValueError, match="not a GPU block"):
        new_layer(_Scene(), "donut")
    with pytest.raises(ValueError, match="no block named"):
        new_layer(_Scene(), "../nebula-bg")


def test_verbs_record_an_event_when_their_play_begins(monkeypatch):
    from manimvox.kit.gpu import new_layer, stamp

    monkeypatch.setenv("MANIMVOX_GPU", "1")
    h = new_layer(_Scene(), "nebula-bg", shown=False)
    ev = h.show(run_time=1.5, rate="linear")
    now = h.set(intensity=0.3)
    assert h.layer.events == []  # made, not played
    stamp(ev, 4.0)
    stamp(now, 6.0)
    assert h.layer.events == [tl.Event(4.0, 1.5, "show", {}, "linear"), tl.Event(6.0, 0.0, "set", {"intensity": 0.3})]


def test_an_event_takes_the_run_time_and_rate_the_play_gives_it(monkeypatch):
    from manim import rate_functions

    from manimvox.kit.gpu import new_layer, stamp

    monkeypatch.setenv("MANIMVOX_GPU", "1")
    h = new_layer(_Scene(), "nebula-bg", shown=False)
    ev, now = h.show(run_time=1.5), h.set(intensity=0.3)
    for anim in (ev, now):  # what play(..., run_time=1.0, rate_func=linear) does, as say() does with run_time
        anim.run_time, anim.rate_func = 1.0, rate_functions.linear
    stamp(ev, 2.0)
    stamp(now, 2.0)
    assert h.layer.events == [tl.Event(2.0, 1.0, "show", {}, "linear"),
                              tl.Event(2.0, 0.0, "set", {"intensity": 0.3}, "linear")]  # "at once" stays at once


def test_an_event_in_a_group_starts_at_its_own_place_in_it(monkeypatch):
    from manim import LaggedStart, Succession, Wait

    from manimvox.kit.gpu import new_layer, stamp

    monkeypatch.setenv("MANIMVOX_GPU", "1")
    h = new_layer(_Scene(), "nebula-bg")
    lagged = LaggedStart(Wait(1.0), h.pulse(run_time=1.0), lag_ratio=0.5)  # spans 1.5 s; the pulse starts at 0.5
    lagged.run_time = 3.0  # play(..., run_time=3.0) stretches the whole group 2x
    stamp(lagged, 10.0)
    stamp(Succession(Wait(2.0), h.hide(run_time=1.0)), 20.0)
    assert [(e.verb, e.t, e.dur) for e in h.layer.events] == [("pulse", 11.0, 2.0), ("hide", 22.0, 1.0)]


def test_only_an_f32_uniform_eases(monkeypatch):
    from manimvox.kit.gpu import new_layer

    monkeypatch.setenv("MANIMVOX_GPU", "1")
    h = new_layer(_Scene(), "nebula-bg", hue="accent")
    with pytest.raises(ValueError, match="hue: a role uniform changes at once and cannot ease"):
        h.set(hue="violet", intensity=0.2, run_time=3)
    h.set(hue="violet")  # at once is fine
    h.set(intensity=0.2, run_time=3)  # and an f32 eases
    h._uniforms = [*h._uniforms, {"name": "octaves", "type": "i32", "default": 4, "min": 1, "max": 8}]
    with pytest.raises(ValueError, match="octaves: a i32 uniform changes at once"):
        h.set(octaves=8, run_time=2)  # 4.37 on the way would not pack


def test_a_pulse_needs_time_and_keeps_its_rate(monkeypatch):
    from manim import rate_functions

    from manimvox.kit.gpu import new_layer, stamp

    monkeypatch.setenv("MANIMVOX_GPU", "1")
    h = new_layer(_Scene(), "nebula-bg")
    with pytest.raises(ValueError, match="needs a run_time above 0"):
        h.pulse(run_time=0)
    ev = h.pulse(run_time=1.0)
    ev.rate_func = rate_functions.rush_into  # play(sky.pulse(), rate_func=rush_into)
    stamp(ev, 0.0)
    assert h.layer.events[-1].rate == "rush_into"
    assert tl.state(h.layer, 0.9).gain == pytest.approx(1 + tl.PULSE * tl.rate("rush_into", 0.9))


def test_only_a_pulse_may_come_back_to_where_it_started(monkeypatch):
    from manim import rate_functions

    from manimvox.kit.gpu import new_layer, stamp

    monkeypatch.setenv("MANIMVOX_GPU", "1")
    h = new_layer(_Scene(), "nebula-bg")
    for verb in (lambda: h.show(rate="there_and_back"), lambda: h.hide(rate="there_and_back"),
                 lambda: h.set(intensity=0.2, run_time=1, rate="there_and_back")):
        with pytest.raises(ValueError, match="comes back to the start; use pulse"):
            verb()
    ev = h.show()
    ev.rate_func = rate_functions.there_and_back  # play(sky.show(), rate_func=there_and_back)
    stamp(ev, 0.0)
    assert h.layer.events[-1].rate == "smooth"  # keeps its own, rather than pop at the end


def test_a_child_is_placed_where_the_group_put_it(monkeypatch):
    from manim import LaggedStart, Wait

    from manimvox.kit.gpu import new_layer, stamp

    monkeypatch.setenv("MANIMVOX_GPU", "1")
    h = new_layer(_Scene(), "nebula-bg")
    ev = h.show(run_time=1.0)
    group = LaggedStart(Wait(1.0), ev, lag_ratio=0.5)  # timings fixed here: the show runs 0.5 to 1.5
    ev.run_time = 4.0  # changed afterwards; Manim still plays it from 0.5 to 1.5
    stamp(group, 0.0)
    assert (h.layer.events[0].t, h.layer.events[0].dur) == (0.5, 1.0)


def test_a_block_cannot_name_a_uniform_after_a_verb_argument(monkeypatch):
    from manimvox.kit import gpu

    monkeypatch.setenv("MANIMVOX_GPU", "1")
    b, data = gpu._block("nebula-bg")
    data = {**data, "uniforms": [*data["uniforms"], {"name": "rate", "type": "f32", "default": 1.0}]}
    monkeypatch.setattr(gpu, "_block", lambda name: (b, data))
    with pytest.raises(ValueError, match="uniform named 'rate'.*rename it"):
        gpu.new_layer(_Scene(), "nebula-bg")


def test_verbs_refuse_what_the_block_does_not_offer(monkeypatch):
    from manimvox.kit.gpu import new_layer

    monkeypatch.setenv("MANIMVOX_GPU", "1")
    h = new_layer(_Scene(), "nebula-bg")
    with pytest.raises(ValueError, match="needs at least one uniform"):
        h.set()
    with pytest.raises(ValueError, match="outside the allowed range"):
        h.set(drift=9.0)
    with pytest.raises(ValueError, match="rate must be one of"):
        h.show(rate="bounce")
    h._events = ["show", "set"]
    with pytest.raises(ValueError, match="has no 'pulse' event"):
        h.pulse()


# ------------------------------------------------------------------ the compositor

W, H = 64, 36


def _clear_clip(path: Path, n: int = 3, half: bool = False) -> Path:
    """A transparent clip like Manim's: clear everywhere but an opaque white square in the middle, and with `half`
    a 50% white square in a corner, premultiplied as Manim writes it (128, 128, 128, 128)."""
    with av.open(str(path), "w") as c:
        s = c.add_stream("qtrle", rate=10)
        s.width, s.height, s.pix_fmt = W, H, "argb"
        for _ in range(n):
            rgba = np.zeros((H, W, 4), np.uint8)
            rgba[12:24, 24:40] = 255
            if half:
                rgba[0:12, 0:16] = 128
            for p in s.encode(av.VideoFrame.from_ndarray(rgba, format="rgba")):
                c.mux(p)
        for p in s.encode():
            c.mux(p)
    return path


class _Flat:
    """A backend that paints every layer one colour, and remembers what it was asked."""

    def __init__(self, rgba=(0, 0, 255, 255)):
        self.rgba, self.calls = bytes(rgba), []

    def render(self, layers, theme, size, time=0.0, dt=1 / 30, manim=None):
        self.calls.append((layers[0].values, round(time, 3)))
        return self.rgba * (size[0] * size[1])


def _frames(path):
    with av.open(str(path)) as c:
        return [f.to_ndarray(format="rgb24") for f in c.decode(video=0)]


THEME = Theme.from_dict({"bg": "#000000"})


def test_compose_puts_the_layer_under_manims_picture(tmp_path):
    src = _clear_clip(tmp_path / "clear.mov")
    be = _Flat()
    n = compose(src, [_layer(t0=0.0)], THEME, tmp_path / "out.mp4", be, [blocks_path()])
    assert n == 3
    f = _frames(tmp_path / "out.mp4")[0].astype(int)
    assert f[2, 2, 2] > 200 and f[2, 2, 0] < 40  # the corner shows the layer (blue)
    assert (f[18, 32] > 200).all()  # Manim's opaque square stays on top, white
    assert [t for _v, t in be.calls] == [0.0, 0.1, 0.2]  # the layer is drawn at each frame's own time


def test_compose_follows_the_timeline(tmp_path):
    src = _clear_clip(tmp_path / "clear.mov")
    lay = _layer(t0=0.0, shown=False, events=[tl.Event(0.1, 0.0, "show"), tl.Event(0.1, 0.0, "set", {"intensity": 0.2})])
    be = _Flat()
    compose(src, [lay], THEME, tmp_path / "out.mp4", be, [blocks_path()])
    first, second = _frames(tmp_path / "out.mp4")[:2]
    assert first[2, 2].max() < 40  # hidden at 0.0: the background
    assert second[2, 2, 2] > 200  # shown from 0.1
    assert be.calls[0][0]["intensity"] == pytest.approx(0.2)  # a hidden frame is not drawn at all


def test_compose_without_a_backend_draws_the_ground_and_manim_only(tmp_path):
    src = _clear_clip(tmp_path / "clear.mov")
    compose(src, [_layer(t0=0.0)], THEME, tmp_path / "out.mp4", None, [blocks_path()])
    f = _frames(tmp_path / "out.mp4")[0]
    assert f[2, 2].max() < 30 and (f[18, 32] > 200).all()


def test_a_half_clear_manim_pixel_is_blended_premultiplied(tmp_path):
    src = _clear_clip(tmp_path / "clear.mov", half=True)
    compose(src, [_layer(t0=0.0)], THEME, tmp_path / "out.mp4", _Flat(), [blocks_path()])
    r, g, b = (int(c) for c in _frames(tmp_path / "out.mp4")[0][6, 8])
    # 50% white over the blue layer is (128, 128, 255); a straight-alpha blend would halve it again to (64, 64, 191)
    assert abs(r - 128) < 16 and abs(g - 128) < 16 and b > 235


def test_compose_removes_the_output_when_it_fails(tmp_path):
    src = _clear_clip(tmp_path / "clear.mov")

    class Broken(_Flat):
        def render(self, *a, **k):
            raise BackendUnavailable("device lost")

    with pytest.raises(BackendUnavailable):
        compose(src, [_layer(t0=0.0)], THEME, tmp_path / "out.mp4", Broken(), [blocks_path()])
    assert not (tmp_path / "out.mp4").exists()


def test_ground_rgb_matches_the_theme():
    flat = ground_rgb(Theme.from_dict({"bg": "#102030"}), (8, 4))
    assert flat.shape == (4, 8, 3) and (flat == [16, 32, 48]).all()
    grain = ground_rgb(Theme.from_dict({"bg": "#102030", "ground": {"kind": "grain", "amount": 1.0}}), (8, 4))
    assert grain.shape == (4, 8, 3) and grain.std() > 0


# ------------------------------------------------------------------ the runner


def test_a_clear_render_never_reuses_manims_cache(tmp_path):
    ep = type("Ep", (), {"stem": "ep01_x", "path": tmp_path / "x.py", "cls": "Ep01"})()
    assert "--disable_caching" not in runner.manim_command(ep, "final", tmp_path)  # a plain final keeps its cache
    for quality in ("draft", "final"):  # a cached play moves scene.time by its run_time, not its whole frames
        assert runner.manim_command(ep, quality, tmp_path, transparent=True).count("--disable_caching") == 1


def test_manim_renders_clear_only_for_gpu_layers(tmp_path):
    ep = type("Ep", (), {"stem": "ep01_x", "path": tmp_path / "x.py", "cls": "Ep01"})()
    assert "--transparent" not in runner.manim_command(ep, "final", tmp_path)
    assert "--transparent" in runner.manim_command(ep, "final", tmp_path, transparent=True)


def _project(tmp_path, renderer="auto"):
    from manimvox.project import Project

    return Project(root=tmp_path, series="x", post=PostOptions(gpu=GpuOptions(True, renderer)))


def _no_renderer(spec):
    raise BackendUnavailable("no usable renderer for auto")


def test_gpu_backend_stops_a_final_render_without_a_renderer(tmp_path, monkeypatch):
    from manimvox.gpu import probe

    monkeypatch.setenv("MANIMVOX_EXPERIMENTAL", "gpu")
    monkeypatch.setattr(probe, "select", _no_renderer)
    with pytest.raises(runner.RenderError, match="--gpu-fallback"):
        runner._gpu_backend(_project(tmp_path), "final", False, lambda s: None)


@pytest.mark.parametrize("quality, fallback", [("draft", False), ("final", True)])
def test_gpu_backend_falls_back_for_drafts_and_when_asked(tmp_path, monkeypatch, quality, fallback):
    from manimvox.gpu import probe

    notes = []
    monkeypatch.setenv("MANIMVOX_EXPERIMENTAL", "gpu")
    monkeypatch.setattr(probe, "select", _no_renderer)
    assert runner._gpu_backend(_project(tmp_path), quality, fallback, notes.append) is None
    assert "GPU layers and effects are left out" in notes[0]


def test_gpu_backend_needs_the_experimental_feature(tmp_path, monkeypatch):
    monkeypatch.delenv("MANIMVOX_EXPERIMENTAL", raising=False)
    with pytest.raises(runner.RenderError, match="(?s)experimental and off.*--gpu-fallback") as err:
        runner._gpu_backend(_project(tmp_path), "final", False, lambda s: None)
    assert isinstance(err.value.__cause__, ExperimentalOff)


@pytest.mark.parametrize("quality, fallback", [("draft", False), ("final", True)])
def test_without_the_experimental_feature_a_draft_or_fallback_leaves_the_layers_out(tmp_path, monkeypatch, quality,
                                                                                     fallback):
    monkeypatch.delenv("MANIMVOX_EXPERIMENTAL", raising=False)
    notes = []
    assert runner._gpu_backend(_project(tmp_path), quality, fallback, notes.append) is None
    assert "GPU layers and effects are left out" in notes[0]


def test_gpu_backend_refuses_an_unknown_renderer_name(tmp_path, monkeypatch):
    monkeypatch.setenv("MANIMVOX_EXPERIMENTAL", "gpu")
    with pytest.raises(runner.RenderError, match="post.gpu.renderer"):
        runner._gpu_backend(_project(tmp_path, "opengl-please"), "final", True, lambda s: None)


def _fake_manim(tmp_path, monkeypatch, timeline):
    """runner._render with Manim replaced: it writes a clear clip, and the GPU timeline when `timeline` is given."""
    import subprocess

    pr = _project(tmp_path)
    ep = type("Ep", (), {"stem": "ep01_x", "path": tmp_path / "ep01_x.py", "cls": "Ep01"})()
    built = runner.built_path(pr, ep, "draft")

    def run(cmd, **kw):
        built.parent.mkdir(parents=True, exist_ok=True)
        _clear_clip(built.with_suffix(".mov"))
        if timeline is not None:
            (pr.build_dir / ep.stem).mkdir(parents=True, exist_ok=True)
            (pr.build_dir / ep.stem / "gpu.json").write_text(timeline, encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(runner.subprocess, "run", run)
    return pr, ep, built


@pytest.mark.parametrize("src, calls", [
    ("class Ep01(Episode):\n    def build(self):\n        sky = self.gpu('nebula-bg')\n", True),
    ("class Ep01(Episode):\n    def build(self):\n        self.say('no layers')\n", False),
    ("class Ep01(Episode):\n    def build(self):\n        # sky = self.gpu('nebula-bg')\n        pass\n", False),
    ('class Ep01(Episode):\n    """Uses self.gpu(...) later."""\n', False),
    ("x = torch.gpu(0)\n", False),
    ("def build(self:\n", False),  # Manim reports the syntax error
])
def test_only_an_episode_that_calls_self_gpu_goes_through_the_compositor(tmp_path, src, calls):
    ep = type("Ep", (), {"path": tmp_path / "ep.py"})()
    ep.path.write_text(src)
    assert runner._calls_gpu(ep, tmp_path) is calls


@pytest.mark.parametrize("files, imp", [
    ({"common.py": "class Base(Episode):\n    def build(self):\n        self.gpu('nebula-bg')\n"}, "from common import Base"),
    ({"episodes/base.py": "class Base:\n    def sky(self):\n        return self.gpu('nebula-bg')\n"}, "from base import Base"),
    ({"lib/__init__.py": "", "lib/look.py": "def f(self):\n    self.gpu('nebula-bg')\n"}, "from lib import look"),
    ({"episodes/shared.py": "def f(self):\n    self.gpu('nebula-bg')\n"}, "from .shared import f"),
])
def test_a_layer_from_a_project_module_the_episode_imports_counts(tmp_path, files, imp):
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    ep = type("Ep", (), {"path": tmp_path / "episodes" / "ep01.py"})()
    ep.path.parent.mkdir(exist_ok=True)
    ep.path.write_text(f"from manimvox.kit import *\n{imp}\n\n\nclass Ep01(Base):\n    pass\n")
    assert runner._calls_gpu(ep, tmp_path)
    ep.path.write_text("from manimvox.kit import *\nimport os\n")
    assert not runner._calls_gpu(ep, tmp_path)


def test_imports_that_climb_out_or_dotted_folders_do_not_break_the_scan(tmp_path):
    proj = tmp_path / "my.proj"
    (proj / "episodes").mkdir(parents=True)
    (proj / "lib.py").write_text("def f(self):\n    self.gpu('nebula-bg')\n")
    ep = type("Ep", (), {"path": proj / "episodes" / "ep01.py"})()
    ep.path.write_text("from " + "." * 40 + " import helpers\nfrom lib import f\n")
    assert runner._calls_gpu(ep, proj)  # no traceback from the climb, and lib.py is found under my.proj


def test_a_plain_episode_needs_no_renderer(tmp_path, monkeypatch):
    from manimvox.gpu import probe

    monkeypatch.setattr(probe, "select", lambda spec: pytest.fail("probed a renderer"))
    seen = {}

    def run(cmd, env, **kw):
        seen.update(cmd=cmd, gpu=env.get("MANIMVOX_GPU"))
        return runner.subprocess.CompletedProcess(cmd, 1, "", "stop here")

    monkeypatch.setattr(runner.subprocess, "run", run)
    pr = _project(tmp_path)
    ep = type("Ep", (), {"stem": "ep02_x", "path": tmp_path / "ep02_x.py", "cls": "Ep02"})()
    ep.path.write_text("class Ep02(Episode):\n    def build(self):\n        self.say('no layers')\n")
    with pytest.raises(runner.RenderError, match="manim failed"):
        runner.render_episode(pr, ep, "final", None, note=lambda s: None)
    assert "--transparent" not in seen["cmd"] and seen["gpu"] == "plain"


def test_a_layer_from_a_plain_episode_says_why(monkeypatch):
    from manimvox.kit.gpu import new_layer

    monkeypatch.setenv("MANIMVOX_GPU", "plain")
    with pytest.raises(ValueError, match="calls self.gpu"):
        new_layer(_Scene(), "nebula-bg")


def test_a_render_without_a_gpu_timeline_stops(tmp_path, monkeypatch):
    pr, ep, built = _fake_manim(tmp_path, monkeypatch, None)
    ep.path.write_text("class Ep01(Episode):\n    def build(self):\n        self.gpu('nebula-bg')\n")
    with pytest.raises(runner.RenderError, match="wrote no GPU timeline"):
        runner._render(pr, ep, "draft", None, built, True, None, lambda s: None)
    assert not built.with_suffix(".mov").exists()


def test_a_compose_failure_names_the_episode(tmp_path, monkeypatch):
    pr, ep, built = _fake_manim(tmp_path, monkeypatch, '{"version": 99, "layers": []}')
    with pytest.raises(runner.RenderError, match="gpu compose failed for ep01_x: ValueError"):
        runner._render(pr, ep, "draft", None, built, True, None, lambda s: None)
    assert not built.with_suffix(".mov").exists()


def test_a_failed_manim_run_leaves_no_clear_mov(tmp_path, monkeypatch):
    pr, ep, built = _fake_manim(tmp_path, monkeypatch, None)

    def fail(cmd, **kw):
        built.parent.mkdir(parents=True, exist_ok=True)
        _clear_clip(built.with_suffix(".mov"))  # a partial clip
        return runner.subprocess.CompletedProcess(cmd, 1, "", "scene raised")

    monkeypatch.setattr(runner.subprocess, "run", fail)
    with pytest.raises(runner.RenderError, match="manim failed"):
        runner._render(pr, ep, "draft", None, built, True, None, lambda s: None)
    assert not built.with_suffix(".mov").exists()


def test_a_render_with_no_layers_still_draws_the_ground(tmp_path, monkeypatch):
    pr, ep, built = _fake_manim(tmp_path, monkeypatch, tl.dump([]))
    assert runner._render(pr, ep, "draft", None, built, True, None, lambda s: None) == built
    assert built.exists() and not built.with_suffix(".mov").exists()


def test_compose_progress_is_throttled(monkeypatch, capsys):
    now = [0.0]
    monkeypatch.setattr(runner.time, "monotonic", lambda: now[0])
    progress = runner._every(seconds=10)
    for n in range(1, 31):
        now[0] = n  # a frame a second
        progress(n)
    err = capsys.readouterr().err.splitlines()
    assert err == ["gpu: 10 frames composited", "gpu: 20 frames composited", "gpu: 30 frames composited"]


# ------------------------------------------------------------------ on a real GPU


@pytest.mark.gpu
def test_compose_draws_a_real_block(tmp_path):
    from manimvox.gpu.probe import close_quietly, select

    try:
        _found, be = select("auto")
    except BackendUnavailable as e:
        pytest.skip(f"no GPU renderer: {e}")
    try:
        src = _clear_clip(tmp_path / "clear.mov")
        compose(src, [_layer(t0=0.0)], THEME, tmp_path / "out.mp4", be, [blocks_path()])
    finally:
        close_quietly(be)
    f = _frames(tmp_path / "out.mp4")[0]
    assert f[2, 2].max() > 20  # nebula, not the black background
    assert Fraction(len(_frames(tmp_path / "out.mp4"))) == 3


def test_a_later_set_takes_over_from_where_the_last_one_got_to():
    lay = _layer(events=[tl.Event(1.0, 2.0, "set", {"intensity": 1.0}, "linear"),
                         tl.Event(2.0, 1.0, "set", {"intensity": 0.0}, "linear")])
    # at 2.0 the first set has eased 0.6 -> 0.8; the second takes 0.8 -> 0 over one second
    assert tl.state(lay, 2.5).values["intensity"] == pytest.approx(0.4)
    assert tl.state(lay, 3.5).values["intensity"] == pytest.approx(0.0)
