"""GPU phase 3b: over and post layers, crisp and soft text, the built-in effects (issue #77, section 6.3)."""
import json
import shutil

import numpy as np
import pytest

from manimvox import runner
from manimvox.blocks import blocks_path
from manimvox.gpu import timeline as tl
from manimvox.gpu.backend import BackendUnavailable
from manimvox.gpu.compose import compose, ground_rgb
from manimvox.gpu.passes import ORDER, chain
from manimvox.kit.theme import Theme
from manimvox.post.options import GpuOptions, PostOptions, parse_gpu
from tests.test_gpu_episode import THEME, H, W, _clear_clip, _frames, _layer, _project


def _roots(tmp_path, **placements):
    """A block folder holding a copy of nebula-bg for each name, placed as given: `_roots(p, sky="over")`."""
    root = tmp_path / "blocks"
    for name, where in placements.items():
        shutil.copytree(blocks_path() / "nebula-bg", root / name)
        meta = root / name / "block.json"
        data = json.loads(meta.read_text())
        meta.write_text(json.dumps({**data, "name": name, "layer": where}))
    return [root, blocks_path()]


class _Fake:
    """A layer is opaque blue; a post pass turns its input red where it was dark, and remembers what it was given."""

    def __init__(self):
        self.calls = []

    def render(self, layers, theme, size, time=0.0, dt=1 / 30, manim=None):
        self.calls.append(([lay.layer for lay in layers], manim))
        w, h = size
        if layers[0].layer == "post":
            px = np.frombuffer(manim, np.uint8).reshape(h, w, 4).copy()
            px[..., 0] = 255
            return px.tobytes()
        return bytes((0, 0, 255, 255)) * (w * h)


CORNER, MIDDLE = (2, 2), (18, 32)  # clear in Manim's picture, and under its opaque white square


def test_crisp_keeps_manim_on_top_of_an_over_layer(tmp_path):
    src = _clear_clip(tmp_path / "clear.mov")
    compose(src, [_layer(block="sky", t0=0.0)], THEME, tmp_path / "out.mp4", _Fake(), _roots(tmp_path, sky="over"))
    f = _frames(tmp_path / "out.mp4")[0].astype(int)
    assert f[CORNER][2] > 200 and (f[MIDDLE] > 200).all()  # the layer around, Manim's white square on top


def test_soft_puts_an_over_layer_on_top_of_manim(tmp_path):
    src = _clear_clip(tmp_path / "clear.mov")
    compose(src, [_layer(block="sky", t0=0.0)], THEME, tmp_path / "out.mp4", _Fake(), _roots(tmp_path, sky="over"),
            text="soft")
    f = _frames(tmp_path / "out.mp4")[0].astype(int)
    assert f[MIDDLE][2] > 200 and f[MIDDLE][0] < 40  # blue over the white square


def test_an_under_layer_stays_under_manim_in_soft_too(tmp_path):
    src = _clear_clip(tmp_path / "clear.mov")
    compose(src, [_layer(t0=0.0)], THEME, tmp_path / "out.mp4", _Fake(), [blocks_path()], text="soft")
    assert (_frames(tmp_path / "out.mp4")[0][MIDDLE] > 200).all()


@pytest.mark.parametrize("text, manim_in_input", [("crisp", False), ("soft", True)])
def test_a_post_layer_reads_the_frame_with_manim_only_when_soft(tmp_path, text, manim_in_input):
    src = _clear_clip(tmp_path / "clear.mov")
    be = _Fake()
    compose(src, [_layer(block="fx", t0=0.0)], THEME, tmp_path / "out.mp4", be, _roots(tmp_path, fx="post"), text=text)
    layers, given = be.calls[0]
    assert layers == ["post"]
    seen = np.frombuffer(given, np.uint8).reshape(H, W, 4)
    assert bool((seen[MIDDLE][:3] > 200).all()) == manim_in_input  # the white square, only in soft's input
    f = _frames(tmp_path / "out.mp4")[0].astype(int)
    assert f[CORNER][0] > 200  # the post pass reddened the dark corner
    assert (f[MIDDLE] > 200).all()  # and the white square is white either way (red on white stays white)


