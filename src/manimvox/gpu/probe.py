"""EXPERIMENTAL (issue #77, section 7): which GPU renderers work on this machine, and which one to use.

A renderer is one way to run the WGSL layers: wgpu on one adapter, through that adapter's graphics API (Vulkan, Metal,
D3D12 or OpenGL) on a GPU or on a CPU driver such as Mesa llvmpipe, or headless Chromium's WebGPU (SwiftShader, on the
CPU). OpenGL is not a renderer of its own: it is wgpu's GL backend, listed when wgpu finds a GL adapter.

`probe()` draws a small test frame on every renderer, so one is called usable only after it has drawn. `select()`
opens the renderer a name asks for and keeps it open for the render:

- `auto`: wgpu on a GPU (discrete, then integrated, then virtual), then wgpu on the CPU, then Chromium;
- `wgpu`: the best wgpu adapter; `wgpu:<api>` (wgpu:vulkan, wgpu:metal, wgpu:d3d12, wgpu:gl): the best of that API;
  when several adapters share an API, the second and later are `wgpu:<api>#2`, `#3` (best first), to pick exactly;
- `chromium`: headless Chromium.

Nothing here imports `wgpu` or `playwright` until a renderer is probed or selected.
"""
from __future__ import annotations

import contextlib
import importlib.util
import os
import sys
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from pathlib import Path

from .backend import Backend, BackendUnavailable, GpuLayer
from .theme import ThemeUniform

AUTO = "auto"
BACKENDS = ("wgpu", "chromium")
# wgpu's adapter_type and backend_type, as the probe names them
DEVICES = {"DiscreteGPU": "discrete", "IntegratedGPU": "integrated", "VirtualGPU": "virtual", "CPU": "cpu"}
APIS = {"Vulkan": "vulkan", "Metal": "metal", "D3D12": "d3d12", "OpenGL": "gl"}
RANK = {"discrete": 0, "integrated": 1, "virtual": 2, "unknown": 3, "cpu": 4}  # within one backend; lower first
TEST_SIZE = (16, 16)
TEST_SHADER = "fn shade(uv: vec2<f32>) -> vec4<f32> {\n  return vec4<f32>(uv.x, uv.y, theme.bg.b, 1.0);\n}\n"


@dataclass(frozen=True)
class Renderer:
    """One renderer as the probe found it."""

    id: str  # what `--renderer` takes: wgpu:metal, wgpu:vulkan, wgpu:gl, chromium; or wgpu when wgpu has none
    backend: str  # wgpu or chromium
    api: str  # Vulkan, Metal, D3D12, OpenGL, WebGPU, or "" when unknown
    adapter: str  # the device's name, or "" before it opened
    device: str  # discrete, integrated, virtual, cpu or unknown
    hardware: bool  # a real GPU, discrete or integrated (not a virtual GPU, not a CPU driver)
    usable: bool  # it drew the test frame
    reason: str = ""  # why it is not usable
    test_ms: float | None = None  # how long opening it and drawing the test frame took


@dataclass(frozen=True)
class _Candidate:
    renderer: Renderer  # what is known before trying it
    make: Callable[[], Backend]


def _missing(backend: str, reason: str) -> Renderer:
    return Renderer(backend, backend, "", "", "unknown", False, False, reason)


def _wgpu_candidates() -> tuple[list[_Candidate], list[Renderer]]:
    from .wgpu_backend import WgpuBackend

    try:
        import wgpu
    except ImportError:
        return [], [_missing("wgpu", "wgpu is not installed (pip install 'manimvox[gpu]')")]
    try:
        adapters = wgpu.gpu.enumerate_adapters_sync()
    except Exception as e:  # noqa: BLE001 - wgpu raises several types when no driver loads
        return [], [_missing("wgpu", f"wgpu could not list adapters: {e}")]
    if not adapters:
        return [], [_missing("wgpu", "wgpu found no adapter: no GPU driver, and no CPU driver such as Mesa llvmpipe")]
    found = []
    for a in adapters:
        info = a.info
        api, device = info.get("backend_type", ""), DEVICES.get(info.get("adapter_type", ""), "unknown")
        r = Renderer(f"wgpu:{APIS.get(api, api.lower() or 'unknown')}", "wgpu", api, info.get("device", ""), device,
                     device in ("discrete", "integrated"), False)
        found.append(_Candidate(r, lambda a=a: WgpuBackend(a)))
    return _number(found), []


