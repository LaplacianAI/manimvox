"""GPU spike: pass preparation, backend selection and clear errors need no adapter; render tests are marked `gpu`."""
import struct

import pytest

from manimvox.gpu import spike
from manimvox.gpu.backend import BackendUnavailable, GpuLayer, prepare
from manimvox.gpu.chromium_backend import ChromiumBackend
from manimvox.gpu.theme import ThemeUniform
from manimvox.gpu.wgpu_backend import WgpuBackend
from manimvox.kit.theme import Theme

SMALL = (8, 4)
SHADE = "fn shade(uv: vec2<f32>) -> vec4<f32> {\n  return vec4<f32>(uv.x, uv.y, 0.25, 1.0);\n}\n"


def _theme():
    return ThemeUniform.from_theme(Theme.from_dict({}))


def _manim(size=SMALL, rgba=(255, 0, 0, 255)):
    return bytes(rgba) * (size[0] * size[1])


def test_prepare_one_pass_per_layer_without_input_when_no_manim():
    passes = prepare([GpuLayer(SHADE)], _theme(), SMALL, 0.0, 1 / 30, None)
    assert len(passes) == 1 and not passes[0].with_input
    assert "manim_tex" not in passes[0].wgsl
    assert len(passes[0].frame) == 48 and len(passes[0].theme) == 288 and len(passes[0].params) == 16


def test_prepare_later_passes_read_the_previous_one():
    passes = prepare([GpuLayer(SHADE), GpuLayer(SHADE, "over")], _theme(), SMALL, 0.0, 1 / 30, None)
    assert [p.with_input for p in passes] == [False, True]
    assert "manim_tex" in passes[1].wgsl


def test_prepare_with_manim_frame_gives_every_pass_an_input():
    passes = prepare([GpuLayer(SHADE, "over"), GpuLayer(SHADE, "post")], _theme(), SMALL, 0.0, 1 / 30, _manim())
    assert all(p.with_input for p in passes)


def test_prepare_packs_time_dt_size_and_seed():
    p = prepare([GpuLayer(SHADE, seed=7)], _theme(), (16, 9), 2.5, 0.125, None)[0]
    time, dt, w, h = struct.unpack_from("<4f", p.frame)
    assert (time, dt, w, h) == (2.5, 0.125, 16.0, 9.0)
    assert struct.unpack_from("<I", p.frame, 32)[0] == 7


def test_prepare_is_deterministic():
    a = prepare([GpuLayer(SHADE, seed=3)], _theme(), SMALL, 1.0, 0.1, None)
    b = prepare([GpuLayer(SHADE, seed=3)], _theme(), SMALL, 1.0, 0.1, None)
    assert a == b


def test_prepare_packs_uniform_values_and_defaults():
    uniforms = ({"name": "amount", "type": "f32", "default": 0.5},)
    p = prepare([GpuLayer(SHADE, uniforms=uniforms, values={"amount": 2.0})], _theme(), SMALL, 0.0, 0.1, None)[0]
    assert struct.unpack_from("<f", p.params)[0] == 2.0
    d = prepare([GpuLayer(SHADE, uniforms=uniforms)], _theme(), SMALL, 0.0, 0.1, None)[0]
    assert struct.unpack_from("<f", d.params)[0] == 0.5


def test_prepare_refuses_no_layers():
    with pytest.raises(ValueError, match="no layers"):
        prepare([], _theme(), SMALL, 0.0, 0.1, None)


def test_prepare_refuses_a_wrong_sized_manim_frame():
    with pytest.raises(ValueError, match=r"expected 128 for 8x4"):
        prepare([GpuLayer(SHADE)], _theme(), SMALL, 0.0, 0.1, b"\0" * 10)


def test_prepare_refuses_post_without_a_frame():
    with pytest.raises(ValueError, match="post layer reads the Manim frame"):
        prepare([GpuLayer(SHADE, "post")], _theme(), SMALL, 0.0, 0.1, None)