def test_a_post_layer_mixes_in_by_its_opacity(tmp_path):
    src = _clear_clip(tmp_path / "clear.mov")
    half = _layer(block="fx", t0=0.0, shown=False, events=[tl.Event(0.0, 0.2, "show", {}, "linear")])
    compose(src, [half], THEME, tmp_path / "out.mp4", _Fake(), _roots(tmp_path, fx="post"))
    reds = [int(f[CORNER][0]) for f in _frames(tmp_path / "out.mp4")]
    assert reds[0] < 30 and 100 < reds[1] < 160 and reds[2] > 230  # 0, half, all


def test_the_effects_run_last_in_one_call_and_never_on_crisp_text(tmp_path):
    src = _clear_clip(tmp_path / "clear.mov")
    be = _Fake()
    compose(src, [], THEME, tmp_path / "out.mp4", be, [blocks_path()], effects={"vignette": 0.2, "bloom": 0.3})
    layers, given = be.calls[0]
    assert layers == ["post"] and len(be.calls) == 3  # every effect in one pass, one call a frame
    assert not (np.frombuffer(given, np.uint8).reshape(H, W, 4)[MIDDLE][:3] > 200).all()  # Manim not in the input
    f = _frames(tmp_path / "out.mp4")[0].astype(int)
    assert f[CORNER][0] > 200 and (f[MIDDLE] > 200).all()


def test_without_a_backend_there_are_no_effects(tmp_path):
    src = _clear_clip(tmp_path / "clear.mov")
    compose(src, [], THEME, tmp_path / "out.mp4", None, [blocks_path()], effects={"grain": 1.0})
    assert _frames(tmp_path / "out.mp4")[0][CORNER].max() < 30


def test_the_effects_are_one_pass_or_none():
    (fx,) = chain({"vignette": 0.5, "bloom": 0.25})
    assert fx.layer == "post" and fx.values == {"bloom": 0.25, "vignette": 0.5, "grain": 0.0}
    assert chain({}) == [] and chain({"grain": 0.0}) == [] and ORDER == ("bloom", "vignette", "grain")


# ------------------------------------------------------------------ options


def test_post_gpu_takes_text_and_effects():
    o = parse_gpu({"enabled": True, "text": "soft", "bloom": 0.3, "vignette": 1})
    assert (o.text, o.bloom, o.grain, o.vignette) == ("soft", 0.3, 0.0, 1.0)
    assert o.effects == {"bloom": 0.3, "vignette": 1.0}
    assert GpuOptions().effects == {} and GpuOptions().text == "crisp"


@pytest.mark.parametrize("raw, words", [
    ({"text": "sharp"}, 'post.gpu.text must be "crisp" or "soft"'),
    ({"bloom": 1.5}, "post.gpu.bloom must be a number from 0 to 1"),
    ({"grain": True}, "post.gpu.grain must be a number"),
    ({"vignette": -0.1}, "post.gpu.vignette must be a number"),
])
def test_post_gpu_refuses_bad_text_and_effects(raw, words):
    with pytest.raises(ValueError, match=words):
        parse_gpu(raw)


# ------------------------------------------------------------------ the runner


def _project_with(tmp_path, **gpu):
    from manimvox.project import Project

    return Project(root=tmp_path, series="x", post=PostOptions(gpu=GpuOptions(True, **gpu)))


