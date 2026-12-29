"""Presets for shots (issue #91 section 4.3, phase 3a): materials, lights and camera moves by name, so a shot is
written in words an agent can choose between rather than numbers it must tune.

Every number lives here, on the MIT side; the Blender bridge only applies what it is given (shader inputs, lamps,
a background colour). Sizes assume the bridge's frame: the assets together fill a sphere of radius 2 resting on
the ground, so a lamp 3 radii away is 6 units from the middle of the subject.
"""
from __future__ import annotations

import math
import re

# ---- materials -------------------------------------------------------------------------------------------------
# Principled BSDF inputs by their Blender 4.x names; colours are linear RGB. "xray" is not a Principled material:
# the bridge draws it as a see-through glow, strongest at the edges.
MATERIALS: dict[str, dict] = {
    "skin": {"Base Color": [0.80, 0.52, 0.42], "Roughness": 0.45, "Subsurface Weight": 0.35,
             "Subsurface Radius": [1.0, 0.35, 0.2], "Subsurface Scale": 0.05, "Sheen Weight": 0.1},
    "bone": {"Base Color": [0.85, 0.80, 0.68], "Roughness": 0.6, "Subsurface Weight": 0.08,
             "Subsurface Radius": [1.0, 0.9, 0.7], "Subsurface Scale": 0.02},
    "muscle": {"Base Color": [0.50, 0.08, 0.07], "Roughness": 0.35, "Subsurface Weight": 0.25,
               "Subsurface Radius": [1.0, 0.2, 0.1], "Subsurface Scale": 0.04, "Coat Weight": 0.2},
    "blood": {"Base Color": [0.30, 0.005, 0.005], "Roughness": 0.08, "Coat Weight": 0.6, "Coat Roughness": 0.05},
    "metal": {"Base Color": [0.90, 0.90, 0.92], "Metallic": 1.0, "Roughness": 0.22},
    "glass": {"Base Color": [1.0, 1.0, 1.0], "Roughness": 0.0, "Transmission Weight": 1.0, "IOR": 1.45},
    "plastic": {"Base Color": [0.80, 0.80, 0.80], "Roughness": 0.35, "Coat Weight": 0.1},
    "xray": {"kind": "xray", "Color": [0.35, 0.75, 1.0], "Strength": 2.0},
}


