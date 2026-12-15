# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 LaplacianAI
#
# The manimvox Blender maker. Blender runs this file (blender -b --python make.py -- job.json); it builds a model
# from a recipe with Blender's Python API and saves it as a .glb. Like the bridge beside it, it uses that API (and,
# for humans, MPFB's), so it is licensed under the GNU GPL version 3 or later (see LICENSE in this folder);
# everything else in manimvox is MIT and only starts Blender as a separate program. This file imports nothing from
# manimvox.
#
# This program is free software: you can redistribute it and/or modify it under the terms of the GNU General
# Public License as published by the Free Software Foundation, either version 3 of the License, or (at your
# option) any later version. This program is distributed in the hope that it will be useful, but WITHOUT ANY
# WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU
# General Public License for more details.
"""Make a model: {"maker", "spec", "root", "out", "mpfb_install"} (see manimvox.shots.makers).

`script` runs a Blender Python script of the project in an empty scene, with the add-ons it names enabled; `blend`
appends one collection of a .blend; `mpfb` builds a human with MPFB from its settings and MakeHuman's assets,
refusing an asset whose licence is not CC0. Then everything that renders (meshes, their armatures and the empties
that hold them) is saved as one .glb at `out`, with its animations and its modifiers applied (except on a mesh with
shape keys, which glTF keeps as morph targets: Blender's exporter leaves its modifiers out). Events are printed as
`MANIMVOX {json}`, as the bridge does."""
import json
import os
import re
import sys
import time
from pathlib import Path

import addon_utils
import bpy

t_start = time.perf_counter()


def say(**event):
    print("MANIMVOX " + json.dumps(event), flush=True)


def job_from_argv():
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if len(args) != 1:
        raise SystemExit("usage: blender -b --factory-startup --python make.py -- job.json")
    return json.loads(Path(args[0]).read_text(encoding="utf-8"))


def enable(module):
    """Turn an add-on or extension on for this run, or stop saying which one is missing or why it did not load."""
    if module not in {m.__name__ for m in addon_utils.modules()}:
        raise SystemExit(f"Blender has no add-on {module}; install it in Blender, or leave it out of addons")
    failed = []
    try:
        mod = addon_utils.enable(module, default_set=True, handle_error=failed.append)
    except Exception as e:  # noqa: BLE001 - an add-on's own failure to load, reported as one line
        failed.append(e)
        mod = None
    if mod is None:
        why = f": {type(failed[0]).__name__}: {failed[0]}" if failed else ""
        raise SystemExit(f"the add-on {module} is installed but did not load{why}")
    return mod


def hidden_collections():
    """The collections hidden from renders, directly or through a parent collection."""
    hidden = {c for c in bpy.data.collections if c.hide_render}
    return hidden | {child for c in hidden for child in c.children_recursive}


def rendered(o, hidden):
    """Whether `o` is in the picture: in the view layer (not in an excluded collection), not hidden from renders,
    and in a collection not in `hidden` (hidden_collections()): one linked in a hidden and a shown one renders."""
    if o.name not in bpy.context.view_layer.objects or o.hide_render:
        return False
    return any(c not in hidden for c in o.users_collection)


# ---- makers ---------------------------------------------------------------------------------------------------


def make_script(spec, root):
    for module in spec.get("addons") or []:
        enable(module)
    path = Path(root) / spec["file"]
    code = compile(path.read_text(encoding="utf-8"), str(path), "exec")
    os.chdir(root)  # the script reads the project's files by paths relative to it
    for folder in (str(Path(root)), str(path.parent)):  # and imports its own modules, beside it or from the project
        if folder not in sys.path:
            sys.path.insert(0, folder)
    try:
        exec(code, {"__name__": "__main__", "__file__": str(path)})  # noqa: S102 - the project's own script
    except SystemExit as e:  # sys.exit() or sys.exit(0) ends a script that finished; any other code is a failure
        if e.code not in (None, 0):
            raise SystemExit(f"{spec['file']} stopped: {e.code}") from None


def make_blend(spec, root):
    path = Path(root) / spec["file"]
    with bpy.data.libraries.load(str(path), link=False) as (src, dst):
        if spec["collection"] not in src.collections:
            raise SystemExit(f"{spec['file']} has no collection {spec['collection']!r} (it has: "
                             f"{', '.join(src.collections) or 'none'})")
        dst.collections = [spec["collection"]]
    for c in dst.collections:
        bpy.context.scene.collection.children.link(c)
        # the rigs and empties its meshes hang from or bend with, when they are in another collection of the file:
        # loaded with it, but in no collection of the scene (a mesh there is not part of the collection's model)
        here = set(bpy.context.scene.objects)
        for o in c.all_objects:
            holders = [o.parent] + [m.object for m in getattr(o, "modifiers", []) if m.type == "ARMATURE"]
            for h in holders:
                while h is not None:
                    if h not in here and h.type in ("ARMATURE", "EMPTY"):
                        bpy.context.scene.collection.objects.link(h)
                        here.add(h)
                    h = h.parent