def test_effects_take_an_episode_without_layers_through_the_compositor(tmp_path, monkeypatch):
    from manimvox.gpu import probe

    probed = []
    monkeypatch.setenv("MANIMVOX_EXPERIMENTAL", "gpu")
    monkeypatch.setattr(probe, "select", lambda spec: probed.append(spec) or (_ for _ in ()).throw(
        BackendUnavailable("none here")))
    ep = type("Ep", (), {"stem": "ep02_x", "path": tmp_path / "ep02_x.py", "cls": "Ep02"})()
    ep.path.write_text("class Ep02(Episode):\n    def build(self):\n        self.say('no layers')\n")
    with pytest.raises(runner.RenderError, match="layers and effects out"):
        runner.render_episode(_project_with(tmp_path, grain=0.3), ep, "final", None, note=lambda s: None)
    assert probed == ["auto"]


def test_effects_without_a_renderer_give_a_plain_draft(tmp_path, monkeypatch):
    from manimvox.gpu import probe

    monkeypatch.setenv("MANIMVOX_EXPERIMENTAL", "gpu")
    monkeypatch.setattr(probe, "select", lambda spec: (_ for _ in ()).throw(BackendUnavailable("none here")))
    seen = {}

    def run(cmd, env, **kw):
        seen.update(cmd=cmd, gpu=env.get("MANIMVOX_GPU"))
        return runner.subprocess.CompletedProcess(cmd, 1, "", "stop here")

    monkeypatch.setattr(runner.subprocess, "run", run)
    ep = type("Ep", (), {"stem": "ep02_x", "path": tmp_path / "ep02_x.py", "cls": "Ep02"})()
    ep.path.write_text("class Ep02(Episode):\n    def build(self):\n        self.say('no layers')\n")
    notes = []
    with pytest.raises(runner.RenderError, match="manim failed"):
        runner.render_episode(_project_with(tmp_path, vignette=0.3), ep, "draft", None, note=notes.append)
    assert "--transparent" not in seen["cmd"] and seen["gpu"] == "plain"
    assert "layers and effects are left out" in notes[0]


def test_effects_set_while_post_gpu_is_off_are_named(tmp_path, monkeypatch):
    from manimvox.project import Project

    monkeypatch.setattr(runner, "_render", lambda *a, **k: tmp_path / "v.mp4")
    ep = type("Ep", (), {"stem": "ep02_x", "path": tmp_path / "ep02_x.py", "cls": "Ep02"})()
    ep.path.write_text("x = 1\n")
    notes = []
    pr = Project(root=tmp_path, series="x", post=PostOptions(gpu=GpuOptions(False, bloom=0.5, text="soft")))
    runner.render_episode(pr, ep, "draft", None, note=notes.append)
    assert notes == [('warning: post.gpu sets bloom, text but not "enabled": true, so it changes nothing; '
                      'set post.gpu.enabled to true to use it')]


def test_a_refused_gpu_render_keeps_the_last_good_video(tmp_path, monkeypatch):
    from manimvox.gpu import probe

    monkeypatch.setenv("MANIMVOX_EXPERIMENTAL", "gpu")
    monkeypatch.setattr(probe, "select", lambda spec: (_ for _ in ()).throw(BackendUnavailable("none here")))
    pr = _project(tmp_path)
    ep = type("Ep", (), {"stem": "ep01_x", "path": tmp_path / "ep01_x.py", "cls": "Ep01"})()
    ep.path.write_text("class Ep01(Episode):\n    def build(self):\n        self.gpu('nebula-bg')\n")
    old = runner.built_path(pr, ep, "final")
    old.parent.mkdir(parents=True)
    old.write_bytes(b"last good")
    with pytest.raises(runner.RenderError, match="no GPU renderer works here"):
        runner.render_episode(pr, ep, "final", None, note=lambda s: None)
    assert old.read_bytes() == b"last good"


def test_from_dot_import_scans_the_package_init(tmp_path):
    (tmp_path / "episodes").mkdir()
    (tmp_path / "episodes" / "__init__.py").write_text("class Base:\n    def build(self):\n        self.gpu('nebula-bg')\n")
    (tmp_path / "episodes" / "helpers.py").write_text("X = 1\n")
    ep = type("Ep", (), {"path": tmp_path / "episodes" / "ep01.py"})()
    ep.path.write_text("from . import helpers\n")
    assert runner._calls_gpu(ep, tmp_path)


