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

`models` maps an asset id to a glTF file relative to `root`; they are framed together. `places` maps an asset id
to where it stands: {"size": metres along its longest side or null, "turn": degrees about the vertical, "at": [right,
up, toward the camera] in metres for the middle of its underside, or null for where its file puts it}. `track` holds, for every
frame of the shot (from 1), the camera's [azimuth in degrees, distance as a multiple of the distance that frames the
models whole, elevation in degrees, slide to its right in model radii]. `materials` maps an asset id to the
Principled BSDF inputs that replace its materials (or {"kind": "xray", ...}); `background` is what the camera sees
behind the models (linear RGB, or null for the HDRI); `lamps` are lamps aimed at the models; `focus_track` holds,
for every frame, [from asset, to asset, 0..1] where the depth of field's focus is. `shake` (only with a handheld
move) holds, for every frame, how far the camera is off its aimed place: right, up and back as shares of its distance,
then its turns about those axes in degrees. `motion` maps an asset id to its
clips (one of its glTF animations by index, or a BVH file with its joints paired to the model's bones) and, for every
frame, [which clip, the clip's time in seconds]; `effects` lists effect tracks: {"asset", "kind" (xray or cut),
"parts" (glTF node names, [] for the whole asset), "side" and "fill" (cut) or "color" and "strength" (xray), "track"
(its value on every frame, 0 to 1)}, and emitters: {"asset", "kind": "emit", "parts", "look" (presets.PARTICLES on the
MIT side, and "lives", the shortest and longest life), "window" (the seconds it gives off particles between), "clock"
(the time of every frame), "seed", and "cuts" when the asset has any: for each its "parts", its "side", and its value
in "track" at each of "times"}, and smoke or fire: {"asset", "kind": "fluid", "folder" (of its simulation, relative
to `root`), "steps" (the step to show on every frame, from 1, 0 for none), "left" (how much of it is left, 0 to 1),
"look"}; `births` are times whose entries end each track of `motion` and `placed`, after the
framing ones: when a moving model that gives off particles is read; `still` names each model's first animation, whose first pose it
stands in when no clip plays; `placed` maps an asset id to, for every frame, [turn in degrees,
right, up, toward the camera in subject radii, scale]. Only the frames listed in
`frames` (or given after the job as --frames 1-10,12) are rendered, each to a temporary name and then moved into
place, so a frame in `out` is always whole.

A job with `simulate` draws nothing: it works out the smoke or fire of one effect, {"asset", "parts", "rate" (steps a
second), "steps", "on" (the steps it is given off in, from the first), "jumps" (the steps at which the asset is
suddenly somewhere else than on the one before), "amount", "look" (presets.FLUIDS' flow)}, the asset moving as `motion` and `placed` say on
each step, and writes a volume file for each step and fluid.json to `out`.

Each event is printed on its own line as `MANIMVOX {json}`, so the caller reads progress and timings from stdout
among Blender's own messages."""
import json
import math
import os
import re
import shutil
import sys
import time
from pathlib import Path

import bpy
import numpy
from mathutils import Matrix, Quaternion, Vector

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


HOLDER = "all assets"  # the empty every asset hangs from; no asset id has a space, so none is taken for it


def import_models(models, root, still=None, places=None, size=2.0):
    """Import each glTF under an empty named after its asset id (which its motion moves), through a second empty
    that stands it where `places` says, all under one holder scaled so that together their bounding sphere has radius
    `size`, resting on the ground: one scale whatever their units (mm, m, km), so lights, shadows and clipping
    behave. Returns the middle, the radius, the floor and each asset's meshes."""
    holder = bpy.data.objects.new(HOLDER, None)
    bpy.context.scene.collection.objects.link(holder)
    parts = {}
    for aid, rel in models.items():
        path = Path(root) / rel
        before, actions = set(bpy.data.objects), set(bpy.data.actions)
        imported(path, aid)
        # only what renders: the importer also makes shapes to draw bones with, in a collection it hides
        objs = [o for o in bpy.data.objects if o not in before and rendered(o)]
        meshes = [o for o in objs if o.type == "MESH"]
        if not meshes:
            raise SystemExit(f"{rel}: no mesh in the model")
        NODES[aid] = set(bpy.data.objects) - before  # every object its file made, empties too, for effects' parts
        asset = bpy.data.objects.new(aid, None)
        bpy.context.scene.collection.objects.link(asset)
        asset.parent = holder
        spot = bpy.data.objects.new(f"{aid} place", None)  # where the asset stands; its motion moves `asset`
        bpy.context.scene.collection.objects.link(spot)
        SPOTS[aid] = spot
        spot.parent = asset
        for o in objs:
            if o.parent is None:
                o.parent = spot
        ANIMS[aid] = take_animations(objs, [a for a in bpy.data.actions if a not in actions])
        # the still pose is a nicety: with no one action Blender made for that animation (one that only morphs,
        # say, or an older Blender), the model keeps the importer's own pose
        mine = (still or {}).get(aid)
        if mine and bpy.app.version[:2] >= MOTION_BLENDER and len(find_actions(aid, mine)) == 1:
            pose_from(aid, mine, mine["start"])
        parts[aid] = meshes
        place(spot, meshes, (places or {}).get(aid), rel)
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


NODE = "manimvox_node"  # the glTF node an imported object was made from, by name


def imported(path, aid):
    """Import a glTF so each object is named after its node exactly (Blender adds .001 to a name another object
    has, and the importer keeps no other record): every object already here steps aside under a stand-in name,
    the new ones note their node's name in NODE and take `asset:node` names, which no other import or empty of
    this scene has, and the others take their names back."""
    aside = {}
    for k, o in enumerate(list(bpy.data.objects)):
        aside[o] = o.name
        o.name = f"~{k}"
    before = set(bpy.data.objects)
    try:
        bpy.ops.import_scene.gltf(filepath=str(path))
    finally:
        new = [o for o in bpy.data.objects if o not in before]
        for k, o in enumerate(new):
            o[NODE] = o.name
            o.name = f"~new{k}"
        for o, name in aside.items():
            o.name = name
        for o in new:
            o.name = f"{aid}:{o[NODE]}"


def place(spot, meshes, where, rel):
    """Scale the model so its longest side is `size` metres and turn it about the vertical, then move it so the
    middle of its underside is `at` (right is +X, up +Z, toward the camera -Y), or, with no `at`, where it was in
    its file."""
    if not where:
        return
    lo, hi = bounds(meshes)
    if where.get("at"):
        right, up, toward = where["at"]
        goal = Vector((right, -toward, up))
    else:
        goal = Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, lo.z))
    if where.get("size"):
        longest = max(hi - lo)
        if longest <= 0:
            raise SystemExit(f"{rel}: the model has no size")
        spot.scale = (where["size"] / longest,) * 3
    # the middle of its underside as it faces in its file, then turned with it: a turn of 30 degrees moves that
    # point, not the middle of the box around the turned model
    lo, hi = bounds(meshes)
    mid = Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, lo.z))
    turn = math.radians(where.get("turn") or 0)
    spot.rotation_euler = (0, 0, turn)
    spot.location = goal - Matrix.Rotation(turn, 3, "Z") @ mid


def unplaced(bake, job):
    """bake(job) with every model as its file stands it: a BVH is fitted to the skeleton in the world, so a place's
    turn there would be undone limb by limb. The bake keys each part in its parent's frame, so the places, put back
    after, carry the motion with them."""
    kept = {aid: spot.matrix_basis.copy() for aid, spot in SPOTS.items()}
    for spot in SPOTS.values():
        spot.matrix_basis = Matrix.Identity(4)
    bpy.context.view_layer.update()
    try:
        return bake(job)
    finally:
        for aid, m in kept.items():
            SPOTS[aid].matrix_basis = m
        bpy.context.view_layer.update()


def rendered(o):
    return (o.name in bpy.context.scene.objects and not o.hide_render and o.visible_get()
            and not any(c.hide_render for c in o.users_collection))


NODES = {}  # asset id -> the objects its import made
SPOTS = {}  # asset id -> the empty that stands it where the shot places it
ANIMS = {}  # asset id -> {"objects", "actions" (the ones its import made), "slots": {object: {action name: slot}}}


def take_animations(objs, actions):
    """Note which objects each imported animation moves (from the importer's NLA strips, with their action slots),
    then take the animations off, so a model stands still unless the shot plays one of them. Shape-key (morph)
    animation is taken off too, and never played: a model that morphs stands in its first shape."""
    slots = {}
    for o in objs:
        keys = getattr(o.data, "shape_keys", None) if o.type == "MESH" else None
        if keys is not None and keys.animation_data is not None:
            for track in list(keys.animation_data.nla_tracks):
                keys.animation_data.nla_tracks.remove(track)
            keys.animation_data.action = None
    for o in objs:
        ad = o.animation_data
        if ad is None:
            continue
        mine = slots.setdefault(o.name, {})
        if ad.action is not None:
            mine[ad.action.name] = getattr(ad, "action_slot", None)
        for track in list(ad.nla_tracks):
            for strip in track.strips:
                if strip.action is not None:
                    mine.setdefault(strip.action.name, getattr(strip, "action_slot", None))
            ad.nla_tracks.remove(track)
        ad.action = None
    return {"objects": objs, "actions": actions, "slots": slots}


