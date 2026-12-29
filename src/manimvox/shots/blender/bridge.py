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

`physics` (only when something falls) has the "folder" of how it does, relative to `root`, the time in "clock" of every
entry the tracks have, and the shot's "length"; `level`, that the ground is at height 0 of `places` or lower.

A job with `fall` draws nothing: it works out how models fall, with "times", one for each entry of the tracks before the
framing ones, and "bodies": {"asset", "part" (a glTF node's name, or null for all of it), "from" and "until" (when it is
let go, and stopped), "lead" (the two times its speed is read between, null for one at rest), "push" ([right,
up, toward the camera] in metres a second), "bounce"}. It writes physics.json and steps.npy to `out` (see fallen).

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
from mathutils.bvhtree import BVHTree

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
        NODES[aid] = under([o for o in bpy.data.objects if o not in before])  # in an order that is always the same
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


def under(objs):
    """For each of the objects, itself and those under it."""
    out = {o: [] for o in objs}
    for o in objs:
        above = o
        while above is not None:
            if above in out:
                out[above].append(o)
            above = above.parent
    return out


NODES = {}  # asset id -> every object its import made, empties too, and what is under it, itself included: for `parts`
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


def framed(center, radius, parts, poses, swept=None):
    """The middle and radius the camera frames: the models' bounding sphere as the shot starts, or, when a pose of
    `poses` (the framing times over the whole shot, from bake_motion and place_assets) takes a vertex out of it, the
    sphere around every place the models go, so nothing walks, moves or grows out of the frame; and the lowest any
    model goes (None with no poses). `swept` are points around all that falling models go through (see fallen)."""
    if not poses:
        return center, radius, None
    meshes = [m for ms in parts.values() for m in ms]
    seen = []  # only in these poses, the first of them as the shot opens: the pose they stand in now is a drawn frame's
    for pose in poses:
        pose_as(pose)
        seen.append(points(meshes).astype(numpy.float32))  # half the memory: there may be a lot of them
    bpy.context.scene.frame_set(1)  # the keyed poses again
    if swept is not None and len(swept):
        seen.append(swept.astype(numpy.float32))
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
    rides = {(fx["asset"], *fx["parts"]): Ride(job, fx, chosen(fx["asset"], fx["parts"], parts), poses)
             for fx in every if fx["kind"] == "cut"}  # for the cut and for what is given off what it cuts
    for fx in every:
        if fx["kind"] == "emit":
            moving = fx["asset"] in {**(job.get("motion") or {}), **(job.get("placed") or {}), **FALLS}
            cuts = [(c, rides[(fx["asset"], *c["parts"])]) for c in fx.get("cuts") or []]
            emit(fx, chosen(fx["asset"], fx["parts"], parts), radius,
                 (poses[0], born, job["births"]) if moving and born else ({}, [], []), floor, job["frames"], cuts)
        elif fx["kind"] == "fluid":
            FLUIDS.append(fluid(fx, Path(job["root"]) / fx["folder"]))
    for fx in every:
        if fx["kind"] in ("emit", "fluid"):
            continue
        if fx["kind"] == "xray":
            fade(fx, chosen(fx["asset"], fx["parts"], parts))
        else:
            ride = rides[(fx["asset"], *fx["parts"])]
            for on, meshes, middles in ride.pieces():
                cut(fx, meshes, on, middles, ride.low, ride.high)


def chosen(aid, names, parts):
    """The asset's meshes at or under the glTF nodes named (by the name each object noted when imported); all of
    them when none are named."""
    if not names:
        return parts[aid]
    mine = set(parts[aid])
    out = []
    for name in names:
        found = [m for o, all_ in NODES[aid].items() if o.get(NODE) == name for m in all_ if m in mine]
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
        def around(at, _):
            lo, hi = at.min(axis=0), at.max(axis=0)
            return numpy.append((lo + hi) / 2, lo[2])[None]
        middle, reach = follow(meshes, poses, birth, around), look["above"] * radius
        # at any height, not all from the top, so it shows as soon as it begins
        low, top = middle[:, 3], middle[:, 2] + reach
        start = numpy.column_stack([middle[:, :2] + (uv * 2 - 1) * reach, low + pick * (top - low)])
        off = numpy.zeros_like(start)
    else:
        kept, start, off = surface(meshes, poses, birth, pick, uv, cuts)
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
        now = read(points(meshes), times[k] if born else 0.0)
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


def surface(meshes, poses, birth, pick, uv, cuts):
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

    def spot(c):
        return c[:, 0] + (c[:, 1] - c[:, 0]) * u + (c[:, 2] - c[:, 0]) * v

    def read(at, t):
        """The corners of each one's triangle, and how far along each cut's axis it is from the middle the cut rides
        with (see Ride)."""
        out = [at[mine].reshape(len(mine), 9)]
        for cut_, ride in cuts:
            out.append(ride.seen(spot(at[mine]), whose, meshes, t)[:, [SIDES[cut_["side"]][0]]])
        return numpy.hstack(out)
    got = follow(meshes, poses, birth, read)
    c, kept = got[:, :9].reshape(-1, 3, 3), numpy.ones(len(birth), dtype=bool)
    for along, (cut_, ride) in zip(got[:, 9:].T, cuts):
        axis, sign = SIDES[cut_["side"]]
        edge = cut_at(numpy.interp(birth, cut_["times"], cut_["track"]), ride.low, ride.high, axis, sign)
        past = along < edge if sign < 0 else along > edge
        kept &= ~(past & numpy.isin(whose, [k for k, o in enumerate(meshes) if o in ride.meshes]))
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


FALLS = {}  # each asset that falls: its bodies


class Fallen:
    """A body as it is played back: a whole model, or the `part` of it named, let go at `start`. All of it hangs from
    `hung`, which moves it from where it was let go."""

    def __init__(self, body, hung, meshes):
        self.part, self.start, self.hung, self.meshes = body["part"], body["from"], hung, meshes

    def fallen(self):
        """How it has moved since it was let go, in the world, as it is posed now."""
        return self.hung.matrix_world @ self.hung.parent.matrix_world.inverted()


