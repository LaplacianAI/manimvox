"""EXPERIMENTAL spike runner (issue #77): `python -m manimvox.gpu.spike`.

Renders one 1280x720 frame on every backend that works here and prints which backends are usable, the adapter, the
cold and warm time per frame, and whether two renders of the same frame are byte-identical. A backend that cannot run
is reported with its reason; that is not a failure. Chromium is started and stopped one backend at a time.
"""
from __future__ import annotations

import argparse
import hashlib
import sys
import time

from ..kit.theme import Theme
from .backend import Backend, BackendUnavailable, GpuLayer
from .chromium_backend import ChromiumBackend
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


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m manimvox.gpu.spike", description=__doc__.splitlines()[0])
    ap.add_argument("--backend", action="append", choices=["wgpu", "chromium"], help="only this backend (repeatable)")
    ap.add_argument("--frames", type=int, default=WARM_FRAMES, help="warm frames to time (default 5)")
    args = ap.parse_args(argv)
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
