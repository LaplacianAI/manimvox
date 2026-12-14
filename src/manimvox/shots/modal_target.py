"""Modal (modal.com) as a render target (issue #91 phase 4b): a shot's frames rendered on cloud GPUs rented by the
second, through Modal's Python SDK (the optional extra manimvox[modal], Apache-2.0).

A render builds one image (Debian, the libraries Blender's Linux build needs, and that build from
download.blender.org, cached by Modal after its first build), puts the bridge, the job and the project files it
reads on a Volume that lasts only for the render, and maps the frames over up to `gpus` GPUs at once, a few frames
a call. Each call starts Blender with the bridge as this machine does (modal_worker.py) and returns its frames,
which are written into the shot's cache as they come back; the app stops when the render ends or manimvox stops,
so nothing goes on billing. In series.json:

    "shots": {"where": "modal", "modal": {"gpu": "L40S", "gpus": 10}}

`gpu` is one of Modal's GPU types (L40S), `gpus` how many render at once (10, Modal's limit for a Starter plan),
`chunk` the frames each call renders (4), `blender` the Blender version (5.3.1). Modal's own login is used:
`modal token new`, or MODAL_TOKEN_ID and MODAL_TOKEN_SECRET. This module never uses Blender's Python API."""
from __future__ import annotations

import hashlib
import os
import re
import sys
from pathlib import Path

from .blender_app import BRIDGE
from .engines import frame_name, write_atomic
from .render import ShotsError, settings
from .targets import Price, RenderTarget, TargetStatus

# US dollars a second for one GPU, from modal.com/pricing on 2026-12-15; a GPU's own price is what a render pays for
PRICES = {"T4": 0.000150, "L4": 0.000206, "A10": 0.000275, "L40S": 0.000553, "A100-40GB": 0.000608,
          "A100-80GB": 0.000747, "RTX-PRO-6000": 0.000942, "H100": 0.001192, "H200": 0.001386, "B200": 0.002081}
GPU, GPUS, CHUNK, BLENDER = "L40S", 10, 4, "5.3.1"
TIMEOUT = 3 * 3600  # seconds one call may take: a chunk of Cycles frames, well within Modal's 24 h
# what Blender's Linux build needs on Debian, besides the NVIDIA driver Modal provides
APT = ["curl", "ca-certificates", "xz-utils", "libx11-6", "libxi6", "libxxf86vm1", "libxfixes3", "libxrender1",
       "libxkbcommon0", "libsm6", "libice6", "libgl1", "libegl1", "libglib2.0-0"]


def _options(root: Path) -> dict:
    value = settings(root).get("modal", {})
    if not isinstance(value, dict):
        raise ShotsError(f"series.json shots.modal must be an object such as {{\"gpu\": \"L40S\"}}, got {value!r}")
    gpu = value.get("gpu", GPU)
    if gpu not in PRICES:
        raise ShotsError(f"series.json shots.modal.gpu must be one of {', '.join(PRICES)}, got {gpu!r}")
    out = {"gpu": gpu}
    for key, default in (("gpus", GPUS), ("chunk", CHUNK)):
        n = value.get(key, default)
        if not isinstance(n, int) or isinstance(n, bool) or n < 1:
            raise ShotsError(f"series.json shots.modal.{key} must be a whole number, 1 or more, got {n!r}")
        out[key] = n
    blender = value.get("blender", BLENDER)
    if not isinstance(blender, str) or not re.fullmatch(r"\d+\.\d+\.\d+", blender):
        raise ShotsError(f"series.json shots.modal.blender must be a Blender release such as {BLENDER}, got "
                         f"{blender!r}")
    out["blender"] = blender
    return out


def blender_url(version: str) -> str:
    major_minor = ".".join(version.split(".")[:2])
    return f"https://download.blender.org/release/Blender{major_minor}/blender-{version}-linux-x64.tar.xz"


def _signed_in(modal) -> bool:
    """Whether Modal's own settings hold a login (MODAL_TOKEN_ID and MODAL_TOKEN_SECRET, or .modal.toml): read
    locally, without calling Modal."""
    try:
        conf = modal.config.config
        return bool((conf.get("token_id") and conf.get("token_secret")) or os.environ.get("MODAL_OAUTH_REFRESH_TOKEN"))
    except Exception:  # noqa: BLE001 - a settings file Modal cannot read is the same as none
        return False