def pose_from(aid, clip, seconds):
    """Pose the asset's model as the glTF animation `clip` has it at `seconds` of its own time, and return the
    objects it moved (each with its action still on); the caller takes the actions off or keeps them."""
    anims = ANIMS[aid]
    action = clip_action(aid, clip)
    movers = [o for o in anims["objects"] if action.name in anims["slots"].get(o.name, {})]
    for o in movers:
        o.animation_data.action = action
        slot = anims["slots"][o.name][action.name]
        if slot is not None:
            o.animation_data.action_slot = slot
    lo, hi = action.frame_range
    span = clip["end"] - clip["start"]
    set_frame(lo + (seconds - clip["start"]) / span * (hi - lo) if span > 0 else lo)
    for o in movers:  # the pose stays on the objects once the action is off
        o.animation_data.action = None
    return movers


def moved_by(aid, clip):
    """What the glTF animation has channels for: objects by name, and bones as (armature, bone)."""
    action, slots, out = clip_action(aid, clip), ANIMS[aid]["slots"], set()
    for name, mine in slots.items():
        slot = mine.get(action.name)
        bags = [s.channelbag(slot) for layer in action.layers for s in layer.strips] if slot is not None else []
        for curve in (c for bag in bags if bag for c in bag.fcurves):
            bone = re.match(r'pose\.bones\["((?:[^"\\]|\\.)*)"\]', curve.data_path)
            out.add((name, bpy.utils.unescape_identifier(bone[1])) if bone else name)
    return out


MOTION_BLENDER = (4, 4)  # its glTF importer makes one action per animation, named after it, with a slot per object


def find_actions(aid, clip):
    """Every action of the asset that could be the one the importer made for `clip` (see clip_action)."""
    want = clip["name"] or f"Anim_{clip['play']}"
    actions = ANIMS[aid]["actions"]
    base = re.escape(re.sub(r"\.\d+$", "", want))
    return [a for a in actions if a.name == want] or [a for a in actions if re.fullmatch(base + r"\.\d{3,}", a.name)]


def clip_action(aid, clip):
    """The action the importer made for the glTF animation `clip` names: by its name (Blender calls an unnamed one
    Anim_N, N its place in the file). A name another model's action already took gets a number (Walk.001; a name
    ending in one, Run.1, gets a new one), so that form counts only when no action has the name itself and only one
    has that form. The shot's check refuses a model with two animations of one name."""
    if bpy.app.version[:2] < MOTION_BLENDER:
        raise SystemExit(f"playing a model's animations needs Blender {'.'.join(map(str, MOTION_BLENDER))} or "
                         f"later; this is {bpy.app.version_string}")
    want, actions, found = clip["name"] or f"Anim_{clip['play']}", ANIMS[aid]["actions"], find_actions(aid, clip)
    if len(found) != 1:
        raise SystemExit(f"{aid}: Blender made {'no' if not found else 'more than one'} action for the model's "
                         f"animation {want} ({', '.join(a.name for a in actions) or 'none'})")
    return found[0]


def set_frame(frame):
    whole = math.floor(frame)
    bpy.context.scene.frame_set(int(whole), subframe=frame - whole)


def matrix_keys(target, matrix, prev, n):
    """Set `target` (an object or a pose bone) to `matrix` and key it at frame n, the quaternion on the side of
    `prev` so it turns the short way between frames. Returns the quaternion."""
    loc, rot, scale = matrix.decompose()
    if prev is not None and rot.dot(prev) < 0:
        rot = -rot
    target.rotation_mode = "QUATERNION"
    target.location, target.rotation_quaternion, target.scale = loc, rot, scale
    for path in ("location", "rotation_quaternion", "scale"):
        target.keyframe_insert(path, frame=n)
    return rot


def retargeter(aid, clip, root):
    """A function of no arguments that poses the model's skeleton as the BVH figure stands now, returning each
    bone's pose relative to its rest: every paired bone turns, in the world, as its joint has turned from its own
    rest; the root bone also moves as the root joint has since the clip's first frame, scaled by the two figures'
    heights. The two rest poses differ (a T-pose and legs apart, say), so each bone first turns from its own rest to
    point where its joint points at rest, toward the next paired joint down the limb."""
    before = set(bpy.data.objects)
    bpy.ops.import_anim.bvh(filepath=str(Path(root) / clip["bvh"]), use_fps_scale=False, update_scene_fps=False,
                            update_scene_duration=False)
    src = next(o for o in bpy.data.objects if o not in before and o.type == "ARMATURE")
    src.rotation_euler.z += math.radians(clip.get("face", 0.0))
    arms = [o for o in ANIMS[aid]["objects"] if o.type == "ARMATURE"]
    if not arms:
        raise SystemExit(f"{aid}: the model has no armature to put {clip['bvh']} on")
    # the armature that holds the paired bones (the shot's check keeps them to one skeleton)
    dst = max(arms, key=lambda arm: sum(b in arm.data.bones for _, b in clip["bones"]))
    lost = [f"{j} -> {b}" for j, b in clip["bones"] if b not in dst.data.bones or j not in src.data.bones]
    if lost:  # Blender named a bone or joint otherwise than the files do (a duplicate gets .001, say)
        raise SystemExit(f"{aid}: Blender has no bone or joint of these pairs: {', '.join(lost)} (the model's bones "
                         f"in Blender: {', '.join(b.name for b in dst.data.bones)})")
    pairs = {b: j for j, b in clip["bones"]}
    bpy.context.view_layer.update()
    turn = lambda o: o.matrix_world.to_3x3().normalized().to_quaternion()
    q_src, q_dst = turn(src), turn(dst)
    rest_src = {j: q_src @ src.data.bones[j].matrix_local.to_quaternion() for j in pairs.values()}
    bones = sorted(dst.data.bones, key=lambda b: len(b.parent_recursive))
    head = lambda arm, bone: arm.matrix_world @ arm.data.bones[bone].head_local
    align = {}
    for b in bones:
        below = [c for c in b.children_recursive if c.name in pairs and b.name in pairs
                 and src.data.bones[pairs[c.name]] in src.data.bones[pairs[b.name]].children_recursive]
        # the nearest paired bone down the limb; where it forks (hips, chest), the one going up the body
        near = [c for c in below if not any(p in below for p in c.parent_recursive)]
        if near:
            c = max(near, key=lambda c: head(dst, c.name).z)
            to_dst = head(dst, c.name) - head(dst, b.name)
            to_src = head(src, pairs[c.name]) - head(src, pairs[b.name])
            align[b.name] = to_dst.rotation_difference(to_src) if to_dst.length and to_src.length else Quaternion()
        else:  # an end bone, or one not paired: turned as the bone above it
            align[b.name] = align[b.parent.name] if b.parent else Quaternion()
    rest = {b.name: b.matrix_local.copy() for b in bones}
    rel_rest = {b.name: rest[b.parent.name].inverted() @ rest[b.name] if b.parent else rest[b.name] for b in bones}
    root_joint = src.data.bones[0].name if src.data.bones else None
    root_bone = next((b for b, j in pairs.items() if j == root_joint), None)
    ratio = 1.0
    if root_bone:
        floor_src = min((src.matrix_world @ b.head_local).z for b in src.data.bones)
        floor_dst = min((dst.matrix_world @ b.head_local).z for b in dst.data.bones)
        h_src = (src.matrix_world @ src.data.bones[root_joint].head_local).z - floor_src
        h_dst = (dst.matrix_world @ dst.data.bones[root_bone].head_local).z - floor_dst
        ratio = h_dst / h_src if h_src > 1e-6 else 1.0
        # the root moves from where it stands on the clip's first frame (a BVH's frames hold its height, which its
        # rest pose does not), so the model starts where it stands
        bpy.context.scene.frame_set(1)
        first_head_src = src.matrix_world @ src.pose.bones[root_joint].head
    to_dst = dst.matrix_world.inverted().to_3x3()

    def pose():
        posed, out = {}, {}
        for b in bones:
            parent = b.parent.name if b.parent else None
            inherited = (posed[parent] @ rel_rest[b.name]) if parent else rest[b.name]
            if b.name in pairs:
                j = pairs[b.name]
                now = q_src @ src.pose.bones[j].matrix.to_quaternion()
                q = q_dst.inverted() @ (now @ rest_src[j].inverted()) @ align[b.name] @ q_dst \
                    @ rest[b.name].to_quaternion()
            else:
                q = inherited.to_quaternion()
            head = inherited.translation.copy()
            if b.name == root_bone:
                moved = src.matrix_world @ src.pose.bones[root_joint].head - first_head_src
                head = inherited.translation + to_dst @ (moved * ratio)  # under any bone above it, as posed
            posed[b.name] = Matrix.LocRotScale(head, q, None)
            local = posed[b.name] if parent is None else posed[parent].inverted() @ posed[b.name]
            out[b.name] = rel_rest[b.name].inverted() @ local
        return {dst.name: out}

    return src, pose


