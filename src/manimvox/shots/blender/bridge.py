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
"""Render a job: {"root", "models", "hdri", "track", "engine", "size", "samples", "frames", "out", ...}.

`models` maps an asset id to a glTF file relative to `root`; they are framed together. `track` holds, for every
frame of the shot (from 1), the camera's [azimuth in degrees, distance as a multiple of the distance that frames the
models whole, elevation in degrees, slide to its right in model radii]. `materials` maps an asset id to the
Principled BSDF inputs that replace its materials (or {"kind": "xray", ...}); `background` is what the camera sees
behind the models (linear RGB, or null for the HDRI); `lamps` are lamps aimed at the models; `focus_track` holds,
for every frame, [from asset, to asset, 0..1] where the depth of field's focus is. Only the frames listed in
`frames` (or given after the job as --frames 1-10,12) are rendered, each to a temporary name and then moved into
place, so a frame in `out` is always whole.

Each event is printed on its own line as `MANIMVOX {json}`, so the caller reads progress and timings from stdout
among Blender's own messages."""
import json
import math
import os
import sys
import time
from pathlib import Path

import bpy
from mathutils import Vector

t_start = time.perf_counter()


def say(**event):
    print("MANIMVOX " + json.dumps(event), flush=True)


def frame_ranges(text):
    """Frames such as 1-10,12 as a list (on a render farm each task renders its own ranges of one job)."""
    frames = []
    for part in text.split(","):
        first, _, last = part.strip().partition("-")
        frames += list(range(int(first), int(last or first) + 1))
    return frames


def job_from_argv():
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if len(args) not in (1, 3) or (len(args) == 3 and args[1] != "--frames"):
        raise SystemExit("usage: blender -b --factory-startup --python bridge.py -- job.json [--frames 1-10,12]")
    job = json.loads(Path(args[0]).read_text(encoding="utf-8"))
    if len(args) == 3:
        job["frames"] = frame_ranges(args[2])
    return job


def clear_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def import_models(models, root, size=2.0):
    """Import each glTF under an empty named after its asset id, all under one holder scaled so that together
    their bounding sphere has radius `size`, resting on the ground: one scale whatever their units (mm, m, km), so
    lights, shadows and clipping behave. Returns the middle, the radius, the floor and each asset's meshes."""
    holder = bpy.data.objects.new("subject", None)
    bpy.context.scene.collection.objects.link(holder)
    parts = {}
    for aid, rel in models.items():
        path = Path(root) / rel
        before = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=str(path))
        objs = [o for o in bpy.data.objects if o not in before]
        meshes = [o for o in objs if o.type == "MESH"]
        if not meshes:
            raise SystemExit(f"{rel}: no mesh in the model")
        asset = bpy.data.objects.new(aid, None)
        bpy.context.scene.collection.objects.link(asset)
        asset.parent = holder
        for o in objs:
            if o.parent is None:
                o.parent = asset
        parts[aid] = meshes
    meshes = [m for ms in parts.values() for m in ms]
    lo, hi = bounds(meshes)
    radius = (hi - lo).length / 2
    if radius <= 0:
        raise SystemExit("the models have no size")
    holder.location = -(lo + hi) / 2 * (size / radius)
    holder.location.z = -lo.z * (size / radius)  # resting on the ground, centred above the origin
    holder.scale = (size / radius,) * 3
    lo, hi = bounds(meshes)
    return (lo + hi) / 2, (hi - lo).length / 2, lo.z, parts


def bounds(meshes):
    """The world-space box around the meshes."""
    bpy.context.view_layer.update()  # world matrices of parented glTF nodes are stale until the scene updates
    corners = [o.matrix_world @ Vector(c) for o in meshes for c in o.bound_box]
    lo = Vector((min(c.x for c in corners), min(c.y for c in corners), min(c.z for c in corners)))
    hi = Vector((max(c.x for c in corners), max(c.y for c in corners), max(c.z for c in corners)))
    return lo, hi


def hdri_file(name, root):
    """A file relative to `root`, or one of the studio-light HDRIs this Blender ships, by name."""
    if name.lower().endswith((".exr", ".hdr")):
        return str(Path(root) / name)
    folder = bpy.utils.system_resource("DATAFILES", path="studiolights/world")
    path = Path(folder) / f"{name}.exr"
    if not path.is_file():
        raise SystemExit(f"this Blender has no studio HDRI named {name!r} (looked in {folder})")
    return str(path)