def test_from_dot_import_does_not_scan_a_file_named_after_the_folder(tmp_path):
    (tmp_path / "episodes").mkdir()
    (tmp_path / "episodes.py").write_text("def f(self):\n    self.gpu('nebula-bg')\n")
    (tmp_path / "episodes" / "helpers.py").write_text("X = 1\n")
    ep = type("Ep", (), {"path": tmp_path / "episodes" / "ep01.py"})()
    ep.path.write_text("from . import helpers\n")
    assert not runner._calls_gpu(ep, tmp_path)


def test_one_play_stamped_twice_records_one_event(monkeypatch):
    from manim import Succession

    from manimvox.kit.gpu import new_layer, stamp
    from tests.test_gpu_episode import _Scene

    monkeypatch.setenv("MANIMVOX_GPU", "1")
    h = new_layer(_Scene(), "nebula-bg")
    p = h.pulse(run_time=1.0)
    stamp(p, 1.0, play=0)
    stamp(p, 1.0, play=0)  # the same play again: still one pulse
    stamp(p, 1.0, play=1)  # another play at the same time: a second one
    stamp(Succession(p, p), 5.0, play=2)  # twice in one play, one after the other: both
    for t in (7.0, 8.0, 7.0):  # one play: 7 again after 8 is still the same event
        stamp(p, t, play=3)
    assert [e.t for e in h.layer.events] == [1.0, 1.0, 5.0, 6.0, 7.0, 8.0]


def test_the_ground_matches_the_kits_at_full_size():
    from manimvox.kit.ground import ground_pixels

    theme = Theme.from_dict({"bg": "#102030", "ground": {"kind": "grid", "amount": 1.0}})
    px = ground_pixels("grid", 1.0, theme["bg"], theme["ink"])
    assert (ground_rgb(theme, px.shape[1::-1]) == px).all()


# ------------------------------------------------------------------ on a real GPU


@pytest.mark.gpu
def test_the_effects_compile_run_and_leave_crisp_text_alone(tmp_path):
    from manimvox.gpu.probe import close_quietly, select

    try:
        _found, be = select("auto")
    except BackendUnavailable as e:
        pytest.skip(f"no GPU renderer: {e}")
    theme = Theme.from_dict({"bg": "#404040"})
    try:
        src = _clear_clip(tmp_path / "clear.mov")
        fx = {"bloom": 1.0, "grain": 1.0, "vignette": 1.0}
        compose(src, [], theme, tmp_path / "plain.mp4", be, [blocks_path()])
        compose(src, [], theme, tmp_path / "fx.mp4", be, [blocks_path()], effects=fx)
        compose(src, [], theme, tmp_path / "again.mp4", be, [blocks_path()], effects=fx)
        compose(src, [], theme, tmp_path / "soft.mp4", be, [blocks_path()], effects=fx, text="soft")
    finally:
        close_quietly(be)
    plain, fx, again, soft = (_frames(tmp_path / n)[1].astype(int) for n in ("plain.mp4", "fx.mp4", "again.mp4",
                                                                                "soft.mp4"))
    assert np.abs(fx - plain)[:10].mean() > 2  # the background changed: grain and the vignette's corner
    assert fx[CORNER].mean() < plain[CORNER].mean()  # the vignette darkens the corner
    assert (fx == again).all()  # the same frame on every run
    assert (np.abs(fx[14:22, 28:36] - 255) < 6).all()  # crisp: the white square's inside is untouched
    assert np.abs(soft[14:22, 28:36] - 255).max() > 6  # soft: the grain reaches it