def fallen(job, parts, poses):
    """Move what falls as `tumble` worked it out: each body hangs from an empty of its own, which does nothing until
    the body is let go and then moves it as it fell. Keys the frames and returns the poses at the framing times and
    the births' with the falls in them, the points around all they go through until the shot's end (none for a job
    that has no `length`), and the ground they fell on."""
    spec, holder = job["physics"], bpy.data.objects[HOLDER]
    folder = Path(job["root"]) / spec["folder"]
    made, steps = json.loads((folder / "physics.json").read_text(encoding="utf-8")), numpy.load(folder / "steps.npy")
    scene, clock, times = bpy.context.scene, spec["clock"], numpy.array(made["times"])
    drawn = job.get("framing_from", len(clock))
    poses = [dict(p) for p in poses] or [{} for _ in clock[drawn:]]
    space = holder.matrix_world.copy()
    back = space.inverted()
    # a part goes with the rest of a moving asset until it is let go: where it is by then, before any is taken off
    riders = [(k, b, part_root(b)) for k, b in enumerate(made["bodies"]) if b["part"] is not None
              and b["asset"] in {**(job.get("motion") or {}), **(job.get("placed") or {})}]
    rides = {}
    for n, t in enumerate(clock):
        early = [(k, o) for k, b, o in riders if t < b["from"]]
        if early:
            if n < drawn:
                scene.frame_set(n + 1)
            else:
                pose_as(poses[n - drawn])
            rides.update({(k, n): o.matrix_world.copy() for k, o in early})
    swept = []
    for k, b in enumerate(made["bodies"]):
        hung = bpy.data.objects.new(f"{b['asset']} fall {k}", None)
        scene.collection.objects.link(hung)
        hung.parent = holder
        FALLS.setdefault(b["asset"], []).append(Fallen(b, hung, chosen(
            b["asset"], [b["part"]] if b["part"] else [], parts)))
        if b["part"] is None:
            bpy.data.objects[b["asset"]].parent = hung
        else:
            top = part_root(b)
            top.parent = hung  # first: this clears the matrix it stands in its parent by
            top.animation_data_clear()  # its own motion is in where it is let go
            for p in poses:
                p.pop(top.name, None)
            for name, m in b["under"].items():  # what a clip moves on it stays as it was then
                o, prev = bpy.data.objects[name], None
                for n, t in enumerate(clock):
                    if t >= b["from"] and n < drawn:
                        prev = matrix_keys(o, Matrix(m), prev, n + 1)
                    elif t >= b["from"]:
                        poses[n - drawn][name] = Matrix(m)
            top.matrix_parent_inverse, top.matrix_basis = back @ Matrix(b["stood"]), Matrix.Identity(4)
            stood = Matrix(b["stood"]).inverted()
        at, turn = fell(b, times, steps[:, k], numpy.array(clock))
        middle, mats = Matrix.Translation(-Vector(b["middle"])), []
        for n, t in enumerate(clock):
            if t >= b["from"]:
                m = Matrix.LocRotScale(Vector(at[n]), Quaternion(turn[n]), None) @ middle
            elif (k, n) in rides:
                m = rides[k, n] @ stood
            else:
                m = Matrix.Identity(4)
            mats.append(back @ m @ space)
        prev = None
        for n, m in enumerate(mats[:drawn], start=1):
            prev = matrix_keys(hung, m, prev, n)
        for p, m in zip(poses, mats[drawn:]):
            p[hung.name] = m
        if "length" in spec:
            swept.append(sweep(b, times, steps[:, k], spec["length"]))
    scene.frame_set(1)
    return poses, outer(numpy.concatenate(swept)) if swept else numpy.zeros((0, 3)), made["floor"]


def part_root(body):
    return next(o for o in NODES[body["asset"]] if o.get(NODE) == body["part"])


def fell(body, times, steps, at):
    """Where a body's middle is, and its turn as a quaternion, at each of the times `at`: between the steps either
    side."""
    after = numpy.clip(numpy.searchsorted(times, at, side="right"), 1, len(times) - 1)
    share = numpy.clip((at - times[after - 1]) / (times[after] - times[after - 1]), 0, 1)[:, None]
    a, b = steps[after - 1], steps[after]
    turn = a[:, 3:] * (1 - share) + b[:, 3:] * numpy.where((a[:, 3:] * b[:, 3:]).sum(axis=1) < 0, -1, 1)[:, None] * share
    return a[:, :3] * (1 - share) + b[:, :3] * share, turn / numpy.linalg.norm(turn, axis=1, keepdims=True)


def sweep(body, times, steps, length):
    """The points furthest out of all those the body goes through from when it is let go to the shot's end."""
    moved = numpy.append(True, numpy.abs(numpy.diff(steps, axis=0)).max(axis=1) > 1e-5)  # not where it lies still
    at = numpy.append(times[(times >= body["from"]) & (times < length) & moved], length)
    where, turn = fell(body, times, steps, at)
    shell = numpy.array(body["shell"])
    return outer(numpy.concatenate([shell @ numpy.array(Quaternion(q).to_matrix()).T + p for p, q in zip(where, turn)]))


def ways_out():
    """Some 400 directions, evenly spread, and the 26 of a box's faces, edges and corners."""
    k = numpy.arange(400) + 0.5
    z, a = 1 - 2 * k / 400, k * math.pi * (1 + 5 ** 0.5)
    r = numpy.sqrt(1 - z * z)
    box = [(x, y, z) for x in (-1, 0, 1) for y in (-1, 0, 1) for z in (-1, 0, 1) if (x, y, z) != (0, 0, 0)]
    return numpy.vstack([numpy.column_stack([r * numpy.cos(a), r * numpy.sin(a), z]), box])


def outer(at):
    """Those of the points that are furthest out some way: all that a hull around them needs."""
    ways, keep = ways_out(), set()
    for k in range(0, len(ways), 32):  # some at a time, for the memory
        keep.update((at @ ways[k:k + 32].T).argmax(axis=0).tolist())
    return at[sorted(keep)]


SKIN = 0.005  # how far apart the solver keeps two shapes: a stand-in is that much smaller than its model
FINEST = 20_000  # vertices of a model that others fall on: more only slow the solver down
HZ = 1000  # the solver's own steps a second: always as long, however long a frame is, or what presses on each other bursts


GRAVITY = 9.81
LONGEST = 0.2  # seconds of the solver's own a frame takes at most: in a much longer one a stack creeps
WATCH = 1 / 30  # and while something that bounces moves
SETTLE = 0.004  # and the frames in which a hit comes to its end
KICK, KICKS = 0.001, 8  # and the one in which bodies are made to bounce, and how many are at once
HIT = 0.3  # a sudden change of speed smaller than this is no hit, and a bounce smaller than this none


