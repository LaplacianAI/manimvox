"""A shot as the scene Bloodshot draws (issue #91; experimental, feature "shots").

Bloodshot has no scene builder to do it, so the numbers are worked out here to stand, frame and light a shot as the
Blender engine does: every model scaled together to a bounding sphere of radius SIZE, resting on the ground, seen from
the camera `shot.view` gives. Everything is in glTF's axes: right +X, up +Y, toward the camera +Z. What this engine
cannot draw, `missing` names."""
from __future__ import annotations

import math

import numpy as np

from .bloodshot_model import SHRUNK, corners, drawn, refused
from .shot import Shot, Timing, focus_at, gltf_json, shaken, view

SIZE = 2.0  # the radius of the models' bounding sphere
SENSOR = 36.0  # mm, along the frame's longer side
MARGIN = 1.1  # the frame holds a sphere this many times the models'
CLEAR = 0.02  # subject radii: as near the ground as a shake may take the camera
SHUTTER = 0.5  # frames the shutter is open for, around each frame's moment
UP = np.array([0.0, 1.0, 0.0])


# ---- models ----------------------------------------------------------------------------------------------------
def _ends(points: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    return points.min(axis=0), points.max(axis=0)


def _scaled(k: float, at=(0.0, 0.0, 0.0)) -> np.ndarray:
    out = np.diag([k, k, k, 1.0])
    out[:3, 3] = at
    return out


def _placed(points: np.ndarray, place) -> np.ndarray:
    """Where `place` (shot.Place) stands a model: `size` along its longest side, then turned about the middle of its
    underside, which goes to `at`, or stays where the file has it."""
    lo, hi = _ends(points)
    k = place.size / max(hi - lo) if place.size else 1.0
    under = np.array([(lo[0] + hi[0]) / 2, lo[1], (lo[2] + hi[2]) / 2])
    a = math.radians(place.turn)
    out = np.eye(4)
    out[:3, :3] = np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]]) * k
    out[:3, 3] = (under if place.at is None else np.array(place.at)) - out[:3, :3] @ under
    return out


def _moved(points: np.ndarray, m: np.ndarray) -> np.ndarray:
    return points @ m[:3, :3].T + m[:3, 3]


def stand(shot: Shot) -> tuple[dict[str, np.ndarray], np.ndarray, dict[str, np.ndarray]]:
    """Each asset's transform, the middle of them all and each one's own. Raises ValueError when they have no size."""
    points, mats = {}, {}
    for aid, path in sorted(shot.assets.items()):
        try:
            points[aid] = corners(path)
        except (KeyError, IndexError, TypeError) as e:
            raise ValueError(f"{path.name}: not a whole glTF model ({type(e).__name__}: {e})") from None
        except ValueError as e:
            raise ValueError(f"{path.name}: {e}") from None
        mats[aid] = _placed(points[aid], shot.places[aid]) if aid in shot.places else np.eye(4)
        points[aid] = _moved(points[aid], mats[aid])
    lo, hi = _ends(np.concatenate(list(points.values())))
    radius = float(np.linalg.norm(hi - lo)) / 2
    if not radius > 0:
        raise ValueError("the models have no size")
    k = SIZE / radius
    whole = _scaled(k, -np.array([(lo[0] + hi[0]) / 2, lo[1], (lo[2] + hi[2]) / 2]) * k)
    middles = {aid: sum(_ends(_moved(p, whole))) / 2 for aid, p in points.items()}
    return {aid: whole @ m for aid, m in mats.items()}, np.array([0.0, (hi[1] - lo[1]) / 2 * k, 0.0]), middles


# ---- the camera ------------------------------------------------------------------------------------------------
def fov_y(lens: float, size: tuple[int, int]) -> float:
    return math.degrees(2 * math.atan(SENSOR / (2 * lens) * size[1] / max(size)))


