"""Browser backend: headless Chromium's WebGPU, driven by playwright.

One browser per backend object, started by `open()` and always stopped by `close()` (also on error). Chromium needs
its shared libraries on the loader path (`LD_LIBRARY_PATH`), and `PLAYWRIGHT_BROWSERS_PATH` may point at an install.

Chromium's renderer sandbox stays on, since block code runs in the page (the GPU process stays unsandboxed for
software WebGPU). It is turned off only when running as root, where Chromium refuses to start with it, or when
`MANIMVOX_CHROMIUM_NO_SANDBOX=1` is set (containers without user namespaces). The
page can reach nothing but its own routed URL: every other request is aborted.
"""
from __future__ import annotations

import base64
import contextlib
import os
import re

from .backend import BackendUnavailable, FrameRejected, GpuLayer, Pass, prepare
from .theme import ThemeUniform

ARGS = ["--enable-unsafe-webgpu", "--enable-features=Vulkan,WebGPU", "--use-angle=swiftshader",
        "--use-webgpu-adapter=swiftshader", "--disable-gpu-sandbox", "--ignore-gpu-blocklist"]


def sandboxed() -> bool:
    """Whether to launch Chromium with its sandbox: yes, unless root or MANIMVOX_CHROMIUM_NO_SANDBOX=1."""
    root = hasattr(os, "geteuid") and os.geteuid() == 0
    return not root and os.environ.get("MANIMVOX_CHROMIUM_NO_SANDBOX") != "1"

