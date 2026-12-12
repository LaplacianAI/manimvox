# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 LaplacianAI
#
# The manimvox Blender bridge. Blender runs this file (blender -b --python bridge.py -- job.json); it reads the
# JSON job, builds the scene with Blender's Python API and renders the frames. It is the only manimvox code that
# uses that API, so it is licensed under the GNU GPL version 3 or later (see LICENSE in this folder); everything
# else in manimvox is MIT and only starts Blender as a separate program. This file imports nothing from manimvox.
#
# This program is free software: you can redistribute it and/or modify it under the terms of the GNU General
# Public License as published by the Free Software Foundation, either version 3 of the License, or (at your
# option) any later version. This program is distributed in the hope that it will be useful, but WITHOUT ANY
# WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU
# General Public License for more details.
"""Render a job: {"model", "hdri", "engine", "size", "samples", "frames", "orbit", "out", ...}.

Each event is printed on its own line as `MANIMVOX {json}`, so the caller reads progress and timings from stdout
among Blender's own messages."""
import json
import math
import sys
import time
from pathlib import Path

import bpy
from mathutils import Vector

t_start = time.perf_counter()


def say(**event):
    print("MANIMVOX " + json.dumps(event), flush=True)


def job_from_argv():
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if len(args) != 1:
        raise SystemExit("usage: blender -b --factory-startup --python bridge.py -- job.json")
    return json.loads(Path(args[0]).read_text(encoding="utf-8"))


def clear_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def import_model(path, size=2.0):
    """Import the glTF; with `size`, scale it so its bounding sphere has that radius, resting on the ground."""
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(path))
    objs = [o for o in bpy.data.objects if o not in before]
    meshes = [o for o in objs if o.type == "MESH"]
    if not meshes:
        raise SystemExit(f"{path}: no mesh in the model")
    lo, hi = bounds(meshes)
    radius = (hi - lo).length / 2
    if radius <= 0:
        raise SystemExit(f"{path}: the model has no size")
    if size:  # one scale for every model, whatever its units (mm, m, km): lights, shadows and clipping then behave
        holder = bpy.data.objects.new("model", None)
        bpy.context.scene.collection.objects.link(holder)
        for o in objs:
            if o.parent is None:
                o.parent = holder
        holder.location = -(lo + hi) / 2 * (size / radius)
        holder.location.z = -lo.z * (size / radius)  # resting on the ground, centred above the origin
        holder.scale = (size / radius,) * 3
        lo, hi = bounds(meshes)
        radius = (hi - lo).length / 2
    return (lo + hi) / 2, radius, lo.z


def bounds(meshes):
    """The world-space box around the meshes."""
    bpy.context.view_layer.update()  # world matrices of parented glTF nodes are stale until the scene updates
    corners = [o.matrix_world @ Vector(c) for o in meshes for c in o.bound_box]
    lo = Vector((min(c.x for c in corners), min(c.y for c in corners), min(c.z for c in corners)))
    hi = Vector((max(c.x for c in corners), max(c.y for c in corners), max(c.z for c in corners)))
    return lo, hi


def hdri_file(name):
    """A path as given, or one of the studio-light HDRIs this Blender ships, by name."""
    if name.lower().endswith((".exr", ".hdr")):
        return name
    folder = bpy.utils.system_resource("DATAFILES", path="studiolights/world")
    path = Path(folder) / f"{name}.exr"
    if not path.is_file():
        raise SystemExit(f"this Blender has no studio HDRI named {name!r} (looked in {folder})")
    return str(path)


def world_hdri(path, strength, rotation):
    world = bpy.data.worlds.new("manimvox")
    bpy.context.scene.world = world
    world.use_nodes = True
    nodes, links = world.node_tree.nodes, world.node_tree.links
    nodes.clear()
    coord = nodes.new("ShaderNodeTexCoord")
    mapping = nodes.new("ShaderNodeMapping")
    mapping.inputs["Rotation"].default_value[2] = math.radians(rotation)
    env = nodes.new("ShaderNodeTexEnvironment")
    env.image = bpy.data.images.load(str(path))
    bg = nodes.new("ShaderNodeBackground")
    bg.inputs["Strength"].default_value = strength
    out = nodes.new("ShaderNodeOutputWorld")
    links.new(coord.outputs["Generated"], mapping.inputs["Vector"])
    links.new(mapping.outputs["Vector"], env.inputs["Vector"])
    links.new(env.outputs["Color"], bg.inputs["Color"])
    links.new(bg.outputs["Background"], out.inputs["Surface"])


def ground(z, radius):
    bpy.ops.mesh.primitive_plane_add(size=radius * 40, location=(0, 0, z))
    plane = bpy.context.object
    mat = bpy.data.materials.new("ground")
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (0.18, 0.18, 0.18, 1)
    bsdf.inputs["Roughness"].default_value = 0.6
    plane.data.materials.append(mat)