def target(key):
    """What a pose is for: an object by its name, or a bone as (armature name, bone name)."""
    return bpy.data.objects[key] if isinstance(key, str) else bpy.data.objects[key[0]].pose.bones[key[1]]


def bake_motion(job):
    """Play each asset's clips on the shot's frames: for every frame, pose the model from the clip at its time,
    note the pose, then key the notes as the model's own animation (linear, the clip already gives the motion).
    Entries from `framing_from` on are the framing times (see framed), then the births (see emit): noted, not keyed,
    and returned, one {target: matrix} for each."""
    framing = []
    for aid, spec in sorted((job.get("motion") or {}).items()):
        extra, bvh, mine = [], {}, {}
        # as the model came in: each pose starts from here, so it holds nothing of the one worked out before it
        came = {o.name: o.matrix_basis.copy() for o in ANIMS[aid]["objects"]}
        came.update({(o.name, p.name): p.matrix_basis.copy() for o in ANIMS[aid]["objects"] if o.type == "ARMATURE"
                     for p in o.pose.bones})
        for k, clip in enumerate(spec["clips"]):
            if "bvh" in clip:
                figure, bvh[k] = retargeter(aid, clip, job["root"])
                extra.append(figure)
            else:
                mine[k] = moved_by(aid, clip)

        def noted(k, seconds, aid=aid, spec=spec, bvh=bvh, mine=mine, came=came):
            """The pose the clip gives at that time, for each object and bone it moves."""
            clip, note = spec["clips"][k], {}
            if k in bvh:
                set_frame(1 + seconds / clip["frame_time"])
                bpy.context.view_layer.update()
                for arm, bones in bvh[k]().items():
                    note.update({(arm, name): m for name, m in bones.items()})
            else:
                for key, m in came.items():
                    target(key).matrix_basis = m
                pose_from(aid, clip, seconds)
                note.update({key: target(key).matrix_basis.copy() for key in mine[k]})
            return note
        notes = [noted(k, seconds) for k, seconds in spec["track"]]
        # every object or bone any clip moves is keyed on every frame: where the clip playing leaves it alone it
        # keeps the pose the last clip to move it left it in (or, before one first does, that one's first), so it
        # never drifts between clips; worked out from the clips, so a frame drawn alone has it too
        if len(spec["clips"]) > 1:
            ends = [[noted(k, s) for s in both] for k, both in enumerate(spec["ends"])]
            for (k, _), note in zip(spec["track"], notes):
                for first, _ in reversed(ends[k + 1:]):
                    note.update({key: m for key, m in first.items() if key not in ends[k][0]})
                for _, last in ends[:k]:
                    note.update({key: m for key, m in last.items() if key not in ends[k][0]})
        for o in extra:
            bpy.data.objects.remove(o)
        drawn = job.get("framing_from", len(notes))
        prev = {}
        for n, note in enumerate(notes[:drawn], start=1):
            for key, m in note.items():
                prev[key] = matrix_keys(target(key), m, prev.get(key), n)
        framing = [{**a, **b} for a, b in zip(framing, notes[drawn:])] if framing else notes[drawn:]
    return framing


def place_assets(job, parts, radius):
    """Turn, move and scale each asset whose `placed` track says so, about the middle of its own meshes: the turn
    about the vertical, the move along the camera's first right, up and toward, in subject radii. Like bake_motion,
    keys the frames' entries and returns the framing ones."""
    holder = bpy.data.objects[HOLDER]
    to_holder = holder.matrix_world.inverted()
    framing = []
    for aid, track in sorted((job.get("placed") or {}).items()):
        asset = bpy.data.objects[aid]
        lo, hi = bounds(parts[aid])
        middle = to_holder @ ((lo + hi) / 2)
        unit = radius / holder.scale.x  # one subject radius, in the holder's units
        drawn = job.get("framing_from", len(track))
        mats = [Matrix.Translation(middle + Vector((right, -toward, up)) * unit)
                @ Quaternion((0, 0, 1), math.radians(turn)).to_matrix().to_4x4()
                @ Matrix.Scale(scale, 4) @ Matrix.Translation(-middle)
                for turn, right, up, toward, scale in track]
        # keyed as an angle about the vertical, not a quaternion, so a turn of more than half a circle between two
        # frames still turns all the way
        asset.rotation_mode = "XYZ"
        for n, (m, (turn, *_rest, scale)) in enumerate(zip(mats[:drawn], track), start=1):
            asset.location, asset.rotation_euler, asset.scale = m.to_translation(), (0, 0, math.radians(turn)), \
                (scale,) * 3
            for path in ("location", "rotation_euler", "scale"):
                asset.keyframe_insert(path, frame=n)
        mine = [{aid: m} for m in mats[drawn:]]
        framing = [{**a, **b} for a, b in zip(framing, mine)] if framing else mine
    return framing


def framed(center, radius, parts, poses):
    """The middle and radius the camera frames: the models' bounding sphere as the shot starts, or, when a pose of
    `poses` (the framing times over the whole shot, from bake_motion and place_assets) takes a vertex out of it, the
    sphere around every place the models go, so nothing walks, moves or grows out of the frame; and the lowest any
    model goes (None with no poses)."""
    if not poses:
        return center, radius, None
    meshes = [m for ms in parts.values() for m in ms]
    seen = []  # only in these poses, the first of them as the shot opens: the pose they stand in now is a drawn frame's
    for pose in poses:
        pose_as(pose)
        seen.append(points(meshes).astype(numpy.float32))  # half the memory: there may be a lot of them
    bpy.context.scene.frame_set(1)  # the keyed poses again
    ends = numpy.array([(at.min(axis=0), at.max(axis=0)) for at in seen], dtype=float)
    lowest, highest = ends[:, 0].min(axis=0), ends[:, 1].max(axis=0)
    low = float(lowest[2])  # the lowest any model goes, for the ground

    def reach(middle):  # a pose at a time, for the memory too
        off = (at - middle.astype(numpy.float32) for at in seen)
        return max(float(numpy.einsum("ij,ij->i", v, v).max()) for v in off) ** 0.5
    if reach(numpy.array(center)) <= radius * 1.001:
        return center, radius, low
    middle = (lowest + highest) / 2
    return Vector(middle), reach(middle), low


def points(meshes):
    """Every vertex of the meshes in the world, as they are drawn now (a skinned mesh where its skeleton puts it)."""
    graph = bpy.context.evaluated_depsgraph_get()
    out = []
    for o in meshes:
        shown = o.evaluated_get(graph)
        bends = o.modifiers or o.data.shape_keys or o.parent_type == "ARMATURE"
        mesh = shown.to_mesh() if bends else o.data  # one that only moves as a whole needs no copy: far quicker
        co = numpy.empty(len(mesh.vertices) * 3, dtype=numpy.float32)
        mesh.vertices.foreach_get("co", co)
        if bends:
            shown.to_mesh_clear()
        m = numpy.array(shown.matrix_world)
        out.append(co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3])
    return numpy.concatenate(out) if out else numpy.zeros((0, 3))


def bounds(meshes):
    """The world-space box around the meshes, as they are drawn: a skinned mesh where its skeleton puts it."""
    bpy.context.view_layer.update()  # world matrices of parented glTF nodes are stale until the scene updates
    graph = bpy.context.evaluated_depsgraph_get()
    shown = [o.evaluated_get(graph) for o in meshes]
    corners = [o.matrix_world @ Vector(c) for o in shown for c in o.bound_box]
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
            links.new(xray_shader(nodes, links, spec["Color"], spec["Strength"]), out.inputs["Surface"])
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


def xray_shader(nodes, links, color, strength):
    """The X-ray glow's nodes in a material: see-through face on, glowing at the edges. Returns its shader output."""
    facing = nodes.new("ShaderNodeLayerWeight")
    facing.inputs["Blend"].default_value = 0.35
    glow = nodes.new("ShaderNodeEmission")
    glow.inputs["Color"].default_value = (*color, 1)
    glow.inputs["Strength"].default_value = strength
    clear = nodes.new("ShaderNodeBsdfTransparent")
    mix = nodes.new("ShaderNodeMixShader")
    links.new(facing.outputs["Facing"], mix.inputs["Fac"])
    links.new(clear.outputs["BSDF"], mix.inputs[1])
    links.new(glow.outputs["Emission"], mix.inputs[2])
    return mix.outputs["Shader"]


SIDES = {"front": (1, -1), "back": (1, 1), "left": (0, -1), "right": (0, 1), "top": (2, 1), "bottom": (2, -1)}


