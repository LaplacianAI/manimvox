"""EXPERIMENTAL spike runner (issue #77): `python -m manimvox.gpu.spike`.

Renders one 1280x720 frame on every backend that works here and prints which backends are usable, the adapter, the
cold and warm time per frame, and whether two renders of the same frame are byte-identical. A backend that cannot run
is reported with its reason; that is not a failure. Chromium is started and stopped one backend at a time.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import sys
import time
from dataclasses import dataclass, replace

from ..experimental import ExperimentalOff, here, require
from ..kit.theme import Theme
from .backend import Backend, BackendUnavailable, FrameRejected, GpuLayer, prepare
from .chromium_backend import ChromiumBackend
from .probe import AUTO, Renderer, close_quietly, none_left, opened
from .theme import ThemeUniform
from .wgpu_backend import WgpuBackend

SIZE = (1280, 720)
WARM_FRAMES = 5

SHADER = """\
fn shade(uv: vec2<f32>) -> vec4<f32> {
  let p = uv * vec2<f32>(frame.res.x / frame.res.y, 1.0) * 3.0;
  let w = 0.5 + 0.5 * sin(p.x * 2.0 + frame.time) * cos(p.y * 2.0 - frame.time * 0.5);
  let col = mix(theme.bg.rgb, params.tint.rgb, w * params.amount);
  return vec4<f32>(col, 1.0);
}
"""

UNIFORMS = ({"name": "amount", "type": "f32", "default": 0.6}, {"name": "tint", "type": "role", "default": "accent"})


def spike_layers() -> list[GpuLayer]:
    return [GpuLayer(SHADER, "under", UNIFORMS, {}, seed=1)]


def block_layer(name: str, root=None) -> GpuLayer:
    """The layer of a registry GPU block: its block.wgsl, layer and uniforms (defaults for every value)."""
    from ..blocks import get_block, gpu_shader_file

    b = get_block(name, root)
    if b.kind != "gpu":
        raise ValueError(f"block {name!r} is not a GPU block (kind {b.kind!r})")
    data = json.loads((b.path / "block.json").read_text(encoding="utf-8"))
    shader = gpu_shader_file(b.path, data).read_text(encoding="utf-8")
    return GpuLayer(shader, data["layer"], tuple(data.get("uniforms", ())), {}, seed=1)


class BlockFailed(BackendUnavailable):
    """At least one renderer opened and drew the test frame, then failed on the block: a failure to report, never a
    "no GPU here" to skip."""


class BlockRejected(BlockFailed):
    """Every renderer that works here refused the block's shader: the block is at fault, not the machine."""


@dataclass(frozen=True)
class Drawn:
    """Where render_block drew a block: the adapter (device, type and API), the renderer id, and each renderer that
    rejected the block's shader first ("id failed: reason"). Prints as one line."""

    adapter: str
    renderer: str
    fallbacks: tuple[str, ...] = ()

    def __str__(self) -> str:
        text = f"{self.adapter} via {self.renderer}"
        return text + (f"; fell back after {'; '.join(self.fallbacks)}" if self.fallbacks else "")