class Solver:
    """Blender's rigid-body solver (Bullet), in a scene of its own, a frame at a time, each as long as it is asked for.

    How long and how fine a frame is, and which bodies are held in it, are keyed (set plainly, they would start the solver
    over), and take effect while it stands still, before that frame: Blender does not say whether the solver of a frame
    sees what is keyed on the same one, and it sometimes would not."""

    def __init__(self, floor):
        self.scene = scene = bpy.data.scenes.new("solver")
        scene.render.fps, scene.render.fps_base, scene.gravity = 1, 1.0, (0, 0, -GRAVITY)
        with bpy.context.temp_override(scene=scene):
            bpy.ops.rigidbody.world_add()
        self.world = world = scene.rigidbody_world
        world.collection = bpy.data.collections.new("solids")
        scene.collection.children.link(world.collection)
        world.solver_iterations = 20
        world.use_split_impulse = True  # what overlaps is moved apart, not shot apart
        world.point_cache.frame_start, world.point_cache.frame_end = 1, 1_000_000
        self.frame, self.now = 0, None
        self.length = keyed(scene, "rigidbody_world.time_scale")
        self.passes = keyed(scene, "rigidbody_world.substeps_per_frame")
        bpy.ops.mesh.primitive_cube_add(size=1)
        slab = solid(world, bpy.context.object.data, "BOX", "PASSIVE", 0.0)
        slab.scale, slab.location = (2000, 2000, 10), (0, 0, floor - 5)
        self.kickers = []

    def end(self):
        for o in list(self.scene.collection.all_objects):
            bpy.data.objects.remove(o)
        bpy.data.scenes.remove(self.scene)

    def kick(self, bodies, seconds):
        """Change the speed of each of the bodies, at most KICKS, as its `bounce` says, over the next frame, which is
        `seconds` long: by a force field that reaches no further than the middle of that body, and is gone after it."""
        while len(self.kickers) < len(bodies):
            o = bpy.data.objects.new("kick", None)
            self.scene.collection.objects.link(o)
            self.scene.view_layers[0].update()
            with bpy.context.temp_override(scene=self.scene, view_layer=self.scene.view_layers[0], object=o,
                                           active_object=o):
                bpy.ops.object.forcefield_toggle()
            f = o.field
            f.type, f.shape, f.falloff_power, f.flow, f.noise = "FORCE", "POINT", 0, 0, 0
            f.use_max_distance, f.distance_max = True, SKIN * 2
            self.kickers.append((o, keyed(o, "field.strength")))
        for (o, strength), b in zip(self.kickers, bodies):
            change = b.bounce()
            size = float(numpy.linalg.norm(change))
            o.location = b.at - change / max(size, 1e-9) * SKIN
            key(strength, b.object.rigid_body.mass * size / seconds)

    def go(self, t):
        seconds = 1e-3 if self.now is None else t - self.now
        self.frame, self.now = self.frame + 1, t
        key(self.length, min(seconds, 100.0))
        key(self.passes, max(1, math.ceil(seconds * HZ - 1e-6)))
        self.scene.view_layers[0].update()
        self.scene.frame_set(self.frame)
        for o, strength in self.kickers:
            o.location = (0, 0, 1e5)
            key(strength, 0.0)
        return self.scene.view_layers[0].depsgraph


def keyed(thing, path):
    """The curve that keys this property of `thing`, with the one key that `key` sets."""
    thing.keyframe_insert(path, frame=1)
    action, slot = thing.animation_data.action, getattr(thing.animation_data, "action_slot", None)
    if hasattr(action, "fcurves"):  # Blender before 5
        return next(c for c in action.fcurves if c.data_path == path)
    return next(c for layer in action.layers for s in layer.strips for c in s.channelbag(slot).fcurves
                if c.data_path == path)


def key(curve, value):
    curve.keyframe_points[0].co = (1, value)
    curve.update()


class Body:
    """A falling model, or part of one, as the solver has it: a hull around it as it is let go, which until then goes
    where the model goes.

    The solver takes no speed, but a body that is moved for three short frames keeps the speed it was moved at: that is
    how one is let go moving, or pushed. Bullet's own bounce depends on where in its steps a body happens to touch. So
    here it stops everything dead, and what bounces is given `bounce` times the hit it took once more (see
    Solver.kick)."""

    def __init__(self, spec, parts):
        self.spec = spec
        self.top = bpy.data.objects[spec["asset"]] if spec["part"] is None else part_root(spec)
        self.meshes = chosen(spec["asset"], [spec["part"]] if spec["part"] else [], parts)

    def let_go(self, lead, clip):
        """Read, on the frame it is let go, its shape and where it stands; and how fast it was going, from the two frames
        of `lead` and the seconds between them (None for one at rest). `clip` says a clip may carry it."""
        scene = bpy.context.scene
        here = scene.frame_current
        self.stood = self.top.matrix_world.copy()
        at = points(self.meshes)
        self.clip, self.mean = clip, at.mean(axis=0)
        # in its own axes: a box is a box though it is turned
        own = SPOTS[self.spec["asset"]].matrix_world if self.spec["part"] is None else self.stood
        self.shape, self.middle, self.volume = hull(outer(at), numpy.array(own.to_quaternion().to_matrix()))
        self.shell = outer(at) - self.middle
        self.size = float(numpy.linalg.norm(self.shell, axis=1).max())
        self.under = {o.name: [list(row) for row in o.matrix_basis] for o in NODES[self.spec["asset"]][self.top]
                      if o is not self.top and o.animation_data} if self.spec["part"] else {}
        self.speed, self.spin = numpy.zeros(3), numpy.zeros(3)  # units, and radians about each axis, a second
        if lead is not None:
            seen = []
            for frame in lead[0]:
                scene.frame_set(frame)
                seen.append((self.top.matrix_world.copy(), points(self.meshes) if clip else None))
            (was, before), (now, after) = seen
            if clip:  # a clip moves its bones, not itself: as the whole of it goes
                went, there = rigid(before, after), Vector(self.middle + after.mean(axis=0) - self.mean)
            else:
                went, there = now @ was.inverted(), now @ self.stood.inverted() @ Vector(self.middle)
            self.speed = numpy.array(there - went.inverted() @ there) / lead[1]
            self.spin = turned_by(Quaternion(), went.to_quaternion()) / lead[1]
            scene.frame_set(here)

    def ready(self, pace):
        """Set it as it is let go, in the solver's own time."""
        right, up, toward = self.spec["push"]
        self.speed, self.spin = self.speed / pace + numpy.array((right, -toward, up)) * pace, self.spin / pace
        self.gone, self.stop = self.spec["from"] * pace, self.spec["until"] * pace
        self.at, self.turn, self.now = numpy.array(self.middle), Quaternion(), None
        self.hit, self.hits, self.kick = numpy.zeros(3), 0, numpy.zeros(3)
        self.free, self.struck, self.within = False, False, set()
        self.shoved, self.sent = False, self.speed
        mesh, axes, _, _ = self.shape
        turn = numpy.array(axes.to_matrix())
        self.corners = numpy.array([v.co for v in mesh.vertices]) @ turn.T
        faces = [(numpy.array(f.center) @ turn.T, numpy.array(f.normal) @ turn.T) for f in mesh.polygons]
        self.sides = numpy.array([n if c @ n > 0 else -n for c, n in faces])

    def add(self, solver, most):
        mesh, self.axes, kind, skin = self.shape
        self.object = solid(solver.world, mesh, kind, "ACTIVE", skin)
        r = self.object.rigid_body
        # what lies still sleeps until it is hit or its support moves, so a tall stack does not creep
        r.use_deactivation, r.deactivate_linear_velocity, r.deactivate_angular_velocity = True, 0.1, 0.1
        r.mass = max(self.volume / most, 0.01) * 10  # by its size, though never too unlike for the solver
        r.linear_damping = 0.0  # no air
        r.kinematic = True
        self.held = keyed(self.object, "rigid_body.kinematic")

    def hand_over(self, at, lead):
        """Be let go at the time `at` as it is now, one that falls already too, in a solver that starts then: for three
        frames, each `lead` long, it comes along the way it goes, so nothing is in its way that was not before."""
        if at > self.stop:  # it stays where it stopped
            self.stop = -math.inf
        if not (self.within or self.shoved):  # else as fast as it went before it was moved out of another body
            self.sent = self.speed
        self.gone, self.lead, self.then = at, lead, (self.at, self.turn)

    def short(self):
        """How long each of the three frames that give it its speed is: Bullet loses a very small turn in rounding."""
        return 0.005 if numpy.linalg.norm(self.spin) > 0.05 else 0.001

    def stand(self, t):
        """Go to where it is at `t`, unless it falls by itself then."""
        left, free = self.gone - t, False
        if t > self.stop + 1e-9:
            where = Vector(self.at), self.turn
        elif -1e-9 < left < self.lead * 3.5:
            where = gone_on(*self.then, self.speed, self.spin, -left)
        elif left > 0:
            where = Vector(self.middle), Quaternion()
        else:
            free = True
        key(self.held, not free)
        if not free:
            stand_at(self.object, where[0], where[1] @ self.axes)
        self.free = free

    def read(self, graph, t):
        """Where it is now, and how fast it goes; and what hit it, if anything did."""
        loc, turn, _ = self.object.evaluated_get(graph).matrix_world.decompose()
        loc, turn = numpy.array(loc), turn @ self.axes.inverted()
        seconds, falls = t - self.now if self.now is not None else 0.0, numpy.array((0, 0, -GRAVITY))
        if self.free and seconds < 1e-4:  # two stops that all but meet: too short to tell a speed from rounding
            self.speed = self.speed + falls * seconds
        elif self.free:
            # at the end of the frame: its average speed over it and half of what gravity adds
            speed = (loc - self.at) / seconds + falls * seconds / 2
            change = speed - self.speed - falls * seconds - self.kick
            if float(numpy.linalg.norm(change)) > HIT + GRAVITY * 1.5 * seconds:  # more than what it lies on
                if not self.hits:
                    self.came = self.speed
                self.hit, self.hits = self.hit + change, self.hits + 1
                self.struck = True
            else:
                self.struck = False
                if not self.due():
                    self.hit, self.hits = numpy.zeros(3), 0
            if self.within:  # let go in another body: the solver moves them apart, which is no hit to bounce off,
                self.hit, self.hits, self.struck = numpy.zeros(3), 0, False
                self.within = self.meets(self.within, SKIN / 4)
                self.shoved = not self.within  # and once they are, it goes no faster for it
            self.speed = speed
            if seconds > 2e-3:  # in less, a turn is lost in rounding
                self.spin = turned_by(self.turn, turn) / seconds
        self.at, self.turn, self.now, self.kick = loc, turn, t, numpy.zeros(3)

    def deep_in(self, other):
        """How far this body and the other are in each other: the least they overlap, straight off any side of either."""
        apart = self.at - other.at
        if numpy.linalg.norm(apart) > self.size + other.size:
            return 0.0
        mine, its = (numpy.array(b.turn.to_matrix()) for b in (self, other))
        ways = numpy.vstack([self.sides @ mine.T, other.sides @ its.T])
        a, b = (self.corners @ mine.T + apart) @ ways.T, other.corners @ its.T @ ways.T
        return float(numpy.minimum(a.max(axis=0) - b.min(axis=0), b.max(axis=0) - a.min(axis=0)).min())

    def meets(self, bodies, deep):
        return {b for b in bodies if b is not self and self.deep_in(b) > deep}

    def lively(self):
        return self.free and self.spec["bounce"] > 0 and (self.hits > 0 or float(numpy.linalg.norm(self.speed)) > HIT)

    def due(self):
        """Whether it was hit so that it bounces."""
        return self.free and (self.shoved or float(numpy.linalg.norm(self.hit)) * self.spec["bounce"] > HIT)

    def settled(self):
        """Whether that hit is over: none in the last frame, or it goes on and on, as in a heap."""
        return not self.struck or self.hits > 4

    def bounce(self):
        """The change of speed that makes it bounce off what it hit, though no faster than it came or than the hit
        sent it: in a heap, where each hits the next, their speeds would only grow."""
        if self.shoved:
            self.shoved, self.hit, self.hits, self.kick = False, numpy.zeros(3), 0, self.sent - self.speed
            return self.kick
        way = self.hit / numpy.linalg.norm(self.hit)
        after = float(self.speed @ way)
        before = after - float(numpy.linalg.norm(self.hit))
        # a hit that stops it dead leaves it no speed away from what it hit: a little is the solver pushing it out
        slip = way * (after if 0 < after < -0.35 * before else 0.0)
        speed = self.speed - slip + (self.hit - slip) * self.spec["bounce"]
        most = max(float(numpy.linalg.norm(self.came)), float(numpy.linalg.norm(self.speed)))
        self.kick = speed * min(1.0, most / max(float(numpy.linalg.norm(speed)), 1e-9)) - self.speed
        self.hit, self.hits = numpy.zeros(3), 0
        return self.kick