def effects(job, parts, radius, poses, born, floor):
    """Key each effect track on the frames: an X-ray fade or a cut, on an asset or the parts of it named. Emitters
    come first: they read the models' surfaces before a cut changes them."""
    every = job.get("effects") or []
    rides = {}  # each cut's meshes and where they go, for the cut and for what is given off them
    for fx in every:
        if fx["kind"] == "cut":
            meshes, clip = chosen(fx["asset"], fx["parts"], parts), fx["asset"] in (job.get("motion") or {})
            rides[(fx["asset"], *fx["parts"])] = \
                meshes, clip, riding(bpy.data.objects[fx["asset"]], meshes, len(fx["track"]), poses if clip else [])
    for fx in every:
        if fx["kind"] == "emit":
            moving = fx["asset"] in {**(job.get("motion") or {}), **(job.get("placed") or {})}
            cuts = [(c, *rides[(fx["asset"], *c["parts"])]) for c in fx.get("cuts") or []]
            emit(fx, chosen(fx["asset"], fx["parts"], parts), radius,
                 (poses[0], born, job["births"]) if moving and born else ({}, [], []), floor, job["frames"], cuts)
        elif fx["kind"] == "fluid":
            FLUIDS.append(fluid(fx, Path(job["root"]) / fx["folder"]))
    for fx in every:
        if fx["kind"] in ("emit", "fluid"):
            continue
        meshes = chosen(fx["asset"], fx["parts"], parts)
        if fx["kind"] == "xray":
            fade(fx, meshes)
        else:
            cut(fx, meshes, rides[(fx["asset"], *fx["parts"])][2])


def chosen(aid, names, parts):
    """The asset's meshes at or under the glTF nodes named (by the name each object noted when imported); all of
    them when none are named."""
    if not names:
        return parts[aid]
    mine = set(parts[aid])
    out = []
    for name in names:
        found = [m for o in bpy.data.objects if o in NODES[aid] and o.get(NODE) == name
                 for m in [o, *o.children_recursive] if m in mine]
        if not found:
            raise SystemExit(f"{aid}: no drawn mesh is at or under the part {name}")
        out += [m for m in found if m not in out]
    return out


def emit(fx, meshes, radius, poses, floor, frames, cuts):
    """Give off particles from the meshes. Where one is follows from its age alone (see drift), so any frame can be
    drawn by itself: it leaves the place the surface had when it was born (see surface, for `poses` and `cuts`).
    Only those that show on `frames`, the ones this Blender draws, are made."""
    look, (a, b) = fx["look"], fx["window"]
    n = int(look["rate"] * (b - a))
    if n < 1:
        return
    rng = numpy.random.default_rng(fx["seed"])
    birth = a + (numpy.arange(n) + rng.random(n)) * (b - a) / n
    life = look["life"] * rng.uniform(*look["lives"], n)
    size = look["size"] * radius * rng.uniform(0.6, 1.4, n)
    phase = rng.uniform(0, 2 * math.pi, n)
    way = rng.normal(size=(n, 3))
    way /= numpy.linalg.norm(way, axis=1, keepdims=True)
    force, pick, uv = rng.uniform(0.4, 1.0, (n, 1)), rng.random(n), rng.random((n, 2))
    # only those in the air on some frame drawn, a little either way for motion blur; left out only now, so which
    # frames are drawn changes nothing about the rest
    clock = numpy.sort(numpy.array([fx["clock"][n - 1] for n in frames], dtype=float))
    near = clock[numpy.minimum(numpy.searchsorted(clock, birth - 0.1), len(clock) - 1)]
    seen = (near >= birth - 0.1) & (near <= birth + life + 0.1)
    if not seen.any():
        return
    birth, life, size, phase, way, force, pick, uv = (v[seen] for v in (birth, life, size, phase, way, force, pick, uv))
    if look["above"]:
        def around(at):
            lo, hi = at.min(axis=0), at.max(axis=0)
            return numpy.append((lo + hi) / 2, lo[2])[None]
        middle, reach = follow(meshes, poses, birth, around), look["above"] * radius
        # at any height, not all from the top, so it shows as soon as it begins
        low, top = middle[:, 3], middle[:, 2] + reach
        start = numpy.column_stack([middle[:, :2] + (uv * 2 - 1) * reach, low + pick * (top - low)])
        off = numpy.zeros_like(start)
    else:
        kept, start, off = surface(meshes, poses, birth, pick, uv, fx["asset"], cuts)
        if not kept.any():
            return
        birth, life, size, phase, way, force = (v[kept] for v in (birth, life, size, phase, way, force))
    speed = (off * look["speed"] + way * look["spread"] + numpy.array([0, 0, look["lift"]])) * force * radius
    drift(fx, radius, floor, start, speed, birth, life, size, phase)


def pose_as(pose):
    """Stand the models in one of the poses bake_motion and place_assets return."""
    for key, m in pose.items():
        target(key).matrix_basis = m
    bpy.context.view_layer.update()


def follow(meshes, poses, birth, read):
    """What `read` makes of the meshes' vertices as each particle is born, between the poses either side of it: a
    row for each. `read` returns a row for each particle, or one for all; `poses` is the pose the shot opens in, those
    at the births' times, and these times (see engines._births; none for a model that never moves)."""
    opening, born, times = poses
    times = numpy.array(times)
    after = numpy.clip(numpy.searchsorted(times, birth, side="right"), 1, max(len(times) - 1, 1))
    wanted = {*after.tolist(), *(after - 1).tolist()}  # only the poses either side of a birth: a heavy one is slow
    out = before = None
    for k, pose in enumerate(born or [opening]):  # two at a time: all of them may not fit in memory
        if k not in wanted:
            continue
        pose_as(pose)
        now = read(points(meshes))
        if out is None:
            out = numpy.array(numpy.broadcast_to(now, (len(birth), now.shape[1])))
        else:
            here = numpy.flatnonzero(after == k)
            share = numpy.clip((birth[here] - times[k - 1]) / (times[k] - times[k - 1]), 0, 1)[:, None]
            old, new = (v[here] if len(v) > 1 else v for v in (before, now))
            out[here] = old * (1 - share) + new * share
        before = now
    bpy.context.scene.frame_set(1)  # the keyed poses again
    return out


def triangles(meshes):
    """The meshes' triangles as they are drawn now, by the vertices `points` gives; for each, which way round it runs
    (-1 for a mirrored part's) and which of the meshes it is of."""
    graph, tris, sides, whose, base = bpy.context.evaluated_depsgraph_get(), [], [], [], 0
    for k, o in enumerate(meshes):
        shown = o.evaluated_get(graph)
        mesh = shown.to_mesh()
        mesh.calc_loop_triangles()
        # a mirrored part's triangles run the other way round
        sides += [-1.0 if shown.matrix_world.determinant() < 0 else 1.0] * len(mesh.loop_triangles)
        whose += [k] * len(mesh.loop_triangles)
        t = numpy.empty(len(mesh.loop_triangles) * 3, dtype=numpy.int32)
        mesh.loop_triangles.foreach_get("vertices", t)
        tris.append(t.reshape(-1, 3) + base)
        base += len(mesh.vertices)
        shown.to_mesh_clear()
    return numpy.concatenate(tris), numpy.array(sides), numpy.array(whose)


def surface(meshes, poses, birth, pick, uv, aid, cuts):
    """A place on the meshes for each particle as it is born, and the way straight off it there: `pick` chooses a
    triangle, larger ones more often, and `uv` a point in it. First, which particles there are: none come off what
    one of the `cuts` has taken away by then."""
    tris, sides, whose = triangles(meshes)
    pose_as(poses[0])  # not the frame drawn, whose triangles may be stretched otherwise
    at = points(meshes)
    p, q, r = (at[tris[:, k]] for k in range(3))
    area = numpy.cumsum(numpy.linalg.norm(numpy.cross(q - p, r - p), axis=1))
    if not len(area) or area[-1] <= 0:
        raise SystemExit("emit: the asset has no surface to give particles off")
    those = numpy.minimum(numpy.searchsorted(area, pick * area[-1]), len(tris) - 1)
    u, v = numpy.where(uv.sum(axis=1, keepdims=True) > 1, 1 - uv, uv).T[..., None]
    mine, side, whose = tris[those], sides[those][:, None], whose[those]
    asset = bpy.data.objects[aid]

    def spot(c):
        return c[:, 0] + (c[:, 1] - c[:, 0]) * u + (c[:, 2] - c[:, 0]) * v

    def read(at):
        """The corners of each one's triangle, and how far along each cut's axis it is from the middle the cut rides
        with (see cut)."""
        out = [at[mine].reshape(len(mine), 9)]
        if cuts:
            m = numpy.array(asset.matrix_world.inverted())
            own = spot(at[mine]) @ m[:3, :3].T + m[:3, 3]
        for cut_, others, clip, (middles, *_) in cuts:
            axis = SIDES[cut_["side"]][0]
            middle = in_asset(asset, others).mean(axis=0) if clip else middles[0]
            out.append(own[:, [axis]] - middle[axis])
        return numpy.hstack(out)
    got = follow(meshes, poses, birth, read)
    c, kept = got[:, :9].reshape(-1, 3, 3), numpy.ones(len(birth), dtype=bool)
    for along, (cut_, others, _, (_, low, high)) in zip(got[:, 9:].T, cuts):
        axis, sign = SIDES[cut_["side"]]
        edge = cut_at(numpy.interp(birth, cut_["times"], cut_["track"]), low, high, axis, sign)
        past = along < edge if sign < 0 else along > edge
        kept &= ~(past & numpy.isin(whose, [k for k, o in enumerate(meshes) if o in others]))
    off = numpy.cross(c[:, 1] - c[:, 0], c[:, 2] - c[:, 0]) * side
    off /= numpy.maximum(numpy.linalg.norm(off, axis=1, keepdims=True), 1e-12)
    return kept, spot(c)[kept], off[kept]