def hex_linear(text: str) -> list[float]:
    """#rrggbb (sRGB, as a designer writes it) as linear RGB, as a shader takes it. Raises ValueError."""
    if not isinstance(text, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", text):
        raise ValueError(f"a colour is #rrggbb, such as #c0392b, got {text!r}")

    def lin(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    return [round(lin(int(text[i:i + 2], 16) / 255), 5) for i in (1, 3, 5)]


def material(name: str, color: str | None = None) -> dict:
    """The preset's settings, its colour replaced by `color` (#rrggbb) if given."""
    m = dict(MATERIALS[name])
    if color is not None:
        m["Color" if m.get("kind") == "xray" else "Base Color"] = hex_linear(color)
    return m


DESCRIBE_MATERIALS = {
    "skin": "soft, warm, light passes a little under the surface", "bone": "pale, matte, a touch translucent",
    "muscle": "deep red, wet sheen", "blood": "dark red, glossy", "metal": "polished steel",
    "glass": "clear, refracting", "plastic": "light grey, satin", "xray": "see-through glow, bright at the edges",
}


# ---- lights ----------------------------------------------------------------------------------------------------
def kelvin(k: float) -> list[float]:
    """The colour of light at `k` kelvin as linear RGB, brightest channel 1 (Tanner Helland's fit)."""
    t = k / 100
    r = 255.0 if t <= 66 else 329.698727446 * (t - 60) ** -0.1332047592
    g = 99.4708025861 * math.log(t) - 161.1195681661 if t <= 66 else \
        288.1221695283 * (t - 60) ** -0.0755148492
    b = 255.0 if t >= 66 else (0.0 if t <= 19 else 138.5177312231 * math.log(t - 10) - 305.0447927307)
    rgb = [min(255.0, max(0.0, v)) / 255 for v in (r, g, b)]
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    top = max(lin)
    return [round(c / top, 5) for c in lin]


def _lamp(kind: str, azimuth: float, elevation: float, power: float, k: float, size: float = 2.0,
          distance: float = 3.0) -> dict:
    """A lamp aimed at the middle of the subject, from `azimuth` degrees (0 in front of the camera's start,
    positive to the camera's right) and `elevation` degrees, `distance` subject radii away. `power` is watts for an
    area lamp and strength for a sun; `size` is an area lamp's side in subject radii, or a sun's angle in degrees."""
    return {"kind": kind, "azimuth": azimuth, "elevation": elevation, "distance": distance, "power": power,
            "size": size, "color": kelvin(k)}


# hdri: Blender's studio HDRI by name; strength of it; background: what the camera sees behind the subject (None:
# the HDRI itself, else linear RGB); lamps on top. The HDRI always lights the scene, even behind a background.
LIGHTS: dict[str, dict] = {
    "studio": {"hdri": "studio", "strength": 1.0, "background": None, "lamps": [
        _lamp("area", -45, 35, 400, 5600, size=3), _lamp("area", 150, 30, 250, 6500, size=2)]},
    "clinical": {"hdri": "interior", "strength": 0.8, "background": [0.82, 0.86, 0.88], "lamps": [
        _lamp("area", -30, 50, 600, 6500, size=4), _lamp("area", 40, 20, 300, 6500, size=4),
        _lamp("area", 180, 45, 300, 7000, size=2)]},
    "dramatic": {"hdri": "night", "strength": 0.05, "background": [0.004, 0.004, 0.006], "lamps": [
        _lamp("area", -80, 25, 900, 3800, size=1.2), _lamp("area", 160, 35, 700, 8000, size=1.0)]},
    "sunset": {"hdri": "sunset", "strength": 1.0, "background": None, "lamps": [
        _lamp("sun", -60, 8, 6.0, 2300, size=1.5)]},
    "night": {"hdri": "night", "strength": 0.5, "background": [0.004, 0.007, 0.02], "lamps": [
        _lamp("sun", 120, 30, 0.6, 9500, size=0.5), _lamp("area", -40, 20, 120, 3200, size=1.0)]},
}

DESCRIBE_LIGHTS = {
    "studio": "even and neutral: a soft key, a fill, the studio HDRI", "clinical": "bright, cool, shadowless, "
    "pale background", "dramatic": "dark background, a warm key from the side and a cool rim",
    "sunset": "low warm sun, long shadows, the sunset sky", "night": "dim moonlight and a warm lamp, dark blue sky",
}


# ---- particles -------------------------------------------------------------------------------------------------
# What an `emit` effect gives off. Lengths are in subject radii, times in seconds. Each second `rate` particles leave
# the asset's surface (or, with `above`, the air around it, that far up and out to each side) at `speed` straight off it,
# `spread` any way and `lift` upwards; `drag` a second brings each to its own steady `fall` (negative) or rise, while
# it sways by `wobble`. `streak` draws it out along its path by so many seconds of travel. `look` is how the bridge
# shades it: glow (hot to dark as it ages), matte or bubble, and `strength` the light of its own it gives; `sides` is how round it is (an icosphere's subdivisions).
PARTICLES: dict[str, dict] = {
    "sparks": {"rate": 320, "life": 1.0, "size": 0.0035, "speed": 0.9, "spread": 0.7, "lift": 0.9, "drag": 0.9,
               "fall": -2.6, "wobble": 0.0, "streak": 0.045, "above": 0.0, "look": "glow", "sides": 1,
               "color": [1.0, 0.22, 0.02], "strength": 9.0},
    "dust": {"rate": 130, "life": 6.0, "size": 0.0045, "speed": 0.10, "spread": 0.10, "lift": 0.03, "drag": 0.8,
             "fall": 0.015, "wobble": 0.06, "streak": 0.0, "above": 0.0, "look": "matte", "sides": 1,
             "color": [0.62, 0.55, 0.45], "strength": 0.15},
    "bubbles": {"rate": 24, "life": 3.5, "size": 0.034, "speed": 0.15, "spread": 0.08, "lift": 0.1, "drag": 2.0,
                "fall": 0.50, "wobble": 0.05, "streak": 0.0, "above": 0.0, "look": "bubble", "sides": 3,
                "color": [0.85, 0.95, 1.0], "strength": 0.0},
    "snow": {"rate": 300, "life": 6.0, "size": 0.008, "speed": 0.0, "spread": 0.06, "lift": 0.0, "drag": 2.0,
             "fall": -0.55, "wobble": 0.08, "streak": 0.0, "above": 2.4, "look": "matte", "sides": 2,
             "color": [0.92, 0.95, 1.0], "strength": 0.35},
}
PARTICLES_LIVES = (0.7, 1.3)  # the shortest and the longest life, times `life`
PARTICLES_MOST = 20000  # in one effect: a long one gives off fewer a second, rather than fill the memory

DESCRIBE_PARTICLES = {
    "sparks": "hot streaks thrown off the surface, falling and going dark: grinding, welding, a short circuit",
    "dust": "fine motes drifting off the surface: age, wear, something just moved",
    "bubbles": "clear bubbles rising off the surface: water, boiling, a gas given off",
    "snow": "flakes falling all around the asset: cold, winter",
}

# ---- smoke and fire --------------------------------------------------------------------------------------------
# What an `emit` effect gives off by a real simulation (see fluids.py). `before` seconds are worked out ahead of a shot
# it is there from the start of, and it thins out for `after` seconds once its second mark stops it. `flow` is for the
# simulation, whose key it is in: `fuel` burns (0 for none), `density` of smoke comes off the surface, `heat` lifts it,
# `swirl` makes it curl, it is gone `fades` seconds after it came off, and it is followed up for `rise` of the source's
# sizes and a little more, in cells of its size over `cells`. The rest is only how it is drawn: `color`, how thick it is
# to look through (`strength`) and how brightly its flames shine (`glow`).
FLUIDS: dict[str, dict] = {
    "smoke": {"before": 4.0, "after": 5.0, "color": [0.42, 0.42, 0.44], "strength": 9.0, "glow": 0.0,
              "flow": {"fuel": 0.0, "density": 1.0, "heat": 2.0, "swirl": 0.1, "fades": 5.0, "rise": 2.4,
                       "cells": 16}},
    "fire": {"before": 2.0, "after": 3.0, "color": [1.0, 0.2, 0.02], "strength": 1.6, "glow": 4.0,
             "flow": {"fuel": 1.0, "density": 0.6, "heat": 1.0, "swirl": 0.35, "fades": 2.0, "rise": 1.9,
                      "cells": 20}},
}

DESCRIBE_FLUIDS = {
    "smoke": "smoke rising and curling off the surface, simulated: a chimney, an exhaust, something overheating",
    "fire": "flames with a little smoke, simulated: burning, an engine, a torch",
}


# ---- camera moves ----------------------------------------------------------------------------------------------
# a camera move: what `amount` means, its default, and the range it may take
MOVES = {
    "orbit": ("degrees around the subject; negative goes the other way", 90.0, (-3600.0, 3600.0)),
    "push_in": ("how much closer, as a share of the distance (0.3 is 30% closer)", 0.3, (0.0, 0.9)),
    "pull_out": ("how much farther, as a share of the distance (0.3 is 30% farther)", 0.3, (0.0, 4.0)),
    "crane": ("degrees the camera rises (negative sinks), seen from the side", 20.0, (-80.0, 80.0)),
    "dolly": ("how far the camera slides sideways, in subject radii (positive to its right)", 0.5, (-3.0, 3.0)),
    "rack_focus": ("unused: the focus moves to the asset named by `focus` (needs camera.dof)", 0.0, (0.0, 0.0)),
    "handheld": ("how much of the recording named by `shake`: 0 is still, 1 is as recorded", 1.0, (0.0, 2.0)),
}

# ---- a project's own presets (shots/presets.json) --------------------------------------------------------------
PROJECT_FILE = "presets.json"  # in the project's shots/ folder
MATERIAL_KEYS = {  # a friendly name -> the Principled input it sets, and its range
    "roughness": ("Roughness", 0.0, 1.0), "metallic": ("Metallic", 0.0, 1.0),
    "transmission": ("Transmission Weight", 0.0, 1.0), "subsurface": ("Subsurface Weight", 0.0, 1.0),
    "coat": ("Coat Weight", 0.0, 1.0), "sheen": ("Sheen Weight", 0.0, 1.0), "ior": ("IOR", 1.0, 3.0),
    "emission_strength": ("Emission Strength", 0.0, 100.0),
}
LAMP_RANGES = {"azimuth": (-360.0, 360.0), "elevation": (-90.0, 90.0), "distance": (0.5, 50.0),
               "power": (0.0, 100000.0), "kelvin": (1000.0, 40000.0), "size": (0.0, 50.0)}


def _number(value, at: str, lo: float, hi: float, errors: list[str]) -> float | None:
    try:
        ok = not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value) \
            and lo <= value <= hi
    except OverflowError:
        ok = False
    if not ok:
        errors.append(f"{at} must be a number from {lo:g} to {hi:g}, got {value!r}")
        return None
    return float(value)


def _material(name: str, spec: object, at: str, errors: list[str]) -> dict | None:
    """A project material: a built-in (`like`, default plastic) with its colour and values changed."""
    if not isinstance(spec, dict):
        errors.append(f"{at} must be an object, got {spec!r}")
        return None
    extra = sorted(set(spec) - {"like", "color", "emission", *MATERIAL_KEYS})
    if extra:
        errors.append(f"{at}: {', '.join(map(repr, extra))} not known (it knows like, color, emission, "
                      f"{', '.join(MATERIAL_KEYS)})")
    like = spec.get("like", "plastic")
    if not isinstance(like, str) or like not in MATERIALS:
        errors.append(f"{at}.like must be a built-in material ({', '.join(MATERIALS)}), got {like!r}")
        return None
    out = dict(MATERIALS[like])
    try:
        if "color" in spec:
            out["Color" if out.get("kind") == "xray" else "Base Color"] = hex_linear(spec["color"])
        if "emission" in spec:
            out["Emission Color"] = hex_linear(spec["emission"])
            out.setdefault("Emission Strength", 1.0)
    except ValueError as e:
        errors.append(f"{at}: {e}")
    if out.get("kind") == "xray" and set(spec) & {*MATERIAL_KEYS, "emission"}:
        errors.append(f"{at}: an xray material takes only color")
        return None
    for key, (field, lo, hi) in MATERIAL_KEYS.items():
        if key in spec:
            v = _number(spec[key], f"{at}.{key}", lo, hi, errors)
            if v is not None:
                out[field] = v
    return out


def _light(name: str, spec: object, at: str, errors: list[str], hdri) -> dict | None:
    """A project light: a built-in (`like`, default studio) with its HDRI, strength, background or lamps changed.
    `hdri(value, at)` checks an HDRI name or file and returns what the shot stores, or None."""
    if not isinstance(spec, dict):
        errors.append(f"{at} must be an object, got {spec!r}")
        return None
    extra = sorted(set(spec) - {"like", "hdri", "strength", "background", "lamps"})
    if extra:
        errors.append(f"{at}: {', '.join(map(repr, extra))} not known (it knows like, hdri, strength, background, "
                      "lamps)")
    like = spec.get("like", "studio")
    if not isinstance(like, str) or like not in LIGHTS:
        errors.append(f"{at}.like must be a built-in light ({', '.join(LIGHTS)}), got {like!r}")
        return None
    out = {**LIGHTS[like], "lamps": list(LIGHTS[like]["lamps"])}
    if "hdri" in spec:
        out["hdri"] = hdri(spec["hdri"], f"{at}.hdri", errors)
    if "strength" in spec:
        out["strength"] = _number(spec["strength"], f"{at}.strength", 0, 100, errors)
    if "background" in spec:
        bg = spec["background"]
        try:
            out["background"] = None if bg is None else hex_linear(bg)
        except ValueError as e:
            errors.append(f"{at}.background: {e} (or null to see the HDRI)")
    if "lamps" in spec:
        lamps = spec["lamps"]
        if not isinstance(lamps, list):
            errors.append(f"{at}.lamps must be a list, got {lamps!r}")
            return out
        out["lamps"] = []
        for i, lamp in enumerate(lamps):
            la = f"{at}.lamps[{i}]"
            if not isinstance(lamp, dict):
                errors.append(f"{la} must be an object, got {lamp!r}")
                continue
            extra = sorted(set(lamp) - {"kind", *LAMP_RANGES})
            if extra:
                errors.append(f"{la}: {', '.join(map(repr, extra))} not known (it knows kind, "
                              f"{', '.join(LAMP_RANGES)})")
            kind = lamp.get("kind", "area")
            if kind not in ("area", "sun"):
                errors.append(f"{la}.kind must be area or sun, got {kind!r}")
                continue
            vals = {"azimuth": 0.0, "elevation": 30.0, "distance": 3.0, "power": 300.0 if kind == "area" else 3.0,
                    "kelvin": 5600.0, "size": 2.0 if kind == "area" else 1.0}
            for key, (lo, hi) in LAMP_RANGES.items():
                if key in lamp:
                    v = _number(lamp[key], f"{la}.{key}", lo, hi, errors)
                    if v is not None:
                        vals[key] = v
            out["lamps"].append(_lamp(kind, vals["azimuth"], vals["elevation"], vals["power"], vals["kelvin"],
                                      size=vals["size"], distance=vals["distance"]))
    return out


FILE_FAULT = ("file", "")  # the key of faults in presets.json as a whole, not in one preset


def project_presets(folder, hdri) -> tuple[dict, dict, dict[tuple[str, str], list[str]]]:
    """The built-in materials and lights with the project's own from <folder>/presets.json added, and the faults
    found: (kind, name) -> its faults ("materials" or "lights"), or FILE_FAULT for the file as a whole. A preset with
    a fault is left out, so a shot reports it only if it names it. `hdri(value, at, errors)` checks an HDRI name or
    file and returns what the shot stores. A project preset may not take a built-in's name: it starts from one with
    `like` instead."""
    import json
    from pathlib import Path

    materials, lights = {k: dict(v) for k, v in MATERIALS.items()}, {k: dict(v) for k, v in LIGHTS.items()}
    faults: dict[tuple[str, str], list[str]] = {}
    path = Path(folder) / PROJECT_FILE
    if not path.is_file():
        return materials, lights, faults
    where = f"shots/{PROJECT_FILE}"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        faults[FILE_FAULT] = [f"{where}: not readable as JSON: {e}"]
        return materials, lights, faults
    if not isinstance(data, dict) or set(data) - {"materials", "lights"}:
        got = sorted(data) if isinstance(data, dict) else data
        faults[FILE_FAULT] = [f"{where} must be an object with \"materials\" and \"lights\", got {got!r}"]
        return materials, lights, faults
    for kind, table, make in (("materials", materials, _material), ("lights", lights, _light)):
        raw = data.get(kind, {})
        if not isinstance(raw, dict):
            faults.setdefault(FILE_FAULT, []).append(f"{where}: {kind} must be an object, got {raw!r}")
            continue
        for name, spec in raw.items():
            at, errors = f"{where}: {kind}.{name}", []
            if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", name):
                errors.append(f"{at}: not a preset name (lowercase letters, digits, - and _)")
            elif name in (MATERIALS if kind == "materials" else LIGHTS):
                errors.append(f"{at}: {name!r} is a built-in {kind[:-1]}; give yours another name and start "
                              f"from it with \"like\": \"{name}\"")
            else:
                made = make(name, spec, at, errors) if kind == "materials" else make(name, spec, at, errors, hdri)
                if made is not None and not errors:
                    table[name] = made
            if errors:
                faults[(kind, str(name))] = errors
    return materials, lights, faults