def rigid(a, b):
    """The move and turn that best take the points `a` to `b`."""
    ma, mb = a.mean(axis=0), b.mean(axis=0)
    u, _, v = numpy.linalg.svd((a - ma).T @ (b - mb))
    turn = v.T @ numpy.diag([1, 1, numpy.sign(numpy.linalg.det(v.T @ u.T)) or 1]) @ u.T
    return Matrix.Translation(mb) @ Matrix(turn.tolist()).to_4x4() @ Matrix.Translation(-ma)


def turned_by(a, b):
    """The turn that takes the quaternion `a` to `b`, the short way: its axis times its angle."""
    d = b @ a.inverted()
    v = numpy.array((d.x, d.y, d.z)) * (-1 if d.w < 0 else 1)
    size = float(numpy.linalg.norm(v))
    return v * (2 * math.asin(min(size, 1.0)) / size) if size > 1e-7 else numpy.zeros(3)


def gone_on(loc, turn, speed, spin, seconds):
    """Where something is `seconds` after (or, less than 0, before) it is at `loc`, turned by `turn`."""
    angle = float(numpy.linalg.norm(spin)) * seconds
    return Vector(numpy.array(loc) + speed * seconds), \
        (Quaternion(Vector(spin), angle) if angle else Quaternion()) @ turn