def _euler(x: float, y: float, z: float) -> np.ndarray:
    """Degrees about X, then Y, then Z."""
    (a, b, c), (sa, sb, sc) = np.cos(np.radians([x, y, z])), np.sin(np.radians([x, y, z]))
    return np.array([[c, -sc, 0], [sc, c, 0], [0, 0, 1]]) @ np.array([[b, 0, sb], [0, 1, 0], [-sb, 0, b]]) \
        @ np.array([[1, 0, 0], [0, a, -sa], [0, sa, a]])


def _eye(shot: Shot, middle: np.ndarray, whole: float, pose: list[float], shake: list[float], focus: np.ndarray | None,
         ) -> dict:
    """The camera for [azimuth, distance, elevation, slide], in degrees and shares of `whole` (the distance that
    frames the models), shaken by [right, up, back] distances and degrees about the same axes."""
    azimuth, distance, elevation, slide = pose
    a, e, d = math.radians(azimuth), math.radians(elevation), distance * whole
    right = np.array([math.cos(a), 0.0, -math.sin(a)])
    back = np.array([math.sin(a) * math.cos(e), math.sin(e), math.cos(a) * math.cos(e)])
    axes = np.column_stack([right, np.cross(back, right), back])
    aim = middle + right * slide * SIZE
    shift = axes @ (np.array(shake[:3]) * d)
    if shot.ground and any(shake):  # a shake never takes it through the ground, on whichever side of it the moves are
        height = middle[1] + d * math.sin(e)
        side = 1 if height >= 0 else -1
        shift = shift + UP * side * max(0.0, min(side * height, CLEAR * SIZE) - side * (height + shift[1]))
    eye, axes = aim + back * d + shift, axes @ _euler(*shake[3:])
    ahead = -axes[:, 2]
    level = np.cross(ahead, UP)
    level /= np.linalg.norm(level)
    over = np.cross(level, ahead)
    return {"eye": _xyz(eye), "target": _xyz(eye + ahead * d),
            "roll": math.degrees(math.atan2(axes[:, 1] @ level, axes[:, 1] @ over)),
            "focus": max(float((focus - eye) @ ahead), 1e-3) if focus is not None else d}


def _eyes(shot: Shot, when: Timing, times: list[float], blur: bool, middle: np.ndarray, middles: dict,
          size: tuple[int, int], dof: bool) -> list[list[dict]]:
    """The camera on every frame; with `blur`, as its shutter opens and closes, between it and its neighbours."""
    fov = 2 * math.atan(SENSOR / (2 * shot.lens) * min(size) / max(size))
    whole = SIZE / math.sin(fov / 2) * MARGIN
    keys = []
    for t in times:
        v, at = view(shot, when, t), None
        if dof:
            a, b, k = focus_at(shot, when, t)
            at = middles[a] + (middles[b] - middles[a]) * k
        keys.append((np.array([v.azimuth, v.distance, v.elevation, v.slide]), np.array(shaken(shot, when, t)), at))

    def between(a, b, k):
        return [x if x is None else x + (y - x) * k for x, y in zip(a, b)]

    out = []
    for n, key in enumerate(keys):
        poses = [key]
        if blur:
            before, after = keys[max(n - 1, 0)], keys[min(n + 1, len(keys) - 1)]
            poses = [between(key, before, SHUTTER / 2), between(key, after, SHUTTER / 2)]
        out.append([_eye(shot, middle, whole, *pose) for pose in poses])
    return out


# ---- light and materials ---------------------------------------------------------------------------------------
def _xyz(v) -> dict:
    return {"x": float(v[0]), "y": float(v[1]), "z": float(v[2])}


def _lamp(spec: dict, middle: np.ndarray) -> dict:
    """A lamp of a light preset (see presets._lamp): an area lamp's watts as the radiance of its square panel."""
    a, e = math.radians(spec["azimuth"]), math.radians(spec["elevation"])
    away = np.array([math.sin(a) * math.cos(e), math.sin(e), math.cos(a) * math.cos(e)])
    color, zero = np.array(spec["color"], dtype=float), _xyz((0, 0, 0))
    if spec["kind"] == "sun":
        return {"sun": True, "at": _xyz(-away), "u": zero, "v": zero, "light": _xyz(color * spec["power"]),
                "angle": max(spec["size"] / 2, 0.05)}
    side = spec["size"] * SIZE
    u = np.cross(UP, -away)
    u = u / np.linalg.norm(u) if np.linalg.norm(u) > 1e-6 else np.array([1.0, 0.0, 0.0])
    return {"sun": False, "at": _xyz(middle + away * spec["distance"] * SIZE), "u": _xyz(u * side),
            "v": _xyz(np.cross(-away, u) * side), "light": _xyz(color * spec["power"] / (math.pi * side * side)),
            "angle": 0.0}


