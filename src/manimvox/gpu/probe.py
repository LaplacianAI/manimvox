"""EXPERIMENTAL (issue #77, section 7): which GPU renderers work on this machine, and which one to use.

A renderer is one way to run the WGSL layers: wgpu on one adapter, through that adapter's graphics API (Vulkan, Metal,
D3D12 or OpenGL) on a GPU or on a CPU driver such as Mesa llvmpipe, or headless Chromium's WebGPU (SwiftShader, on the
CPU). OpenGL is not a renderer of its own: it is wgpu's GL backend, listed when wgpu finds a GL adapter.

`probe()` draws a small test frame on every renderer, so one is called usable only after it has drawn. `select()`
opens the renderer a name asks for and keeps it open for the render:

- `auto`: wgpu on a GPU (discrete, then integrated, then virtual; for one device, Metal, D3D12 or Vulkan before
  OpenGL), then wgpu on the CPU, then Chromium;
- `wgpu`: the best wgpu adapter, falling back to the next;
- `wgpu:<api>#<device>` (as `gpu status` lists them, such as wgpu:metal#apple-m1): that device, never another;
- `wgpu:<api>` (wgpu:vulkan, wgpu:metal, wgpu:d3d12, wgpu:gl): a shortcut for the best adapter of that API now,
  and only it (adding a better one changes which; name the device to pin it);
- `chromium`: headless Chromium.

Nothing here imports `wgpu` or `playwright` until a renderer is probed or selected.
"""
from __future__ import annotations

import contextlib
import importlib.util
import re
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace

from .backend import Backend, BackendUnavailable, GpuLayer
from .theme import ThemeUniform

AUTO = "auto"
BACKENDS = ("wgpu", "chromium")
# wgpu's adapter_type and backend_type, as the probe names them
DEVICES = {"DiscreteGPU": "discrete", "IntegratedGPU": "integrated", "VirtualGPU": "virtual", "CPU": "cpu"}
APIS = {"Vulkan": "vulkan", "Metal": "metal", "D3D12": "d3d12", "OpenGL": "gl"}
RANK = {"discrete": 0, "integrated": 1, "virtual": 2, "unknown": 3, "cpu": 4}  # within one backend; lower first
API_ORDER = {"Metal": 0, "D3D12": 1, "Vulkan": 2, "OpenGL": 3}  # within one device type; lower first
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
    tried: bool = True  # False when the probe skipped it (see reason): then `usable` says nothing about it


@dataclass(frozen=True)
class _Candidate:
    renderer: Renderer  # what is known before trying it
    make: Callable[[], Backend]


def _missing(backend: str, reason: str) -> Renderer:
    return Renderer(backend, backend, "", "", "unknown", False, False, reason)


def _wgpu_candidates() -> tuple[list[_Candidate], list[Renderer]]:
    try:
        import wgpu

        from .wgpu_backend import WgpuBackend
    except ImportError:
        return [], [_missing("wgpu", "wgpu is not installed (pip install 'manimvox[gpu]')")]
    except Exception as e:  # noqa: BLE001 - installed, but its native library will not load (wrong arch, a library)
        return [], [_missing("wgpu", f"wgpu is installed but will not load: {type(e).__name__}: {e}")]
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


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "adapter"


def _number(found: list[_Candidate]) -> list[_Candidate]:
    """Give every wgpu adapter an id named after its device, `wgpu:<api>#<device>` (`wgpu:metal#apple-m1`,
    `wgpu:vulkan#llvmpipe-llvm-17`; `-2`, `-3` only for identical devices). An id stays with its device whatever else
    is attached, and a device that is renamed or gone makes its id fail, never pick another adapter. The bare
    `wgpu:<api>` is a shortcut for whichever adapter of that API is best now (see `_alias`)."""
    taken: set[str] = set()
    out = []
    for c in sorted(found, key=lambda c: (_rank(c.renderer), c.renderer.adapter)):
        base = f"{c.renderer.id.split('#')[0]}#{_slug(c.renderer.adapter)}"
        rid, n = base, 1
        while rid in taken:
            n += 1
            rid = f"{base}-{n}"
        taken.add(rid)
        out.append(_Candidate(replace(c.renderer, id=rid), c.make))
    return out


