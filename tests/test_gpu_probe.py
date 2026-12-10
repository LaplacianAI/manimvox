"""GPU renderer probe and selection: ordering, names and failures need no adapter; the real probe is marked `gpu`."""
import json
from typing import ClassVar

import pytest

from manimvox.gpu import probe as gp
from manimvox.gpu.backend import BackendUnavailable, FrameRejected


class Fake:
    """A backend that opens and draws, or fails with `fails`; it records what happened to it."""

    log: ClassVar[list] = []

    def __init__(self, label, fails=None, adapter=None):
        self.label, self.fails, self.adapter = label, fails, adapter or f"{label} device"
        self.closed = False

    def open(self):
        Fake.log.append(("open", self.label))
        if self.fails:
            raise BackendUnavailable(self.fails)
        return self.adapter

    def render(self, layers, theme, size, time=0.0):
        return bytes(size[0] * size[1] * 4)

    def close(self):
        self.closed = True
        Fake.log.append(("close", self.label))


def wgpu_adapter(api, device, name, fails=None):
    hardware = device in ("discrete", "integrated")
    r = gp.Renderer(f"wgpu:{gp.APIS.get(api, api.lower())}", "wgpu", api, name, device, hardware, False)
    return gp._Candidate(r, lambda: Fake(name, fails, name))


@pytest.fixture
def machine(monkeypatch):
    """Replace both finders: set["wgpu"] and set["chromium"] to (candidates, missing)."""
    Fake.log = []
    found = {"wgpu": ([], [gp._missing("wgpu", "wgpu is not installed")]),
             "chromium": ([], [gp._missing("chromium", "playwright is not installed")])}
    monkeypatch.setitem(gp.FINDERS, "wgpu", lambda: found["wgpu"])
    monkeypatch.setitem(gp.FINDERS, "chromium", lambda: found["chromium"])
    return found


def chromium(fails=None):
    r = gp.Renderer("chromium", "chromium", "WebGPU", "", "cpu", False, False)
    return gp._Candidate(r, lambda: Fake("chromium", fails, "SwiftShader"))


def test_auto_prefers_a_gpu_then_a_cpu_driver_then_chromium(machine):
    machine["wgpu"] = (gp._number([wgpu_adapter("Vulkan", "cpu", "llvmpipe"),
                                   wgpu_adapter("OpenGL", "integrated", "Intel"),
                                   wgpu_adapter("Vulkan", "discrete", "RTX")]), [])
    machine["chromium"] = ([chromium()], [])
    found = gp.probe(everything=True)  # Chromium too, though wgpu works
    assert [r.adapter for r in found] == ["RTX", "Intel", "llvmpipe", "SwiftShader"]
    assert [r.id for r in found] == ["wgpu:vulkan#rtx", "wgpu:gl#intel", "wgpu:vulkan#llvmpipe", "chromium"]  # one id each
    assert all(r.usable and r.test_ms is not None for r in found)
    assert gp.choose(found).adapter == "RTX"
    assert gp.choose(found, "wgpu:gl").adapter == "Intel"
    assert gp.choose(found, "wgpu:vulkan").adapter == "RTX"  # the shortcut: the best of that API  # the best of that API keeps the plain id
    assert gp.choose(found, "wgpu:vulkan#llvmpipe").adapter == "llvmpipe"  # exactly that adapter
    assert gp.choose(found, " Chromium ").adapter == "SwiftShader"
    opened = [x for e, x in Fake.log if e == "open"]
    assert "chromium" in opened and sorted(opened) == sorted(x for e, x in Fake.log if e == "close")  # all closed