def landing(z, up, fall, drag, low, life):
    """The age at which each particle comes down to the height `low`, or past its life if it never does."""
    def height(age):
        return z[:, None] + fall * age + (up[:, None] - fall) * (1 - numpy.exp(-drag * age)) / drag - low[:, None]
    ages = numpy.linspace(0, 1, 97)[None] * life[:, None]
    under = height(ages) <= 0
    under[:, 0] = False
    first = numpy.argmax(under, axis=1)
    lands = first > 0
    row = numpy.arange(len(z))
    a, b = ages[row, numpy.maximum(first - 1, 0)], ages[row, first]
    for _ in range(20):
        m = (a + b) / 2
        down = height(m[:, None])[:, 0] <= 0
        a, b = numpy.where(down, a, m), numpy.where(down, m, b)
    return numpy.where(lands, b, life * 2)


class Sums:
    """Geometry nodes written as sums: each method adds a node and returns its output."""

    def __init__(self, tree):
        self.tree = tree

    def node(self, kind, *inputs, out=0, **settings):
        n = self.tree.nodes.new(kind)
        for k, v in settings.items():
            setattr(n, k, v)
        for k, v in enumerate(inputs):
            if isinstance(v, bpy.types.NodeSocket):
                self.tree.links.new(v, n.inputs[k])
            elif v is not None:
                n.inputs[k].default_value = v
        return n.outputs[out]

    def math(self, op, *v):
        return self.node("ShaderNodeMath", *v, operation=op)

    def vec(self, op, *v):
        return self.node("ShaderNodeVectorMath", *v, operation=op, out=1 if op in ("DOT_PRODUCT", "LENGTH") else 0)

    def scale(self, v, by):
        n = self.tree.nodes.new("ShaderNodeVectorMath")
        n.operation = "SCALE"
        self.tree.links.new(v, n.inputs[0])
        if isinstance(by, bpy.types.NodeSocket):
            self.tree.links.new(by, n.inputs["Scale"])
        else:
            n.inputs["Scale"].default_value = by
        return n.outputs[0]

    def named(self, name, kind):
        n = self.tree.nodes.new("GeometryNodeInputNamedAttribute")
        n.data_type = kind
        n.inputs[0].default_value = name
        return next(o for o in n.outputs if o.enabled)


def drift(fx, radius, floor, start, speed, birth, life, size, phase):
    """One mesh of every particle, a small ball each, that geometry nodes put in place from the time: with drag k and
    a steady fall f, a particle that left p at speed v is at p + f t + (v - f) (1 - e^-kt) / k after t seconds. The
    time is keyed on every frame, so motion blur sees the moments between frames too."""
    look, count = fx["look"], len(start)
    lands = life * 2  # never
    if floor is not None:
        start[:, 2] = numpy.maximum(start[:, 2], floor + size)
    if floor is not None and look["fall"] < 0:  # it comes to rest where it reaches the ground
        lands = landing(start[:, 2], speed[:, 2], look["fall"] * radius, look["drag"], floor + size, life)
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=look["sides"], radius=1)
    ball = bpy.context.object
    form = numpy.array([v.co for v in ball.data.vertices])
    faces = numpy.array([p.vertices for p in ball.data.polygons])
    bpy.data.objects.remove(ball)
    mesh = bpy.data.meshes.new("particles")
    ids = (faces[None] + numpy.arange(count)[:, None, None] * len(form)).reshape(-1, 3)
    mesh.vertices.add(count * len(form))
    mesh.loops.add(ids.size)
    mesh.polygons.add(len(ids))
    mesh.loops.foreach_set("vertex_index", ids.ravel())
    mesh.polygons.foreach_set("loop_start", numpy.arange(0, ids.size, 3))
    mesh.polygons.foreach_set("use_smooth", numpy.ones(len(ids), dtype=bool))
    mesh.vertices.foreach_set("co", numpy.repeat(start, len(form), axis=0).ravel())
    for name, v in {"speed": speed, "birth": birth, "life": life, "size": size, "phase": phase,
                    "lands": lands}.items():
        kind, field = ("FLOAT_VECTOR", "vector") if v.ndim == 2 else ("FLOAT", "value")
        mesh.attributes.new(name, kind, "POINT").data.foreach_set(field, numpy.repeat(v, len(form), axis=0)
                                                                  .astype(numpy.float32).ravel())
    mesh.attributes.new("form", "FLOAT_VECTOR", "POINT").data.foreach_set(
        "vector", numpy.tile(form, (count, 1)).astype(numpy.float32).ravel())
    mesh.update(calc_edges=True)
    o = bpy.data.objects.new("particles", mesh)
    bpy.context.scene.collection.objects.link(o)
    o.visible_shadow = False  # specks this small only speckle what is behind them

    tree = bpy.data.node_groups.new("particles", "GeometryNodeTree")
    for way in ("INPUT", "OUTPUT"):
        tree.interface.new_socket("Geometry", in_out=way, socket_type="NodeSocketGeometry")
    s = Sums(tree)
    now = tree.nodes.new("ShaderNodeValue").outputs[0]
    for frame, t in enumerate(fx["clock"], start=1):
        now.default_value = t
        now.keyframe_insert("default_value", frame=frame)
    lasts, big = s.named("life", "FLOAT"), s.named("size", "FLOAT")
    age = s.math("MINIMUM", s.math("MAXIMUM", s.math("SUBTRACT", now, s.named("birth", "FLOAT")), 0.0), lasts)
    share = s.math("DIVIDE", age, lasts)
    # it grows from nothing as it is born and shrinks to nothing as it ends
    there = s.math("MINIMUM", s.math("MINIMUM", s.math("MULTIPLY", share, 12.0), 1.0),
                   s.math("MULTIPLY", s.math("SUBTRACT", 1.0, share), 5.0))
    flown = s.math("MINIMUM", age, s.named("lands", "FLOAT"))
    fall = (0.0, 0.0, look["fall"] * radius)
    over = s.vec("SUBTRACT", s.named("speed", "FLOAT_VECTOR"), fall)  # its speed over the steady one
    left = s.math("EXPONENT", s.math("MULTIPLY", flown, -look["drag"]))
    going = s.scale(s.vec("ADD", s.scale(over, left), fall), s.math("LESS_THAN", age, s.named("lands", "FLOAT")))
    at = s.vec("ADD", s.node("GeometryNodeInputPosition"), s.node("ShaderNodeCombineXYZ", 0.0, 0.0,
                                                                  s.math("MULTIPLY", flown, fall[2])))
    at = s.vec("ADD", at, s.scale(over, s.math("DIVIDE", s.math("SUBTRACT", 1.0, left), look["drag"])))
    if look["wobble"]:
        turn, sway = s.named("phase", "FLOAT"), s.math("MULTIPLY", s.math("MINIMUM", flown, 1.0), look["wobble"] * radius)
        side = [s.math("MULTIPLY", s.math("SINE", s.math("ADD", s.math("MULTIPLY", flown, rate), s.math(
            "MULTIPLY", turn, by))), sway) for rate, by in ((1.7, 1.0), (2.3, 2.0))]
        at = s.vec("ADD", at, s.node("ShaderNodeCombineXYZ", *side, 0.0))
    if floor is not None:  # one that rises may first sink a little, never into the ground
        at = s.vec("MAXIMUM", at, s.node("ShaderNodeCombineXYZ", -1e9, -1e9, s.math("ADD", big, floor)))
    form_ = s.named("form", "FLOAT_VECTOR")
    ball = s.scale(form_, big)
    if look["streak"]:
        along = s.vec("DOT_PRODUCT", form_, s.vec("NORMALIZE", going))
        ball = s.vec("ADD", ball, s.scale(going, s.math("MULTIPLY", along, look["streak"])))
    at = s.vec("ADD", at, s.scale(ball, there))
    put = tree.nodes.new("GeometryNodeSetPosition")
    tree.links.new(tree.nodes.new("NodeGroupInput").outputs[0], put.inputs["Geometry"])
    tree.links.new(at, put.inputs["Position"])
    note = tree.nodes.new("GeometryNodeStoreNamedAttribute")
    note.data_type, note.domain = "FLOAT", "POINT"
    note.inputs["Name"].default_value = "share"
    tree.links.new(put.outputs[0], note.inputs["Geometry"])
    tree.links.new(share, next(i for i in note.inputs if i.name == "Value" and i.enabled))
    tree.links.new(note.outputs[0], tree.nodes.new("NodeGroupOutput").inputs[0])
    o.modifiers.new("particles", "NODES").node_group = tree
    mesh.materials.append(particle_material(look))