def _number(found: list[_Candidate]) -> list[_Candidate]:
    """Give adapters that share an API distinct ids: the best keeps `wgpu:<api>`, the next are `#2`, `#3`."""
    seen: dict[str, int] = {}
    out = []
    for c in sorted(found, key=lambda c: _rank(c.renderer)):  # sorted is stable: wgpu's own order breaks ties
        n = seen[c.renderer.id] = seen.get(c.renderer.id, 0) + 1
        out.append(c if n == 1 else _Candidate(replace(c.renderer, id=f"{c.renderer.id}#{n}"), c.make))
    return out


def _chromium_candidates() -> tuple[list[_Candidate], list[Renderer]]:
    from .chromium_backend import ChromiumBackend

    if importlib.util.find_spec("playwright") is None:
        return [], [_missing("chromium", "playwright is not installed (pip install 'manimvox[gpu]', then "
                                         "playwright install chromium)")]
    if not _chromium_downloaded():  # known without starting playwright's driver and a browser
        return [], [_missing("chromium", "Chromium is not downloaded: run `playwright install chromium`")]
    r = Renderer("chromium", "chromium", "WebGPU", "", "cpu", False, False)  # SwiftShader: WebGPU on the CPU
    return [_Candidate(r, ChromiumBackend)], []


def _browsers_dir() -> Path | None:
    """Where playwright keeps its browsers: PLAYWRIGHT_BROWSERS_PATH, or its per-user default. None for "0" (inside
    the playwright package), where the probe cannot tell and lets the launch decide."""
    env = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "").strip()
    if env == "0":
        return None
    if env:
        return Path(env).expanduser()
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "ms-playwright"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "ms-playwright"
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "ms-playwright"  # empty means unset


def _chromium_downloaded() -> bool:
    """Whether `playwright install chromium` has run: a chromium* folder (the browser or its headless shell) in the
    browsers folder. When that folder cannot be known, say yes and let the launch report it."""
    where = _browsers_dir()
    return where is None or any(where.glob("chromium*"))


FINDERS: dict[str, Callable[[], tuple[list[_Candidate], list[Renderer]]]] = {
    "wgpu": _wgpu_candidates, "chromium": _chromium_candidates}


def _rank(r: Renderer) -> tuple[int, int]:
    return BACKENDS.index(r.backend), RANK.get(r.device, RANK["unknown"])


def _try(c: _Candidate) -> tuple[Renderer, Backend | None]:
    """Open the candidate and draw the test frame. On success the backend stays open, for the caller to use or close."""
    from ..kit.theme import Theme

    be = None
    t0 = time.perf_counter()
    try:
        be = c.make()  # inside the try: a constructor that fails is a reason too
        adapter = be.open()
        be.render([GpuLayer(TEST_SHADER)], ThemeUniform.from_theme(Theme.from_dict({})), TEST_SIZE, time=1.0)
    except Exception as e:  # noqa: BLE001 - a renderer that fails in any way is reported, never raised
        close_quietly(be)
        reason = str(e) if isinstance(e, BackendUnavailable) else f"{type(e).__name__}: {e}"
        return replace(c.renderer, reason=reason), None
    ms = (time.perf_counter() - t0) * 1000
    return replace(c.renderer, adapter=c.renderer.adapter or adapter, usable=True, test_ms=round(ms, 1)), be


def close_quietly(be: Backend | None) -> None:
    """Close a backend that may be half open; a failure here must never hide why it was being closed."""
    if be is not None:
        with contextlib.suppress(Exception):
            be.close()


NOT_TRIED = "not tried: a wgpu renderer works here, and auto never gets to Chromium (try it with --all)"


def probe(backends: tuple[str, ...] = BACKENDS, everything: bool = False) -> list[Renderer]:
    """Every renderer of `backends`, best first by the `auto` order, each tried with a test frame and closed again.
    A renderer that cannot run is listed with its reason; that is not an error. Chromium takes a second or more to
    start, so it is tried only when no wgpu renderer works, as `auto` would, unless `everything`; skipped, it is
    listed with the reason NOT_TRIED."""
    out: list[Renderer] = []
    for name in backends:
        candidates, missing = FINDERS[name]()
        out += missing
        if name == "chromium" and not everything and any(r.usable for r in out if r.backend == "wgpu"):
            out += [replace(c.renderer, reason=NOT_TRIED) for c in candidates]
            continue
        for c in candidates:
            r, be = _try(c)
            close_quietly(be)
            out.append(r)
    return sorted(out, key=lambda r: (not r.usable, _rank(r)))