def test_an_adapter_that_fails_is_listed_with_its_reason_and_skipped(machine):
    machine["wgpu"] = ([wgpu_adapter("Vulkan", "discrete", "RTX", fails="driver too old"),
                        wgpu_adapter("Vulkan", "cpu", "llvmpipe")], [])
    found = gp.probe(("wgpu",))
    assert [(r.adapter, r.usable) for r in found] == [("llvmpipe", True), ("RTX", False)]  # usable first
    assert found[1].reason == "driver too old"
    assert gp.choose(found).adapter == "llvmpipe"
    with pytest.raises(BackendUnavailable, match="no usable renderer for chromium"):
        gp.choose(found, "chromium")


def test_select_keeps_the_chosen_renderer_open_and_starts_chromium_only_when_wgpu_fails(machine):
    machine["wgpu"] = ([wgpu_adapter("Metal", "integrated", "M1")], [])
    machine["chromium"] = ([chromium()], [])
    r, be = gp.select()
    assert r.id == "wgpu:metal" and r.adapter == "M1" and not be.closed
    assert ("open", "chromium") not in Fake.log  # no browser started while a GPU works
    be.close()

    Fake.log = []
    machine["wgpu"] = ([wgpu_adapter("Metal", "integrated", "M1", fails="lost device")], [])
    r, be = gp.select("auto")
    assert r.id == "chromium" and ("close", "M1") in Fake.log
    be.close()


def test_select_names_every_failure_and_points_at_gpu_status(machine):
    machine["wgpu"] = ([wgpu_adapter("Vulkan", "discrete", "RTX", fails="no device")], [])
    with pytest.raises(BackendUnavailable) as e:
        gp.select()
    text = str(e.value)
    assert "wgpu:vulkan: no device" in text and "chromium: playwright is not installed" in text
    assert "manimvox gpu status" in text
    with pytest.raises(BackendUnavailable, match="no usable renderer for wgpu:d3d12"):
        gp.select("wgpu:d3d12")


@pytest.mark.parametrize("spec", ["opengl", "wgpu:", "cuda", "wgpu-vulkan"])
def test_an_unknown_renderer_name_is_refused(machine, spec):
    with pytest.raises(ValueError, match="unknown renderer"):
        gp.select(spec)


def test_nothing_installed_is_reported_not_raised(machine):
    found = gp.probe()
    assert [(r.id, r.usable, r.reason) for r in found] == [("wgpu", False, "wgpu is not installed"),
                                                         ("chromium", False, "playwright is not installed")]


def test_the_tool_and_command_need_the_gpu_feature(machine, monkeypatch, tmp_path, capsys):
    from manimvox import tools
    from manimvox.cli import main

    monkeypatch.delenv("MANIMVOX_EXPERIMENTAL", raising=False)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(tools.ToolError, match="set MANIMVOX_EXPERIMENTAL=gpu"):
        tools.gpu_status()
    assert main(["gpu", "status"]) == 1 and "experimental and off" in capsys.readouterr().err


