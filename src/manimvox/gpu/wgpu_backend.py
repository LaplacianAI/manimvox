"""Native backend: wgpu-py, on whatever adapter wgpu finds (a GPU, or Mesa llvmpipe/lavapipe on a CPU-only box)."""
from __future__ import annotations

from .backend import BackendUnavailable, GpuLayer, Pass, prepare
from .theme import ThemeUniform

FORMAT = "rgba8unorm"


class WgpuBackend:
    name = "wgpu"

    def __init__(self) -> None:
        self._wgpu = None
        self._device = None
        self._pipes: dict[str, tuple] = {}
        self.adapter = ""

    def open(self) -> str:
        try:
            import wgpu
        except ImportError as e:
            raise BackendUnavailable("wgpu is not installed (pip install 'manimvox[gpu]')") from e
        try:
            adapter = wgpu.gpu.request_adapter_sync(power_preference="high-performance")
        except Exception as e:  # wgpu raises RuntimeError and others when no adapter exists
            raise BackendUnavailable(f"wgpu found no adapter: {e}") from e
        if adapter is None:
            raise BackendUnavailable("wgpu found no adapter")
        self._wgpu = wgpu
        self._device = adapter.request_device_sync()
        info = adapter.info
        self.adapter = f"{info['device']} ({info['adapter_type']}, {info['backend_type']})"
        return self.adapter

    def close(self) -> None:
        self._pipes.clear()
        if self._device is not None:
            self._device.destroy()  # frees its GPU memory now, not whenever garbage collection runs
        self._device = None

    def _pipeline(self, p: Pass):
        hit = self._pipes.get(p.wgsl)
        if hit:
            return hit
        w, dev = self._wgpu, self._device
        frag = w.ShaderStage.FRAGMENT
        uni = {"type": "uniform"}
        entries = [{"binding": i, "visibility": frag, "buffer": uni} for i in range(3)]
        if p.with_input:
            entries.append({"binding": 3, "visibility": frag, "texture": {"sample_type": "float", "view_dimension": "2d"}})
        bgl = dev.create_bind_group_layout(entries=entries)
        module = dev.create_shader_module(code=p.wgsl)
        pipe = dev.create_render_pipeline(
            layout=dev.create_pipeline_layout(bind_group_layouts=[bgl]),
            vertex={"module": module, "entry_point": "vs_main"},
            primitive={"topology": "triangle-list"},
            fragment={"module": module, "entry_point": "fs_main", "targets": [{"format": FORMAT}]})
        self._pipes[p.wgsl] = (pipe, bgl)
        return pipe, bgl

    def render(self, layers: list[GpuLayer], theme: ThemeUniform, size: tuple[int, int] = (1280, 720),
               time: float = 0.0, dt: float = 1 / 30, manim: bytes | None = None) -> bytes:
        if self._device is None:
            raise BackendUnavailable("call open() first")
        w, dev = self._wgpu, self._device
        width, height = size
        passes = prepare(layers, theme, size, time, dt, manim)
        usage = w.TextureUsage.RENDER_ATTACHMENT | w.TextureUsage.TEXTURE_BINDING | w.TextureUsage.COPY_DST \
            | w.TextureUsage.COPY_SRC

        made = []  # every texture and buffer of this render, destroyed once the frame is read back

        def texture():
            made.append(dev.create_texture(size=(width, height, 1), format=FORMAT, usage=usage))
            return made[-1]

        try:
            current = None
            if manim is not None:
                current = texture()
                dev.queue.write_texture({"texture": current}, manim,
                                        {"bytes_per_row": width * 4, "rows_per_image": height}, (width, height, 1))
            for p in passes:
                pipe, bgl = self._pipeline(p)
                bufs = [dev.create_buffer_with_data(data=b, usage=w.BufferUsage.UNIFORM)
                        for b in (p.frame, p.theme, p.params)]
                made.extend(bufs)
                entries = [{"binding": i, "resource": {"buffer": b, "offset": 0, "size": b.size}}
                           for i, b in enumerate(bufs)]
                if p.with_input:
                    entries.append({"binding": 3, "resource": current.create_view()})
                group = dev.create_bind_group(layout=bgl, entries=entries)
                out = texture()
                enc = dev.create_command_encoder()
                rp = enc.begin_render_pass(color_attachments=[{
                    "view": out.create_view(), "clear_value": (0, 0, 0, 0), "load_op": "clear", "store_op": "store"}])
                rp.set_pipeline(pipe)
                rp.set_bind_group(0, group)
                rp.draw(3, 1, 0, 0)
                rp.end()
                dev.queue.submit([enc.finish()])
                current = out
            data = dev.queue.read_texture({"texture": current}, {"bytes_per_row": width * 4, "rows_per_image": height},
                                          (width, height, 1))
            return bytes(data)
        finally:
            for obj in made:
                obj.destroy()