def hull(at, axes):
    """What the solver has for the points: a box when they are one, else a convex mesh around them, SKIN smaller, about
    its centre of mass. Returns its mesh, how its axes are turned, its kind and its skin; that centre; its volume."""
    import bmesh  # Blender's own

    _, _, ways = numpy.linalg.svd(at - at.mean(axis=0), full_matrices=False)
    if len(at) > 2 and numpy.ptp(at @ ways[2]) < 0.6 * numpy.ptp(at @ axes, axis=0).min():
        axes = ways.T * [1, 1, numpy.linalg.det(ways)]  # thin, though not along its own axes: along it and straight off it
    own = at @ axes
    low, high = own.min(axis=0), own.max(axis=0)
    size = float((high - low).max())
    if size <= 0:
        raise SystemExit("physics: a falling model has no size")
    # a card or a sheet is made thick enough not to be through another between two of the solver's steps
    off = numpy.maximum(min(SKIN, size / 10) - (high - low) / 2, 0)
    if off.any():
        own = numpy.concatenate([own - off, own + off])
        low, high = low - off, high + off
    half = (high - low) / 2
    skin = min(SKIN, float(half.min()) / 4)
    middle = (low + high) / 2
    if numpy.all(numpy.abs(numpy.abs(own - middle) - half) < size * 1e-3) and len({tuple(p) for p in own > middle}) == 8:
        # box against box is what Bullet does best: flat on flat, where a hull lands on one corner and hops
        return (box_mesh(half), Matrix(axes.tolist()).to_quaternion(), "BOX", skin), axes @ middle, float(half.prod()) * 8
    own = (own - (low + high) / 2) * (1 - skin / half) + (low + high) / 2
    bm = bmesh.new()
    for v in own @ axes.T:
        bm.verts.new(v)
    bmesh.ops.convex_hull(bm, input=bm.verts)
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context="VERTS")
    volume, middle = 0.0, Vector()
    inside = sum((v.co for v in bm.verts), Vector()) / len(bm.verts)
    for f in bm.faces:
        a, b, c = (v.co - inside for v in f.verts[:3])
        v = abs(a.dot(b.cross(c))) / 6
        volume, middle = volume + v, middle + (a + b + c) / 4 * v
    if volume <= 0:
        raise SystemExit("physics: a falling model has no volume, nor a surface to give one")
    middle = inside + middle / volume
    bmesh.ops.translate(bm, verts=bm.verts, vec=-middle)
    mesh = bpy.data.meshes.new("body")
    bm.to_mesh(mesh)
    bm.free()
    return (mesh, Quaternion(), "CONVEX_HULL", skin), numpy.array(middle), volume


def box_mesh(half):
    mesh = bpy.data.meshes.new("box")
    mesh.from_pydata([[x * half[0], y * half[1], z * half[2]] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)], [],
                     [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)])
    return mesh


class Wall:
    """A model that does not fall, for the others to fall on, in its real shape: one that stands still, `rides` on an
    object that moves without changing its size, or bends, its vertices put in place on each step."""

    def __init__(self, meshes, rides=None, bends=False, until=math.inf):
        self.meshes, self.rides, self.bends = meshes, rides, bends
        self.until = until  # when it is let go itself, in seconds of the shot: from then on it is a Body
        self.at, (self.faces, sides, _) = points(meshes), triangles(meshes)
        self.faces[sides < 0] = self.faces[sides < 0][:, ::-1]  # a mirrored part's run the other way round

    def shape(self, starts):
        """Work out what the solver has for it: a slab for each large flat face, and a mesh of the rest. `starts` is where
        what falls is let go, as this wall has it."""
        self.origin = self.rides.matrix_world.copy() if self.rides else Matrix.Identity(4)
        loc, turn, _ = self.origin.decompose()
        m = numpy.array(Matrix.LocRotScale(loc, turn, None).inverted())  # its size stays in its vertices
        at, tris = self.at @ m[:3, :3].T + m[:3, 3], self.faces
        found, tris = ([], tris) if self.bends else slabs(at, tris, starts)
        self.shapes = [(mesh, kind, middle, axes) for mesh, axes, kind, middle in found]
        if len(tris):
            self.keep, tris = thinned(at, tris)
            mesh = mesh_of(len(self.keep), tris)
            mesh.vertices.foreach_set("co", at[self.keep].astype(numpy.float32).ravel())
            mesh.update()
            self.shapes.append((mesh, "MESH", Vector(), Quaternion()))
        self.at = self.faces = None  # not kept, for the memory

    def add(self, world):
        self.solids = []
        for mesh, kind, middle, axes in self.shapes:
            o = solid(world, mesh, kind, "PASSIVE", 0.0)
            o.rigid_body.kinematic, o.rigid_body.use_deform = bool(self.rides or self.bends), self.bends
            self.solids.append((o, middle, axes))
        self.stand(*self.origin.decompose()[:2])

    def stand(self, loc, turn):
        for o, middle, axes in self.solids:
            stand_at(o, loc + turn @ middle, turn @ axes)

    def bend(self, at):
        shape = self.shapes[0][0]  # one that bends has no slabs
        shape.vertices.foreach_set("co", at.astype(numpy.float32).ravel())
        shape.update()


class Bends:
    """The walls that bend, on each step, and between two as they go straight from one to the next. To the solver what
    bends does not move, it is only somewhere else at once, and flings away what it is then too deep in: so while a body
    is near, a frame is no longer than such a wall takes to go twice SKIN."""
    LEAST = 0.001  # seconds

    def __init__(self, walls, times):
        self.walls, self.times, self.known = [w for w in walls if w.bends], times, {}

    def on(self, k):
        """Each wall's vertices on step `k`."""
        if k not in self.known:
            bpy.context.scene.frame_set(k + 1)
            self.known = {j: at for j, at in self.known.items() if j >= k - 1}  # two at a time, for the memory
            self.known[k] = [points(w.meshes)[w.keep] for w in self.walls]
        return self.known[k]

    def between(self, t):
        k = min(max(int(numpy.searchsorted(self.times, t, side="right")), 1), len(self.times) - 1)
        return self.on(k - 1), self.on(k), self.times[k - 1], self.times[k]

    def stand(self, t):
        if self.walls:
            before, after, a, b = self.between(t)
            share = min(max((t - a) / (b - a), 0.0), 1.0)
            for w, p, q in zip(self.walls, before, after):
                w.bend(p + (q - p) * share)

    def longest(self, t, bodies):
        """How long the frame from `t` on may be."""
        if not self.walls or t >= self.times[-1]:
            return math.inf
        out = math.inf
        before, after, a, b = self.between(t)
        for p, q in zip(before, after):
            far = float(numpy.linalg.norm(q - p, axis=1).max())
            low, high = numpy.minimum(p.min(axis=0), q.min(axis=0)), numpy.maximum(p.max(axis=0), q.max(axis=0))
            if far > 0 and any(numpy.linalg.norm(x.at - numpy.clip(x.at, low, high)) < x.size + 10 * SKIN
                               for x in bodies if x.free):
                out = min(out, max(2 * SKIN * (b - a) / far, self.LEAST))
        return out


SLABS = 64  # a wall has slabs on this many of its flat faces, the largest
DEEP = 16 * SKIN  # and each is no deeper than this


def joined(n, pairs):
    """For each of `n` things the least number of those it is one with, by the pairs that are."""
    group = numpy.arange(n)
    while len(pairs):
        least = numpy.minimum(group[pairs[:, 0]], group[pairs[:, 1]])
        now = group.copy()
        for k in (0, 1):
            numpy.minimum.at(now, group[pairs[:, k]], least)
        now = now[now]
        if (now == group).all():
            break
        group = now
    return group


def inside(shape, at):
    """Whether a point is inside a closed shape: a line from it goes through the surface an odd number of times."""
    way, hits = Vector((0.123, 0.271, 0.955)).normalized(), 0  # along no side a model is likely to have
    while hits < 1000:
        at = shape.ray_cast(at, way)[0]
        if at is None:
            break
        at, hits = at + way * SKIN / 100, hits + 1
    return hits % 2 == 1