def test_prepare_refuses_a_shader_without_shade():
    with pytest.raises(ValueError, match="fn shade"):
        prepare([GpuLayer("fn other() {}")], _theme(), SMALL, 0.0, 0.1, None)


def test_prepare_refuses_a_bad_uniform_value():
    uniforms = ({"name": "amount", "type": "f32", "default": 0.5},)
    with pytest.raises(ValueError, match="unknown uniform"):
        prepare([GpuLayer(SHADE, uniforms=uniforms, values={"amout": 1})], _theme(), SMALL, 0.0, 0.1, None)


@pytest.mark.parametrize("cls", [WgpuBackend, ChromiumBackend])
def test_render_before_open_says_so(cls):
    with pytest.raises(BackendUnavailable, match="open"):
        cls().render([GpuLayer(SHADE)], _theme(), SMALL)


@pytest.mark.parametrize("cls", [WgpuBackend, ChromiumBackend])
def test_close_is_safe_without_open_and_twice(cls):
    b = cls()
    b.close()
    b.close()


def test_missing_packages_are_a_clear_unavailable(monkeypatch):
    import builtins

    real = builtins.__import__

    def deny(name, *a, **k):
        if name.split(".")[0] in ("wgpu", "playwright"):
            raise ImportError(name)
        return real(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", deny)
    with pytest.raises(BackendUnavailable, match=r"manimvox\[gpu\]"):
        WgpuBackend().open()
    with pytest.raises(BackendUnavailable, match=r"manimvox\[gpu\]"):
        ChromiumBackend().open()


def test_backend_selection():
    assert [b.name for b in spike.make_backends()] == ["wgpu", "chromium"]
    assert [b.name for b in spike.make_backends(["chromium"])] == ["chromium"]
    with pytest.raises(ValueError, match="unknown backend.*nope"):
        spike.make_backends(["nope"])


def test_measure_reports_an_unavailable_backend_and_closes_it():
    class Dead:
        name = "dead"
        closed = 0

        def open(self):
            raise BackendUnavailable("no adapter here")

        def close(self):
            self.closed += 1

    d = Dead()
    r = spike.measure(d)
    assert r["unavailable"] == "no adapter here" and d.closed == 1


def test_importing_the_gpu_package_needs_neither_wgpu_nor_playwright():
    import subprocess
    import sys

    code = ("import sys, manimvox.gpu.spike, manimvox.gpu.wgpu_backend, manimvox.gpu.chromium_backend;"
            "assert 'wgpu' not in sys.modules and 'playwright' not in sys.modules")
    subprocess.run([sys.executable, "-c", code], check=True)


# --- needs a WebGPU adapter: marked gpu, skips visibly when there is none ---

@pytest.fixture(scope="module")
def wgpu_backend():
    b = WgpuBackend()
    try:
        b.open()
    except BackendUnavailable as e:
        pytest.skip(f"no WebGPU adapter for wgpu: {e}")
    yield b
    b.close()


@pytest.mark.gpu
def test_wgpu_renders_the_gradient_to_the_right_size(wgpu_backend):
    out = wgpu_backend.render([GpuLayer(SHADE)], _theme(), (64, 32))
    assert len(out) == 64 * 32 * 4
    px = out[: 4]
    assert px[3] == 255 and px[0] < 40  # top left: uv.x about 0


@pytest.mark.gpu
def test_wgpu_two_renders_are_byte_identical(wgpu_backend):
    a = wgpu_backend.render([GpuLayer(SHADE, seed=1)], _theme(), (64, 32), time=1.0)
    b = wgpu_backend.render([GpuLayer(SHADE, seed=1)], _theme(), (64, 32), time=1.0)
    assert a == b


@pytest.mark.gpu
def test_wgpu_under_layer_keeps_an_opaque_manim_frame_on_top(wgpu_backend):
    out = wgpu_backend.render([GpuLayer(SHADE, "under")], _theme(), SMALL, manim=_manim())
    assert out[:4] == bytes((255, 0, 0, 255))


@pytest.mark.gpu
def test_wgpu_over_layer_covers_an_opaque_manim_frame(wgpu_backend):
    out = wgpu_backend.render([GpuLayer(SHADE, "over")], _theme(), SMALL, manim=_manim())
    assert out[:4] != bytes((255, 0, 0, 255)) and out[3] == 255


@pytest.mark.gpu
def test_wgpu_transparent_manim_frame_shows_the_layer(wgpu_backend):
    out = wgpu_backend.render([GpuLayer(SHADE, "under")], _theme(), SMALL, manim=_manim(rgba=(0, 0, 0, 0)))
    assert out[3] == 255 and out[:3] != bytes((0, 0, 0))


@pytest.mark.gpu
def test_wgpu_bad_wgsl_raises_not_hangs(wgpu_backend):
    with pytest.raises(Exception, match="(?i)shader|wgsl|error"):
        wgpu_backend.render([GpuLayer("fn shade(uv: vec2<f32>) -> vec4<f32> { return nope; }")], _theme(), SMALL)


# --- the registry GPU block ---

def test_block_layer_reads_the_registry_block():
    layer = spike.block_layer("nebula-bg")
    assert layer.layer == "under" and "fn shade" in layer.shader
    assert [u["name"] for u in layer.uniforms] == ["intensity", "hue", "drift"]
    prepare([layer], _theme(), SMALL, 0.0, 1 / 30, None)  # header + body assemble, uniform defaults pack


def test_block_layer_refuses_a_manim_block_and_an_unknown_one():
    with pytest.raises(ValueError, match="not a GPU block"):
        spike.block_layer("venn")
    with pytest.raises(ValueError, match="no block named"):
        spike.block_layer("nope")


def test_spike_block_needs_out(capsys):
    with pytest.raises(SystemExit):
        spike.main(["--block", "nebula-bg"])
    assert "--block and --out go together" in capsys.readouterr().err


@pytest.mark.gpu
def test_wgpu_renders_nebula_bg(wgpu_backend):
    layer = spike.block_layer("nebula-bg")
    size = (128, 72)
    theme = _theme()
    a = wgpu_backend.render([layer], theme, size, time=2.0)
    assert len(a) == size[0] * size[1] * 4
    assert a[3::4] == b"\xff" * (size[0] * size[1])  # an under layer with no Manim frame is opaque
    assert len(set(a[0::4])) > 20  # clouds, not a flat fill
    assert a == wgpu_backend.render([layer], theme, size, time=2.0)  # byte-identical on the same backend
    assert a != wgpu_backend.render([layer], theme, size, time=3.0)  # it moves


@pytest.mark.gpu
def test_spike_block_writes_a_png(tmp_path):
    PIL = pytest.importorskip("PIL.Image")
    out = tmp_path / "n.png"
    try:
        spike.render_block("nebula-bg", out, size=(64, 36))
    except BackendUnavailable as e:
        pytest.skip(f"no WebGPU adapter for wgpu: {e}")
    with PIL.open(out) as im:
        assert im.size == (64, 36)


# --- spike CLI arguments, backend fallback and the Chromium sandbox: no adapter needed ---

@pytest.mark.parametrize("frames", ["0", "-2"])
def test_spike_refuses_fewer_than_one_frame(frames, capsys):
    with pytest.raises(SystemExit):
        spike.main(["--frames", frames])
    assert "must be at least 1" in capsys.readouterr().err


@pytest.mark.parametrize("size", ["854", "axb", "0x480"])
def test_spike_refuses_a_bad_size(size, capsys):
    with pytest.raises(SystemExit):
        spike.main(["--block", "nebula-bg", "--out", "x.png", "--size", size])
    assert "--size" in capsys.readouterr().err


class _Fake:
    """A backend that opens or not, and remembers that it was closed."""

    def __init__(self, name, fails=None):
        self.name, self.fails, self.closed = name, fails, False

    def open(self):
        if self.fails:
            raise BackendUnavailable(self.fails)
        return f"{self.name} adapter"

    def render(self, layers, theme, size, time=0.0):
        return bytes(size[0] * size[1] * 4)

    def close(self):
        self.closed = True


@pytest.fixture
def renderers(monkeypatch):
    """The probe's finders replaced: a wgpu adapter that fails or not, and a Chromium that works or not."""
    from manimvox.gpu import probe as gp

    made = []

    def finder(backend, fails):
        def find():
            r = gp.Renderer(f"{backend}:x" if backend == "wgpu" else backend, backend, "", "", "cpu", False, False)
            be = _Fake(backend, fails)
            made.append(be)
            return [gp._Candidate(r, lambda: be)], []
        return find

    def set_(wgpu=None, chromium=None):
        monkeypatch.setitem(gp.FINDERS, "wgpu", finder("wgpu", wgpu))
        monkeypatch.setitem(gp.FINDERS, "chromium", finder("chromium", chromium))
    set_.made = made
    return set_


def test_spike_block_falls_back_to_the_next_renderer(monkeypatch, tmp_path, capsys, renderers):
    monkeypatch.setenv("MANIMVOX_EXPERIMENTAL", "gpu")
    renderers(wgpu="wgpu found no adapter")
    out = tmp_path / "x.png"
    assert spike.main(["--block", "nebula-bg", "--out", str(out), "--size", "32x18"]) == 0
    assert all(b.closed for b in renderers.made)
    assert f"wrote {out} (drawn on chromium adapter via chromium)" in capsys.readouterr().out
    from PIL import Image

    with Image.open(out) as im:
        assert im.size == (32, 18)


def test_spike_block_uses_the_renderer_asked_for(monkeypatch, tmp_path, capsys, renderers):
    monkeypatch.setenv("MANIMVOX_EXPERIMENTAL", "gpu")
    renderers()
    out = tmp_path / "x.png"
    assert spike.main(["--block", "nebula-bg", "--out", str(out), "--size", "8x8", "--renderer", "chromium"]) == 0
    assert "via chromium" in capsys.readouterr().out
    assert spike.main(["--block", "nebula-bg", "--out", str(out), "--renderer", "opengl"]) == 1
    assert "unknown renderer 'opengl'" in capsys.readouterr().err


def test_spike_block_reports_every_renderer_when_none_opens(monkeypatch, capsys, renderers):
    monkeypatch.setenv("MANIMVOX_EXPERIMENTAL", "gpu")
    renderers(wgpu="wgpu is missing", chromium="chromium is missing")
    assert spike.main(["--block", "nebula-bg", "--out", "x.png"]) == 1
    err = capsys.readouterr().err
    assert "wgpu:x: wgpu is missing" in err and "chromium: chromium is missing" in err


def test_block_layer_refuses_a_shader_outside_the_block(tmp_path):
    import json
    import shutil

    from manimvox.blocks import blocks_path

    for shader in ("../venn/block.py", "sub/block.wgsl", 3, "missing.wgsl"):
        d = tmp_path / "reg" / "nebula-bg"
        shutil.rmtree(tmp_path / "reg", ignore_errors=True)
        shutil.copytree(blocks_path() / "nebula-bg", d)
        data = json.loads((d / "block.json").read_text(encoding="utf-8"))
        (d / "block.json").write_text(json.dumps({**data, "shader": shader}), encoding="utf-8")
        with pytest.raises(ValueError, match="not a file in the block folder"):
            spike.block_layer("nebula-bg", tmp_path / "reg")


def test_spike_refuses_while_the_gpu_feature_is_off(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("MANIMVOX_EXPERIMENTAL", raising=False)
    monkeypatch.chdir(tmp_path)  # outside any project
    monkeypatch.setattr(spike, "make_backends", lambda names=None: pytest.fail("no backend may open"))
    monkeypatch.setattr(spike, "render_block", lambda *a, **k: pytest.fail("no block may render"))  # the --block path
    assert spike.main(["--block", "nebula-bg", "--out", "x.png"]) == 1
    assert "set MANIMVOX_EXPERIMENTAL=gpu" in capsys.readouterr().err
    assert spike.main([]) == 1


def test_spike_refuses_a_renderer_without_block(capsys):
    """--renderer chooses where --block draws; measuring would ignore it, so it is refused and --backend named."""
    with pytest.raises(SystemExit):
        spike.main(["--renderer", "wgpu:vulkan"])
    assert "--backend" in capsys.readouterr().err


def test_spike_takes_one_backend_with_block_as_the_renderer(monkeypatch, tmp_path, capsys, renderers):
    """--backend chromium --block worked before --renderer existed; it still does, and means --renderer chromium."""
    monkeypatch.setenv("MANIMVOX_EXPERIMENTAL", "gpu")
    renderers()
    out = tmp_path / "x.png"
    assert spike.main(["--block", "nebula-bg", "--out", str(out), "--size", "8x8", "--backend", "chromium"]) == 0
    assert "via chromium" in capsys.readouterr().out
    for given in ("wgpu", "auto"):  # an explicit --renderer auto counts as given, like any other
        with pytest.raises(SystemExit):
            spike.main(["--block", "nebula-bg", "--out", str(out), "--backend", "chromium", "--renderer", given])
        assert "not both" in capsys.readouterr().err


def test_spike_tries_repeated_backends_with_block_in_order(monkeypatch, tmp_path, capsys, renderers):
    """--backend wgpu --backend chromium --block: wgpu first, then chromium, as before --renderer existed."""
    monkeypatch.setenv("MANIMVOX_EXPERIMENTAL", "gpu")
    renderers(wgpu="no adapter")
    out = tmp_path / "x.png"
    args = ["--block", "nebula-bg", "--out", str(out), "--size", "8x8", "--backend", "wgpu", "--backend", "chromium"]
    assert spike.main(args) == 0
    got = capsys.readouterr()
    assert "via chromium" in got.out and "warning: tried first:" in got.err and "no adapter" in got.err


def test_chromium_sandbox_is_on_unless_root_or_opted_out(monkeypatch):
    from manimvox.gpu import chromium_backend as cb

    monkeypatch.delenv("MANIMVOX_CHROMIUM_NO_SANDBOX", raising=False)
    monkeypatch.setattr(cb.os, "geteuid", lambda: 1000, raising=False)
    assert cb.sandboxed()
    assert "--no-sandbox" not in cb.ARGS
    monkeypatch.setenv("MANIMVOX_CHROMIUM_NO_SANDBOX", "1")
    assert not cb.sandboxed()
    monkeypatch.delenv("MANIMVOX_CHROMIUM_NO_SANDBOX")
    monkeypatch.setattr(cb.os, "geteuid", lambda: 0, raising=False)
    assert not cb.sandboxed()


# --- a failed render leaves the backend usable: needs an adapter ---

BAD = "fn shade(uv: vec2<f32>) -> vec4<f32> { return nope; }"


@pytest.fixture(scope="module")
def chromium_backend():
    b = ChromiumBackend()
    try:
        b.open()
    except BackendUnavailable as e:
        pytest.skip(f"no WebGPU in Chromium: {e}")
    yield b
    b.close()


@pytest.mark.gpu
@pytest.mark.parametrize("which", ["wgpu_backend", "chromium_backend"])
def test_a_failed_pipeline_is_not_cached(which, request):
    backend = request.getfixturevalue(which)
    for _ in range(2):  # a second try fails the same way rather than reusing a broken pipeline
        with pytest.raises(Exception, match="(?i)shader|wgsl|error"):
            backend.render([GpuLayer(BAD)], _theme(), SMALL)
    good = backend.render([GpuLayer(SHADE)], _theme(), SMALL)
    assert len(good) == SMALL[0] * SMALL[1] * 4 and good[3] == 255


@pytest.mark.gpu
def test_wgpu_close_destroys_the_device_and_render_then_says_open():
    b = WgpuBackend()
    try:
        b.open()
    except BackendUnavailable as e:
        pytest.skip(f"no WebGPU adapter for wgpu: {e}")
    b.render([GpuLayer(SHADE)], _theme(), SMALL)
    b.close()
    with pytest.raises(BackendUnavailable, match="open"):
        b.render([GpuLayer(SHADE)], _theme(), SMALL)


def test_spike_keeps_earlier_backend_errors_when_a_later_one_raises(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("MANIMVOX_EXPERIMENTAL", "gpu")
    calls = []

    def draw(name, out, size, time, renderer):
        calls.append(renderer)
        if renderer == "wgpu":
            raise BackendUnavailable("wgpu: shader refused")
        raise ValueError("bad frame")

    monkeypatch.setattr(spike, "render_block", draw)
    args = ["--block", "nebula-bg", "--out", str(tmp_path / "x.png"), "--backend", "wgpu", "--backend", "chromium"]
    assert spike.main(args) == 1 and calls == ["wgpu", "chromium"]
    err = capsys.readouterr().err
    assert "warning: tried first: --backend wgpu: wgpu: shader refused" in err and "error: bad frame" in err


def test_spike_stops_at_a_backend_that_reached_the_block_and_failed(monkeypatch, tmp_path, capsys):
    """--backend wgpu --backend chromium: when wgpu reached the block and could not draw it, chromium is not
    tried, so the output never silently comes from the second backend."""
    monkeypatch.setenv("MANIMVOX_EXPERIMENTAL", "gpu")
    calls = []

    def draw(name, out, size, time, renderer):
        calls.append(renderer)
        raise spike.BlockRejected("nebula-bg: every renderer that works here refused the block's shader")

    monkeypatch.setattr(spike, "render_block", draw)
    args = ["--block", "nebula-bg", "--out", str(tmp_path / "x.png"), "--backend", "wgpu", "--backend", "chromium"]
    assert spike.main(args) == 1 and calls == ["wgpu"]
    assert "error: --backend wgpu: nebula-bg: every renderer" in capsys.readouterr().err


def test_spike_prints_the_fallbacks_of_a_block_it_drew(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("MANIMVOX_EXPERIMENTAL", "gpu")
    monkeypatch.setattr(spike, "render_block", lambda *a, **k: spike.Drawn(
        "SwiftShader", "chromium", ("wgpu:metal failed: wgpu rejected the shader: bad",)))
    assert spike.main(["--block", "nebula-bg", "--out", str(tmp_path / "x.png")]) == 0
    assert "warning: wgpu:metal failed: wgpu rejected the shader" in capsys.readouterr().err


def test_spike_goes_on_to_the_next_backend_when_one_broke_on_the_block(monkeypatch, tmp_path, capsys):
    """A lost device or crashed browser (BlockFailed) is not the shader's fault: the next --backend is tried."""
    monkeypatch.setenv("MANIMVOX_EXPERIMENTAL", "gpu")
    calls = []

    def draw(name, out, size, time, renderer):
        calls.append(renderer)
        if renderer == "wgpu":
            raise spike.BlockFailed("nebula-bg: failed on every renderer that reached it: wgpu:metal: device lost")
        return spike.Drawn("SwiftShader", "chromium")

    monkeypatch.setattr(spike, "render_block", draw)
    args = ["--block", "nebula-bg", "--out", str(tmp_path / "x.png"), "--backend", "wgpu", "--backend", "chromium"]
    assert spike.main(args) == 0 and calls == ["wgpu", "chromium"]
    assert "warning: tried first: --backend wgpu: nebula-bg: failed" in capsys.readouterr().err
