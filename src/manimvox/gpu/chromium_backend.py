"""Browser backend: headless Chromium's WebGPU, driven by playwright.

One browser per backend object, started by `open()` and always stopped by `close()` (also on error). Chromium needs
its shared libraries on the loader path (`LD_LIBRARY_PATH`), and `PLAYWRIGHT_BROWSERS_PATH` may point at an install.
"""
from __future__ import annotations

import base64
import contextlib

from .backend import BackendUnavailable, GpuLayer, Pass, prepare
from .theme import ThemeUniform

ARGS = ["--enable-unsafe-webgpu", "--enable-features=Vulkan,WebGPU", "--use-angle=swiftshader",
        "--use-webgpu-adapter=swiftshader", "--disable-gpu-sandbox", "--no-sandbox", "--ignore-gpu-blocklist"]

PAGE = "<!doctype html><title>manimvox gpu</title>"
# WebGPU needs a secure context; about:blank is not one, so the page is served from a routed https URL, no network.
URL = "https://manimvox.invalid/"

JS = r'''
async (job) => {
  const b64 = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
  if (!navigator.gpu) throw new Error('navigator.gpu is missing');
  if (!window.__dev) {
    const adapter = await navigator.gpu.requestAdapter();
    if (!adapter) throw new Error('requestAdapter returned null');
    const i = adapter.info || {};
    window.__info = [i.vendor, i.architecture, i.device, i.description].filter(Boolean).join(' ') || 'webgpu';
    window.__dev = await adapter.requestDevice();
    window.__pipes = new Map();
  }
  if (job.probe) return { adapter: window.__info };
  const dev = window.__dev, [w, h] = job.size;
  const usage = GPUTextureUsage.RENDER_ATTACHMENT | GPUTextureUsage.TEXTURE_BINDING | GPUTextureUsage.COPY_DST | GPUTextureUsage.COPY_SRC;
  const tex = () => dev.createTexture({ size: [w, h, 1], format: 'rgba8unorm', usage });
  const padded = Math.ceil(w * 4 / 256) * 256;
  let cur = null;
  if (job.manim) {
    cur = tex();
    const m = b64(job.manim);
    dev.queue.writeTexture({ texture: cur }, m, { bytesPerRow: w * 4, rowsPerImage: h }, [w, h, 1]);
  }
  const errors = [];
  dev.pushErrorScope('validation');
  for (const p of job.passes) {
    let hit = window.__pipes.get(p.wgsl);
    if (!hit) {
      const bgl = dev.createBindGroupLayout({ entries: [0, 1, 2].map((i) => ({ binding: i, visibility: GPUShaderStage.FRAGMENT, buffer: { type: 'uniform' } }))
        .concat(p.with_input ? [{ binding: 3, visibility: GPUShaderStage.FRAGMENT, texture: { sampleType: 'float' } }] : []) });
      const module = dev.createShaderModule({ code: p.wgsl });
      const info = await module.getCompilationInfo();
      for (const m of info.messages) if (m.type === 'error') errors.push(m.lineNum + ':' + m.linePos + ' ' + m.message);
      if (errors.length) { await dev.popErrorScope(); throw new Error('WGSL: ' + errors.join('; ')); }
      const pipe = dev.createRenderPipeline({ layout: dev.createPipelineLayout({ bindGroupLayouts: [bgl] }),
        vertex: { module, entryPoint: 'vs_main' }, primitive: { topology: 'triangle-list' },
        fragment: { module, entryPoint: 'fs_main', targets: [{ format: 'rgba8unorm' }] } });
      hit = { pipe, bgl };
      window.__pipes.set(p.wgsl, hit);
    }
    const bufs = [p.frame, p.theme, p.params].map((s) => {
      const d = b64(s);
      const buf = dev.createBuffer({ size: d.length, usage: GPUBufferUsage.UNIFORM | GPUBufferUsage.COPY_DST });
      dev.queue.writeBuffer(buf, 0, d);
      return buf;
    });
    const entries = bufs.map((buffer, binding) => ({ binding, resource: { buffer } }));
    if (p.with_input) entries.push({ binding: 3, resource: cur.createView() });
    const group = dev.createBindGroup({ layout: hit.bgl, entries });
    const out = tex();
    const enc = dev.createCommandEncoder();
    const rp = enc.beginRenderPass({ colorAttachments: [{ view: out.createView(), clearValue: [0, 0, 0, 0], loadOp: 'clear', storeOp: 'store' }] });
    rp.setPipeline(hit.pipe); rp.setBindGroup(0, group); rp.draw(3); rp.end();
    dev.queue.submit([enc.finish()]);
    cur = out;
  }
  const buf = dev.createBuffer({ size: padded * h, usage: GPUBufferUsage.COPY_DST | GPUBufferUsage.MAP_READ });
  const enc = dev.createCommandEncoder();
  enc.copyTextureToBuffer({ texture: cur }, { buffer: buf, bytesPerRow: padded }, [w, h, 1]);
  dev.queue.submit([enc.finish()]);
  await buf.mapAsync(GPUMapMode.READ);
  const all = new Uint8Array(buf.getMappedRange());
  const out = new Uint8Array(w * h * 4);
  for (let y = 0; y < h; y++) out.set(all.subarray(y * padded, y * padded + w * 4), y * w * 4);
  buf.unmap();
  const err = await dev.popErrorScope();
  if (err) throw new Error('validation: ' + err.message);
  let s = '';
  for (let i = 0; i < out.length; i += 0x8000) s += String.fromCharCode.apply(null, out.subarray(i, i + 0x8000));
  return btoa(s);
}
'''


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode("ascii")


class ChromiumBackend:
    name = "chromium"

    def __init__(self) -> None:
        self._pw = None
        self._browser = None
        self._page = None
        self.adapter = ""

    def open(self) -> str:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as e:
            raise BackendUnavailable("playwright is not installed (pip install 'manimvox[gpu]')") from e
        try:
            self._pw = sync_playwright().start()
            self._browser = self._pw.chromium.launch(headless=True, args=ARGS)
            self._page = self._browser.new_page()
            self._page.route(URL + "**", lambda r: r.fulfill(status=200, content_type="text/html", body=PAGE))
            self._page.goto(URL)
            self.adapter = "chromium WebGPU: " + self._page.evaluate(JS, {"probe": True})["adapter"]
        except Exception as e:
            self.close()
            raise BackendUnavailable(f"chromium WebGPU is not usable: {str(e).splitlines()[0] if str(e) else e!r}") from e
        return self.adapter

    def close(self) -> None:
        for obj, call in ((self._page, "close"), (self._browser, "close"), (self._pw, "stop")):
            with contextlib.suppress(Exception):  # closing must never raise
                if obj is not None:
                    getattr(obj, call)()
        self._page = self._browser = self._pw = None

    def render(self, layers: list[GpuLayer], theme: ThemeUniform, size: tuple[int, int] = (1280, 720),
               time: float = 0.0, dt: float = 1 / 30, manim: bytes | None = None) -> bytes:
        if self._page is None:
            raise BackendUnavailable("call open() first")
        passes = prepare(layers, theme, size, time, dt, manim)
        job = {"size": list(size), "manim": _b64(manim) if manim is not None else None,
               "passes": [self._job(p) for p in passes]}
        return base64.b64decode(self._page.evaluate(JS, job))

    @staticmethod
    def _job(p: Pass) -> dict:
        return {"wgsl": p.wgsl, "frame": _b64(p.frame), "theme": _b64(p.theme), "params": _b64(p.params),
                "with_input": p.with_input}
