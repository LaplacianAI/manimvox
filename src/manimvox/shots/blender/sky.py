# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs inside Blender: turns an .exr sky into a Radiance .hdr for an engine that cannot read it, mirrored left to
right, as Bloodshot reads a dome the other way round from Blender.

    blender -b --factory-startup --python sky.py -- job.json      {"sky": in.exr, "to": out.hdr}"""
import json
import sys

import bpy
import numpy


def say(**event):
    print("MANIMVOX " + json.dumps(event), flush=True)


def rgbe(pixels):
    """Rows of linear RGB as Radiance's bytes: a shared exponent and three mantissas."""
    top = pixels.max(axis=-1)
    share, power = numpy.frexp(top)
    bright = top > 1e-32
    scale = numpy.where(bright, share * 256 / numpy.where(bright, top, 1), 0)
    out = numpy.zeros((*top.shape, 4), dtype=numpy.uint8)
    out[..., :3] = numpy.clip(pixels * scale[..., None], 0, 255)
    out[..., 3] = numpy.where(bright, numpy.clip(power + 128, 0, 255), 0)
    return out


def radiance(pixels):
    """The file: each row's four channels one after the other, in runs of up to 128 bytes as they are."""
    high, wide = pixels.shape[:2]
    if not 8 <= wide < 32768:
        raise SystemExit(f"a sky is 8 to 32767 pixels wide, this one is {wide}")
    out = bytearray(f"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n-Y {high} +X {wide}\n".encode())
    for row in rgbe(pixels):
        out += bytes((2, 2, wide >> 8, wide & 255))
        for channel in row.T:
            data = channel.tobytes()
            for k in range(0, wide, 128):
                run = data[k:k + 128]
                out += bytes((len(run),)) + run
    return out


def main():
    with open(sys.argv[sys.argv.index("--") + 1], encoding="utf-8") as f:
        job = json.load(f)
    img = bpy.data.images.load(job["sky"])
    wide, high = img.size
    data = numpy.empty(wide * high * 4, dtype=numpy.float32)
    img.pixels.foreach_get(data)
    pixels = data.reshape(high, wide, 4)[::-1, ::-1, :3].astype(float)  # its rows start at the bottom
    with open(job["to"], "wb") as f:
        f.write(radiance(numpy.nan_to_num(pixels, posinf=65504.0).clip(0)))
    say(event="done")


try:
    main()
except SystemExit as e:
    say(event="error", message=str(e))
    raise
except Exception as e:  # noqa: BLE001 - any fault is reported to the caller on stdout, then Blender exits non-zero
    say(event="error", message=f"{type(e).__name__}: {e}")
    sys.exit(1)