def particle_material(look):
    """How a particle is shaded: glow (white hot, then its colour, then dark, by its age), matte, or bubble (clear, a
    reflection at its edge)."""
    mat = bpy.data.materials.new(look["look"])
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    color = (*look["color"], 1)
    if look["look"] == "matte":
        bsdf = nodes["Principled BSDF"]
        bsdf.inputs["Base Color"].default_value = color
        bsdf.inputs["Roughness"].default_value = 0.9
        bsdf.inputs["Emission Color"].default_value = color  # light passes through a flake: its far side is not dark
        bsdf.inputs["Emission Strength"].default_value = look["strength"]
        return mat
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    if look["look"] == "glow":
        aged = nodes.new("ShaderNodeAttribute")
        aged.attribute_name = "share"
        ramp = nodes.new("ShaderNodeValToRGB")
        stops = ramp.color_ramp.elements
        stops[0].color = tuple(0.6 + 0.4 * c for c in look["color"]) + (1,)
        stops[1].position, stops[1].color = 1.0, tuple(0.02 * c for c in look["color"]) + (1,)
        stops.new(0.35).color = color
        light = nodes.new("ShaderNodeEmission")
        light.inputs["Strength"].default_value = look["strength"]
        links.new(aged.outputs["Fac"], ramp.inputs[0])
        links.new(ramp.outputs[0], light.inputs["Color"])
        links.new(light.outputs[0], out.inputs["Surface"])
        return mat
    facing = nodes.new("ShaderNodeLayerWeight")
    facing.inputs["Blend"].default_value = 0.25
    shine = nodes.new("ShaderNodeBsdfGlossy")
    shine.inputs["Color"].default_value = color
    shine.inputs["Roughness"].default_value = 0.02
    mix = nodes.new("ShaderNodeMixShader")
    links.new(facing.outputs["Facing"], mix.inputs["Fac"])
    links.new(nodes.new("ShaderNodeBsdfTransparent").outputs[0], mix.inputs[1])
    links.new(shine.outputs[0], mix.inputs[2])
    links.new(mix.outputs[0], out.inputs["Surface"])
    return mat


CELLS = 1_500_000  # the most a simulation has: a larger space is worked out in larger cells
STEP_EVERY = 15.0  # seconds between two reports of how far it is


def simulate(job):
    """Work out the smoke or fire one asset, or the parts of it named, gives off, with Blender's fluid solver
    (Mantaflow), and write each step's volume to `out`. The solver keeps no step but the last in memory, so they are
    worked out one after another, in the space around the source wherever it goes, open at its sides and top."""
    spec, out = job["simulate"], Path(job["out"])
    look, n = spec["look"], spec["steps"]
    _, radius, floor, parts, _, _ = stand(job)
    scene = bpy.context.scene
    meshes = chosen(spec["asset"], spec["parts"], parts)
    moves = spec["asset"] in job["motion"] or spec["asset"] in job["placed"]
    lows, highs = [], []
    for k in {*range(1, spec["on"], 3), spec["on"]} if moves else (1,):  # where it is while it gives any off
        scene.frame_set(k)
        at = points(meshes)
        lows.append(at.min(axis=0))
        highs.append(at.max(axis=0))
    # everything is in the source's own size, so a chimney smokes as a chimney and a house on fire as a house; one that
    # grows or shrinks counts as large as it gets
    unit = max(float(numpy.linalg.norm(b - a)) / 2 for a, b in zip(lows, highs))
    unit = min(max(unit, radius * 0.15), radius)
    side = unit * 0.9 + radius * 0.2
    low = numpy.min(lows, axis=0) - (side, side, unit * 0.4)
    high = numpy.max(highs, axis=0) + (side, side, unit * look["rise"] + radius * 0.6)
    if floor is not None:  # as low as the source goes
        floor = min(floor, float(numpy.min(lows, axis=0)[2]))
        # some way under the ground: nothing is given off in the solver's outermost cells, where a rug would lie
        low[2] = max(low[2], floor - max(unit * 0.25, radius / 15))
    cell = max(unit / look["cells"], radius / 60, float(numpy.prod(high - low) / CELLS) ** (1 / 3))
    most = math.ceil(float(max(high - low)) / cell)
    cell = float(max(high - low)) / most
    size = numpy.ceil((high - low) / cell - 1e-6) * cell
    # the solver works in a scene of its own, so the models are posed for a step before it takes that step
    solver = bpy.data.scenes.new("solver")
    solver.render.fps, solver.render.fps_base = spec["rate"], 1.0
    solver.frame_start, solver.frame_end = 1, n
    corners = numpy.array([(x, y, z) for x in (0, 1) for y in (0, 1) for z in (0, 1)]) * size + low
    walls = bpy.data.meshes.new("space")
    walls.from_pydata(corners.tolist(), [], [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4),
                                             (1, 5, 7, 3)])
    space = bpy.data.objects.new("space", walls)
    solver.collection.objects.link(space)
    mod = space.modifiers.new("space", "FLUID")
    mod.fluid_type = "DOMAIN"
    d = mod.domain_settings
    d.domain_type, d.resolution_max, d.use_adaptive_domain, d.use_noise = "GAS", most, False, False
    for face in ("front", "back", "left", "right", "top"):
        setattr(d, f"use_collision_border_{face}", False)
    d.use_collision_border_bottom = floor is not None and bool(low[2] < floor)
    d.cfl_condition, d.timesteps_max = 4.0, 2  # twice as quick as its own settings, for much the same flames
    d.vorticity, d.alpha, d.beta = look["swirl"], 0.0, look["heat"]
    d.use_dissolve_smoke, d.use_dissolve_smoke_log = True, False
    d.dissolve_speed = max(1, round(look["fades"] * spec["rate"]))
    d.cache_type, d.cache_data_format, d.cache_directory = "REPLAY", "OPENVDB", str(out / "cache")
    d.cache_frame_start, d.cache_frame_end = 1, n
    source = Source(meshes, solver)
    f = source.flow
    f.flow_type, f.flow_behavior = ("BOTH" if look["fuel"] else "SMOKE"), "INFLOW"
    f.density, f.temperature = min(look["density"] * spec["amount"], 10.0), 1.0
    f.fuel_amount = look["fuel"] * spec["amount"]
    f.surface_distance, f.subframes = 1.0, 0
    for k, on in ((1, True), (spec["on"], True), (spec["on"] + 1, False)):
        f.use_inflow = on
        f.keyframe_insert("use_inflow", frame=k)
    # thinner towards the sides and the top, so none of it ends at a wall
    span = numpy.round(size / cell).astype(int)
    ways = [numpy.arange(m) + 0.5 for m in span]
    ways = [numpy.minimum(ways[0], span[0] - ways[0]), numpy.minimum(ways[1], span[1] - ways[1]), span[2] - ways[2]]
    x, y, z = (numpy.clip(w / (min(span) * 0.18), 0, 1).astype(numpy.float32) for w in ways)
    if floor is not None:
        z[low[2] + (numpy.arange(span[2]) + 0.5) * cell < floor] = 0  # and none under the ground
    thin = x[:, None, None] * y[None, :, None] * z[None, None, :]
    names = ("density", "flame") if look["fuel"] else ("density",)
    told = t0 = time.perf_counter()
    made = [out / "cache" / "data" / f"fluid_data_{k:04d}.vdb" for k in range(1, n + 1)]
    for k in range(1, n + 1):
        if k == 1 or (moves and k <= spec["on"]):
            scene.frame_set(k)
            source.stand(points(meshes), cell, k in spec["jumps"])
        solver.frame_set(k)
        if not made[k - 1].is_file():
            raise SystemExit(f"Blender's fluid solver wrote nothing for step {k} of {n}")
        if k > 1:  # the solver has read the step before by now
            keep_step(made[k - 2], out / f"{k - 1:05d}.vdb", names, thin, cell)
        if time.perf_counter() - told > STEP_EVERY or k == n:
            told = time.perf_counter()
            say(event="step", n=k, of=n, ms=round((told - t0) * 1000))
    keep_step(made[-1], out / f"{n:05d}.vdb", names, thin, cell)
    shutil.rmtree(out / "cache", ignore_errors=True)
    (out / "fluid.json").write_text(json.dumps({"low": low.tolist(), "size": size.tolist(), "cell": cell,
                                                "unit": unit}), encoding="utf-8")