def _material(spec: dict) -> dict:
    """A material preset, in Blender's names for its settings, as Bloodshot's."""
    get = spec.get
    scatter = np.array(get("Subsurface Radius", (1.0, 0.2, 0.1))) * get("Subsurface Scale", 0.05) \
        * get("Subsurface Weight", 0.0)
    return {"albedo": _xyz(get("Base Color", (0.8, 0.8, 0.8))), "metallic": get("Metallic", 0.0),
            "roughness": get("Roughness", 0.5), "ior": get("IOR", 1.5), "glass": get("Transmission Weight", 0.0),
            "coat": get("Coat Weight", 0.0), "coat_roughness": get("Coat Roughness", 0.03),
            "sheen": get("Sheen Weight", 0.0), "scatter": _xyz(scatter),
            "emission": _xyz(np.array(get("Emission Color", (1.0, 1.0, 1.0))) * get("Emission Strength", 0.0))}


# ---- the scene -------------------------------------------------------------------------------------------------
def scene(shot: Shot, when: Timing, times: list[float], size: tuple[int, int], final: bool, rel) -> dict:
    """What shot.blood reads, but with the models and the sky named by `rel`, relative to the project. Raises
    ValueError for a model it cannot measure."""
    mats, middle, middles = stand(shot)
    dof = final and shot.focus is not None
    light = shot.light or {}
    return {
        "models": [{"file": rel(p), "matrix": [float(v) for v in mats[aid][:3].T.ravel()],
                    "material": [_material(shot.materials[aid])] if aid in shot.materials else []}
                   for aid, p in sorted(shot.assets.items())],
        "sky": shot.hdri, "sky_strength": shot.strength,
        # it reads a mirrored dome from +Z, where Blender starts from +X
        "sky_rotation": math.radians(90 - shot.rotation),
        "background": list(light.get("background") or ()),
        "floor": [0.0, SIZE * 20] if shot.ground else [],
        # a panel with no size gives no light in Blender
        "lamps": [_lamp(spec, middle) for spec in light.get("lamps") or ()
                  if spec["kind"] == "sun" or spec["size"] > 0],
        "frames": _eyes(shot, when, times, final and len(times) > 1, middle, middles, size, dof),
        "fov": fov_y(shot.lens, size), "aperture": shot.lens / 1000 / (2 * shot.fstop) if dof else 0.0,
    }


def missing(shot: Shot) -> list[str]:
    """What in `shot` this engine cannot draw, each with what to do about it."""
    out = [f"motion {m.text()}: it only moves the camera, not the models" for m in shot.motion]
    out += [f"effect {e.text()}" for e in shot.effects]
    out += [f"asset {aid}: the xray material" for aid, m in sorted(shot.materials.items()) if m.get("kind") == "xray"]
    for aid, path in sorted(shot.assets.items()):
        try:
            faults = refused(path, shot.materials.get(aid))
        except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError) as e:
            faults = [f"not a whole glTF model ({type(e).__name__}: {e})"]
        out += [f"asset {aid} ({path.name}): {f}" for f in faults]
    if not out:
        try:
            mats, _, _ = stand(shot)
            out += [f"asset {aid} ({shot.assets[aid].name}): its units are too small for its size; export it in metres"
                    for aid, m in mats.items() if any(abs(np.linalg.det((m @ world)[:3, :3])) < SHRUNK
                                                      for _, world in drawn(gltf_json(shot.assets[aid])))]
        except ValueError as e:
            out.append(str(e))
    return out