@pytest.mark.parametrize("gpu", ["1", None])
def test_manim_clears_to_black_only_for_the_compositor(gpu):
    # the .mov is read as premultiplied, so a clear pixel must be (0, 0, 0, 0), not the theme's background at alpha 0
    import os
    import subprocess
    import sys

    env = {k: v for k, v in os.environ.items() if not k.startswith("MANIMVOX_")}
    if gpu:
        env["MANIMVOX_GPU"] = gpu
    code = ("import manimvox.kit.episode as e; from manim import ManimColor, config; "
            "print(config.background_color.to_hex(), ManimColor(e.BG).to_hex())")
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True).stdout
    clear, bg = out.split()
    assert clear.upper() == ("#000000" if gpu else bg.upper()) and bg.upper() != "#000000"


def test_a_block_with_an_unknown_layer_is_refused(tmp_path, monkeypatch):
    from manimvox.kit import _context, gpu

    src = _clear_clip(tmp_path / "clear.mov")
    roots = _roots(tmp_path, odd="overlay")
    with pytest.raises(ValueError, match="block 'odd' has layer 'overlay'; it must be one of under, over, post"):
        compose(src, [_layer(block="odd", t0=0.0)], THEME, tmp_path / "out.mp4", _Fake(), roots)
    monkeypatch.setattr(_context, "PROJECT", type("P", (), {"root": tmp_path})())
    with pytest.raises(ValueError, match="block 'odd' has layer 'overlay'"):  # and already when the episode adds it
        gpu._block("odd")


def test_a_post_layer_never_goes_past_its_effect(tmp_path):
    src = _clear_clip(tmp_path / "clear.mov")
    pulsing = _layer(block="fx", t0=0.0, events=[tl.Event(0.0, 1.0, "pulse", {}, "linear")])
    compose(src, [pulsing], Theme.from_dict({"bg": "#808080"}), tmp_path / "out.mp4", _Fake(), _roots(tmp_path, fx="post"))
    for f in _frames(tmp_path / "out.mp4"):
        r, g, b = (int(c) for c in f[CORNER])
        assert r > 240 and abs(g - 128) < 12 and abs(b - 128) < 12  # the effect (red 255) at most, never past it


def test_an_effects_only_scene_that_writes_no_timeline_still_renders(tmp_path, monkeypatch):
    from tests.test_gpu_episode import _fake_manim

    pr, ep, built = _fake_manim(tmp_path, monkeypatch, None)
    ep.path.write_text("from manim import *\n\n\nclass Ep01(Scene):\n    def construct(self):\n        self.wait()\n")
    runner._render(pr, ep, "draft", None, built, True, None, lambda s: None)
    assert built.exists()


def test_a_clear_render_clears_to_black_whatever_the_project_asks(tmp_path):
    # a plain Scene in a project whose manim.cfg sets a background: a pixel nothing draws must still be (0, 0, 0, 0)
    import subprocess

    import av

    (tmp_path / "manim.cfg").write_text("[CLI]\nbackground_color = #FF0000\n")
    (tmp_path / "s.py").write_text("from manim import *\n\n\nclass S(Scene):\n    def construct(self):\n"
                                   "        self.wait(0.1)\n")
    ep = type("Ep", (), {"stem": "s", "path": tmp_path / "s.py", "cls": "S"})()
    subprocess.run(runner.manim_command(ep, "draft", tmp_path / "media", transparent=True), cwd=tmp_path, check=True,
                   capture_output=True)
    mov = tmp_path / "media" / "videos" / "s" / "480p10" / "s.mov"
    with av.open(str(mov)) as c:
        px = next(c.decode(video=0)).to_ndarray(format="rgba")
    assert px[2, 2].tolist() == [0, 0, 0, 0]