class Source:
    """What gives off a fluid, as one mesh in the solver's scene, stood where the models are on each step. A quick one
    is there several times over, on its way from the step before, so what it gives off has no gaps. (The solver has
    steps in between of its own, but none for a mesh its skeleton moves or one that hangs a few nodes deep.)"""
    MOST = 16  # times over
    POINTS = 3_000_000  # and vertices in all, so a heavy model does not fill the memory

    def __init__(self, meshes, scene):
        self.tris = triangles(meshes)[0]
        if not len(self.tris):
            raise SystemExit("emit: the asset has no surface to give smoke or fire off")
        self.object = bpy.data.objects.new("source", bpy.data.meshes.new("source"))
        scene.collection.objects.link(self.object)
        mod = self.object.modifiers.new("flow", "FLUID")
        mod.fluid_type = "FLOW"
        self.flow = mod.flow_settings
        self.was, self.times = None, 0

    def stand(self, at, cell, jumped):
        times = 1
        if self.was is not None and not jumped:
            far = float(numpy.linalg.norm(at - self.was, axis=1).max())
            times = max(1, min(math.ceil(far / cell), self.MOST, self.POINTS // len(at)))
        if times != self.times:
            old, self.times = self.object.data, times
            self.object.data = mesh_of(len(at) * times, numpy.concatenate(
                [self.tris + k * len(at) for k in range(times)]))
            bpy.data.meshes.remove(old)
        every = [at] if times == 1 else [self.was + (at - self.was) * (k / times) for k in range(1, times + 1)]
        shape = self.object.data
        shape.vertices.foreach_set("co", numpy.concatenate(every).astype(numpy.float32).ravel())
        shape.update()
        self.was = at


def mesh_of(count, tris):
    """A mesh of `count` vertices, still to be placed, and these triangles."""
    mesh = bpy.data.meshes.new("mesh")
    mesh.vertices.add(count)
    mesh.loops.add(tris.size)
    mesh.polygons.add(len(tris))
    mesh.loops.foreach_set("vertex_index", tris.ravel())
    mesh.polygons.foreach_set("loop_start", numpy.arange(0, tris.size, 3))
    mesh.update(calc_edges=True)
    return mesh


FAINT = 0.004  # less smoke or flame than this in a cell is none: what is empty costs a render nothing


def keep_step(made, path, names, thin, cell):
    """Keep of a step the solver wrote only the grids drawn, `names`, times `thin`, in a small file."""
    try:
        import openvdb
    except ImportError:  # its older name
        try:
            import pyopenvdb as openvdb
        except ImportError:
            raise SystemExit(f"smoke and fire need Blender's OpenVDB module, which Blender {bpy.app.version_string} "
                             "has not: use a newer one") from None
    grids = []
    for name in names:
        cells = numpy.zeros(thin.shape, dtype=numpy.float32)
        openvdb.read(str(made), name).copyToArray(cells)
        cells *= thin
        cells[cells < FAINT] = 0
        grid = openvdb.FloatGrid()
        grid.copyFromArray(cells)
        grid.name, grid.saveFloatAsHalf = name, True
        grid.transform = openvdb.createLinearTransform(voxelSize=cell)
        grids.append(grid)
    openvdb.write(str(path), grids=grids)
    made.unlink()


FLUIDS = []  # each effect's volume object, and its file on every frame


def fluid(fx, folder):
    """The volume of one simulated effect, standing where it was worked out; `show_fluids` gives it each frame's
    step."""
    made = json.loads((folder / "fluid.json").read_text(encoding="utf-8"))
    volume = bpy.data.volumes.new("fluid")
    o = bpy.data.objects.new("fluid", volume)
    bpy.context.scene.collection.objects.link(o)
    o.location = [v + made["cell"] / 2 for v in made["low"]]  # a file's cells are named by their middles
    volume.materials.append(fluid_material(fx, made))
    return o, [str(folder / f"{k:05d}.vdb") if k else None for k in fx["steps"]]


def show_fluids(n):
    for o, files in FLUIDS:
        o.hide_render = files[n - 1] is None
        if files[n - 1] and not os.path.isfile(files[n - 1]):  # Blender itself would only draw nothing
            raise SystemExit(f"the simulated smoke or fire of frame {n} is gone ({files[n - 1]}): render again")
        if files[n - 1] and o.data.filepath != files[n - 1]:
            o.data.filepath = files[n - 1]


def fluid_material(fx, made):
    """Smoke, and flames that glow by how hot they are, by how much of it is left on each frame."""
    look = fx["look"]
    mat = bpy.data.materials.new("fluid")
    mat.use_nodes = True
    mat.node_tree.nodes.clear()
    s = Sums(mat.node_tree)
    left = s.tree.nodes.new("ShaderNodeValue").outputs[0]
    for n, v in enumerate(fx["left"], start=1):
        left.default_value = v
        left.keyframe_insert("default_value", frame=n)

    def grid(name):
        a = s.tree.nodes.new("ShaderNodeAttribute")
        a.attribute_name = name
        return s.math("MULTIPLY", a.outputs["Fac"], left)
    volume = s.tree.nodes.new("ShaderNodeVolumePrincipled")
    volume.inputs["Density Attribute"].default_value = ""
    volume.inputs["Blackbody Intensity"].default_value = 0.0
    # by the source's size, so a small one is as thick to look through as a large one
    s.tree.links.new(s.math("MULTIPLY", grid("density"), look["strength"] / made["unit"]), volume.inputs["Density"])
    color = look["color"]
    volume.inputs["Color"].default_value = (*(color if not look["glow"] else (0.05, 0.045, 0.045)), 1)
    if look["glow"]:
        hot = grid("flame")
        ramp = s.tree.nodes.new("ShaderNodeValToRGB")
        stops = ramp.color_ramp.elements
        stops[0].color = tuple(0.5 * c for c in color) + (1,)
        stops[1].position, stops[1].color = 0.9, tuple(c ** 0.45 for c in color) + (1,)
        stops.new(0.4).color = (*color, 1)
        s.tree.links.new(hot, ramp.inputs[0])
        s.tree.links.new(ramp.outputs[0], volume.inputs["Emission Color"])
        s.tree.links.new(s.math("MULTIPLY", s.math("POWER", hot, 1.6), look["glow"] / made["unit"]),
                         volume.inputs["Emission Strength"])
    s.tree.links.new(volume.outputs[0], s.tree.nodes.new("ShaderNodeOutputMaterial").inputs["Volume"])
    return mat


def fade(fx, meshes):
    """Mix each material of the meshes with the X-ray glow, by the track's value on each frame."""
    def glow(nodes, links, mix):
        fac = mix.inputs["Fac"]
        for n, v in enumerate(fx["track"], start=1):
            fac.default_value = v
            fac.keyframe_insert("default_value", frame=n)
        return xray_shader(nodes, links, fx["color"], fx["strength"])
    wrap(meshes, glow)


def wrap(meshes, other):
    """Give each mesh copies of its materials whose surface is mixed with a second shader: `other(nodes, links,
    mix)` makes it and drives the mix. The copies keep the same material elsewhere as it was."""
    copies = {}
    for o in meshes:
        if o.data.users > 1:
            o.data = o.data.copy()
        if not o.data.materials:
            o.data.materials.append(None)
        for i, mat in enumerate(o.data.materials):
            if mat not in copies:
                copies[mat] = mixed(mat, other)
            o.data.materials[i] = copies[mat]


def mixed(mat, other):
    m = mat.copy() if mat else bpy.data.materials.new("plain")
    m.use_nodes = True
    nodes, links = m.node_tree.nodes, m.node_tree.links
    out = next((n for n in nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output), None) \
        or nodes.new("ShaderNodeOutputMaterial")
    surface = out.inputs["Surface"]
    if surface.is_linked:
        was = surface.links[0].from_socket
    else:
        was = nodes.new("ShaderNodeBsdfPrincipled").outputs["BSDF"]
    mix = nodes.new("ShaderNodeMixShader")
    links.new(was, mix.inputs[1])
    links.new(other(nodes, links, mix), mix.inputs[2])
    links.new(mix.outputs["Shader"], surface)
    if hasattr(m, "use_transparent_shadow"):  # what is faded or cut away lets light through to the shadow too
        m.use_transparent_shadow = True
    m.use_backface_culling = False  # a cut or faded model shows its inside faces, which face away from the camera
    return m


def cut(fx, meshes, ride):
    """Cut the meshes at a plane that moves in from the side named, on the asset so the cut moves with it: at 0 it
    stands clear of the meshes, at 1 it has passed them all, and it rides along with what a clip carries (`ride`,
    from riding). An open cut hides what is past the plane in the materials, so what is inside shows; a filled one
    cuts with Blender's exact boolean, which closes the cut face of a closed mesh (a solid section)."""
    asset = bpy.data.objects[fx["asset"]]
    bpy.context.scene.frame_set(1)
    axis, sign = SIDES[fx["side"]]
    # a model a clip carries (a walk) takes its cut along: the plane rides with its middle, and sweeps as far as
    # its limbs reach over the shot
    middles, low, high = ride
    edge = [float(m[axis] + cut_at(v, low, high, axis, sign)) for v, m in zip(fx["track"], middles)]
    if fx.get("fill"):
        filled(fx, meshes, asset, middles, float(max(high - low)) * 2, axis, sign, edge)
        return
    plane = bpy.data.objects.new(f"{fx['asset']} cut", None)
    bpy.context.scene.collection.objects.link(plane)
    plane.parent = asset
    for n, e in enumerate(edge, start=1):
        plane.location = Vector([e if k == axis else 0.0 for k in range(3)])
        plane.keyframe_insert("location", frame=n)

    def clear(nodes, links, mix):  # past the plane: see-through, wherever the mesh is posed
        where = nodes.new("ShaderNodeTexCoord")
        where.object = plane
        xyz = nodes.new("ShaderNodeSeparateXYZ")
        past = nodes.new("ShaderNodeMath")
        past.operation = "LESS_THAN" if sign < 0 else "GREATER_THAN"
        past.inputs[1].default_value = 0.0
        links.new(where.outputs["Object"], xyz.inputs[0])
        links.new(xyz.outputs["XYZ"[axis]], past.inputs[0])
        links.new(past.outputs["Value"], mix.inputs["Fac"])
        return nodes.new("ShaderNodeBsdfTransparent").outputs["BSDF"]
    wrap(meshes, clear)
    bpy.context.scene.frame_set(1)


def cut_at(v, low, high, axis, sign):
    """Where along its axis a cut of `v` stands, on something that reaches from `low` to `high`: at 0 and at 1 clear
    of it by its largest side, so that a limb that for a moment reaches further (see riding) is whole at 0 and gone
    at 1."""
    v, clear = numpy.asarray(v), max(high - low)
    along = v * (high[axis] - low[axis]) + numpy.where(v <= 0, -clear, numpy.where(v >= 1, clear, 0.0))
    return low[axis] + along if sign < 0 else high[axis] - along


def in_asset(asset, meshes):
    """The meshes' vertices as they are drawn now, in the asset's own space."""
    bpy.context.view_layer.update()
    m = numpy.array(asset.matrix_world.inverted())
    return points(meshes) @ m[:3, :3].T + m[:3, 3]


def riding(asset, meshes, frames, poses):
    """Where the meshes are, in the asset's space: their middle (the mean of their vertices, which a swinging arm
    hardly moves) on each frame, and how far below and above it they reach along each axis, with a little to spare.
    For a model a clip carries that is over `poses`, those at the framing times: the same whichever frames are drawn,
    so a preview cuts where the render does. With none, it is where it is on the first frame throughout."""
    def spans():  # its middle, and how far it reaches below and above it
        at = in_asset(asset, meshes)
        middle = at.mean(axis=0)
        return middle, at.min(axis=0) - middle, at.max(axis=0) - middle
    drawn, seen = [], []
    for n in range(1, (frames if poses else 1) + 1):
        bpy.context.scene.frame_set(n)
        drawn.append(spans())
    for pose in poses:
        pose_as(pose)
        seen.append(spans())
    bpy.context.scene.frame_set(1)
    middles = [middle for middle, _, _ in drawn]
    below, above = (numpy.array([s[k] for s in seen or drawn]) for k in (1, 2))
    below, above = below.min(axis=0), above.max(axis=0)
    spare = (float(max(above - below)) or 1.0) * 1e-3
    return middles + [middles[-1]] * (frames - len(middles)), below - spare, above + spare


def filled(fx, meshes, asset, middles, big, axis, sign, edge):
    """Cut the meshes with a box whose face is the cut's plane: it rides with their middle, and `big` (half its
    side) is more than they reach from it on any frame, so it covers them wherever a clip carries them."""
    bpy.ops.mesh.primitive_cube_add(size=2)
    box = bpy.context.object
    box.name = f"{fx['asset']} cut"
    box.hide_render, box.display_type = True, "WIRE"
    box.parent = asset
    box.scale = (big,) * 3
    for n, (e, middle) in enumerate(zip(edge, middles), start=1):
        where = Vector(middle.tolist())
        where[axis] = e - big if sign < 0 else e + big
        box.location = where
        box.keyframe_insert("location", frame=n)
    for o in meshes:
        mod = o.modifiers.new("cut", "BOOLEAN")
        mod.operation, mod.object, mod.solver = "DIFFERENCE", box, "EXACT"
        for n, v in enumerate(fx["track"], start=1):  # nothing cut: no boolean to work out on that frame
            mod.show_render = mod.show_viewport = v > 0
            mod.keyframe_insert("show_render", frame=n)
            mod.keyframe_insert("show_viewport", frame=n)
    bpy.context.scene.frame_set(1)


def ground(z, center, radius):
    bpy.ops.mesh.primitive_plane_add(size=radius * 40, location=(center.x, center.y, z))
    plane = bpy.context.object
    mat = bpy.data.materials.new("ground")
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (0.18, 0.18, 0.18, 1)
    bsdf.inputs["Roughness"].default_value = 0.6
    plane.data.materials.append(mat)


CLEAR = 0.02  # subject radii: as near the ground as a shake may take the camera


def camera(center, radius, parts, job, floor=None):
    """A camera on a pivot at the middle of the models, keyed on every frame from the track: the pivot turns for
    the azimuth, and a mount on it moves for the distance and the elevation and aims at the pivot. The camera sits on
    the mount, so a shake moves and turns it freely once it is aimed, but never through the ground at `floor` (None
    without one); where the moves alone take the camera is the shot's own choice."""
    cam = bpy.data.objects.new("camera", bpy.data.cameras.new("camera"))
    bpy.context.scene.collection.objects.link(cam)
    bpy.context.scene.camera = cam
    cam.data.lens = job.get("lens", 50)
    pivot = bpy.data.objects.new("pivot", None)
    bpy.context.scene.collection.objects.link(pivot)
    pivot.location = center
    mount = bpy.data.objects.new("mount", None)
    bpy.context.scene.collection.objects.link(mount)
    mount.parent, cam.parent = pivot, mount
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
    aim = mount.constraints.new("TRACK_TO")
    aim.target, aim.track_axis, aim.up_axis = pivot, "TRACK_NEGATIVE_Z", "UP_Y"
    for n, (azimuth, distance, elevation, slide) in enumerate(track, start=1):
        d, e, a = distance * whole, math.radians(elevation), math.radians(azimuth)
        pivot.rotation_euler = (0, 0, a)
        pivot.keyframe_insert("rotation_euler", frame=n)
        # a slide moves the camera and its aim together, along the camera's right
        pivot.location = center + Vector((math.cos(a), math.sin(a), 0)) * slide * radius
        pivot.keyframe_insert("location", frame=n)
        mount.location = (0, -d * math.cos(e), d * math.sin(e))
        mount.keyframe_insert("location", frame=n)
        if job.get("shake"):
            shake = job["shake"][n - 1]
            shift = Vector(shake[:3]) * d
            if floor is not None:
                over = Vector((0, math.cos(e), math.sin(e)))  # straight up, as the mount sees it
                height = center.z + d * math.sin(e) - floor  # unshaken, over the ground
                side = 1 if height >= 0 else -1  # it stays on the side of the ground the moves put it
                near = side * (height + shift.dot(over))
                shift += over * side * max(0.0, min(side * height, CLEAR * radius) - near)
            cam.location = shift
            cam.rotation_euler = [math.radians(v) for v in shake[3:]]
            cam.keyframe_insert("location", frame=n)
            cam.keyframe_insert("rotation_euler", frame=n)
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
        if FLUIDS:
            scene.eevee.volumetric_tile_size, scene.eevee.volumetric_samples = "2", 128
            scene.eevee.use_volumetric_shadows = True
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


def stand(job):
    """Load the job's models and key their motion on every frame. Returns the middle and the radius of what the camera
    frames, the models' own radius, the ground's height (None for no ground), each asset's meshes, and the poses at
    the framing times and at the births'."""
    clear_scene()
    # every track keyed here is already eased, or keyed on every frame: straight lines between keys
    bpy.context.preferences.edit.keyframe_new_interpolation_type = "LINEAR"
    center, radius, floor, parts = import_models(job["models"], job["root"], job.get("still"), job.get("places"))
    poses = unplaced(bake_motion, job)
    bpy.context.scene.frame_set(1)
    if poses:  # as the shot opens, whatever frame is drawn first: each one's middle, for its turn
        pose_as(poses[0])
    placed = place_assets(job, parts, radius)
    poses = [{**a, **b} for a, b in zip(poses, placed)] if poses and placed else poses or placed
    # the camera, the lamps and the ground all hold every place the models go
    born = poses[len(poses) - len(job["births"]):] if job.get("births") else []  # the last ones: see emit
    poses = poses[:len(poses) - len(born)]
    view, reach, low = framed(center, radius, parts, poses)
    floor = (floor if low is None else min(floor, low)) if job.get("ground", True) else None
    return (view, reach), radius, floor, parts, poses, born


def main():
    job = job_from_argv()
    if "simulate" in job:
        simulate(job)
        say(event="done", ms=round((time.perf_counter() - t_start) * 1000))
        return
    (view, reach), radius, floor, parts, poses, born = stand(job)
    world_hdri(hdri_file(job["hdri"], job["root"]), job.get("hdri_strength", 1.0), job.get("hdri_rotation", 0),
               job.get("background"))
    materials(parts, job.get("materials") or {})
    lamps(view, reach, job.get("lamps") or [])
    if floor is not None:  # under the models wherever they go: a model that moves down is not buried
        ground(floor, view, reach)
    camera(view, reach, parts, job, floor)
    effects(job, parts, radius, poses, born, floor)  # after the framing and the focus, which take the whole models
    device = use_engine(job)
    say(event="ready", ms=round((time.perf_counter() - t_start) * 1000), device=device,
        engine=bpy.context.scene.render.engine, blender=bpy.app.version_string)
    out = Path(job["out"])
    out.mkdir(parents=True, exist_ok=True)
    for n in job["frames"]:
        t0 = time.perf_counter()
        show_fluids(n)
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