def _modal():
    try:
        import modal
    except ImportError:
        return None
    return modal


class ModalTarget(RenderTarget):
    name = "modal"
    description = "Modal (modal.com): cloud GPUs rented by the second, through its Python SDK (manimvox[modal])"
    remote = True

    def status(self, root, engine):
        if engine.name != "blender":
            return TargetStatus(False, f"Modal renders Blender jobs; this shot's engine is {engine.name}")
        try:
            o = _options(root)
        except ShotsError as e:
            return TargetStatus(False, str(e))
        modal = _modal()
        if modal is None:
            return TargetStatus(False, "Modal's Python SDK is not installed: install manimvox[modal] (ask the user "
                                       "first)")
        if not _signed_in(modal):
            return TargetStatus(False, "Modal has no login on this machine: run `modal token new` (or set "
                                       "MODAL_TOKEN_ID and MODAL_TOKEN_SECRET); it needs a Modal account with a "
                                       "payment method for GPUs")
        return TargetStatus(True, f"Modal {modal.__version__}: up to {o['gpus']} {o['gpu']} GPUs at "
                                  f"${PRICES[o['gpu']] * 3600:.2f} an hour each, Blender {o['blender']}")

    def fingerprint(self, root, engine):
        # the picture depends on the Blender release and the bridge, not on which GPU draws it
        bridge = hashlib.sha256(BRIDGE.read_bytes()).hexdigest()[:16]
        return f"blender {_options(root)['blender']} on modal bridge {bridge}"

    def price(self, root):
        o = _options(root)
        return Price(o["gpu"], PRICES[o["gpu"]] * 3600, f"up to {o['gpus']} {o['gpu']} GPUs on Modal")

    def destination(self, root):
        o = _options(root)
        return f"Modal (modal.com), on up to {o['gpus']} {o['gpu']} GPUs"

    def run(self, engine, job, root, out, frames, progress=lambda _: None):
        import json

        from .flamenco import chunks
        from .modal_worker import make_worker

        modal = _modal()
        if modal is None:
            raise ShotsError("Modal's Python SDK is not installed: install manimvox[modal] (ask the user first)")
        o = _options(root)
        parts = chunks(frames, o["chunk"]).split(";")
        spec = json.dumps({**job.input, "frames": []}).encode()
        image = (modal.Image.debian_slim(python_version=f"{sys.version_info[0]}.{sys.version_info[1]}")
                 .apt_install(*APT)
                 .run_commands(f"curl -fsSL {blender_url(o['blender'])} | tar -xJ -C /opt",
                               f"ln -s /opt/blender-{o['blender']}-linux-x64/blender /usr/local/bin/blender"))
        app = modal.App("manimvox-shots")
        total, back = len(frames), 0
        progress(f"shots: modal: {total} frames in {len(parts)} calls on up to {min(o['gpus'], len(parts))} "
                 f"{o['gpu']} GPUs")
        try:
            with modal.Volume.ephemeral() as volume:
                with volume.batch_upload() as batch:
                    batch.put_file(str(BRIDGE), "/bridge.py")
                    batch.put_file(_bytes(spec), "/job.json")
                    for p in job.files:
                        batch.put_file(str(p), "/project/" + Path(p).relative_to(root).as_posix())
                render = app.function(image=image, gpu=o["gpu"], timeout=TIMEOUT, serialized=True,
                                      include_source=False, max_containers=o["gpus"],
                                      volumes={"/job": volume})(make_worker())
                with app.run():
                    for done in render.map(parts, order_outputs=False):
                        for n, png in done:
                            write_atomic(out / frame_name(n), lambda p, png=png: p.write_bytes(png))
                        back += len(done)
                        progress(f"shots: modal: {back} of {total} frames back")
        except ShotsError:
            raise
        except Exception as e:  # Modal's own errors (login, quota, a failed call) are one line here
            raise ShotsError(f"Modal: {type(e).__name__}: {e}; the frames already back are kept, and the same "
                             "render run again renders only the rest") from e
        missing = [n for n in frames if not (out / frame_name(n)).is_file()]
        if missing:
            raise ShotsError(f"Modal returned no frame {missing[0]} ({len(missing)} missing); run the render again")
        return f"Modal, {o['gpu']} GPUs"


def _bytes(data: bytes):
    import io

    return io.BytesIO(data)