def _wanted(spec: str) -> Callable[[Renderer], bool]:
    if spec == AUTO:
        return lambda r: True
    if spec in BACKENDS:
        return lambda r: r.backend == spec
    if spec.startswith("wgpu:") and spec != "wgpu:":
        if "#" in spec:
            return lambda r: r.id == spec  # one adapter exactly
        return lambda r: r.id.split("#")[0] == spec  # the best adapter of that API
    raise ValueError(f"unknown renderer {spec!r}: use auto, wgpu, wgpu:<api> (wgpu:vulkan, wgpu:metal, wgpu:d3d12, "
                     "wgpu:gl) or chromium")


def choose(renderers: list[Renderer], spec: str = AUTO) -> Renderer:
    """The renderer `spec` picks from probed `renderers` (see the module docstring for the order)."""
    spec = (spec or AUTO).strip().lower()
    want = _wanted(spec)
    pool = sorted((r for r in renderers if r.usable and want(r)), key=_rank)
    if pool:
        return pool[0]
    # a backend that is missing altogether is listed under its plain name (wgpu, chromium): its reason belongs to
    # every spec of that backend, so `wgpu:vulkan` without wgpu says "wgpu is not installed", as select does
    whole = [r for r in renderers if not r.usable and r.id in BACKENDS
             and (spec == AUTO or spec == r.id or spec.startswith(f"{r.id}:"))]
    raise BackendUnavailable(_none_message(spec, whole + [r for r in renderers if want(r) and r not in whole],
                                           renderers))


def _none_message(spec: str, tried: list[Renderer], everything: list[Renderer]) -> str:
    why = "; ".join(f"{r.id}: {r.reason}" for r in tried if r.reason) or "no such renderer here"
    usable = sorted({r.id for r in everything if r.usable})
    tail = f"; usable here: {', '.join(usable)}" if usable else "; `manimvox gpu status` lists what works here"
    return f"no usable renderer for {spec} ({why}){tail}"


def opened(spec: str = AUTO, tried: list[Renderer] | None = None) -> Iterator[tuple[Renderer, Backend]]:
    """Each renderer `spec` allows, in the `auto` order, opened and past the test frame. The caller uses the backend,
    closes it, and asks for the next one only when its own work failed there. Candidates are found lazily, so
    Chromium starts only once every wgpu adapter has been used up. Those that fail to open are added to `tried`.
    An unknown `spec` raises ValueError here, at the call, not at the first step of the loop."""
    spec = (spec or AUTO).strip().lower()
    want = _wanted(spec)
    return _opened(spec, want, [] if tried is None else tried)


def _opened(spec: str, want: Callable[[Renderer], bool], tried: list[Renderer]) -> Iterator[tuple[Renderer, Backend]]:
    for name in BACKENDS:
        if spec not in (AUTO, name) and not spec.startswith(f"{name}:"):
            continue
        candidates, missing = FINDERS[name]()
        tried += missing
        for c in sorted((c for c in candidates if want(c.renderer)), key=lambda c: _rank(c.renderer)):
            r, be = _try(c)
            if be is None:
                tried.append(r)
                continue
            yield r, be


def select(spec: str = AUTO) -> tuple[Renderer, Backend]:
    """Open the renderer `spec` names and return it with its backend, open; the caller closes it. The first in the
    `auto` order that draws the test frame wins. Raises BackendUnavailable naming why each candidate failed, and
    ValueError for a name it does not know (`choose` too)."""
    tried: list[Renderer] = []
    for found in opened(spec, tried):
        return found
    raise BackendUnavailable(_none_message((spec or AUTO).strip().lower(), tried, tried))


def none_left(spec: str, tried: list[Renderer]) -> BackendUnavailable:
    """The error for `opened` running out: every renderer it tried, with its reason."""
    return BackendUnavailable(_none_message((spec or AUTO).strip().lower(), tried, tried))
