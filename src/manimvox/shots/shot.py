"""A shot, version 1 (issue #91 section 4.3): what a realistic 3D shot shows, as renderer-neutral data.

A shot is `shots/<name>.json` in a project:

    {
      "assets": {"heart": {"file": "research/assets/heart.glb", "material": "muscle"}},
      "world": {"light": "clinical", "ground": true},
      "camera": {"lens": 50, "elevation": 18, "dof": {"focus": "heart", "fstop": 2.8},
                 "moves": [{"from": "open", "to": "close", "move": "orbit", "amount": 90}]},
      "marks": ["open", "close"]
    }

Times are marks, never seconds: the episode places them on the narration (phase 2). Until then a render takes
their times from `Timing`, which spaces them evenly unless told otherwise. `start` and `end` are marks every shot
has. The assets are framed together: the camera looks at the middle of all of them, from far enough away to see
them whole, and each move changes that view between two marks. Each model stands where its own file places it, so
parts exported from one scene line up; models made apart overlap at their origins (placing them is phase 3)."""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath, PureWindowsPath
from urllib.parse import unquote

from .presets import FILE_FAULT, HANDHELD, HANDHELD_SCALE, MOVES, hex_linear, project_presets

VERSION = 1
FOLDER = "shots"  # in the project: shots/<name>.json
NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
MODEL_TYPES = (".glb", ".gltf")
HDRI_TYPES = (".exr", ".hdr")
BUILTIN_HDRIS = ("studio", "city", "courtyard", "forest", "interior", "night", "sunrise", "sunset")  # Blender's
EDGES = ("start", "end")  # marks every shot has: its first and its last moment
SPACING = 2.0  # seconds between marks when nothing places them (phase 2 takes them from the narration)
MAX_LENGTH = 600.0  # seconds: a longer shot is a typo, not a shot (18,000 frames at 30 fps)

KEYS = {
    "shot": {"assets", "world", "camera", "marks"},
    "asset": {"file", "material", "color"},
    "world": {"light", "hdri", "strength", "rotation", "ground"},
    "camera": {"lens", "elevation", "dof", "moves"},
    "dof": {"focus", "fstop"},
    "move": {"from", "to", "move", "amount", "focus"},
}


class ShotError(ValueError):
    """A shot file that is missing, unreadable or not a valid shot; the message names the file and the fault."""


@dataclass(frozen=True)
class Move:
    start: str  # the mark it starts at
    end: str  # the mark it ends at
    kind: str  # a key of MOVES
    amount: float
    focus: str | None = None  # rack_focus: the asset the focus moves to


@dataclass(frozen=True)
class Shot:
    name: str
    assets: dict[str, Path]  # asset id -> the model file, inside the project
    hdri: str  # a name in BUILTIN_HDRIS, or a file inside the project
    strength: float = 1.0
    rotation: float = 0.0  # degrees the HDRI turns about the vertical
    ground: bool = True  # a plain floor under the assets, for their shadow
    lens: float = 50.0  # mm, on a 36 mm sensor
    elevation: float = 18.0  # degrees the camera looks down at the start
    focus: str | None = None  # depth of field on this asset (final quality only), None for none
    fstop: float = 2.8
    moves: tuple[Move, ...] = ()
    marks: tuple[str, ...] = ()  # in the order they happen, without start and end
    parts: tuple[Path, ...] = ()  # files the models read besides themselves: a .gltf's buffers and textures
    materials: dict[str, dict] = field(default_factory=dict)  # asset id -> its material's settings (presets)
    light: dict | None = None  # the light preset's background and lamps, or None for the HDRI alone
    light_name: str | None = None

    def files(self) -> list[Path]:
        """Every file the shot reads: what its picture depends on, besides the shot itself."""
        hdri = [Path(self.hdri)] if self.hdri not in BUILTIN_HDRIS else []
        return [*self.assets.values(), *hdri]

    def depends(self) -> list[Path]:
        """Every file the picture depends on: the shot's own files and the ones its models read."""
        return [*self.files(), *self.parts]

    def data(self, root: Path) -> dict:
        """The shot as plain data, its files relative to `root`: what a render's cache key reads."""
        rel = lambda p: Path(p).relative_to(root).as_posix()
        return {"version": VERSION, "assets": {k: rel(v) for k, v in sorted(self.assets.items())},
                "hdri": self.hdri if self.hdri in BUILTIN_HDRIS else rel(self.hdri), "strength": self.strength,
                "rotation": self.rotation, "ground": self.ground, "lens": self.lens, "elevation": self.elevation,
                "focus": self.focus, "fstop": self.fstop, "marks": list(self.marks),
                "moves": [[m.start, m.end, m.kind, m.amount, m.focus] for m in self.moves],
                "materials": dict(sorted(self.materials.items())), "light": self.light}


