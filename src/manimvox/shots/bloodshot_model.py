"""A shot's model as Bloodshot reads it (issue #91; experimental, feature "shots"): its size, and why one is refused.

Bloodshot's glTF reader takes a part of the format, stops at some of the rest and draws the remainder wrongly without a
word (an extension it does not know, a texture's transform, a shape key). So `refused` lets through what that reader is
known to draw as Blender does, and names whatever else a model has."""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np

from .shot import gltf_json

SHRUNK = 1e-12  # it refuses a part whose transform makes it smaller than this (its determinant)
LIGHTS = "KHR_lights_punctual"
READ = {f"KHR_materials_{k}" for k in ("transmission", "ior", "emissive_strength", "clearcoat", "specular", "sheen",
                                       "volume")}
IDLE = {"KHR_materials_variants", "KHR_xmp_json_ld"}  # they change nothing in the picture
# the textures of READ's materials that it reads, or that change nothing in the picture; it leaves out any other
TEXTURES = {"clearcoatNormalTexture", "thicknessTexture"}
CLEAR = 0.1  # glass rougher than this is frosted
NEAREST = 9728  # a sampler's magFilter: Blender's "Closest"
WHITE = 0.98  # glass with less than this in a channel has a colour


def _local(node: dict) -> np.ndarray:
    if "matrix" in node:
        return np.array(node["matrix"], dtype=float).reshape(4, 4).T  # glTF writes columns
    x, y, z, w = node.get("rotation", (0, 0, 0, 1))
    n = math.sqrt(x * x + y * y + z * z + w * w) or 1.0
    x, y, z, w = x / n, y / n, z / n, w / n
    turn = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    out = np.eye(4)
    out[:3, :3] = turn * np.array(node.get("scale", (1, 1, 1)), dtype=float)
    out[:3, 3] = node.get("translation", (0, 0, 0))
    return out


def _nodes(doc: dict):
    """Each node of the default scene, with its place in the model."""
    nodes, scenes = doc.get("nodes") or [], doc.get("scenes") or []
    roots = scenes[doc.get("scene", 0)].get("nodes", []) if scenes else range(len(nodes))
    todo, seen = [(k, np.eye(4)) for k in roots], set()
    while todo:
        k, parent = todo.pop()
        if k in seen:
            continue
        seen.add(k)
        world = parent @ _local(nodes[k])
        yield nodes[k], world
        todo += [(c, world) for c in nodes[k].get("children", ())]


def drawn(doc: dict):
    """Those of them that hold a mesh."""
    return ((node, world) for node, world in _nodes(doc) if "mesh" in node)


def corners(path: Path) -> np.ndarray:
    """The eight corners of the box around each mesh, as the model's nodes place it, from the bounds glTF requires a
    file to state. Raises ValueError for a model with none."""
    doc = gltf_json(path)
    accessors, out = doc.get("accessors") or [], []
    for node, world in drawn(doc):
        ends = [accessors[p["attributes"]["POSITION"]] for p in doc["meshes"][node["mesh"]]["primitives"]]
        lo = np.min([a["min"] for a in ends], axis=0)
        hi = np.max([a["max"] for a in ends], axis=0)
        box = np.array([[(lo, hi)[i >> k & 1][k] for k in range(3)] + [1.0] for i in range(8)])
        out.append((box @ world.T)[:, :3])
    if not out:
        raise ValueError("no mesh in the model")
    return np.concatenate(out)


def refused(path: Path, preset: dict | None = None) -> list[str]:
    """What in the model Bloodshot cannot draw, with what to do about it; `preset` is the material the shot gives it."""
    if path.suffix.lower() != ".glb":
        return ["it reads .glb files only; export the model as one"]
    doc = gltf_json(path)
    if not doc.get("scenes"):
        return ["it has no scene; export the model again"]
    return [*_parts(doc), *_materials(doc, preset), *_extensions(doc), *_stored(doc)]