def _chromium_candidates() -> tuple[list[_Candidate], list[Renderer]]:
    try:
        from .chromium_backend import ChromiumBackend
    except Exception as e:  # noqa: BLE001 - listed, never raised
        return [], [_missing("chromium", f"the Chromium backend will not load: {type(e).__name__}: {e}")]
    if importlib.util.find_spec("playwright") is None:
        return [], [_missing("chromium", "playwright is not installed (pip install 'manimvox[gpu]', then "
                                         "playwright install chromium)")]
    # whether the browser was downloaded is left to the launch (ChromiumBackend.open says to run `playwright install
    # chromium`): playwright may keep it anywhere, and a guess here could hide the last renderer that works. The
    # launch costs a second, and happens only when no wgpu adapter works, or with --all
    r = Renderer("chromium", "chromium", "WebGPU", "", "cpu", False, False)  # SwiftShader: WebGPU on the CPU
    return [_Candidate(r, ChromiumBackend)], []


FINDERS: dict[str, Callable[[], tuple[list[_Candidate], list[Renderer]]]] = {
    "wgpu": _wgpu_candidates, "chromium": _chromium_candidates}


def _rank(r: Renderer) -> tuple[int, int, int]:
    """Backend, then device type, then graphics API: one GPU listed under Vulkan and OpenGL is drawn through the
    platform's native API (Metal, D3D12, Vulkan), not through GL."""
    return BACKENDS.index(r.backend), RANK.get(r.device, RANK["unknown"]), API_ORDER.get(r.api, len(API_ORDER))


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
    # the backend's own name (device, type and API), the same text a block preview prints
    return replace(c.renderer, adapter=adapter or c.renderer.adapter, usable=True, test_ms=round(ms, 1)), be


def close_quietly(be: Backend | None) -> None:
    """Close a backend that may be half open; a failure here must never hide why it was being closed."""
    if be is not None:
        with contextlib.suppress(Exception):
            be.close()


NOT_TRIED = ("not tried: a wgpu renderer works here, and auto reaches Chromium only if every wgpu renderer fails "
             "(try it now with --all)")


def probe(backends: tuple[str, ...] = BACKENDS, everything: bool = False) -> list[Renderer]:
    """Every renderer of `backends`, best first by the `auto` order, each tried with a test frame and closed again.
    A renderer that cannot run is listed with its reason; that is not an error. Chromium takes a second or more to
    start, so it is tried only when no wgpu renderer works, as `auto` would, unless `everything`; skipped, it is
    listed with the reason NOT_TRIED."""
    unknown = [n for n in backends if n not in FINDERS]
    if unknown:
        raise ValueError(f"unknown backend(s) {', '.join(map(repr, unknown))}; choose from {', '.join(BACKENDS)}")
    out: list[Renderer] = []
    for name in (b for b in BACKENDS if b in backends):  # wgpu first, whatever order they were given in
        candidates, missing = FINDERS[name]()
        out += missing
        if name == "chromium" and not everything and any(r.usable for r in out if r.backend == "wgpu"):
            out += [replace(c.renderer, reason=NOT_TRIED, tried=False) for c in candidates]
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
            return lambda r: r.id == spec  # one device exactly: asking for it never runs on another
        return lambda r: r.id.split("#")[0] == spec  # an API: narrowed to its best adapter by _alias
    raise ValueError(f"unknown renderer {spec!r}: use auto, wgpu, wgpu:<api> (wgpu:vulkan, wgpu:metal, wgpu:d3d12, "
                     "wgpu:gl) or chromium")


def _alias(spec: str) -> bool:
    """`wgpu:<api>` without a device: the best adapter of that API, and only that one (no fall-back to the next)."""
    return spec.startswith("wgpu:") and "#" not in spec


def choose(renderers: list[Renderer], spec: str = AUTO) -> Renderer:
    """The renderer `spec` picks from probed `renderers` (see the module docstring for the order)."""
    spec = (spec or AUTO).strip().lower()
    want = _wanted(spec)
    if _alias(spec):  # the best of that API, usable or not: a shortcut never falls back to another adapter
        best = sorted((r for r in renderers if want(r)), key=lambda r: (_rank(r), r.id))[:1]
        if best and best[0].usable:
            return best[0]
        pool = []
    else:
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
        chosen = sorted((c for c in candidates if want(c.renderer)), key=lambda c: (_rank(c.renderer), c.renderer.id))
        for c in chosen[:1] if _alias(spec) else chosen:  # a shortcut is its best adapter only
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
    with contextlib.closing(opened(spec, tried)) as each:  # closed at once, not when garbage collection gets to it
        for found in each:
            return found
    raise BackendUnavailable(_none_message((spec or AUTO).strip().lower(), tried, tried))


def none_left(spec: str, tried: list[Renderer]) -> BackendUnavailable:
    """The error for `opened` running out: every renderer it tried, with its reason."""
    return BackendUnavailable(_none_message((spec or AUTO).strip().lower(), tried, tried))