PAGE = "<!doctype html><title>manimvox gpu</title>"
# a WGSL compile error as the page throws it: "WGSL: ..." at the start of the message, behind nothing but playwright's
# own "Page.evaluate: Error: " prefixes, so a log or stack line that mentions WGSL elsewhere never counts
_WGSL = re.compile(r"^(?:[\w.]+: )*WGSL: ")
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
  // Run fn inside a validation scope that is always popped, so scopes never pile up on this long-lived page.
  const scoped = async (fn) => {
    dev.pushErrorScope('validation');
    let result, thrown = null;
    try { result = await fn(); } catch (e) { thrown = e; }
    const err = await dev.popErrorScope();
    if (thrown) throw thrown;
    if (err) throw new Error('validation: ' + err.message);
    return result;
  };
  const usage = GPUTextureUsage.RENDER_ATTACHMENT | GPUTextureUsage.TEXTURE_BINDING | GPUTextureUsage.COPY_DST | GPUTextureUsage.COPY_SRC;
  const made = [];  // every texture and buffer of this render, destroyed at the end
  const keep = (o) => { made.push(o); return o; };
  const tex = () => keep(dev.createTexture({ size: [w, h, 1], format: 'rgba8unorm', usage }));
  const padded = Math.ceil(w * 4 / 256) * 256;
  // A pipeline is cached only once its own scope came back clean; a failed one is never reused.
  const pipeline = async (p) => {
    let hit = window.__pipes.get(p.wgsl);
    if (hit) return hit;
    hit = await scoped(async () => {
      const bgl = dev.createBindGroupLayout({ entries: [0, 1, 2].map((i) => ({ binding: i, visibility: GPUShaderStage.FRAGMENT, buffer: { type: 'uniform' } }))
        .concat(p.with_input ? [{ binding: 3, visibility: GPUShaderStage.FRAGMENT, texture: { sampleType: 'float' } }] : []) });
      const module = dev.createShaderModule({ code: p.wgsl });
      const info = await module.getCompilationInfo();
      const errors = info.messages.filter((m) => m.type === 'error').map((m) => m.lineNum + ':' + m.linePos + ' ' + m.message);
      if (errors.length) throw new Error('WGSL: ' + errors.join('; '));
      const pipe = dev.createRenderPipeline({ layout: dev.createPipelineLayout({ bindGroupLayouts: [bgl] }),
        vertex: { module, entryPoint: 'vs_main' }, primitive: { topology: 'triangle-list' },
        fragment: { module, entryPoint: 'fs_main', targets: [{ format: 'rgba8unorm' }] } });
      return { pipe, bgl };
    });
    window.__pipes.set(p.wgsl, hit);
    return hit;
  };
  try {
    const out = await scoped(async () => {
      let cur = null;
      if (job.manim) {
        cur = tex();
        dev.queue.writeTexture({ texture: cur }, b64(job.manim), { bytesPerRow: w * 4, rowsPerImage: h }, [w, h, 1]);
      }
      for (const p of job.passes) {
        const hit = await pipeline(p);
        const bufs = [p.frame, p.theme, p.params].map((s) => {
          const d = b64(s);
          const buf = keep(dev.createBuffer({ size: d.length, usage: GPUBufferUsage.UNIFORM | GPUBufferUsage.COPY_DST }));
          dev.queue.writeBuffer(buf, 0, d);
          return buf;
        });
        const entries = bufs.map((buffer, binding) => ({ binding, resource: { buffer } }));
        if (p.with_input) entries.push({ binding: 3, resource: cur.createView() });
        const group = dev.createBindGroup({ layout: hit.bgl, entries });
        const next = tex();
        const enc = dev.createCommandEncoder();
        const rp = enc.beginRenderPass({ colorAttachments: [{ view: next.createView(), clearValue: [0, 0, 0, 0], loadOp: 'clear', storeOp: 'store' }] });
        rp.setPipeline(hit.pipe); rp.setBindGroup(0, group); rp.draw(3); rp.end();
        dev.queue.submit([enc.finish()]);
        cur = next;
      }
      const buf = keep(dev.createBuffer({ size: padded * h, usage: GPUBufferUsage.COPY_DST | GPUBufferUsage.MAP_READ }));
      const enc = dev.createCommandEncoder();
      enc.copyTextureToBuffer({ texture: cur }, { buffer: buf, bytesPerRow: padded }, [w, h, 1]);
      dev.queue.submit([enc.finish()]);
      await buf.mapAsync(GPUMapMode.READ);
      const all = new Uint8Array(buf.getMappedRange());
      const rows = new Uint8Array(w * h * 4);
      for (let y = 0; y < h; y++) rows.set(all.subarray(y * padded, y * padded + w * 4), y * w * 4);
      buf.unmap();
      return rows;
    });
    let s = '';
    for (let i = 0; i < out.length; i += 0x8000) s += String.fromCharCode.apply(null, out.subarray(i, i + 0x8000));
    return btoa(s);
  } finally {
    for (const o of made) o.destroy();
  }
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
            self._browser = self._pw.chromium.launch(headless=True, args=ARGS, chromium_sandbox=sandboxed())
            self._page = self._browser.new_page()
            self._page.route("**", lambda r: r.abort())  # routes added later win, so only URL gets through
            self._page.route(URL + "**", lambda r: r.fulfill(status=200, content_type="text/html", body=PAGE))
            self._page.goto(URL)
            self.adapter = "chromium WebGPU: " + self._page.evaluate(JS, {"probe": True})["adapter"]
        except Exception as e:
            self.close()
            if "Executable doesn't exist" in str(e):  # playwright is installed, its browser is not downloaded yet
                raise BackendUnavailable("Chromium is not downloaded: run `playwright install chromium`") from e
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
        from playwright.sync_api import Error as PageError

        try:
            return base64.b64decode(self._page.evaluate(JS, job))
        except PageError as e:
            first = str(e).splitlines()[0] if str(e) else repr(e)
            if _WGSL.match(first):  # the page's own `throw new Error('WGSL: ...')`, after playwright's prefixes only
                raise FrameRejected(f"chromium rejected the shader: {first}") from e
            raise BackendUnavailable(f"chromium failed: {first}") from e  # a crashed browser, a closed page

    @staticmethod
    def _job(p: Pass) -> dict:
        return {"wgsl": p.wgsl, "frame": _b64(p.frame), "theme": _b64(p.theme), "params": _b64(p.params),
                "with_input": p.with_input}