def test_the_command_lists_renderers_and_what_auto_picks(machine, monkeypatch, tmp_path, capsys):
    from manimvox.cli import main

    monkeypatch.setenv("MANIMVOX_EXPERIMENTAL", "gpu")
    monkeypatch.chdir(tmp_path)
    machine["wgpu"] = ([wgpu_adapter("Vulkan", "cpu", "llvmpipe")], [])
    assert main(["gpu", "status"]) == 0
    out = capsys.readouterr().out
    assert "wgpu:vulkan" in out and "llvmpipe [CPU]" in out and "auto picks: wgpu:vulkan" in out
    assert "chromium" in out and "playwright is not installed" in out
    assert main(["gpu", "status", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] and report["auto"] == "wgpu:vulkan" and report["renderers"][0]["device"] == "cpu"


def test_no_renderer_is_exit_1_with_a_hint(machine, monkeypatch, tmp_path, capsys):
    from manimvox import tools
    from manimvox.cli import main

    monkeypatch.setenv("MANIMVOX_EXPERIMENTAL", "gpu")
    monkeypatch.chdir(tmp_path)
    r = tools.gpu_status()
    assert not r.ok and r.auto == "" and "manimvox[gpu]" in r.hint
    assert main(["gpu", "status"]) == 1 and "no renderer works here" in capsys.readouterr().err


@pytest.mark.gpu
def test_the_real_probe_lists_something_and_auto_draws():
    found = gp.probe()
    assert found and all(r.usable or r.reason for r in found)
    if not any(r.usable for r in found):
        pytest.skip("no WebGPU renderer here: " + "; ".join(f"{r.id}: {r.reason}" for r in found))
    r, be = gp.select()
    try:
        assert r.usable and r.id == gp.choose(found).id
    finally:
        be.close()


def test_a_virtual_gpu_is_not_called_hardware(machine, monkeypatch, tmp_path, capsys):
    from manimvox.cli import main

    monkeypatch.setenv("MANIMVOX_EXPERIMENTAL", "gpu")
    monkeypatch.chdir(tmp_path)
    machine["wgpu"] = ([wgpu_adapter("Vulkan", "virtual", "virtio-gpu")], [])
    found = gp.probe(("wgpu",))
    assert found[0].device == "virtual" and not found[0].hardware
    assert main(["gpu", "status"]) == 0 and "virtio-gpu [virtual GPU]" in capsys.readouterr().out


def test_a_block_a_renderer_rejects_renders_on_the_next_one(machine, monkeypatch, tmp_path):
    """The test frame passes on both, but the block's own shader fails on the first: the second draws it."""
    from manimvox.gpu import spike

    class Picky(Fake):
        def render(self, layers, theme, size, time=0.0):
            if layers[0].shader != gp.TEST_SHADER:
                raise FrameRejected("wgpu rejected the frame: shader rejected by this driver")
            return super().render(layers, theme, size, time)

    r = gp.Renderer("wgpu:gl", "wgpu", "OpenGL", "GL", "integrated", True, False)
    machine["wgpu"] = ([gp._Candidate(r, lambda: Picky("GL", None, "GL"))], [])
    machine["chromium"] = ([chromium()], [])
    out = tmp_path / "n.png"
    used = str(spike.render_block("nebula-bg", out, size=(8, 8)))
    assert used.startswith("SwiftShader via chromium; fell back after wgpu:gl failed: wgpu rejected the frame: "
                           "shader rejected by this driver") and out.is_file()  # the fallback is never silent
    assert ("close", "GL") in Fake.log

    machine["chromium"] = ([], [gp._missing("chromium", "playwright is not installed")])
    with pytest.raises(spike.BlockRejected, match=r"nebula-bg: every renderer that works here refused the block's shader, so the "
                                                  r"shader is the likely cause: wgpu:gl: wgpu rejected the frame: "
                                                  r"shader rejected.*\(unusable here: chromium: playwright is not "
                                                  r"installed"):
        spike.render_block("nebula-bg", out, size=(8, 8))


def test_a_backend_that_fails_to_build_or_close_is_reported_not_raised(machine):
    def broken():
        raise ImportError("libvulkan.so.1: cannot open shared object file")

    class BadClose(Fake):
        def close(self):
            raise RuntimeError("browser already gone")

    r = gp.Renderer("wgpu:vulkan", "wgpu", "Vulkan", "RTX", "discrete", True, False)
    machine["wgpu"] = ([gp._Candidate(r, broken)], [])
    cr = gp.Renderer("chromium", "chromium", "WebGPU", "", "cpu", False, False)
    machine["chromium"] = ([gp._Candidate(cr, lambda: BadClose("chromium", "page crashed"))], [])
    found = {x.id: x for x in gp.probe()}
    assert found["wgpu:vulkan"].reason == "ImportError: libvulkan.so.1: cannot open shared object file"
    assert found["chromium"].reason == "page crashed"  # the open error, not the close error
    with pytest.raises(BackendUnavailable, match="page crashed"):
        gp.select()


def test_chromium_starts_only_when_no_wgpu_works_unless_all(machine, monkeypatch, tmp_path, capsys):
    from manimvox.cli import main

    machine["wgpu"] = ([wgpu_adapter("Metal", "integrated", "M1")], [])
    machine["chromium"] = ([chromium()], [])
    found = gp.probe()
    assert ("open", "chromium") not in Fake.log and found[-1].reason == gp.NOT_TRIED
    assert not found[-1].tried and all(r.tried for r in found[:-1])  # skipped, not broken
    assert gp.choose(found).id == "wgpu:metal"
    assert all(r.usable for r in gp.probe(everything=True))
    assert ("open", "chromium") in Fake.log

    monkeypatch.setenv("MANIMVOX_EXPERIMENTAL", "gpu")
    monkeypatch.chdir(tmp_path)
    Fake.log = []
    assert main(["gpu", "status"]) == 0
    assert "not tried" in capsys.readouterr().out and ("open", "chromium") not in Fake.log
    assert main(["gpu", "status", "--all"]) == 0 and ("open", "chromium") in Fake.log


def test_a_close_that_fails_after_a_rejected_block_does_not_stop_the_fallback(machine, tmp_path):
    from manimvox.gpu import spike

    class Rejects(Fake):
        def render(self, layers, theme, size, time=0.0):
            if layers[0].shader != gp.TEST_SHADER:
                raise FrameRejected("wgpu rejected the frame: shader rejected")
            return super().render(layers, theme, size, time)

        def close(self):
            super().close()
            raise RuntimeError("device lost while closing")

    r = gp.Renderer("wgpu:gl", "wgpu", "OpenGL", "GL", "integrated", True, False)
    machine["wgpu"] = ([gp._Candidate(r, lambda: Rejects("GL", None, "GL"))], [])
    machine["chromium"] = ([chromium()], [])
    out = tmp_path / "n.png"
    used = str(spike.render_block("nebula-bg", out, size=(8, 8)))
    assert used.startswith("SwiftShader via chromium; fell back after wgpu:gl") and out.is_file()


@pytest.mark.parametrize("spec", ["wgpu:", "foo"])
def test_an_unknown_name_is_refused_at_the_call(machine, spec):
    with pytest.raises(ValueError, match="unknown renderer"):
        gp.opened(spec)  # not deferred to the first step of the loop


def test_render_block_names_the_adapter_as_the_backend_does(machine, tmp_path):
    """The backend's name carries the device type and API, as `gpu status` shows them; no fallback, no note."""
    from manimvox.gpu import spike

    r = gp.Renderer("wgpu:metal", "wgpu", "Metal", "Apple M1", "integrated", True, False)
    machine["wgpu"] = ([gp._Candidate(r, lambda: Fake("M1", None, "Apple M1 (IntegratedGPU, Metal)"))], [])
    assert str(spike.render_block("nebula-bg", tmp_path / "n.png", size=(8, 8))) == \
        "Apple M1 (IntegratedGPU, Metal) via wgpu:metal"


def test_a_bad_size_or_uniform_raises_before_any_renderer_opens(machine, tmp_path):
    from manimvox.gpu import spike

    machine["wgpu"] = ([wgpu_adapter("Metal", "integrated", "M1")], [])
    machine["chromium"] = ([chromium()], [])
    with pytest.raises(ValueError, match="width and height of at least 1"):
        spike.render_block("nebula-bg", tmp_path / "n.png", size=(0, 0), renderer="wgpu:metal")
    assert Fake.log == []  # no renderer opened, none blamed


def test_choose_keeps_the_reason_a_whole_backend_is_missing(machine):
    found = gp.probe()
    with pytest.raises(BackendUnavailable, match="wgpu: wgpu is not installed"):
        gp.choose(found, "wgpu:vulkan")
    with pytest.raises(BackendUnavailable) as e:
        gp.choose(found, "chromium")
    assert "playwright is not installed" in str(e.value) and "wgpu is not installed" not in str(e.value)


def test_a_named_adapter_never_runs_on_another(machine, tmp_path):
    """wgpu:vulkan#rtx is that device; the shortcut wgpu:vulkan is the best Vulkan adapter only. When it fails,
    neither runs on wgpu:vulkan#intel in its place; wgpu and auto fall back."""
    from manimvox.gpu import spike

    machine["wgpu"] = (gp._number([wgpu_adapter("Vulkan", "discrete", "RTX", fails="device lost"),
                                   wgpu_adapter("Vulkan", "integrated", "Intel")]), [])
    for spec in ("wgpu:vulkan#rtx", "wgpu:vulkan"):
        with pytest.raises(BackendUnavailable, match="wgpu:vulkan#rtx: device lost"):
            gp.select(spec)
    with pytest.raises(BackendUnavailable):
        spike.render_block("nebula-bg", tmp_path / "n.png", size=(8, 8), renderer="wgpu:vulkan")
    assert gp.select("wgpu:vulkan#intel")[0].adapter == "Intel"
    assert gp.select("wgpu")[0].adapter == "Intel"
    found = gp.probe(("wgpu",))
    with pytest.raises(BackendUnavailable):
        gp.choose(found, "wgpu:vulkan")  # its best is RTX, which failed: no fall-back to Intel
    assert gp.choose(found, "wgpu:vulkan#intel").adapter == "Intel"


def test_chromium_is_offered_whenever_playwright_is_installed(monkeypatch):
    """Whether the browser was downloaded is the launch's to say: a folder guess could hide the last renderer."""
    monkeypatch.setattr(gp.importlib.util, "find_spec", lambda name: object())
    candidates, missing = gp._chromium_candidates()
    assert [c.renderer.id for c in candidates] == ["chromium"] and not missing


def test_a_frame_larger_than_every_adapter_takes_raises_before_any_renderer(machine, tmp_path):
    from manimvox.gpu import spike

    machine["wgpu"] = ([wgpu_adapter("Metal", "integrated", "M1")], [])
    with pytest.raises(ValueError, match="at most 8192 pixels a side"):
        spike.render_block("nebula-bg", tmp_path / "n.png", size=(20000, 20000))
    assert Fake.log == []


def test_the_status_table_fits_the_longest_id(machine, monkeypatch, tmp_path, capsys):
    from manimvox.cli import main

    monkeypatch.setenv("MANIMVOX_EXPERIMENTAL", "gpu")
    monkeypatch.chdir(tmp_path)
    machine["wgpu"] = (gp._number([wgpu_adapter("Vulkan", "discrete", "RTX"),
                                   wgpu_adapter("Vulkan", "cpu", "llvmpipe")]), [])
    assert main(["gpu", "status"]) == 0
    rows = [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("wgpu")]
    assert len({ln.index(f" {name} [") for ln, name in zip(rows, ("RTX", "llvmpipe"), strict=True)}) == 1  # aligned


def test_probe_refuses_an_unknown_backend():
    with pytest.raises(ValueError, match="unknown backend.*'gl'.*choose from wgpu, chromium"):
        gp.probe(("gl",))


def test_an_adapter_name_never_fails_a_renderer():
    from manimvox.gpu.wgpu_backend import describe

    assert describe({"device": "M1", "adapter_type": "IntegratedGPU", "backend_type": "Metal"}) == \
        "M1 (IntegratedGPU, Metal)"
    assert describe({}) == "unknown device (unknown type, unknown API)"
    assert describe({"device": ""}).startswith("unknown device")


def test_wgpu_that_will_not_load_is_listed_not_raised(monkeypatch):
    import builtins

    real = builtins.__import__

    def broken(name, *a, **k):
        if name == "wgpu":
            raise OSError("libwgpu_native.dylib: incompatible architecture")
        return real(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", broken)
    candidates, missing = gp._wgpu_candidates()
    assert not candidates and "will not load: OSError: libwgpu_native.dylib" in missing[0].reason


def test_the_status_json_says_chromium_was_skipped(machine, monkeypatch, tmp_path, capsys):
    import json as _json

    from manimvox.cli import main

    monkeypatch.setenv("MANIMVOX_EXPERIMENTAL", "gpu")
    monkeypatch.chdir(tmp_path)
    machine["wgpu"] = ([wgpu_adapter("Metal", "integrated", "M1")], [])
    machine["chromium"] = ([chromium()], [])
    assert main(["gpu", "status", "--json"]) == 0
    rows = {r["id"]: r for r in _json.loads(capsys.readouterr().out)["renderers"]}
    assert rows["chromium"]["tried"] is False and rows["wgpu:metal"]["tried"] is True


def test_ids_for_other_adapters_are_their_device_names(machine):
    """The extra ids follow the device, not a position: listing order changes nothing, and two identical devices are
    told apart; a renamed or missing device makes its id match nothing rather than another adapter."""
    a = [wgpu_adapter("Vulkan", "discrete", "GeForce RTX 4090"), wgpu_adapter("Vulkan", "discrete", "Alpha"),
         wgpu_adapter("Vulkan", "cpu", "llvmpipe (LLVM 17)"), wgpu_adapter("Vulkan", "cpu", "llvmpipe (LLVM 17)")]
    for order in (a, a[::-1]):
        assert sorted(c.renderer.id for c in gp._number(order)) == sorted([
            "wgpu:vulkan#alpha", "wgpu:vulkan#geforce-rtx-4090", "wgpu:vulkan#llvmpipe-llvm-17",
            "wgpu:vulkan#llvmpipe-llvm-17-2"])
    found = [c.renderer for c in gp._number(a)]
    with pytest.raises(BackendUnavailable):
        gp.choose([replace_usable(r) for r in found], "wgpu:vulkan#old-name")


def replace_usable(r):
    from dataclasses import replace

    return replace(r, usable=True)


def test_status_json_with_the_feature_off_is_still_json(monkeypatch, tmp_path, capsys):
    from manimvox.cli import main

    monkeypatch.delenv("MANIMVOX_EXPERIMENTAL", raising=False)
    monkeypatch.chdir(tmp_path)
    assert main(["gpu", "status", "--json"]) == 1
    got = capsys.readouterr()
    report = json.loads(got.out)
    assert set(report) == {"ok", "renderers", "auto", "hint", "error"}  # one shape, the probe's report
    assert report["ok"] is False and "MANIMVOX_EXPERIMENTAL=gpu" in report["error"] and got.err == ""


def test_a_failure_that_is_not_the_renderers_is_shown_as_itself_and_the_next_one_draws(machine, tmp_path):
    """Any failure on one renderer lets the next try, so one broken backend cannot stop a preview run; only a
    shader refusal is ever called a shader fault, and anything else keeps its type in the report."""
    from manimvox.gpu import spike

    class Buggy(Fake):
        def render(self, layers, theme, size, time=0.0):
            if layers[0].shader != gp.TEST_SHADER:
                raise KeyError("a bug in the backend")
            return super().render(layers, theme, size, time)

    r = gp.Renderer("wgpu:metal", "wgpu", "Metal", "M1", "integrated", True, False)
    machine["wgpu"] = ([gp._Candidate(r, lambda: Buggy("M1", None, "M1"))], [])
    machine["chromium"] = ([chromium()], [])
    drawn = spike.render_block("nebula-bg", tmp_path / "n.png", size=(8, 8))
    assert drawn.renderer == "chromium" and drawn.fallbacks == ("wgpu:metal failed: KeyError: 'a bug in the backend'",)
    machine["chromium"] = ([], [gp._missing("chromium", "playwright is not installed")])
    with pytest.raises(spike.BlockFailed) as e:
        spike.render_block("nebula-bg", tmp_path / "n.png", size=(8, 8))
    assert not isinstance(e.value, spike.BlockRejected) and "KeyError" in str(e.value)


def test_a_renderer_that_breaks_is_not_called_a_shader_fault(machine, tmp_path):
    """A crashed browser or lost device lets the next renderer try, but never makes the block "the likely cause"."""
    from manimvox.gpu import spike

    class Crashes(Fake):
        def render(self, layers, theme, size, time=0.0):
            if layers[0].shader != gp.TEST_SHADER:
                raise BackendUnavailable("chromium failed: Target page, context or browser has been closed")
            return super().render(layers, theme, size, time)

    machine["wgpu"] = ([], [gp._missing("wgpu", "wgpu is not installed")])
    cr = gp.Renderer("chromium", "chromium", "WebGPU", "", "cpu", False, False)
    machine["chromium"] = ([gp._Candidate(cr, lambda: Crashes("chromium", None, "SwiftShader"))], [])
    with pytest.raises(BackendUnavailable) as e:
        spike.render_block("nebula-bg", tmp_path / "n.png", size=(8, 8))
    assert isinstance(e.value, spike.BlockFailed) and not isinstance(e.value, spike.BlockRejected)
    assert "has been closed" in str(e.value)


@pytest.mark.parametrize("message,kind", [("Error: WGSL: 3:9 unresolved identifier", FrameRejected),
                                          ("Error: validation: shader entry point fs_main is missing",
                                           BackendUnavailable),  # validation after compiling: not the WGSL's
                                          ("Error: validation: binding size too small", BackendUnavailable),
                                          ("Error: validation: Exceeded limit maxBindingsPerShaderStage",
                                           BackendUnavailable),
                                          ("Target page, context or browser has been closed", BackendUnavailable)])
def test_chromium_tells_a_refused_frame_from_a_broken_page(monkeypatch, message, kind):
    pytest.importorskip("playwright")
    from playwright.sync_api import Error as PageError

    from manimvox.gpu.chromium_backend import ChromiumBackend
    from manimvox.gpu.theme import ThemeUniform
    from manimvox.kit.theme import Theme

    class Page:
        def evaluate(self, js, job):
            raise PageError(message)

    be = ChromiumBackend()
    be._page = Page()
    with pytest.raises(BackendUnavailable) as e:
        be.render([gp.GpuLayer(gp.TEST_SHADER)], ThemeUniform.from_theme(Theme.from_dict({})), (4, 4))
    assert type(e.value) is kind


def test_wgpu_blames_the_shader_only_when_the_module_does_not_compile():
    """Told by where and how it failed: a validation error from shader-module creation is the WGSL's fault; memory
    or a lost device there, or any error at a later step, is the renderer's, whatever its message says."""
    from types import SimpleNamespace

    from manimvox.gpu.backend import prepare
    from manimvox.gpu.theme import ThemeUniform
    from manimvox.gpu.wgpu_backend import WgpuBackend
    from manimvox.kit.theme import Theme

    class GPUError(Exception):
        pass

    class GPUValidationError(GPUError):
        pass

    def backend(fail_at, kind):
        def boom(*a, **k):
            raise kind("Shader limit exceeded in WGSL")  # the words prove nothing either way

        dev = SimpleNamespace(create_bind_group_layout=lambda **k: object(),
                              create_shader_module=boom if fail_at == "module" else (lambda **k: object()),
                              create_pipeline_layout=lambda **k: object(),
                              create_render_pipeline=boom)
        be = WgpuBackend()
        be._device = dev
        be._wgpu = SimpleNamespace(GPUError=GPUError, GPUValidationError=GPUValidationError,
                                   ShaderStage=SimpleNamespace(FRAGMENT=2))
        return be

    p = prepare([gp.GpuLayer(gp.TEST_SHADER)], ThemeUniform.from_theme(Theme.from_dict({})), (4, 4), 0.0, 0.1, None)[0]
    with pytest.raises(FrameRejected, match="wgpu rejected the shader"):
        backend("module", GPUValidationError)._pipeline(p)
    with pytest.raises(BackendUnavailable) as e:  # out of memory or a lost device while compiling: not the shader
        backend("module", GPUError)._pipeline(p)
    assert not isinstance(e.value, FrameRejected)
    with pytest.raises(GPUValidationError):  # after compiling: not a FrameRejected; render makes it BackendUnavailable
        backend("pipeline", GPUValidationError)._pipeline(p)


def test_one_gpu_under_two_apis_is_drawn_through_the_native_one(machine):
    """Listed through OpenGL first, the same discrete GPU is still drawn through Vulkan, and keeps the plain id."""
    machine["wgpu"] = (gp._number([wgpu_adapter("OpenGL", "discrete", "RTX"),
                                   wgpu_adapter("Vulkan", "discrete", "RTX")]), [])
    found = gp.probe(("wgpu",))
    assert [r.api for r in found] == ["Vulkan", "OpenGL"] and gp.choose(found).api == "Vulkan"
    assert gp.select()[0].api == "Vulkan"


def test_status_json_exits_1_when_no_renderer_works_and_still_prints_the_report(machine, monkeypatch, tmp_path,
                                                                                 capsys):
    from manimvox.cli import main

    monkeypatch.setenv("MANIMVOX_EXPERIMENTAL", "gpu")
    monkeypatch.chdir(tmp_path)
    assert main(["gpu", "status", "--json"]) == 1  # as the text mode, and as blocks check --json
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] is False and report["renderers"] and "manimvox[gpu]" in report["hint"]


def test_the_probe_names_an_adapter_as_the_backend_does(machine):
    """gpu status and a block preview print the same adapter text: the backend's own (device, type and API)."""
    machine["wgpu"] = ([gp._Candidate(gp.Renderer("wgpu:metal", "wgpu", "Metal", "Apple M1", "integrated", True, False),
                                      lambda: Fake("M1", None, "Apple M1 (IntegratedGPU, Metal)"))], [])
    assert gp.probe(("wgpu",))[0].adapter == "Apple M1 (IntegratedGPU, Metal)"


def test_chromium_waits_for_wgpu_whatever_order_backends_are_given_in(machine):
    machine["wgpu"] = ([wgpu_adapter("Metal", "integrated", "M1")], [])
    machine["chromium"] = ([chromium()], [])
    found = gp.probe(("chromium", "wgpu"))
    assert ("open", "chromium") not in Fake.log and any(r.reason == gp.NOT_TRIED for r in found)


@pytest.mark.parametrize("message,kind", [
    ("Page.evaluate: Error: WGSL: 2:7 unresolved identifier 'nope'", FrameRejected),
    ("Error: WGSL: 2:7 unresolved identifier 'nope'", FrameRejected),
    ("Page.evaluate: Error: GPU process crashed\nlog: compiling WGSL: shader 3", BackendUnavailable),
    ("Target closed; last log line WGSL: ok", BackendUnavailable)])
def test_chromium_counts_only_its_own_wgsl_error_as_the_shaders(monkeypatch, message, kind):
    """The marker must open the page's thrown message (behind playwright's prefixes); WGSL mentioned in a log or a
    later line is no shader fault."""
    pytest.importorskip("playwright")
    from playwright.sync_api import Error as PageError

    from manimvox.gpu.chromium_backend import ChromiumBackend
    from manimvox.gpu.theme import ThemeUniform
    from manimvox.kit.theme import Theme

    class Page:
        def evaluate(self, js, job):
            raise PageError(message)

    be = ChromiumBackend()
    be._page = Page()
    with pytest.raises(BackendUnavailable) as e:
        be.render([gp.GpuLayer(gp.TEST_SHADER)], ThemeUniform.from_theme(Theme.from_dict({})), (4, 4))
    assert type(e.value) is kind