def _parts(doc: dict) -> list[str]:
    parts, meshes, faults = list(drawn(doc)), doc.get("meshes") or [], []
    name = lambda node: meshes[node["mesh"]].get("name", node.get("name", "?"))
    lines = [m.get("name", f"#{k}") for k, m in enumerate(meshes)
             if any(p.get("mode", 4) != 4 for p in m["primitives"])]
    flat = [name(n) for n, _ in parts if any("NORMAL" not in p["attributes"] for p in meshes[n["mesh"]]["primitives"])]
    shrunk = [n.get("name", "?") for n, world in _nodes(doc) if abs(np.linalg.det(world[:3, :3])) < SHRUNK]
    if lines:  # it stops at one that nothing uses too
        faults.append(f"meshes of lines, points or strips ({_few(lines)}); export the model as triangles")
    elif flat:  # glTF has these drawn flat; Bloodshot rounds them off
        faults.append(f"meshes with no normals ({_few(flat)}); export the model with them")
    if any("skin" in n for n, _ in _nodes(doc)):
        faults.append("a skeleton")
    if any(any(n.get("weights") or meshes[n["mesh"]].get("weights") or ()) for n, _ in parts):
        faults.append("shape keys that are on; apply them, or export the model without them")
    if doc.get("animations"):  # Blender would stand it in its first animation's first pose
        faults.append("animations; export the model without them if it only stands")
    if shrunk:
        faults.append(f"parts shrunk to nothing ({_few(shrunk)}); delete them")
    return faults


def _materials(doc: dict, preset: dict | None) -> list[str]:
    all_, faults = doc.get("materials") or [], []
    used = [p for m in doc.get("meshes") or [] for p in m["primitives"]]
    worn = {p.get("material") for p in used}  # it reads no other
    named = lambda test: [m.get("name", f"#{k}") for k, m in enumerate(all_) if k in worn and test(m)]
    painted = any("COLOR_0" in p["attributes"] and (preset or "material" not in p) for p in used)
    # Bloodshot stops at these in a material that a preset replaces, too
    see = named(lambda m: m.get("alphaMode", "OPAQUE") != "OPAQUE")
    if see:
        faults.append(f"see-through materials ({_few(see)})")
    second = named(lambda m: any(info.get("texCoord", 0) for _, info in _textures(m)))
    if second:
        faults.append(f"textures laid by a second UV map ({_few(second)}); use the first for all of them")
    steep = named(lambda m: max(_extension(m, "specular").get("specularColorFactor", (1,))) > 1
                  or not 1 <= _extension(m, "ior").get("ior", 1.5) <= 3)
    if steep:
        faults.append(f"reflections it does not take ({_few(steep)}): a specular level over 0.5 in Blender, or an IOR "
                      "outside 1 to 3")
    textures, samplers = doc.get("textures") or [], doc.get("samplers") or []
    blocky = {k for k, x in enumerate(textures)
              if "sampler" in x and samplers[x["sampler"]].get("magFilter") == NEAREST}
    bare = {p["material"] for p in used if "material" in p and "TEXCOORD_0" not in p["attributes"]}
    if any(True for k in bare for _ in _textures(all_[k])):
        faults.append("a texture on a mesh with no UV map")
    if preset:
        its = ["its material preset"] if preset.get("Transmission Weight", 0) > 0 else []
        tinted = its if min(preset.get("Base Color", (0.8,))) < WHITE else []
        frosted = its if preset.get("Roughness", 0.5) > CLEAR else []
    else:
        dyed = {p["material"] for p in used if "material" in p and "COLOR_0" in p["attributes"]}
        tinted = [m.get("name", f"#{k}") for k, m in enumerate(all_) if k in worn and _tinted(m, k in dyed)]
        frosted = named(lambda m: _glass(m) and (m.get("pbrMetallicRoughness") or {}).get("roughnessFactor", 1) > CLEAR)
        sharp = named(lambda m: any(info["index"] in blocky for _, info in _textures(m)))
        if sharp:
            faults.append(f"textures drawn as hard-edged pixels ({_few(sharp)}), which it would blur")
        thin = named(lambda m: _glass(m) and m.get("doubleSided")
                     and _extension(m, "volume").get("thicknessFactor", 0) > 0)
        if thin:  # it takes these for a pane, Blender for a solid
            faults.append(f"glass with a thickness that is double-sided ({_few(thin)}); export it single-sided")
        lost = named(lambda m: any(key not in TEXTURES for ext in (m.get("extensions") or {}).values()
                                   for key, _ in _textures(ext))
                     or (_glass(m) and "metallicRoughnessTexture" in (m.get("pbrMetallicRoughness") or {})))
        if lost:
            faults.append(f"textures of a finish, such as a coat's, a sheen's or how rough glass is ({_few(lost)})")
    if tinted:
        faults.append(f"coloured glass ({_few(tinted)}), which it would draw clear or too deep")
    if frosted:
        faults.append(f"frosted glass ({_few(frosted)}), which it would draw dark; a roughness up to {CLEAR} is fine")
    if painted:
        faults.append("vertex colours, which would show through the material preset" if preset else
                      "vertex colours with no material; give the model one")
    return faults