def world_hdri(path, strength, rotation, background=None):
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
    if background is None:
        links.new(bg.outputs["Background"], out.inputs["Surface"])
        return
    # the HDRI still lights the scene; only the camera sees the plain background behind the models
    plain = nodes.new("ShaderNodeBackground")
    plain.inputs["Color"].default_value = (*background, 1)
    path_ = nodes.new("ShaderNodeLightPath")
    mix = nodes.new("ShaderNodeMixShader")
    links.new(path_.outputs["Is Camera Ray"], mix.inputs["Fac"])
    links.new(bg.outputs["Background"], mix.inputs[1])
    links.new(plain.outputs["Background"], mix.inputs[2])
    links.new(mix.outputs["Shader"], out.inputs["Surface"])


def lamps(center, radius, specs):
    """Lamps aimed at the middle of the models: azimuth 0 is where the camera starts, positive to its right."""
    aim = bpy.data.objects.new("lamp_aim", None)
    bpy.context.scene.collection.objects.link(aim)
    aim.location = center
    for i, spec in enumerate(specs):
        a, e = math.radians(spec["azimuth"]), math.radians(spec["elevation"])
        d = spec["distance"] * radius
        light = bpy.data.lights.new(f"lamp{i}", "AREA" if spec["kind"] == "area" else "SUN")
        light.color = spec["color"]
        light.energy = spec["power"]
        if spec["kind"] == "area":
            light.size = spec["size"] * radius
        else:
            light.angle = math.radians(spec["size"])
        lamp = bpy.data.objects.new(f"lamp{i}", light)
        bpy.context.scene.collection.objects.link(lamp)
        lamp.location = center + Vector((d * math.sin(a) * math.cos(e), -d * math.cos(a) * math.cos(e),
                                         d * math.sin(e)))
        track = lamp.constraints.new("TRACK_TO")
        track.target, track.track_axis, track.up_axis = aim, "TRACK_NEGATIVE_Z", "UP_Y"


def materials(parts, specs):
    """Replace each named asset's materials with the one given."""
    for aid, spec in specs.items():
        mat = bpy.data.materials.new(f"preset_{aid}")
        mat.use_nodes = True
        nodes, links = mat.node_tree.nodes, mat.node_tree.links
        if spec.get("kind") == "xray":
            nodes.clear()
            out = nodes.new("ShaderNodeOutputMaterial")
            facing = nodes.new("ShaderNodeLayerWeight")
            facing.inputs["Blend"].default_value = 0.35
            glow = nodes.new("ShaderNodeEmission")
            glow.inputs["Color"].default_value = (*spec["Color"], 1)
            glow.inputs["Strength"].default_value = spec["Strength"]
            clear = nodes.new("ShaderNodeBsdfTransparent")
            mix = nodes.new("ShaderNodeMixShader")
            links.new(facing.outputs["Facing"], mix.inputs["Fac"])  # see-through face on, glowing at the edges
            links.new(clear.outputs["BSDF"], mix.inputs[1])
            links.new(glow.outputs["Emission"], mix.inputs[2])
            links.new(mix.outputs["Shader"], out.inputs["Surface"])
            if hasattr(mat, "surface_render_method"):  # EEVEE: blended, so what is behind shows through
                mat.surface_render_method = "BLENDED"
            elif hasattr(mat, "blend_method"):
                mat.blend_method = "BLEND"
        else:
            bsdf = nodes["Principled BSDF"]
            for name, value in spec.items():
                if name in bsdf.inputs:  # an input this Blender lacks is left at its default
                    socket = bsdf.inputs[name]
                    socket.default_value = (*value, 1) if isinstance(value, list) and len(socket.default_value) == 4 \
                        else value
        for obj in parts[aid]:
            if obj.type != "MESH":  # parts holds meshes; anything else has no materials to replace
                continue
            obj.data.materials.clear()
            obj.data.materials.append(mat)


def ground(z, radius):
    bpy.ops.mesh.primitive_plane_add(size=radius * 40, location=(0, 0, z))
    plane = bpy.context.object
    mat = bpy.data.materials.new("ground")
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (0.18, 0.18, 0.18, 1)
    bsdf.inputs["Roughness"].default_value = 0.6
    plane.data.materials.append(mat)