def slabs(at, tris, starts):
    """A slab under each large flat face of a mesh, for what lands flat on it: Bullet meets a mesh a triangle and a corner
    at a time, and a box then hops and slides off. Only for a face that has no hole or bay, as it is filled. `starts` is
    where what falls is let go. Returns each one's mesh, how it is turned, its kind and its middle; and the triangles of
    the rest."""
    _, same = numpy.unique(numpy.round(at / (numpy.ptp(at, axis=0).max() * 1e-5)), axis=0, return_inverse=True)
    same = same.reshape(-1)  # where a file splits a vertex, for its normals say, it is one all the same
    off = numpy.cross(at[tris[:, 1]] - at[tris[:, 0]], at[tris[:, 2]] - at[tris[:, 0]])
    area = numpy.linalg.norm(off, axis=1)
    good = area > area.sum() * 1e-9
    tris, off, area = tris[good], off[good] / area[good][:, None], area[good] / 2
    if not len(tris):
        return [], tris
    shape, rest = BVHTree.FromPolygons(at.tolist(), tris.tolist()), numpy.ones(len(tris), dtype=bool)
    # the triangles either side of an edge are of one face when they are of one plane
    edges = numpy.sort(same[tris[:, [0, 1, 1, 2, 2, 0]]].reshape(-1, 2), axis=1)
    whose = numpy.repeat(numpy.arange(len(tris)), 3)
    order = numpy.lexsort(edges.T)
    edges, whose = edges[order], whose[order]
    pairs = numpy.column_stack([whose[:-1], whose[1:]])[(edges[:-1] == edges[1:]).all(axis=1)]
    # a shell with no open edge is solid, unless something that falls starts inside it: then it is a room
    shell = joined(len(tris), pairs)
    _, first, times = numpy.unique(edges, axis=0, return_index=True, return_counts=True)
    closed = numpy.ones(len(tris), dtype=bool)
    closed[shell[whose[first[times % 2 == 1]]]] = False
    closed = closed[shell] & (not any(inside(shape, p) for p in starts))
    pairs = pairs[(off[pairs[:, 0]] * off[pairs[:, 1]]).sum(axis=1) > 0.99999]
    face = joined(len(tris), pairs)
    out, size = [], numpy.bincount(face, weights=area)
    for k in numpy.argsort(-size, kind="stable")[:SLABS]:
        if size[k] < max(size.sum() * 0.005, (8 * SKIN) ** 2):
            break
        mine = face == k
        z = off[mine][0]
        x = numpy.cross(z, (1.0, 0, 0) if abs(z[0]) < 0.9 else (0, 1.0, 0))
        x /= numpy.linalg.norm(x)
        axes = numpy.column_stack([x, numpy.cross(z, x), z])
        own = at[numpy.unique(tris[mine])] @ axes
        if numpy.ptp(own[:, 2]) > SKIN:  # it bends a little at each edge
            continue
        rim = around(own[:, :2])
        if len(rim) < 3 or area_of(rim) - size[k] > max(area_of(rim) * 1e-5, SKIN ** 2 / 4):  # something is missing
            continue
        # turned along the side that makes the smallest rectangle around it
        turns = []
        for a, b in zip(rim, numpy.roll(rim, -1, axis=0)):
            c, d = (b - a) / max(numpy.linalg.norm(b - a), 1e-12)
            way = numpy.array([[c, -d], [d, c]])
            turns.append((numpy.ptp(rim @ way, axis=0).prod(), way))
        whole, way = min(turns, key=lambda t: t[0])
        rim, axes = rim @ way, numpy.column_stack([axes[:, :2] @ way, z])
        low, high = rim.min(axis=0), rim.max(axis=0)
        # as deep as the model is there, up to DEEP, or something thin and fast is through it between two steps. One that is
        # not closed may be a sheet, or a room seen from inside, which a slab sticks into: where nothing is close behind it
        # is only SKIN deep
        start = float(own[:, 2].min()) - SKIN / 10
        behind = [shape.ray_cast(Vector(axes @ [*(rim.mean(axis=0) * (1 - k) + p * k), start]), Vector(-z))[3]
                  for p in rim for k in (0.0, 0.5, 0.95)]
        far, else_ = (DEEP, DEEP) if closed[mine].all() else (4 * SKIN, SKIN)
        deep = max(min(SKIN if d is None else d if d <= far else else_ for d in behind), SKIN / 10)
        half = numpy.array([*(high - low) / 2, deep / 2])
        middle = numpy.array([*(low + high) / 2, float(own[:, 2].max()) - deep / 2])
        if area_of(rim) > 0.98 * whole:
            mesh, kind = box_mesh(half), "BOX"
        else:
            mesh, kind = bpy.data.meshes.new("slab"), "CONVEX_HULL"
            mesh.from_pydata([[*(p - middle[:2]), z] for z in (-deep / 2, deep / 2) for p in rim], [], [])
        rest &= ~mine
        out.append((mesh, Matrix(axes.tolist()).to_quaternion(), kind, Vector(axes @ middle)))
    return out, tris[rest]


def around(at):
    """The corners of the convex outline of points in a plane, in order."""
    at = numpy.unique(at, axis=0)
    out = []
    for line in (at, at[::-1]):
        half = []
        for p in line:
            while len(half) > 1 and (half[-1][0] - half[-2][0]) * (p[1] - half[-2][1]) \
                    <= (half[-1][1] - half[-2][1]) * (p[0] - half[-2][0]):
                half.pop()
            half.append(p)
        out += half[:-1]
    return numpy.array(out)


def area_of(rim):
    x, y = rim.T
    return abs(float((x * numpy.roll(y, -1) - y * numpy.roll(x, -1)).sum())) / 2


def thinned(at, tris):
    """The vertices to keep of a mesh so that it has at most FINEST, one in each cell of a grid, and its triangles
    between them."""
    cell = float(numpy.linalg.norm(at.max(axis=0) - at.min(axis=0))) / 1000
    if len(at) > FINEST and not cell:
        raise SystemExit("physics: a model that grows from nothing is too detailed to be hit; start it at a small size")
    keep, to = numpy.arange(len(at)), numpy.arange(len(at))
    while len(keep) > FINEST:
        cells = numpy.floor((at - at.min(axis=0)) / cell).astype(numpy.int64)
        _, keep, to = numpy.unique(cells @ [1, 1 << 20, 1 << 40], return_index=True, return_inverse=True)
        cell *= 1.4
    tris = to.reshape(-1)[tris]
    return keep, tris[(tris[:, 0] != tris[:, 1]) & (tris[:, 1] != tris[:, 2]) & (tris[:, 2] != tris[:, 0])]


def solid(world, mesh, shape, kind, skin):
    o = bpy.data.objects.new("solid", mesh)
    o.rotation_mode = "QUATERNION"
    world.collection.objects.link(o)
    r = o.rigid_body
    r.type, r.collision_shape, r.use_margin, r.collision_margin = kind, shape, True, skin
    r.friction, r.restitution = 0.6, 0.0
    return o


def stand_at(o, loc, turn):
    o.location, o.rotation_quaternion = loc, turn