def shot_path(root: Path, name: str) -> Path:
    if not NAME.fullmatch(name):
        raise ShotError(f"{name!r} is not a shot name: lowercase letters, digits, - and _, starting with a letter "
                        "or digit")
    return Path(root) / FOLDER / f"{name}.json"


def shot_names(root: Path) -> list[str]:
    folder = Path(root) / FOLDER
    return sorted(p.stem for p in folder.glob("*.json") if NAME.fullmatch(p.stem)) if folder.is_dir() else []


def load_shot(root: Path, name: str) -> Shot:
    """Read and check shots/<name>.json; raises ShotError naming every fault found."""
    root = Path(root).resolve()
    path = shot_path(root, name)
    if not path.is_file():
        have = ", ".join(shot_names(root)) or "none yet"
        raise ShotError(f"no shot {path.relative_to(root).as_posix()} (shots here: {have})")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:  # ValueError covers bad UTF-8 and bad JSON
        raise ShotError(f"{path}: not readable as JSON: {e}") from e
    return parse_shot(raw, root, name, where=path.relative_to(root).as_posix())


def parse_shot(raw: object, root: Path, name: str, where: str = "the shot") -> Shot:
    root = Path(root).resolve()
    errors: list[str] = []

    def obj(value: object, kind: str, at: str) -> dict | None:
        """The object at `at`, its unknown keys reported; None (reported) when it is not an object."""
        if not isinstance(value, dict):
            errors.append(f"{at} must be an object, got {value!r}")
            return None
        extra = sorted(set(value) - KEYS[kind])
        if extra:
            errors.append(f"{at}: {', '.join(map(repr, extra))} not in shot version {VERSION} (it knows "
                          f"{', '.join(sorted(KEYS[kind]))})")
        return value

    def number(value: object, at: str, lo: float, hi: float, default: float) -> float:
        if value is None:
            return default
        try:  # an int too large for a float is out of range like any other
            ok = not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value) \
                and lo <= value <= hi
        except OverflowError:
            ok = False
        if not ok:
            errors.append(f"{at} must be a number from {lo:g} to {hi:g}, got {value!r}")
            return default
        return float(value)

    def inside(text: object, at: str, types: tuple[str, ...]) -> Path | None:
        return file_in(root, text, at, types, errors)

    top = obj(raw, "shot", where) or {}
    assets: dict[str, Path] = {}
    parts: list[Path] = []
    materials: dict[str, dict] = {}

    def hdri_of(value: object, at: str) -> str:
        return hdri_in(root, value, at, errors)

    all_materials, all_lights, faults = project_presets(root / FOLDER, lambda v, at, errs: hdri_in(root, v, at, errs))

    def named_fault(kind: str, name: object) -> bool:
        """Report the faults of a project preset this shot names (or of presets.json, when the name is in no table):
        a fault in a preset no shot names stops nothing. True when there was one to report."""
        if not isinstance(name, str):  # not a name at all: the shot's own fault, said by the caller
            return False
        found = faults.get((kind, name))
        if not found and name not in (all_materials if kind == "materials" else all_lights):
            found = faults.get(FILE_FAULT)
        errors.extend(found or [])
        return bool(found)
    raw_assets = top.get("assets")
    if not isinstance(raw_assets, dict) or not raw_assets:
        errors.append(f"{where}: 'assets' must name at least one model, such as "
                      '{"heart": {"file": "research/assets/heart.glb"}}')
    else:
        for aid, spec in raw_assets.items():
            if not NAME.fullmatch(aid):
                errors.append(f"assets: {aid!r} is not an asset id (lowercase letters, digits, - and _)")
                continue
            spec = obj(spec, "asset", f"assets.{aid}")
            if spec is None:
                continue
            path = inside(spec.get("file"), f"assets.{aid}.file", MODEL_TYPES)
            if path is not None:
                assets[aid] = path
                parts += gltf_parts(path, root, f"assets.{aid}.file", errors)
            preset, color = spec.get("material"), spec.get("color")
            if preset is not None and (not isinstance(preset, str) or preset not in all_materials):
                if not named_fault("materials", preset):
                    errors.append(f"assets.{aid}.material must be one of {', '.join(all_materials)}, got {preset!r}")
            elif color is not None and preset is None:
                errors.append(f"assets.{aid}.color tints a material: give a material too, such as \"plastic\"")
            elif color is not None and not (isinstance(color, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", color)):
                errors.append(f"assets.{aid}.color must be #rrggbb, such as #c0392b, got {color!r}")
            elif preset is not None:
                materials[aid] = dict(all_materials[preset])
                if color is not None:
                    materials[aid]["Color" if materials[aid].get("kind") == "xray" else "Base Color"] = \
                        hex_linear(color)
    world = obj(top.get("world", {}), "world", "world") or {}
    light = world.get("light")
    if light is not None and (not isinstance(light, str) or light not in all_lights):
        if not named_fault("lights", light):
            errors.append(f"world.light must be one of {', '.join(all_lights)}, got {light!r}")
        light = None
    preset = all_lights[light] if light else {"hdri": "studio", "strength": 1.0}  # the light's own, unless given
    # a light's HDRI is checked already (a project light's file is its full path); one given here is checked now
    hdri_value = hdri_of(world["hdri"], "world.hdri") if "hdri" in world else preset["hdri"]
    ground = world.get("ground", True)
    if not isinstance(ground, bool):
        errors.append(f"world.ground must be true or false, got {ground!r}")
        ground = True

    raw_marks = top.get("marks", [])
    marks: list[str] = []
    if not isinstance(raw_marks, list):
        errors.append(f"marks must be a list of names, got {raw_marks!r}")
    else:
        for m in raw_marks:
            if not isinstance(m, str) or not NAME.fullmatch(m):
                errors.append(f"marks: {m!r} is not a mark name (lowercase letters, digits, - and _)")
            elif _is_number(m):
                errors.append(f"marks: {m!r} looks like a time in seconds; give the mark a name with a letter")
            elif m in EDGES:
                errors.append(f"marks: {m!r} is a mark every shot already has; leave it out")
            elif m in marks:
                errors.append(f"marks: {m!r} is listed twice")
            else:
                marks.append(m)
    known = ["start", *marks, "end"]

    camera = obj(top.get("camera", {}), "camera", "camera") or {}
    lens = number(camera.get("lens"), "camera.lens", 8, 300, 50.0)
    elevation = number(camera.get("elevation"), "camera.elevation", -80, 80, 18.0)
    focus, fstop = None, 2.8
    if "dof" in camera:
        dof = obj(camera["dof"], "dof", "camera.dof") or {}
        focus = dof.get("focus")
        ids = raw_assets if isinstance(raw_assets, dict) else {}
        if not isinstance(focus, str) or focus not in ids:
            errors.append(f"camera.dof.focus must name an asset ({', '.join(ids) or 'none yet'}), "
                          f"got {focus!r}")
            focus = None
        fstop = number(dof.get("fstop"), "camera.dof.fstop", 0.5, 64, 2.8)
    moves: list[Move] = []
    raw_moves = camera.get("moves", [])
    if not isinstance(raw_moves, list):
        errors.append(f"camera.moves must be a list, got {raw_moves!r}")
        raw_moves = []
    for i, mv in enumerate(raw_moves):
        at = f"camera.moves[{i}]"
        mv = obj(mv, "move", at)
        if mv is None:
            continue
        kind = mv.get("move")
        if not isinstance(kind, str) or kind not in MOVES:
            errors.append(f"{at}.move must be one of {', '.join(MOVES)}, got {kind!r}")
            continue
        ends = []
        for key in ("from", "to"):
            m = mv.get(key)
            if m not in known:
                errors.append(f"{at}.{key} must be a mark ({', '.join(known)}), got {m!r}")
            ends.append(m)
        if any(m not in known for m in ends):
            continue
        if known.index(ends[1]) <= known.index(ends[0]):
            errors.append(f"{at}: 'to' ({ends[1]}) must come after 'from' ({ends[0]}) in the marks")
            continue
        target = mv.get("focus")
        if kind == "rack_focus":
            ids = raw_assets if isinstance(raw_assets, dict) else {}
            if "amount" in mv:
                errors.append(f"{at}: rack_focus takes focus (the asset to focus on), not amount")
            if focus is None:
                errors.append(f"{at}: rack_focus needs camera.dof, to say where the focus starts")
            if not isinstance(target, str) or target not in ids:
                errors.append(f"{at}.focus must name an asset ({', '.join(ids) or 'none yet'}), got {target!r}")
                continue
            moves.append(Move(ends[0], ends[1], kind, 0.0, target))
            continue
        if target is not None:
            errors.append(f"{at}: only rack_focus takes focus")
        _, default, (lo, hi) = MOVES[kind]
        moves.append(Move(ends[0], ends[1], kind, number(mv.get("amount"), f"{at}.amount", lo, hi, default)))
    strength = number(world.get("strength"), "world.strength", 0, 100, preset["strength"])
    rotation = number(world.get("rotation"), "world.rotation", -360, 360, 0.0)
    if errors:
        raise ShotError(f"{where}:\n  " + "\n  ".join(errors))
    return Shot(name=name, assets=assets, hdri=hdri_value, strength=strength, rotation=rotation, ground=ground,
                lens=lens, elevation=elevation, focus=focus, fstop=fstop, moves=tuple(moves), marks=tuple(marks),
                parts=tuple(dict.fromkeys(parts)), materials=materials, light_name=light,
                light={"background": preset["background"], "lamps": [dict(x) for x in preset["lamps"]]} if light
                else None)


def _is_number(text: str) -> bool:
    try:
        float(text)
    except ValueError:
        return False
    return True


def file_in(root: Path, text: object, at: str, types: tuple[str, ...], errors: list[str]) -> Path | None:
    """A file named relative to the project `root`, which must be in it: a shot never reads outside its project.
    None, with the fault in `errors`, when it is not."""
    if not isinstance(text, str) or not text.strip():
        errors.append(f"{at} must be a file path relative to the project, got {text!r}")
        return None
    if PurePosixPath(text).anchor or PureWindowsPath(text).anchor:  # /x, C:\x, \\server: rooted on any system
        errors.append(f"{at}: {text!r} must be relative to the project folder")
        return None
    path = (Path(root) / text).resolve()
    if not path.is_relative_to(Path(root).resolve()):
        errors.append(f"{at}: {text!r} is outside the project")
        return None
    if path.suffix.lower() not in types:
        errors.append(f"{at}: {text!r} must be a {' or '.join(types)} file")
        return None
    if not path.is_file():
        errors.append(f"{at}: {text!r} does not exist")
        return None
    return path


def hdri_in(root: Path, value: object, at: str, errors: list[str]) -> str:
    """A built-in HDRI's name, or an .exr or .hdr file in the project (as its full path); "studio", with the fault
    in `errors`, when it is neither."""
    if isinstance(value, str) and value in BUILTIN_HDRIS:
        return value
    if isinstance(value, str) and value.lower().endswith(HDRI_TYPES):
        found = file_in(root, value, at, HDRI_TYPES, errors)
        return str(found) if found else "studio"
    errors.append(f"{at} must be one of {', '.join(BUILTIN_HDRIS)} or a .exr or .hdr file in the project, "
                  f"got {value!r}")
    return "studio"


def gltf_parts(path: Path, root: Path, at: str, errors: list[str]) -> list[Path]:
    """The files a .gltf reads besides itself (its buffers and images, by URI relative to it), which its picture
    depends on as much as on the .gltf. A .glb holds them inside. Each must be in the project, like the shot's own
    files; one missing or outside is reported in `errors`."""
    if path.suffix.lower() != ".gltf":
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        errors.append(f"{at}: {path.name} is not a readable glTF: {e}")
        return []
    found = []
    items = [*(data.get("buffers") or []), *(data.get("images") or [])] if isinstance(data, dict) else []
    for item in items:
        uri = item.get("uri") if isinstance(item, dict) else None
        if not isinstance(uri, str) or uri.startswith("data:"):
            continue  # embedded, or an image held in a buffer view
        part = (path.parent / unquote(uri)).resolve()
        if "://" in uri or not part.is_relative_to(root):
            errors.append(f"{at}: {path.name} reads {uri!r}, which is outside the project")
        elif not part.is_file():
            errors.append(f"{at}: {path.name} reads {uri!r}, which does not exist")
        else:
            found.append(part)
    return found


@dataclass(frozen=True)
class Timing:
    """When each mark happens, in seconds from the shot's start, and how long the shot is."""
    times: dict[str, float]  # every mark, start and end included
    length: float

    def at(self, where: str | float) -> float:
        """A mark's time, or seconds given as a number or as text such as "1.5"."""
        if isinstance(where, str) and where in self.times:
            return self.times[where]
        try:
            t = float(where)
        except (TypeError, ValueError):
            raise ShotError(f"{where!r} is not a mark of this shot ({', '.join(self.times)}) or a time in "
                            "seconds") from None
        if not 0 <= t <= self.length:
            raise ShotError(f"{t:g} s is outside the shot, which is {self.length:g} s long")
        return t


def timing(shot: Shot, times: dict[str, float] | None = None, length: float | None = None) -> Timing:
    """Each mark's time: from `times` where given, else a step after the mark before it (start is 0 s). The step is
    SPACING, or with a `length` that length shared evenly, so the marks fit. The shot lasts `length`, or one step
    past its last mark."""
    times = dict(times or {})
    unknown = sorted(set(times) - set(shot.marks))
    if unknown:
        raise ShotError(f"no mark {', '.join(unknown)} in shot {shot.name} (its marks: "
                        f"{', '.join(shot.marks) or 'none'}; start is always 0 s and end is the length)")
    step = SPACING if length is None or not math.isfinite(length) else length / (len(shot.marks) + 1)
    out = {"start": 0.0}
    last = 0.0
    for m in shot.marks:
        t = times.get(m, last + step)
        if not math.isfinite(t) or t < last:
            raise ShotError(f"mark {m} at {t:g} s comes before the mark before it ({last:g} s); marks happen in "
                            "the order the shot lists them")
        out[m] = last = float(t)
    end = (last + SPACING) if length is None else length
    if math.isfinite(end) and end > MAX_LENGTH:
        raise ShotError(f"a shot lasts at most {MAX_LENGTH:g} s, got {end:g} s; split it into shots")
    if not math.isfinite(end) or end <= 0 or end < last:
        raise ShotError(f"the shot's length must be more than 0 s and not before its last mark ({last:g} s), "
                        f"got {end:g}")
    out["end"] = float(end)
    return Timing(out, float(end))


def ease(x: float) -> float:
    """Slow in, slow out: 0 at 0, 1 at 1, still at both ends (smoothstep)."""
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


@dataclass(frozen=True)
class View:
    """Where the camera is at one moment, around the middle of the assets."""
    azimuth: float  # degrees about the vertical, 0 in front
    distance: float  # times the distance that frames the assets whole
    elevation: float  # degrees above the horizontal
    slide: float = 0.0  # subject radii the camera and its aim have slid to the camera's right


HANDHELD_RAMP = 0.5  # seconds a handheld shake takes to grow and to settle


def view(shot: Shot, when: Timing, t: float) -> View:
    """The camera at `t` seconds: every move adds its change, eased, between its two marks; moves may overlap. A
    handheld shake grows and settles over HANDHELD_RAMP seconds at its ends and is the same on every render."""
    az, dist, elev, slide = 0.0, 1.0, shot.elevation, 0.0
    for m in shot.moves:
        a, b = when.times[m.start], when.times[m.end]
        k = (1.0 if t >= a else 0.0) if b <= a else ease((t - a) / (b - a))  # two marks at one time: a cut
        if m.kind == "handheld":
            if a < t < b:
                env = min(ease((t - a) / HANDHELD_RAMP), ease((b - t) / HANDHELD_RAMP))
                shake = [sum(math.sin(2 * math.pi * f * t + ph) for f, ph in axis) / len(axis) for axis in HANDHELD]
                az += shake[0] * HANDHELD_SCALE[0] * m.amount * env
                elev += shake[1] * HANDHELD_SCALE[1] * m.amount * env
                slide += shake[2] * HANDHELD_SCALE[2] * m.amount * env
            continue
        if m.kind == "orbit":
            az += m.amount * k
        elif m.kind == "push_in":
            dist *= 1 - m.amount * k
        elif m.kind == "pull_out":
            dist *= 1 + m.amount * k
        elif m.kind == "crane":
            elev += m.amount * k
        elif m.kind == "dolly":
            slide += m.amount * k
    return View(round(az, 6), round(dist, 6), round(max(-85.0, min(85.0, elev)), 6), round(slide, 6))


def focus_at(shot: Shot, when: Timing, t: float) -> tuple[str, str, float] | None:
    """Where the focus is at `t`: (from asset, to asset, how far between them, 0 to 1), moved by rack_focus in
    the order the moves happen; None without depth of field."""
    if shot.focus is None:
        return None
    here = shot.focus
    for m in sorted((m for m in shot.moves if m.kind == "rack_focus"), key=lambda m: when.times[m.start]):
        a, b = when.times[m.start], when.times[m.end]
        if t >= b:
            here = m.focus
        elif t > a:
            return (here, m.focus, round(ease((t - a) / (b - a)), 6))
        else:
            break
    return (here, here, 0.0)