def make_mpfb(spec, root, install):
    found = [m.__name__ for m in addon_utils.modules() if m.__name__.rsplit(".", 1)[-1] == "mpfb"]
    if not found:
        raise SystemExit(f"MPFB is not installed in this Blender: {install}")
    enable(found[0])
    services = f"{found[0]}.services"
    HumanService = __import__(f"{services}.humanservice", fromlist=["HumanService"]).HumanService
    TargetService = __import__(f"{services}.targetservice", fromlist=["TargetService"]).TargetService
    AssetService = __import__(f"{services}.assetservice", fromlist=["AssetService"]).AssetService
    ExportService = __import__(f"{services}.exportservice", fromlist=["ExportService"]).ExportService
    def asset(name, kind, ext):
        path = AssetService.find_asset_absolute_path(f"{name}/{name}.{ext}", kind)
        if not path:
            have = sorted({Path(p).parent.name for p in (AssetService.list_mhmat_assets(kind) if ext == "mhmat"
                                                         else AssetService.list_mhclo_assets(kind))})
            hint = f" (it has: {', '.join(have)})" if have else f"; {install}"
            raise SystemExit(f"MPFB has no {kind} named {name!r}{hint}")
        packs = Path(path).parents[2] / "packs"  # <data>/<kind>/<name>/<file>: the packs installed in <data>
        if not any(packs.glob("*.json")):
            raise SystemExit(f"MPFB has the {kind} {name!r} but no MakeHuman pack records its licence (no "
                             f"{packs}/*.json): {install}")
        licence = licence_of(name, kind, packs)  # MPFB bundles no skins, clothes or hair: each comes from a pack
        if not is_cc0(licence):
            said = licence or f"of no licence on record (no {kind} entry {name!r} in {packs}/*.json)"
            raise SystemExit(f"the {kind} {name!r} is {said}, not CC0: manimvox uses only CC0 MakeHuman assets "
                             "for a human; pick another (or make it with a script recipe stating its licence)")
        return path

    body = spec["body"]
    macro = TargetService.get_default_macro_info_dict()
    for key in ("gender", "age", "height", "weight", "muscle", "proportions"):
        if key in body:
            macro[key] = body[key]
    if "race" in body:
        total = sum(body["race"].values())
        macro["race"] = {k: v / total for k, v in body["race"].items()}
    human = HumanService.create_human(macro_detail_dict=macro)
    rig = HumanService.add_builtin_rig(human, spec["rig"])
    if spec.get("skin"):
        HumanService.set_character_skin(asset(spec["skin"], "skins", "mhmat"), human, skin_type="GAMEENGINE",
                                        material_instances=False)
    parts = [("high-poly", "eyes")] + [(spec[k], k) for k in ("eyebrows", "eyelashes", "hair") if spec.get(k)]
    parts += [(c, "clothes") for c in spec.get("clothes") or []]
    for name, kind in parts:
        HumanService.add_mhclo_asset(asset(name, kind, "mhclo"), human, asset_type=kind, subdiv_levels=0,
                                     material_type="MAKESKIN")
    # the shape it was given, as plain geometry: no helper meshes, masks or shape keys left for the glTF
    ExportService.bake_modifiers_remove_helpers(human, bake_masks=True, bake_subdiv=False, remove_helpers=True)
    for o in bpy.context.scene.objects:  # the body, and its clothes and hair, wherever they hang
        if o.type == "MESH" and o.data.shape_keys is not None:  # the mix of its keys, applied to the mesh
            with bpy.context.temp_override(object=o, active_object=o, selected_objects=[o]):
                bpy.ops.object.shape_key_remove(all=True, apply_mix=True)
    return rig


CC0_WORDS = {"cc0", "1", "0", "10", "v1", "universal", "public", "domain", "dedication", "license", "licence",
             "creative", "commons"}


def is_cc0(licence):
    """Whether a pack's licence text is CC0 and nothing else, however it is written: "CC0", "CC-0", "CC0-1.0",
    "CC0 1.0 Universal Public Domain Dedication", "Creative Commons Zero". Every word must be one of CC0's own, so
    text that names another licence too ("CC0 + CC-BY") is not."""
    text = re.sub(r"creative\s*commons\s*zero|\bcc[\s_-]*0", "cc0", licence.lower())
    words = re.findall(r"[a-z0-9]+", text)
    return "cc0" in words and all(w in CC0_WORDS for w in words)