def tumble(job):
    """Work out how the models that fall do, with Blender's rigid-body solver (Bullet), and write where each is on
    every step. `fall` has the time of each step and the bodies: each an asset, or a part of it, that is let go at
    `from` and stopped at `until`."""
    spec, out = job["fall"], Path(job["out"])
    _, _, floor, parts, _, _ = stand({**job, "ground": True})  # the ground stops them, seen or not
    scene, times = bpy.context.scene, spec["times"]
    metre = bpy.data.objects[HOLDER].scale.x  # in the units of the scene, where all models are of one size
    frame = {t: k for k, t in enumerate(times, start=1)}
    clips, moving = set(job["motion"]), {*job["motion"], *job["placed"]}
    bodies = []
    for b in spec["bodies"]:
        body = Body(b, parts)
        scene.frame_set(frame[b["from"]])
        lead = None if b["lead"] is None else ([frame[t] for t in b["lead"]], b["lead"][1] - b["lead"][0])
        body.let_go(lead if b["asset"] in moving else None, b["part"] is None and b["asset"] in clips)
        bodies.append(body)
    scene.frame_set(1)
    walls = []

    def wall(aid, meshes, on, until=math.inf):
        """The walls these meshes of an asset are, which move with the object `on` unless a clip moves each by itself."""
        if aid not in clips:
            walls.append(Wall(meshes, on if aid in moving else None, until=until))
        else:
            for m in meshes:
                bent = bool(m.modifiers or m.data.shape_keys or m.parent_type == "ARMATURE")
                walls.append(Wall([m], None if bent else m, bent, until))
    loose = {m for b in bodies for m in b.meshes}
    for aid, meshes in parts.items():
        if any(m not in loose for m in meshes):
            wall(aid, [m for m in meshes if m not in loose], bpy.data.objects[aid])
    first = min(b.spec["from"] for b in bodies)
    for b in bodies:
        if b.spec["from"] > first:  # until it falls it is in the way as it is
            wall(b.spec["asset"], b.meshes, b.top, b.spec["from"])
    # where all that moves is on each step
    tracks = {w: [] for w in walls if w.rides}
    for k in range(1, len(times) + 1) if tracks else ():
        scene.frame_set(k)
        for w, track in tracks.items():
            track.append(w.rides.matrix_world.copy())
    scene.frame_set(1)
    for w in walls:
        if w.rides and any(abs(a - b) > 1e-3 * abs(b) for m in tracks[w]
                           for a, b in zip(m.to_scale(), tracks[w][0].to_scale())):
            w.rides, w.bends = None, True  # it grows: the solver keeps a shape's size, so its vertices move instead
            del tracks[w]

    # Bullet works best with things that fall as they do around us, whatever their size: a scene where a metre is
    # `metre` units is worked out in a time of its own, in which gravity is GRAVITY units
    pace = metre ** 0.5
    for b in bodies:
        b.ready(pace)
    for w in walls:
        starts = []
        for b in bodies:
            loc, turn, _ = (tracks[w][frame[b.spec["from"]] - 1] if w.rides else Matrix.Identity(4)).decompose()
            starts.append(turn.inverted() @ (Vector(b.middle) - loc))
        w.shape(starts)
    most = max(b.volume for b in bodies)

    def along(track, t):
        """Where something is at the time `t` of the solver, between the steps either side: its place and turn."""
        t /= pace
        k = min(max(int(numpy.searchsorted(times, t, side="right")), 1), len(track) - 1)
        share = min(max((t - times[k - 1]) / (times[k] - times[k - 1]), 0.0), 1.0)
        (a, p, _), (b, q, _) = track[k - 1].decompose(), track[k].decompose()
        return a.lerp(b, share), p.slerp(q, share)

    agenda = {t * pace: k for k, t in enumerate(times)}  # the times to stop at: each step's, and others, with None
    steps = numpy.zeros((len(times), len(bodies), 7), dtype=numpy.float32)
    for k, b in enumerate(bodies):
        steps[:, k] = (*b.at, *b.turn)
    told = t0 = time.perf_counter()
    done = 0

    def run(solver, on, bends, falls, end):
        """Go on to the time `end`, with the walls `on` and the bodies that fall."""
        nonlocal told, done

        def go(t):
            for w in on:
                if w.rides:
                    w.stand(*along(tracks[w], t))
            bends.stand(t)
            for b in falls:
                b.stand(t)
            graph = solver.go(t)
            for b in falls:
                b.read(graph, t)
        while agenda and min(agenda) <= end:
            t, over = min(agenda), []
            left = t if solver.now is None else t - solver.now
            soon = t
            if solver.now is not None:
                soon = min(t, solver.now + LONGEST, solver.now + bends.longest(solver.now, falls))
                hit = [b for b in falls if b.due()]
                if hit and left > 1e-4:
                    over = [b for b in hit if b.settled()][:KICKS]
                    soon = min(soon, solver.now + (KICK if over else SETTLE))
                elif any(b.lively() for b in falls):  # what may bounce is watched closely
                    soon = min(soon, solver.now + WATCH)
            if over:
                solver.kick(over, soon - solver.now)
            if soon < t - 1e-6:
                go(soon)
                continue
            step = agenda.pop(t)
            if solver.now is None or left > 1e-6:
                go(t)
            if step is None:
                continue
            for k, b in enumerate(bodies):
                if b in falls:
                    steps[step, k] = (*b.at, *b.turn)
            done += 1
            if time.perf_counter() - told > STEP_EVERY or done == len(times):
                told = time.perf_counter()
                say(event="step", n=done, of=len(times), ms=round((told - t0) * 1000))

    # The solver keeps the shape a body starts with. So for each time that something is let go there is a new one, in which
    # that is a Body and no longer a Wall, and what falls already falls on as it did.
    solver, on, bends, falls = None, [], None, []
    for at in sorted({b.gone for b in bodies}):
        late = [b for b in bodies if b.spec["from"] * pace == at]
        if solver:
            agenda.setdefault(at - 0.005, None)  # the last frame is short: its speed is read at the end of it
            run(solver, on, bends, falls, at)
            solver.end()
        falls = [*falls, *late]
        lead = max(b.short() for b in falls)
        for b in falls:
            b.hand_over(at, lead)
        agenda.update({t: agenda.get(t) for t in (*(at - k * lead for k in (3, 2, 1)), at, at + lead)})
        solver, on = Solver(floor), [w for w in walls if w.until * pace > at]
        for w in on:
            w.add(solver.world)
        for b in falls:
            b.add(solver, most)
        for b in falls:
            b.within = b.meets(falls, 3 * SKIN) | b.meets(b.within, SKIN / 4)
        bends = Bends(on, [t * pace for t in times])
    run(solver, on, bends, falls, math.inf)
    if not numpy.isfinite(steps).all():
        raise SystemExit("physics: the solver lost a falling model; start its models apart from each other")
    out.mkdir(parents=True, exist_ok=True)
    numpy.save(out / "steps.npy", steps)
    (out / "physics.json").write_text(json.dumps({
        "times": times, "floor": floor, "bodies": [
            {"asset": b.spec["asset"], "part": b.spec["part"], "from": b.spec["from"], "middle": b.middle.tolist(),
             "stood": [list(row) for row in b.stood], "under": b.under, "shell": b.shell.tolist()} for b in bodies]}), encoding="utf-8")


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
    moves = spec["asset"] in {*job["motion"], *job["placed"], *FALLS}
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