def _extension(material: dict, name: str) -> dict:
    return (material.get("extensions") or {}).get(f"KHR_materials_{name}") or {}


def _glass(material: dict) -> bool:
    return _extension(material, "transmission").get("transmissionFactor", 0) > 0


def _tinted(material: dict, dyed: bool) -> bool:
    """Whether it is glass coloured at its surface (`dyed`: by vertex colours), or through its depth."""
    pbr, volume = material.get("pbrMetallicRoughness") or {}, _extension(material, "volume")
    surface = dyed or "baseColorTexture" in pbr or min(pbr.get("baseColorFactor", (1,))[:3]) < WHITE
    depth = "attenuationDistance" in volume and min(volume.get("attenuationColor", (1,))) < WHITE
    return _glass(material) and (surface or depth)


def _textures(material: dict):
    """The name and the settings of each texture in a material, its extensions' too."""
    for key, value in material.items():
        if isinstance(value, dict):
            if "index" in value:
                yield key, value
            else:
                yield from _textures(value)


def _extensions(doc: dict) -> list[str]:
    used = set(doc.get("extensionsUsed") or ())
    # a maker's own extension that a file does not require is for that maker's programs: Blender passes over it too
    odd = {e for e in used if e.startswith(("KHR_", "EXT_"))} | set(doc.get("extensionsRequired") or ())
    odd -= READ | IDLE | {LIGHTS}
    return (["lamps of its own; use a light preset"] if LIGHTS in used else []) + \
        ([f"glTF extensions it does not read ({_few(sorted(odd))}); export the model without them"] if odd else [])


def _stored(doc: dict) -> list[str]:
    """How the file keeps its data."""
    accessors, faults = doc.get("accessors") or [], []
    read = {p["attributes"].get(k) for m in doc.get("meshes") or [] for p in m["primitives"]
            for k in ("POSITION", "NORMAL", "TEXCOORD_0", "COLOR_0")}
    read |= {p.get("indices") for m in doc.get("meshes") or [] for p in m["primitives"]}
    bare = any("bufferView" not in a for a in accessors)
    if bare and any("targets" in p for m in doc.get("meshes") or [] for p in m["primitives"]):  # how Blender keeps them
        faults.append("shape keys; apply them, or export the model without them")
    elif bare or any("sparse" in accessors[k] for k in read - {None}):
        faults.append("sparse or compressed meshes; export the model without them")
    if len(doc.get("buffers") or ()) != 1 or "uri" in doc["buffers"][0]:
        faults.append("data kept outside the file; export the model as one .glb")
    images, textures = doc.get("images") or (), doc.get("textures") or ()
    if any(i.get("mimeType") not in ("image/png", "image/jpeg") or "bufferView" not in i for i in images) \
            or any("source" not in x for x in textures):
        faults.append("pictures that are not PNG or JPEG in the file itself")
    return faults


def _few(names: list[str]) -> str:
    return ", ".join(names[:4]) + ("..." if len(names) > 4 else "")