def camera_orbit(center, radius, job):
    cam = bpy.data.objects.new("camera", bpy.data.cameras.new("camera"))
    bpy.context.scene.collection.objects.link(cam)
    bpy.context.scene.camera = cam
    cam.data.lens = job.get("lens", 50)
    pivot = bpy.data.objects.new("pivot", None)
    bpy.context.scene.collection.objects.link(pivot)
    pivot.location = center
    cam.parent = pivot
    # far enough that the model's bounding sphere fits the frame's narrower side. Blender fits the sensor width to
    # the frame's longer side (sensor_fit AUTO), so the narrower side sees the sensor scaled by short / long.
    w, h = job["size"]
    cam.data.sensor_fit = "AUTO"
    fov = 2 * math.atan(cam.data.sensor_width / (2 * cam.data.lens) * min(w, h) / max(w, h))
    dist = radius / math.sin(fov / 2) * 1.1  # the whole bounding sphere inside the view, at any lens
    elev = math.radians(job.get("elevation", 18))
    cam.location = (0, -dist * math.cos(elev), dist * math.sin(elev))
    # clipping follows the model's size, so a model in millimetres or a huge scene is never cut away
    cam.data.clip_start = max(1e-4, (dist - radius) / 100)
    cam.data.clip_end = (dist + radius) * 50
    aim = cam.constraints.new("TRACK_TO")
    aim.target, aim.track_axis, aim.up_axis = pivot, "TRACK_NEGATIVE_Z", "UP_Y"
    last = job["length"]
    bpy.context.preferences.edit.keyframe_new_interpolation_type = "LINEAR"  # a steady orbit, not eased
    pivot.rotation_euler = (0, 0, 0)
    pivot.keyframe_insert("rotation_euler", frame=1)
    pivot.rotation_euler = (0, 0, math.radians(job.get("orbit", 90)))
    pivot.keyframe_insert("rotation_euler", frame=last)
    if job.get("dof"):
        cam.data.dof.use_dof = True
        cam.data.dof.focus_object = pivot
        cam.data.dof.aperture_fstop = job["dof"]


def use_engine(job):
    scene = bpy.context.scene
    if job["engine"] == "cycles":
        scene.render.engine = "CYCLES"
        prefs = bpy.context.preferences.addons["cycles"].preferences
        device = "CPU"
        for kind in ("OPTIX", "CUDA", "METAL", "HIP", "ONEAPI"):
            try:
                prefs.compute_device_type = kind
            except TypeError:
                continue
            prefs.get_devices()
            gpus = [d for d in prefs.devices if d.type == kind]
            if gpus:
                for d in prefs.devices:
                    d.use = d.type == kind
                device = f"{kind}: {', '.join(d.name for d in gpus)}"
                break
        if device == "CPU":  # no GPU of any kind: no backend is left chosen whose devices are not there
            prefs.compute_device_type = "NONE"
        scene.cycles.device = "GPU" if device != "CPU" else "CPU"
        scene.cycles.samples = job.get("samples", 128)
        scene.cycles.use_denoising = True
        scene.cycles.seed = job.get("seed", 0)
    else:
        for name in ("BLENDER_EEVEE", "BLENDER_EEVEE_NEXT"):  # the id changed between 4.x and 5.x
            try:
                scene.render.engine = name
                break
            except TypeError:
                continue
        else:
            raise SystemExit("this Blender has no EEVEE engine")
        scene.eevee.taa_render_samples = job.get("samples", 64)
        device = eevee_device()
    scene.render.use_motion_blur = bool(job.get("motion_blur", False))
    w, h = job["size"]
    scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = w, h, 100
    scene.render.fps = job.get("fps", 30)
    scene.render.image_settings.file_format = "PNG"
    scene.view_settings.view_transform = job.get("view", "AgX")
    scene.frame_start, scene.frame_end = 1, job["length"]
    return device


def eevee_device():
    """The GPU EEVEE draws with (Metal, OpenGL or Vulkan, and the device), once Blender has started it."""
    try:
        import gpu  # Blender's GPU module

        return f"EEVEE on {gpu.platform.backend_type_get()}: {gpu.platform.renderer_get()}"
    except Exception:  # noqa: BLE001 - only a label for the report; the render says if the GPU is unusable
        return "EEVEE (device not started yet)"


def main():
    job = job_from_argv()
    clear_scene()
    center, radius, floor = import_model(job["model"], job.get("size_to", 2.0))
    world_hdri(hdri_file(job["hdri"]), job.get("hdri_strength", 1.0), job.get("hdri_rotation", 0))
    if job.get("ground", True):
        ground(floor, radius)
    camera_orbit(center, radius, job)
    device = use_engine(job)
    say(event="ready", ms=round((time.perf_counter() - t_start) * 1000), device=device,
        engine=bpy.context.scene.render.engine, blender=bpy.app.version_string)
    out = Path(job["out"])
    out.mkdir(parents=True, exist_ok=True)
    for n in job["frames"]:
        t0 = time.perf_counter()
        bpy.context.scene.frame_set(n)
        bpy.context.scene.render.filepath = str(out / f"frame_{n:04d}.png")
        bpy.ops.render.render(write_still=True)
        say(event="frame", n=n, ms=round((time.perf_counter() - t0) * 1000), path=bpy.context.scene.render.filepath)
        if n == job["frames"][0] and job["engine"] != "cycles":  # its GPU has started now: name it
            say(event="device", device=eevee_device())
    say(event="done", ms=round((time.perf_counter() - t_start) * 1000))


try:
    main()
except SystemExit as e:
    say(event="error", message=str(e))
    raise
except Exception as e:  # noqa: BLE001 - any fault is reported to the caller on stdout, then Blender exits non-zero
    say(event="error", message=f"{type(e).__name__}: {e}")
    sys.exit(1)