@pytest.mark.gpu
def test_bloom_leaves_a_plain_light_frame_alone_and_glows_from_light_above_it(tmp_path):
    from manimvox.gpu.probe import close_quietly, select

    try:
        _found, be = select("auto")
    except BackendUnavailable as e:
        pytest.skip(f"no GPU renderer: {e}")
    try:
        for name, bg in (("light", "#F0F0F0"), ("dark", "#202020")):
            theme = Theme.from_dict({"bg": bg})
            src = _clear_clip(tmp_path / f"{name}.mov")
            compose(src, [], theme, tmp_path / f"{name}.mp4", be, [blocks_path()], effects={"bloom": 1.0},
                    text="soft")
            f = _frames(tmp_path / f"{name}.mp4")[0].astype(int)
            plain = int(bg[1:3], 16)
            assert abs(f[CORNER].mean() - plain) < 6  # the background itself does not glow
            if name == "dark":
                assert f[10, 32].mean() > plain + 10  # but the white square spills light just above it
    finally:
        close_quietly(be)


def test_a_stamp_without_a_play_records_every_time(monkeypatch):
    from manimvox.kit.gpu import new_layer, stamp
    from tests.test_gpu_episode import _Scene

    monkeypatch.setenv("MANIMVOX_GPU", "1")
    h = new_layer(_Scene(), "nebula-bg")
    p = h.pulse()
    stamp(p, 1.0)
    stamp(p, 1.0)  # no play number (not from an Episode): nothing to tell them apart by, so both count
    assert len(h.layer.events) == 2


def test_an_over_block_that_reads_the_frame_is_refused(tmp_path, monkeypatch):
    from manimvox.kit import _context, gpu

    root = _roots(tmp_path, peek="over")[0]
    shader = next((root / "peek").glob("*.wgsl"))
    shader.write_text(shader.read_text() + "\nfn peek() -> vec4<f32> { return textureLoad(manim_tex, vec2<i32>(0), 0); }\n")
    monkeypatch.setattr(_context, "PROJECT", type("P", (), {"root": tmp_path})())
    with pytest.raises(ValueError, match="block 'peek' reads manim_tex, which only a post layer has"):
        gpu._block("peek")


@pytest.mark.parametrize("theme, gpu_call, words", [
    ({"bg": "#101010"}, False, "bloom has nothing to glow from"),
    ({"bg": "#F5F5F5"}, True, "this theme's background is light"),
])
def test_idle_bloom_is_named_before_manim_starts(tmp_path, monkeypatch, theme, gpu_call, words):
    from manimvox.gpu import probe
    from manimvox.project import Project

    monkeypatch.setenv("MANIMVOX_EXPERIMENTAL", "gpu")
    found = type("Found", (), {"id": "x", "adapter": "y"})()
    monkeypatch.setattr(probe, "select", lambda spec: (found, _Fake()))
    monkeypatch.setattr(probe, "close_quietly", lambda be: None)
    seen = []
    monkeypatch.setattr(runner, "_render", lambda *a, **k: seen.append(list(notes)) or tmp_path / "v.mp4")
    ep = type("Ep", (), {"stem": "ep02_x", "path": tmp_path / "ep02_x.py", "cls": "Ep02"})()
    ep.path.write_text("class E:\n    def build(self):\n        self.gpu('nebula-bg')\n" if gpu_call else "x = 1\n")
    notes = []
    pr = Project(root=tmp_path, series="x", theme=theme, post=PostOptions(gpu=GpuOptions(True, bloom=0.5)))
    runner.render_episode(pr, ep, "draft", None, note=notes.append)
    assert any(words in n for n in seen[0])  # already noted when the render began


def test_a_comment_naming_manim_tex_is_not_a_read(tmp_path, monkeypatch):
    from manimvox.kit import _context, gpu

    root = _roots(tmp_path, calm="under")[0]
    shader = next((root / "calm").glob("*.wgsl"))
    shader.write_text(shader.read_text() + "\n// this layer never reads manim_tex\n/* nor manim_tex here */\n")
    monkeypatch.setattr(_context, "PROJECT", type("P", (), {"root": tmp_path})())
    gpu._block("calm")