def render_block(name: str, out, size: tuple[int, int] = (854, 480), time: float = 4.0, renderer: str = AUTO,
                 root=None) -> Drawn:
    """Render one frame of a GPU block to the PNG `out` on the renderer `renderer` picks (`manimvox.gpu.probe`:
    auto, wgpu, wgpu:<api> or chromium) and return where it drew (`Drawn`). Raises
    BackendUnavailable naming why each candidate failed, and ValueError for a renderer name it does not know. A
    renderer that passes the test frame but fails on this block's shader is closed and the next one is tried, so a
    block one adapter rejects still renders on another; `Drawn.fallbacks` then says which rejected it and why, so a
    shader or driver bug is never hidden behind the fallback."""
    from PIL import Image

    layer = block_layer(name, root)
    theme = ThemeUniform.from_theme(Theme.from_dict({}))
    # the caller's own mistakes (a size, a uniform) raise here, once, and are never blamed on a renderer
    prepare([layer], theme, size, time, 1 / 30, None)
    tried: list[Renderer] = []  # could not open, or failed the test frame
    failed: list[Renderer] = []  # passed the test frame, then failed on this block: refused it, or broke
    rejected: list[Renderer] = []  # of those, the ones whose validation refused the frame
    with contextlib.closing(opened(renderer, tried)) as each:  # closed at once, even on return
        for found, be in each:
            adapter = getattr(be, "adapter", "") or found.adapter  # the backend's own name: device, type and API
            try:
                data = be.render([layer], theme, size, time=time)
            except Exception as e:  # noqa: BLE001 - one renderer failing must not stop the next. Only a
                # FrameRejected (the WGSL did not compile) is ever called a shader fault; anything else keeps its
                # type in the reason, so a bug shows as the bug it is
                reason = str(e) if isinstance(e, BackendUnavailable) else f"{type(e).__name__}: {e}"
                failed.append(replace(found, usable=False, reason=reason))
                if isinstance(e, FrameRejected):
                    rejected.append(failed[-1])
                continue
            finally:
                close_quietly(be)  # a failing close must not hide the render's own result or stop the fallback
            Image.frombytes("RGBA", size, data).save(out)
            return Drawn(adapter, found.id, tuple(f"{r.id} failed: {r.reason}" for r in failed))
    if failed:  # a renderer reached the block and none drew it: the block's failure, not a missing GPU
        others = f" (unusable here: {'; '.join(f'{r.id}: {r.reason}' for r in tried)})" if tried else ""
        reasons = "; ".join(f"{r.id}: {r.reason}" for r in failed)
        if len(rejected) == len(failed):
            raise BlockRejected(f"{name}: every renderer that works here refused the block's shader, so the shader "
                                f"is the likely cause: {reasons}{others}")
        raise BlockFailed(f"{name}: failed on every renderer that reached it (each reason says whether its WGSL "
                          f"did not compile, or what else went wrong): {reasons}{others}")
    raise none_left(renderer, tried)


def make_backends(names: list[str] | None = None) -> list[Backend]:
    table = {"wgpu": WgpuBackend, "chromium": ChromiumBackend}
    chosen = names or list(table)
    unknown = [n for n in chosen if n not in table]
    if unknown:
        raise ValueError(f"unknown backend(s) {', '.join(unknown)}; choose from {', '.join(table)}")
    return [table[n]() for n in chosen]


def measure(backend: Backend, size: tuple[int, int] = SIZE, warm: int = WARM_FRAMES) -> dict:
    """Open, render once cold, `warm` more times, then once more for the identity check. Always closes."""
    theme = ThemeUniform.from_theme(Theme.from_dict({}))
    layers = spike_layers()
    out: dict = {"backend": backend.name}
    try:
        t0 = time.perf_counter()
        out["adapter"] = backend.open()
        out["open_ms"] = (time.perf_counter() - t0) * 1000
        t0 = time.perf_counter()
        first = backend.render(layers, theme, size, time=1.0)
        out["cold_ms"] = (time.perf_counter() - t0) * 1000
        laps = []
        for _ in range(warm):
            t0 = time.perf_counter()
            again = backend.render(layers, theme, size, time=1.0)
            laps.append((time.perf_counter() - t0) * 1000)
        out["warm_ms"] = sum(laps) / len(laps)
        out["warm_min_ms"] = min(laps)
        out["identical"] = first == again
        out["sha256"] = hashlib.sha256(first).hexdigest()[:16]
        out["bytes"] = len(first)
        out["frame"] = first
    except BackendUnavailable as e:
        out["unavailable"] = str(e)
    finally:
        backend.close()
    return out


def _positive(text: str) -> int:
    n = int(text)
    if n < 1:
        raise argparse.ArgumentTypeError(f"must be at least 1, not {n}")
    return n