def licence_of(name, kind, packs):
    """An asset's licence as the MakeHuman packs installed in `packs` record it ("" when none does). A pack's JSON
    maps each asset's name to its details, with its kind under "type" (skins, hair, clothes, eyes...) and its licence
    under "license" (makehuman_system_assets.json: {"afro01": {"type": "hair", "license": "CC0", ...}, ...})."""
    for pack in sorted(packs.glob("*.json")):
        try:
            entry = json.loads(pack.read_text(encoding="utf-8")).get(name)
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(entry, dict) and str(entry.get("type", kind)).rstrip("s") == kind.rstrip("s") \
                and entry.get("license"):  # "skins" or "skin": one kind
            return str(entry["license"])
    return ""


# ---- saving ---------------------------------------------------------------------------------------------------


DRAWN = ("MESH", "CURVE", "SURFACE", "META", "FONT")


def save(out):
    """Everything that renders, with what holds it (armatures, empties), as one .glb."""
    bpy.context.view_layer.update()  # the view layer's objects as the recipe left them (linked, excluded)
    hidden = hidden_collections()
    meshes = [o for o in bpy.context.scene.objects if o.type in DRAWN and rendered(o, hidden)]
    if not meshes:
        raise SystemExit("the recipe made nothing that renders (no mesh, curve or text in the scene)")
    # with what holds and moves them: their parents and the skeletons that bend them, which never render themselves
    # (a rig is often hidden from renders), as long as they are in the view layer
    layer = bpy.context.view_layer.objects
    keep = dict.fromkeys(meshes)
    for m in meshes:
        holders = [m.parent] + [mod.object for mod in m.modifiers if mod.type == "ARMATURE"]
        for h in holders:
            while h is not None:  # an empty or a rig; a mesh, light or camera that holds it is not part of the model
                if h.name in layer and h.type in ("ARMATURE", "EMPTY"):
                    keep[h] = None
                h = h.parent
    keep = list(keep)
    # it renders, so it is part of the model, even hidden in the viewport (which could not be selected): every
    # collection is shown in the viewport too, as only what is shown can be selected and saved
    def show(layer):
        layer.hide_viewport = False
        for child in layer.children:
            show(child)

    show(bpy.context.view_layer.layer_collection)
    for c in bpy.data.collections:
        c.hide_viewport = False
    for o in keep:
        o.hide_viewport, o.hide_select = False, False
        o.hide_set(False)
    bpy.ops.object.select_all(action="DESELECT")
    for o in keep:
        o.select_set(True)
    missed = [o.name for o in keep if not o.select_get()]
    if missed:
        raise SystemExit(f"could not select {', '.join(missed)} to save it, though it renders")
    bpy.ops.export_scene.gltf(filepath=out, export_format="GLB", use_selection=True, export_apply=True,
                              export_animations=True, check_existing=False)
    bones = sum(len(o.data.bones) for o in keep if o.type == "ARMATURE")
    clips = set()  # the actions it holds: active, on NLA strips, and on shape keys
    for o in keep:
        for ad in (o.animation_data, getattr(getattr(o.data, "shape_keys", None), "animation_data", None)):
            if ad is not None:
                clips |= {ad.action.name} if ad.action else set()
                clips |= {s.action.name for t in ad.nla_tracks for s in t.strips if s.action}
    say(event="made", meshes=len(meshes), bones=bones, animations=len(clips))


def main():
    job = job_from_argv()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    maker, spec, root = job["maker"], job["spec"], job["root"]
    if maker == "script":
        make_script(spec, root)
    elif maker == "blend":
        make_blend(spec, root)
    elif maker == "mpfb":
        make_mpfb(spec, root, job.get("mpfb_install", "install MPFB"))
    else:
        raise SystemExit(f"no maker {maker!r}")
    save(job["out"])
    say(event="done", ms=round((time.perf_counter() - t_start) * 1000))


try:
    main()
except SystemExit as e:
    say(event="error", message=str(e))
    raise
except Exception as e:  # noqa: BLE001 - any fault is reported to the caller on stdout, then Blender exits non-zero
    import traceback

    # where in a recipe's script it failed, if it did: the last frame outside this file
    frames = [f for f in traceback.extract_tb(e.__traceback__) if Path(f.filename).resolve() != Path(__file__).resolve()
              and not f.filename.startswith("<")]
    where = f" (at {frames[-1].filename}, line {frames[-1].lineno})" if frames else ""
    say(event="error", message=f"{type(e).__name__}: {e}{where}")
    sys.exit(1)