def camera(center, radius, parts, job):
    """A camera on a pivot at the middle of the models, keyed on every frame from the track: the pivot turns for
    the azimuth, and the camera moves on the pivot for the distance and the elevation."""
    cam = bpy.data.objects.new("camera", bpy.data.cameras.new("camera"))
    bpy.context.scene.collection.objects.link(cam)
    bpy.context.scene.camera = cam
    cam.data.lens = job.get("lens", 50)
    pivot = bpy.data.objects.new("pivot", None)
    bpy.context.scene.collection.objects.link(pivot)
    pivot.location = center
    cam.parent = pivot
    # far enough that the models' bounding sphere fits the frame's narrower side. Blender fits the sensor width to
    # the frame's longer side (sensor_fit AUTO), so the narrower side sees the sensor scaled by short / long.
    w, h = job["size"]
    cam.data.sensor_fit = "AUTO"
    fov = 2 * math.atan(cam.data.sensor_width / (2 * cam.data.lens) * min(w, h) / max(w, h))
    whole = radius / math.sin(fov / 2) * 1.1  # the whole bounding sphere inside the view, at any lens
    track = job["track"]
    near = min(d for _, d, _, _ in track) * whole
    far = max(d for _, d, _, _ in track) * whole
    # clipping follows the models' size and the camera's nearest and farthest points, so nothing is cut away
    cam.data.clip_start = max(1e-4, max(near - radius, near * 0.05) / 100)
    cam.data.clip_end = (far + radius) * 50
    aim = cam.constraints.new("TRACK_TO")
    aim.target, aim.track_axis, aim.up_axis = pivot, "TRACK_NEGATIVE_Z", "UP_Y"
    bpy.context.preferences.edit.keyframe_new_interpolation_type = "LINEAR"  # the track is already eased
    for n, (azimuth, distance, elevation, slide) in enumerate(track, start=1):
        d, e, a = distance * whole, math.radians(elevation), math.radians(azimuth)
        pivot.rotation_euler = (0, 0, a)
        pivot.keyframe_insert("rotation_euler", frame=n)
        # a slide moves the camera and its aim together, along the camera's right
        pivot.location = center + Vector((math.cos(a), math.sin(a), 0)) * slide * radius
        pivot.keyframe_insert("location", frame=n)
        cam.location = (0, -d * math.cos(e), d * math.sin(e))
        cam.keyframe_insert("location", frame=n)
    dof = job.get("dof")
    if dof:
        target = bpy.data.objects.new("focus", None)
        bpy.context.scene.collection.objects.link(target)
        middles = {aid: sum(bounds(ms), Vector()) / 2 for aid, ms in parts.items()}
        target.location = middles[dof["focus"]]
        for n, (a, b, k) in enumerate(job.get("focus_track") or [], start=1):  # a rack focus moves it
            target.location = middles[a].lerp(middles[b], k)
            target.keyframe_insert("location", frame=n)
        cam.data.dof.use_dof = True
        cam.data.dof.focus_object = target
        cam.data.dof.aperture_fstop = dof["fstop"]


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
    scene.frame_start, scene.frame_end = 1, len(job["track"])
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
    center, radius, floor, parts = import_models(job["models"], job["root"])
    world_hdri(hdri_file(job["hdri"], job["root"]), job.get("hdri_strength", 1.0), job.get("hdri_rotation", 0),
               job.get("background"))
    materials(parts, job.get("materials") or {})
    lamps(center, radius, job.get("lamps") or [])
    if job.get("ground", True):
        ground(floor, radius)
    camera(center, radius, parts, job)
    device = use_engine(job)
    say(event="ready", ms=round((time.perf_counter() - t_start) * 1000), device=device,
        engine=bpy.context.scene.render.engine, blender=bpy.app.version_string)
    out = Path(job["out"])
    out.mkdir(parents=True, exist_ok=True)
    for n in job["frames"]:
        t0 = time.perf_counter()
        bpy.context.scene.frame_set(n)
        path = out / f"{n:05d}.png"
        part = out / f".{n:05d}.part.png"  # the name it is written by, so a cut-short frame is never taken whole
        bpy.context.scene.render.filepath = str(part)
        bpy.ops.render.render(write_still=True)
        os.replace(part, path)
        say(event="frame", n=n, ms=round((time.perf_counter() - t0) * 1000), path=str(path))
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