def _size(text: str) -> tuple[int, int]:
    try:
        w, h = (int(v) for v in text.lower().split("x"))
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected WIDTHxHEIGHT such as 854x480, not {text!r}") from None
    if w < 1 or h < 1:
        raise argparse.ArgumentTypeError(f"width and height must be at least 1, not {text!r}")
    return w, h


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m manimvox.gpu.spike", description=__doc__.splitlines()[0])
    ap.add_argument("--backend", action="append", choices=["wgpu", "chromium"],
                    help="measure only this backend (repeatable); with --block, the renderers to try in order")
    ap.add_argument("--renderer", default=None, help="the renderer for --block: auto (default), wgpu, wgpu:<api> "
                                                       "such as wgpu:vulkan, or chromium (see `manimvox gpu status`)")
    ap.add_argument("--frames", type=_positive, default=WARM_FRAMES, help="warm frames to time (default 5)")
    ap.add_argument("--block", help="render one frame of this registry GPU block (needs --out) instead of measuring")
    ap.add_argument("--out", help="the PNG file for --block")
    ap.add_argument("--size", type=_size, default=(854, 480), help="the --block frame as WIDTHxHEIGHT (default 854x480)")
    ap.add_argument("--time", type=float, default=4.0, help="the time in seconds of the --block frame (default 4)")
    args = ap.parse_args(argv)
    given = args.renderer is not None  # told apart from the default, so an explicit `--renderer auto` counts
    choices = [args.renderer if given else AUTO]
    if args.block and args.backend:  # the older way to pick the block's backends, in order: still works
        if given:
            ap.error("with --block, give --renderer or --backend (the older spelling), not both")
        choices = args.backend
    if not args.block and given:
        ap.error("--renderer chooses where --block draws; to measure one backend, use --backend")
    if bool(args.block) != bool(args.out):
        ap.error("--block and --out go together")
    try:
        require("gpu", here())
    except ExperimentalOff as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if args.block:
        errors = []
        for choice in choices:  # each --backend in turn, as before --renderer; one choice otherwise
            try:
                adapter = render_block(args.block, args.out, size=args.size, time=args.time, renderer=choice)
            except BlockRejected as e:  # every renderer here refused the shader: another backend is no excuse
                for earlier in errors:
                    print(f"warning: tried first: {earlier}", file=sys.stderr)
                print(f"error: --backend {choice}: {e}" if len(choices) > 1 else f"error: {e}", file=sys.stderr)
                return 1
            except BackendUnavailable as e:  # cannot run here, or broke on the block (BlockFailed): the next may
                errors.append(f"--backend {choice}: {e}" if len(choices) > 1 else str(e))  # which one said it
                continue
            except ValueError as e:
                for earlier in errors:  # a --backend tried first: said, never dropped
                    print(f"warning: tried first: {earlier}", file=sys.stderr)
                print(f"error: {e}", file=sys.stderr)
                return 1
            print(f"wrote {args.out} (drawn on {adapter})")
            for f in adapter.fallbacks:  # a renderer that failed on the block before this one drew it
                print(f"warning: {f}", file=sys.stderr)
            for earlier in errors:  # a --backend tried first failed: said, never dropped
                print(f"warning: tried first: {earlier}", file=sys.stderr)
            return 0
        print(f"error: {'; '.join(errors)}", file=sys.stderr)
        return 1
    results = [measure(b, warm=args.frames) for b in make_backends(args.backend)]
    usable = [r["backend"] for r in results if "unavailable" not in r]
    print(f"usable backends: {', '.join(usable) or 'none'}")
    for r in results:
        if "unavailable" in r:
            print(f"{r['backend']}: unavailable: {r['unavailable']}")
            continue
        print(f"{r['backend']}: adapter {r['adapter']}")
        print(f"  open {r['open_ms']:.0f} ms, cold frame {r['cold_ms']:.0f} ms, "
              f"warm frame {r['warm_ms']:.1f} ms mean / {r['warm_min_ms']:.1f} ms min over {args.frames}")
        print(f"  {SIZE[0]}x{SIZE[1]}, {r['bytes']} bytes, sha256 {r['sha256']}, "
              f"two renders byte-identical: {'yes' if r['identical'] else 'NO'}")
    frames = {r["backend"]: r["frame"] for r in results if "frame" in r}
    if len(frames) == 2:
        a, b = frames.values()
        diff = max(abs(x - y) for x, y in zip(a[::97], b[::97], strict=True))
        print(f"wgpu vs chromium: {'byte-identical' if a == b else f'differ (max sampled channel delta {diff})'}")
    return 0 if usable else 1


if __name__ == "__main__":
    sys.exit(main())