def cut(fx, meshes, on, middles, low, high):
    """Cut the meshes at a plane that moves in from the side named, `on` what they move with so the cut moves with it:
    at 0 it stands clear of the meshes, at 1 it has passed them all, and it rides along with their middle on each frame,
    from which they reach from `low` to `high` (see Ride). An open cut hides what is past the plane in the materials, so
    what is inside shows; a filled one cuts with Blender's exact boolean, which closes the cut face of a closed mesh (a
    solid section)."""
    bpy.context.scene.frame_set(1)
    axis, sign = SIDES[fx["side"]]
    edge = [float(m[axis] + cut_at(v, low, high, axis, sign)) for v, m in zip(fx["track"], middles)]
    if fx.get("fill"):
        filled(fx, meshes, on, middles, float(max(high - low)) * 2, axis, sign, edge)
        return
    plane = bpy.data.objects.new(f"{fx['asset']} cut", None)
    bpy.context.scene.collection.objects.link(plane)
    plane.parent = on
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
    of it by its largest side, so that a limb that for a moment reaches further (see Ride) is whole at 0 and gone
    at 1."""
    v, clear = numpy.asarray(v), max(high - low)
    along = v * (high[axis] - low[axis]) + numpy.where(v <= 0, -clear, numpy.where(v >= 1, clear, 0.0))
    return low[axis] + along if sign < 0 else high[axis] - along


def in_asset(asset, meshes):
    """The meshes' vertices as they are drawn now, in the asset's own space."""
    bpy.context.view_layer.update()
    m = numpy.array(asset.matrix_world.inverted())
    return points(meshes) @ m[:3, :3].T + m[:3, 3]


class Ride:
    """What a cut moves with: the asset, and in it the middle of the meshes it cuts (the mean of their vertices, which a
    swinging arm hardly moves), from which they reach from `low` to `high`, with a little to spare. For a model a clip
    carries, that is over the framing times: the same whichever frames are drawn, so a preview cuts where the render
    does. Else it is where it is throughout.

    Parts that fall take their piece of the cut along, as it was when they were let go, and the rest is cut as if
    nothing fell. So the middle is that of what stays, or, when all of it falls, of what is let go last."""

    def __init__(self, job, fx, meshes, poses):
        self.asset, self.meshes, self.frames = bpy.data.objects[fx["asset"]], meshes, len(fx["track"])
        self.clip, self.moves = (fx["asset"] in (job.get(k) or {}) for k in ("motion", "placed"))
        self.loose = [(b, mine) for b in FALLS.get(fx["asset"], []) if b.part
                      for mine in [[m for m in meshes if m in b.meshes]] if mine]
        self.loose.sort(key=lambda x: x[0].start)
        gone = {m for _, mine in self.loose for m in mine}
        self.rest = [m for m in meshes if m not in gone]
        self.by = self.rest or self.loose[-1][1]
        clock = job["physics"]["clock"] if self.loose else []
        times = clock[self.frames:self.frames + len(poses)]
        if self.clip:
            self.middles = [self.at(n)[0] for n in range(1, self.frames + 1)]
        else:
            self.middles = None
        seen = []
        for k, pose in enumerate(poses if self.clip else poses[:1] if self.loose else [{}]):
            pose_as(pose)
            here = [m for m in meshes if m not in gone] + [m for b, mine in self.loose if times[k] <= b.start
                                                           for m in mine]
            if here:
                middle, at = in_asset(self.asset, self.by).mean(axis=0), in_asset(self.asset, here)
                seen.append((at.min(axis=0) - middle, at.max(axis=0) - middle))
                self.middles = self.middles or [middle] * self.frames
        below, above = numpy.min([a for a, _ in seen], axis=0), numpy.max([b for _, b in seen], axis=0)
        spare = (float(max(above - below)) or 1.0) * 1e-3
        self.low, self.high = below - spare, above + spare
        self.homes = {}  # where the asset, and the middle in it, are as each part is let go: a framing time
        for b, _ in self.loose:
            pose_as(poses[min(range(len(times)), key=lambda k: abs(times[k] - b.start))])
            self.homes[b] = self.asset.matrix_world.copy(), in_asset(self.asset, self.by).mean(axis=0)
        self.clock = clock
        bpy.context.scene.frame_set(1)

    def at(self, n):
        bpy.context.scene.frame_set(n)
        return in_asset(self.asset, self.by).mean(axis=0), self.asset.matrix_world.copy()

    def pieces(self):
        """What each piece of the cut stands on, the meshes it cuts, and their middle on each frame."""
        out = [(self.asset, self.rest, self.middles)] if self.rest else []
        spaces = {}
        for b, mine in self.loose:
            o = bpy.data.objects.new(f"{self.asset.name} piece", None)
            bpy.context.scene.collection.objects.link(o)
            home, middle = self.homes[b]
            spaces[b] = o, home, [None]
            out.append((o, mine, [middle if t >= b.start else m for t, m in zip(self.clock, self.middles)]))
        for n in range(1, self.frames + 1) if spaces else ():
            bpy.context.scene.frame_set(n)
            for b, (o, home, prev) in spaces.items():
                m = b.fallen() @ home if self.clock[n - 1] >= b.start else self.asset.matrix_world
                prev[0] = matrix_keys(o, m, prev[0], n)
        bpy.context.scene.frame_set(1)
        return out

    def seen(self, spots, whose, meshes, t):
        """The spots as the cut sees them at the time `t`, on whose pose the models stand: from its middle, along the
        asset's axes. `whose` says which of the `meshes` each is on."""
        def within(m, at):
            m = numpy.array(m.inverted())
            return at @ m[:3, :3].T + m[:3, 3]
        middle = in_asset(self.asset, self.by).mean(axis=0) if self.clip else self.middles[0]
        out = within(self.asset.matrix_world, spots) - middle
        for b, mine in self.loose:
            if t >= b.start:
                here = numpy.isin(whose, [k for k, m in enumerate(meshes) if m in mine])
                home, was = self.homes[b]
                out[here] = within(b.fallen() @ home, spots[here]) - was
        return out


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
    level = bpy.data.objects[HOLDER].matrix_world.translation.z  # height 0 of `places`
    floor = min(floor, level) if job.get("level") else floor
    swept = None
    if job.get("physics"):
        poses, swept, floor = fallen(job, parts, poses)
    # the camera, the lamps and the ground all hold every place the models go
    born = poses[len(poses) - len(job["births"]):] if job.get("births") else []  # the last ones: see emit
    poses = poses[:len(poses) - len(born)]
    view, reach, low = framed(center, radius, parts, poses, swept)
    if not job.get("ground", True):
        floor = None
    elif low is not None and swept is None and "fall" not in job:  # but what falls is stopped by the ground as it was
        floor = min(floor, low)
    return (view, reach), radius, floor, parts, poses, born


def main():
    job = job_from_argv()
    if "fall" in job:
        tumble(job)
        say(event="done", ms=round((time.perf_counter() - t_start) * 1000))
        return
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
