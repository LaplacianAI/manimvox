"""A shot, version 1 (issue #91 section 4.3): what a realistic 3D shot shows, as renderer-neutral data.

A shot is `shots/<name>.json` in a project:

    {
      "assets": {"heart": {"file": "research/assets/heart.glb", "material": "muscle"},
                 "hand": {"file": "research/assets/hand.glb", "at": [0.4, 0, 0], "turn": -30, "size": 0.2}},
      "world": {"light": "clinical", "ground": true},
      "camera": {"lens": 50, "elevation": 18, "dof": {"focus": "heart", "fstop": 2.8},
                 "moves": [{"from": "open", "to": "close", "move": "orbit", "amount": 90}]},
      "motion": [{"asset": "heart", "play": "Beat", "from": "start", "to": "end", "loop": true},
                 {"asset": "heart", "turn": 180, "from": "open", "to": "close"}],
      "marks": ["open", "close"]
    }

Times are marks, never seconds: the episode places them on the narration (phase 2). Until then a render takes
their times from `Timing`, which spaces them evenly unless told otherwise. `start` and `end` are marks every shot has.
The assets are framed together: the camera looks at the middle of all of them, from far enough away to see them whole,
and each move changes that view between two marks; a `handheld` move instead shakes the camera as the recording its
`shake` names did (shakes.SHAKES, `closeup` by default), `amount` (0 to 2) times as much. Each model stands where its
own file places it, so parts exported from one scene line up, unless the asset places it: `size` scales it so its
longest side is that many metres, `turn` turns it about the vertical, and `at` stands it with the middle of its
underside at [right, up, toward the camera] in metres. Models made apart are placed side by side this way.

`motion` moves any asset between two marks (phase 5a): `play` runs one of its model's own animations (a gear, a
beating heart, a walking figure), `bvh` puts a motion-capture file on its skeleton, and `turn`, `move` and `scale`
move the whole model, animated or not. An asset with animations that no `play` runs stands still. `physics`
(phase 6c) lets the model `fall` from the first mark, or each of the `parts` named by itself, at the speed it moved at
by then and with a `push` [right, up, toward the camera] in metres a second; it hits the ground and the other models,
keeping `bounce` (0 to 1) of its speed, and stops where it is at the second mark (see physics.py).

`effects` show the inside of an asset between two marks (phase 6a): `xray` fades it, or the `parts` named, to a
see-through glow (0 solid, 1 all glow), and `cut` cuts away `amount` of it (0 to 1) from one side (`front` faces the
camera as the shot starts), the cut moving with the asset: open, so what is inside shows, or with `fill` closed
like a solid section. Each item takes its effect from where it was to its own
value, eased between its marks. `emit` gives off particles from the asset (or the `parts` named) from one mark to the
other: presets.PARTICLES, such as sparks or snow, `amount` (0 to 4) times as many as usual, or smoke or fire
(presets.FLUIDS), simulated once (see fluids.py). They live on for a while after the second mark, and from `start` they
are already in the air as the shot opens."""
from __future__ import annotations

import functools
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath, PureWindowsPath
from urllib.parse import unquote

from . import shakes
from .presets import FILE_FAULT, FLUIDS, MOVES, PARTICLES, hex_linear, project_presets

VERSION = 1
FOLDER = "shots"  # in the project: shots/<name>.json
NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
MODEL_TYPES = (".glb", ".gltf")
MOTION_TYPES = (".bvh",)
HDRI_TYPES = (".exr", ".hdr")
BUILTIN_HDRIS = ("studio", "city", "courtyard", "forest", "interior", "night", "sunrise", "sunset")  # Blender's
EDGES = ("start", "end")  # marks every shot has: its first and its last moment
SPACING = 2.0  # seconds between marks when nothing places them (phase 2 takes them from the narration)
MAX_LENGTH = 600.0  # seconds: a longer shot is a typo, not a shot (18,000 frames at 30 fps)

KEYS = {
    "shot": {"assets", "world", "camera", "marks", "motion", "effects"},
    "asset": {"file", "material", "color", "at", "turn", "size"},
    "world": {"light", "hdri", "strength", "rotation", "ground"},
    "camera": {"lens", "elevation", "dof", "moves"},
    "dof": {"focus", "fstop"},
    "move": {"from", "to", "move", "amount", "focus", "shake"},
    "motion": {"asset", "from", "to", "play", "speed", "loop", "bvh", "bones", "face", "turn", "move", "scale",
               "physics", "push", "bounce", "parts"},
    "effect": {"asset", "parts", "from", "to", "xray", "color", "cut", "amount", "fill", "emit"},
}
EFFECTS = ("xray", "cut", "emit")
EMITS = (*PARTICLES, *FLUIDS)  # what an `emit` can give off
SIDES = ("front", "back", "left", "right", "top", "bottom")  # as the camera sees the asset when the shot starts
CLIPS = ("play", "bvh")  # what a motion plays on the model; one at a time on each asset
MOVES_OF_ASSET = ("turn", "move", "scale")  # what moves the whole model; any number at once, added together
PHYSICS = ("fall",)  # what a motion's `physics` can do
BOUNCE = 0.2  # of the speed a falling model hits the ground at, what it leaves it with


@dataclass(frozen=True)
class Place:
    """Where an asset stands, set once for the whole shot: `size` metres along its longest side (None keeps its
    file's), `turn` degrees about the vertical, and `at` [right, up, toward the camera] metres for the middle of its
    underside (None keeps that point where its file puts it). Places are relative: the shot frames its models
    together and stands the lowest on the ground."""
    at: tuple[float, float, float] | None = None
    turn: float = 0.0
    size: float | None = None

    def data(self) -> dict:
        return {"at": list(self.at) if self.at else None, "turn": self.turn, "size": self.size}

    def text(self, asset: str) -> str:
        """The place in a few words, such as "gear at [1.5, 0, 0] turn 30 size 0.4"."""
        words = [f"at [{', '.join(f'{v:g}' for v in self.at)}]" if self.at else "",
                 f"turn {self.turn:g}" if self.turn else "", f"size {self.size:g}" if self.size else ""]
        return " ".join([asset, *(w for w in words if w)] if any(words) else [asset, "as its file places it"])


class ShotError(ValueError):
    """A shot file that is missing, unreadable or not a valid shot; the message names the file and the fault."""


@dataclass(frozen=True)
class Move:
    start: str  # the mark it starts at
    end: str  # the mark it ends at
    kind: str  # a key of MOVES
    amount: float
    focus: str | None = None  # rack_focus: the asset the focus moves to
    shake: str | None = None  # handheld: the recording, a key of shakes.SHAKES

    def text(self) -> str:
        """The move in a few words, such as "handheld walk open->close"."""
        return f"{self.kind}{f' {self.shake}' if self.shake else ''} {self.start}->{self.end}"


@dataclass(frozen=True)
class Clip:
    """What one motion plays: an animation of the model (`index` in its glTF, `name` as the file gives it, None if
    it has none) or a BVH file put on its skeleton (`bones` pairs each BVH joint with a bone of the model). `start`
    and `length` are seconds of the clip's own time."""
    start: float
    length: float
    index: int | None = None
    name: str | None = None
    bvh: Path | None = None
    bones: tuple[tuple[str, str], ...] = ()
    face: float = 0.0  # degrees the BVH figure turns about the vertical, to face as the model does
    frame_time: float = 0.0  # seconds between a BVH file's frames
    unpaired: tuple[str, ...] = ()  # BVH joints paired by name with no bone of the model, so left still


@dataclass(frozen=True)
class Motion:
    asset: str
    start: str  # the mark it starts at
    end: str  # the mark it ends at
    clip: Clip | None = None  # a clip played from `start`; None for a move of the whole model
    speed: float = 1.0
    loop: bool = False  # the clip starts over until `end`; else it plays once and holds its last pose
    turn: float = 0.0  # degrees about the vertical, through the model's middle
    move: tuple[float, float, float] = (0.0, 0.0, 0.0)  # right, up, toward the camera, in subject radii
    scale: float = 1.0
    physics: str | None = None  # one of PHYSICS: from `start` the model is let go, until `end` (see physics.py)
    push: tuple[float, float, float] = (0.0, 0.0, 0.0)  # the shove as it is let go: right, up, toward, metres a second
    bounce: float = BOUNCE
    parts: tuple[str, ...] = ()  # physics: the parts of the model let go, each by itself; () for the whole model

    @property
    def moves(self) -> bool:
        """Whether it is a turn, a move or a scale of the whole model."""
        return self.clip is None and self.physics is None

    def text(self) -> str:
        """The motion in a few words, such as "heart play Beat open->close" or "lid turn 30 move [0, 0.5, 0]"."""
        if self.physics:
            what = " ".join(w for w in (self.physics, f"[{', '.join(self.parts)}]" if self.parts else "",
                                        f"push [{', '.join(f'{v:g}' for v in self.push)}]" if any(self.push) else "",
                                        f"bounce {self.bounce:g}" if self.bounce != BOUNCE else "") if w)
        elif self.clip is None:
            what = " ".join(w for w in (f"turn {self.turn:g}" if self.turn else "",
                                        f"move [{', '.join(f'{v:g}' for v in self.move)}]" if any(self.move) else "",
                                        f"scale {self.scale:g}" if self.scale != 1 else "") if w) or "still"
        elif self.clip.bvh is not None:
            what = f"bvh {self.clip.bvh.name}"
        else:
            what = f"play {self.clip.name or f'#{self.clip.index}'}"
        return f"{self.asset} {what} {self.start}->{self.end}"


@dataclass(frozen=True)
class Effect:
    """One effect on an asset (or the `parts` of its model named, by glTF node name, each with what is under it)
    between two marks: its value goes from where the last item of its kind left it to `amount`."""
    asset: str
    start: str
    end: str
    kind: str  # one of EFFECTS
    amount: float  # xray: 0 solid to 1 all glow; cut: the share of the asset cut away, 0 to 1; emit: how many, 1 usual
    parts: tuple[str, ...] = ()  # () for the whole asset
    side: str | None = None  # cut: the side cut from, one of SIDES
    color: tuple[float, ...] | None = None  # xray: the glow's colour, emit: the particles'; None for the preset's
    fill: bool = False  # cut: close the cut face of a closed mesh (a solid section), rather than show inside it
    emit: str | None = None  # emit: what it gives off, one of EMITS

    def group(self) -> tuple:
        """What one track of values drives: an asset's kind of effect on one set of parts."""
        return self.asset, self.kind, self.parts

    def text(self) -> str:
        """The effect in a few words, such as "body cut front 0.5 [skin] open->close"."""
        of = self.side or self.emit
        what = f"{self.kind}{f' {of}' if of else ''} {self.amount:g}{' filled' if self.fill else ''}"
        parts = f" [{', '.join(self.parts)}]" if self.parts else ""
        return f"{self.asset} {what}{parts} {self.start}->{self.end}"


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
    motion: tuple[Motion, ...] = ()
    places: dict[str, Place] = field(default_factory=dict)  # asset id -> where it stands, for an asset that says
    effects: tuple[Effect, ...] = ()

    def files(self) -> list[Path]:
        """Every file the shot reads: what its picture depends on, besides the shot itself."""
        hdri = [Path(self.hdri)] if self.hdri not in BUILTIN_HDRIS else []
        bvh = [m.clip.bvh for m in self.motion if m.clip and m.clip.bvh]
        return [*self.assets.values(), *hdri, *dict.fromkeys(bvh)]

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
                "moves": [[m.start, m.end, m.kind, m.amount, m.focus, *([m.shake] if m.shake else [])]
                          for m in self.moves],
                "materials": dict(sorted(self.materials.items())), "light": self.light,
                "motion": [_motion_data(m, rel) for m in self.motion],
                # only when some asset is placed: a shot that places none has the data it had before places
                **({"places": {k: v.data() for k, v in sorted(self.places.items())}} if self.places else {}),
                **({"effects": [[e.asset, e.start, e.end, e.kind, e.amount, list(e.parts), e.side,
                                 list(e.color) if e.color else None, e.fill, *([e.emit] if e.emit else [])]
                                for e in self.effects]}
                   if self.effects else {})}


def _motion_data(m: Motion, rel) -> list:
    c = m.clip
    clip = None if c is None else [c.index, c.name, c.start, c.length, rel(c.bvh) if c.bvh else None,
                                   [list(b) for b in c.bones], c.face, c.frame_time]
    # the fall only for one: a shot without any has the data it had before
    return [m.asset, m.start, m.end, clip, m.speed, m.loop, m.turn, list(m.move), m.scale,
            *([[m.physics, list(m.push), m.bounce, list(m.parts)]] if m.physics else [])]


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
    places: dict[str, Place] = {}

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
            place = _place(spec, f"assets.{aid}", number, errors)
            if place is not None:
                places[aid] = place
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
        target, shake = mv.get("focus"), mv.get("shake")
        if shake is not None and kind != "handheld":
            errors.append(f"{at}: only handheld takes shake")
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
        if kind == "handheld":
            shake = shakes.DEFAULT if shake is None else shake
            if not isinstance(shake, str) or shake not in shakes.SHAKES:
                errors.append(f"{at}.shake must be one of {', '.join(shakes.SHAKES)}, got {shake!r}")
                continue
        _, default, (lo, hi) = MOVES[kind]
        moves.append(Move(ends[0], ends[1], kind, number(mv.get("amount"), f"{at}.amount", lo, hi, default),
                          shake=shake))
    motion = _motions(top.get("motion", []), assets, known, root, number, inside, obj, errors)
    effects = _effects(top.get("effects", []), assets, known, number, obj, errors)
    strength = number(world.get("strength"), "world.strength", 0, 100, preset["strength"])
    rotation = number(world.get("rotation"), "world.rotation", -360, 360, 0.0)
    if errors:
        raise ShotError(f"{where}:\n  " + "\n  ".join(errors))
    return Shot(name=name, assets=assets, hdri=hdri_value, strength=strength, rotation=rotation, ground=ground,
                lens=lens, elevation=elevation, focus=focus, fstop=fstop, moves=tuple(moves), marks=tuple(marks),
                parts=tuple(dict.fromkeys(parts)), materials=materials, light_name=light, motion=tuple(motion),
                places=places, effects=tuple(effects),
                light={"background": preset["background"], "lamps": [dict(x) for x in preset["lamps"]]} if light
                else None)


def _place(spec: dict, at: str, number, errors: list[str]) -> Place | None:
    """The asset's place, None when it gives none of at, turn and size, or only ones that change nothing."""
    if not any(k in spec for k in ("at", "turn", "size")):
        return None
    where = spec.get("at")
    if where is not None and not (isinstance(where, list) and len(where) == 3):
        errors.append(f"{at}.at must be [right, up, toward the camera] in metres, such as [1.5, 0, 0], got {where!r}")
        where = None
    elif where is not None:
        where = tuple(number(v, f"{at}.at[{k}]", -10000, 10000, 0.0) for k, v in enumerate(where))
    size = spec.get("size")
    size = None if size is None else number(size, f"{at}.size", 0.0001, 100000, 1.0)
    place = Place(where, number(spec.get("turn"), f"{at}.turn", -360, 360, 0.0), size)
    return None if place == Place() else place


def model_size(path: Path) -> float | None:
    """About how long the model's longest side is in its file's units (metres, in glTF), from its meshes' bounds
    as the file records them; None when the file records none, or scales a node (a model in millimetres often
    scales its root to metres), as then its meshes' own units say nothing. A hint, not a measure: enough to tell a
    model in millimetres from one in metres."""
    try:
        doc = gltf_json(path)
    except (OSError, ValueError):
        return None
    nodes = [n for n in doc.get("nodes") or [] if isinstance(n, dict)]
    if any("matrix" in n or n.get("scale", [1, 1, 1]) != [1, 1, 1] for n in nodes):
        return None
    if sum("mesh" in n for n in nodes) > 1 and any("translation" in n or "rotation" in n for n in nodes):
        return None  # parts placed apart: their meshes' own bounds say little of the whole
    acc = doc.get("accessors") or []
    lo, hi = [math.inf] * 3, [-math.inf] * 3
    for mesh in doc.get("meshes") or []:
        for prim in mesh.get("primitives") or []:
            k = (prim.get("attributes") or {}).get("POSITION")
            a = acc[k] if isinstance(k, int) and 0 <= k < len(acc) and isinstance(acc[k], dict) else {}
            mn, mx = a.get("min"), a.get("max")
            if isinstance(mn, list) and isinstance(mx, list) and len(mn) == len(mx) == 3:
                try:
                    lo = [min(x, float(v)) for x, v in zip(lo, mn)]
                    hi = [max(x, float(v)) for x, v in zip(hi, mx)]
                except (TypeError, ValueError):
                    continue
    side = max((b - a for a, b in zip(lo, hi)), default=0.0)
    return side if math.isfinite(side) and side > 0 else None


def _effects(raw, assets: dict[str, Path], known: list[str], number, obj, errors: list[str]) -> list[Effect]:
    """The shot's `effects` list, checked against its assets, marks and the parts each model has."""
    if not isinstance(raw, list):
        errors.append(f"effects must be a list, got {raw!r}")
        return []
    out: list[Effect] = []
    for i, item in enumerate(raw):
        at = f"effects[{i}]"
        item = obj(item, "effect", at)
        if item is None:
            continue
        aid = item.get("asset")
        if not isinstance(aid, str) or aid not in assets:
            errors.append(f"{at}.asset must name an asset ({', '.join(assets) or 'none yet'}), got {aid!r}")
            continue
        ends = [item.get(k) for k in ("from", "to")]
        bad = [f"{at}.{k} must be a mark ({', '.join(known)}), got {m!r}" for k, m in zip(("from", "to"), ends)
               if m not in known]
        errors += bad
        if bad:
            continue
        if known.index(ends[1]) <= known.index(ends[0]):
            errors.append(f"{at}: 'to' ({ends[1]}) must come after 'from' ({ends[0]}) in the marks")
            continue
        kinds = [k for k in EFFECTS if k in item]
        if len(kinds) != 1:
            errors.append(f"{at} must do one thing: xray (0 solid to 1 all glow), cut (a side, with amount) or emit "
                          f"({', '.join(EMITS)})")
            continue
        loose = [f"{k} is only for {' and '.join(of)}" for k, of in (
            ("color", ("xray", "emit")), ("amount", ("cut", "emit")), ("fill", ("cut",)))
            if k in item and kinds[0] not in of]
        if loose:
            errors.append(f"{at}: {'; '.join(loose)}")
            continue
        parts = _parts_of(assets[aid], item.get("parts"), f"{at}.parts", errors)
        if parts is None:
            continue
        color = item.get("color")
        if color is not None and not (isinstance(color, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", color)):
            errors.append(f"{at}.color must be #rrggbb, such as #66ccff, got {color!r}")
            color = None
        color = tuple(hex_linear(color)) if color else None
        if kinds == ["xray"]:
            out.append(Effect(aid, ends[0], ends[1], "xray", number(item["xray"], f"{at}.xray", 0, 1, 1.0), parts,
                              color=color))
        elif kinds == ["emit"]:
            what = item["emit"]
            if not isinstance(what, str) or what not in EMITS:
                errors.append(f"{at}.emit must be one of {', '.join(EMITS)}, got {what!r}")
                continue
            out.append(Effect(aid, ends[0], ends[1], "emit", number(item.get("amount"), f"{at}.amount", 0, 4, 1.0),
                              parts, color=color, emit=what))
        else:
            side = item["cut"]
            if side not in SIDES:
                errors.append(f"{at}.cut must be the side cut from, one of {', '.join(SIDES)}, got {side!r}")
                continue
            if "amount" not in item:
                errors.append(f"{at}: cut needs amount, the share of the asset cut away (0 to 1), such as 0.5")
                continue
            fill = item.get("fill", False)
            if not isinstance(fill, bool):
                errors.append(f"{at}.fill must be true or false, got {fill!r}")
                continue
            out.append(Effect(aid, ends[0], ends[1], "cut", number(item["amount"], f"{at}.amount", 0, 1, 0.0), parts,
                              side=side, fill=fill))
    order = {m: k for k, m in enumerate(known)}
    for k, a in enumerate(out):
        for b in out[k + 1:]:
            if a.asset != b.asset or a.kind != b.kind or a.kind == "emit":  # sparks and dust go together
                continue
            if a.parts != b.parts and _overlap(assets[a.asset], a.parts, b.parts):
                errors.append(f"effects: {a.kind} on {a.asset} names parts that share meshes "
                              f"({_parts_text(a.parts).strip() or 'the whole asset'} and "
                              f"{_parts_text(b.parts).strip() or 'the whole asset'}); give one set of parts the same "
                              "list, or parts apart")
            elif a.parts == b.parts and order[a.start] < order[b.end] and order[b.start] < order[a.end]:
                errors.append(f"effects: two {a.kind} items on {a.asset}{_parts_text(a.parts)} at once ({a.start} to "
                              f"{a.end} and {b.start} to {b.end}); one ends at or before the mark where the next starts")
            elif a.kind == "xray" and a.parts == b.parts and a.color and b.color and a.color != b.color:
                errors.append(f"effects: an X-ray on {a.asset}{_parts_text(a.parts)} glows in one colour; give the "
                              "same color in each item, or it in one only")
            elif a.kind == "cut" and a.parts == b.parts and (a.side, a.fill) != (b.side, b.fill):
                errors.append(f"effects: cuts on {a.asset}{_parts_text(a.parts)} come from one side and fill or not "
                              f"alike; got {a.side}{' filled' if a.fill else ''} and {b.side}"
                              f"{' filled' if b.fill else ''}")
    return out


def _parts_text(parts: tuple[str, ...]) -> str:
    return f" [{', '.join(parts)}]" if parts else ""


def _nodes(model: Path) -> list[dict]:
    try:
        nodes = gltf_json(model).get("nodes") or []
    except (OSError, ValueError):
        return []
    return [n if isinstance(n, dict) else {} for n in nodes]


def _meshes_under(nodes: list[dict], names: tuple[str, ...]) -> set[int]:
    """The nodes with a mesh at or under the nodes named; every node's when `names` is empty."""
    if not names:
        return {k for k, n in enumerate(nodes) if "mesh" in n}
    todo = [k for k, n in enumerate(nodes) if n.get("name") in names]
    seen: set[int] = set()
    while todo:
        k = todo.pop()
        if k in seen or not 0 <= k < len(nodes):
            continue
        seen.add(k)
        todo += [c for c in nodes[k].get("children") or [] if isinstance(c, int)]
    return {k for k in seen if "mesh" in nodes[k]}


def _overlap(model: Path, a: tuple[str, ...], b: tuple[str, ...]) -> bool:
    nodes = _nodes(model)
    return bool(_meshes_under(nodes, a) & _meshes_under(nodes, b))


def _parts_of(model: Path, raw: object, at: str, errors: list[str]) -> tuple[str, ...] | None:
    """The parts an effect names, as sorted node names of the model; () for the whole asset, None (reported) for a
    list that names no part of it."""
    if raw is None:
        return ()
    if not (isinstance(raw, list) and raw and all(isinstance(n, str) for n in raw)):
        errors.append(f"{at} must be a list of node names in the model, such as [\"ribs\"], got {raw!r}")
        return None
    nodes = _nodes(model)
    names = [n.get("name") for n in nodes if isinstance(n.get("name"), str)]
    try:
        doc = gltf_json(model)
    except (OSError, ValueError):
        doc = {}
    animated = {c.get("target", {}).get("node") for a in doc.get("animations") or [] if isinstance(a, dict)
                for c in a.get("channels") or [] if isinstance(c, dict) and isinstance(c.get("target"), dict)}
    parent = {c: k for k, n in enumerate(nodes) for c in n.get("children") or [] if isinstance(c, int)}

    def chain(k: int) -> list[int]:  # the node and those above it, up to a root
        out = [k]
        while out[-1] in parent and parent[out[-1]] not in out:
            out.append(parent[out[-1]])
        return out
    boned: set[int] = set()  # bones and their skeleton, as Blender's importer makes them: no objects of their own
    for sk in doc.get("skins") or []:
        joints = [j for j in (sk.get("joints") or []) if isinstance(j, int) and 0 <= j < len(nodes)] \
            if isinstance(sk, dict) else []
        if not joints:
            continue
        ends = joints + ([sk["skeleton"]] if isinstance(sk.get("skeleton"), int) else [])
        common = [k for k in chain(ends[0]) if all(k in chain(e) for e in ends[1:])]
        arma = common[0] if common else None  # the deepest node above them all; a bone's parent holds the bones
        if arma is not None and arma in joints:
            arma = parent.get(arma)
        boned.update(joints)
        for j in joints:
            for k in chain(j)[1:]:
                if k == arma:
                    break
                boned.add(k)
        if arma is not None:
            boned.add(arma)
    scenes = [sc for sc in doc.get("scenes") or [] if isinstance(sc, dict)]
    first = doc.get("scene", 0)

    def reached(roots: list) -> set[int]:
        seen: set[int] = set()
        todo = [r for r in roots if isinstance(r, int)]
        while todo:
            k = todo.pop()
            if k not in seen and 0 <= k < len(nodes):
                seen.add(k)
                todo += [c for c in nodes[k].get("children") or [] if isinstance(c, int)]
        return seen
    # Blender brings in the scene it shows and the nodes in no scene, not those only in another scene
    main = reached(scenes[first].get("nodes") or []) if isinstance(first, int) and 0 <= first < len(scenes) else set()
    elsewhere = set().union(*(reached(sc.get("nodes") or []) for k, sc in enumerate(scenes) if k != first)) - main
    index = {n.get("name"): k for k, n in enumerate(nodes) if isinstance(n.get("name"), str)}
    bad = []
    for name in dict.fromkeys(raw):
        numbered = re.fullmatch(r"(.+)\.\d{3}", name)
        if names.count(name) != 1 or len(name.encode()) > 63:
            why = ("two nodes have it" if names.count(name) > 1 else "it is over 63 bytes, so Blender renames it"
                   if name in names else "no node has it")
            bad.append(f"{name!r} ({why})")
        elif numbered and names.count(numbered[1]) > 1:  # Blender may give that name to one of them
            bad.append(f"{name!r} (two nodes are named {numbered[1]!r}, and Blender numbers one of them like this)")
        elif not _meshes_under(nodes, (name,)):
            bad.append(f"{name!r} (no mesh is at or under it)")
        else:
            # Blender's glTF importer moves a skinned mesh under its skeleton, and splits one with nodes under it or
            # an animation of its own from its node: such a mesh is found only by naming its own, unsplit node
            k = index[name]
            on_bones = sorted(nodes[m].get("name") or f"#{m}" for m in _meshes_under(nodes, (name,)) if m in boned)
            under = sorted(nodes[m].get("name") or f"#{m}" for m in _meshes_under(nodes, (name,))
                           if "skin" in nodes[m] and m != k)
            if k in boned and "mesh" not in nodes[k]:
                bad.append(f"{name!r} (a bone, or the skeleton, of which Blender makes no object)")
            elif on_bones:
                bad.append(f"{name!r} (meshes on bones, which Blender moves off their node: "
                           f"{', '.join(on_bones[:6])}{' ...' if len(on_bones) > 6 else ''})")
            elif k in elsewhere:
                bad.append(f"{name!r} (only in another of the model's scenes, which Blender does not bring in)")
            elif under:
                bad.append(f"{name!r} (skinned meshes under it, which Blender moves to their skeleton: name each "
                           f"itself: {', '.join(under[:6])}{' ...' if len(under) > 6 else ''})")
            elif "skin" in nodes[k] and (nodes[k].get("children") or k in animated):
                why = "nodes under it" if nodes[k].get("children") else "an animation of its own"
                bad.append(f"{name!r} (a skinned mesh with {why}, which Blender splits from its node)")
    if bad:
        have = sorted(n for n in names if names.count(n) == 1 and _meshes_under(nodes, (n,)))
        errors.append(f"{at}: {', '.join(bad)}; parts of {model.name}: {', '.join(have[:20]) or 'none named'}"
                      f"{' ...' if len(have) > 20 else ''}")
        return None
    return tuple(sorted(set(raw)))


def effect_at(shot: Shot, when: Timing, group: tuple, t: float) -> float:
    """The value of one effect track at `t`: 0 until its first item, then each item eased from where the one before
    left it to its own amount between its marks."""
    items = sorted((e for e in shot.effects if e.group() == group), key=lambda e: when.times[e.start])
    value = 0.0
    for e in items:
        a, b = when.times[e.start], when.times[e.end]
        if t < a:
            break
        k = 1.0 if b <= a or t >= b else ease((t - a) / (b - a))
        value += (e.amount - value) * k
    return round(value, 6)


def _motions(raw, assets: dict[str, Path], known: list[str], root: Path, number, inside, obj,
             errors: list[str]) -> list[Motion]:
    """The shot's `motion` list, checked against its assets, marks and each model's own animations."""
    if not isinstance(raw, list):
        errors.append(f"motion must be a list, got {raw!r}")
        return []
    out: list[Motion] = []
    for i, item in enumerate(raw):
        at = f"motion[{i}]"
        item = obj(item, "motion", at)
        if item is None:
            continue
        aid = item.get("asset")
        if not isinstance(aid, str) or aid not in assets:
            errors.append(f"{at}.asset must name an asset ({', '.join(assets) or 'none yet'}), got {aid!r}")
            continue
        ends = [item.get(k) for k in ("from", "to")]
        bad = [f"{at}.{k} must be a mark ({', '.join(known)}), got {m!r}" for k, m in zip(("from", "to"), ends)
               if m not in known]
        errors += bad
        if bad:
            continue
        if known.index(ends[1]) <= known.index(ends[0]):
            errors.append(f"{at}: 'to' ({ends[1]}) must come after 'from' ({ends[0]}) in the marks")
            continue
        plays = [k for k in CLIPS if k in item]
        moves = [k for k in MOVES_OF_ASSET if k in item]
        falls = "physics" in item
        if len(plays) + bool(moves) + falls != 1:
            both = " (to play a clip and move the model too, give each its own item)" if plays and moves else ""
            errors.append(f"{at} must do one thing: play (one of the model's animations), bvh (a motion-capture "
                          f"file), turn, move and scale (the whole model), or physics (let it fall){both}")
            continue
        loose = [k for k in ("speed", "loop") if k in item and not plays] + \
            [k for k in ("bones", "face") if k in item and plays != ["bvh"]]
        if loose:
            errors.append(f"{at}: {', '.join(loose)} {'is' if len(loose) == 1 else 'are'} only for "
                          f"{'bvh' if set(loose) <= {'bones', 'face'} else 'play or bvh'}")
            continue
        loose = [k for k in ("push", "bounce", "parts") if k in item and not falls]
        if loose:
            errors.append(f"{at}: {', '.join(loose)} {'is' if len(loose) == 1 else 'are'} only for physics")
            continue
        model = assets[aid]
        if falls:
            if item["physics"] not in PHYSICS:
                errors.append(f"{at}.physics must be {' or '.join(PHYSICS)}, got {item['physics']!r}")
                continue
            parts = _parts_of(model, item.get("parts"), f"{at}.parts", errors)
            push = item.get("push", [0, 0, 0])
            if not (isinstance(push, list) and len(push) == 3):
                errors.append(f"{at}.push must be [right, up, toward the camera] in metres a second, such as "
                              f"[3, 0, 0], got {push!r}")
                push = [0, 0, 0]
            push = tuple(number(v, f"{at}.push[{k}]", -100, 100, 0.0) for k, v in enumerate(push))
            bounce = number(item.get("bounce"), f"{at}.bounce", 0, 1, BOUNCE)
            if parts is not None and _loose(model, parts, f"{at}.parts", errors):
                out.append(Motion(aid, ends[0], ends[1], physics=item["physics"], push=push, bounce=bounce,
                                  parts=parts))
            continue
        if plays == ["play"]:
            clip = _gltf_clip(model, item["play"], f"{at}.play", errors)
        elif plays == ["bvh"]:
            clip = _bvh_clip(model, item, at, root, number, inside, errors)
        else:
            raw_move = item.get("move", [0, 0, 0])
            if not (isinstance(raw_move, list) and len(raw_move) == 3):
                errors.append(f"{at}.move must be [right, up, toward the camera] in subject radii, such as "
                              f"[0.5, 0, 0], got {raw_move!r}")
                raw_move = [0, 0, 0]
            move = tuple(number(v, f"{at}.move[{k}]", -20, 20, 0.0) for k, v in enumerate(raw_move))
            out.append(Motion(aid, ends[0], ends[1], turn=number(item.get("turn"), f"{at}.turn", -3600, 3600, 0.0),
                              move=move, scale=number(item.get("scale"), f"{at}.scale", 0.01, 100, 1.0)))
            continue
        loop = item.get("loop", False)
        if not isinstance(loop, bool):
            errors.append(f"{at}.loop must be true or false, got {loop!r}")
        if clip is not None:
            out.append(Motion(aid, ends[0], ends[1], clip, number(item.get("speed"), f"{at}.speed", 0.05, 20, 1.0),
                              loop is True))
    order = {m: k for k, m in enumerate(known)}
    for k, a in enumerate(out):
        for j, b in enumerate(out):
            if not a.physics or a.asset != b.asset or j == k:
                continue
            if b.physics:
                if k < j and _overlap(assets[a.asset], a.parts, b.parts):
                    errors.append(f"motion: {a.asset}{_parts_text(a.parts)} and {b.asset}{_parts_text(b.parts)} fall "
                                  "in two items; what is let go once falls from then on, so give it one")
            elif not a.parts and order[b.start] >= order[a.start]:
                errors.append(f"motion: {b.text()} starts once {a.asset} falls (from {a.start}); from then on only its "
                              "fall moves it, so start it at an earlier mark")
    # one clip at a time on a model: two that overlap would fight over its pose
    clips = [m for m in out if m.clip]
    for k, a in enumerate(clips):
        for b in clips[k + 1:]:
            if a.asset == b.asset and order[a.start] < order[b.end] and order[b.start] < order[a.end]:
                errors.append(f"motion: two clips play on {a.asset} at once ({a.start} to {a.end} and {b.start} to "
                              f"{b.end}); one ends at or before the mark where the next starts")
    return out


def _loose(model: Path, parts: tuple[str, ...], at: str, errors: list[str]) -> bool:
    """Whether each of the parts can fall by itself: none is under another, and none hangs on a skeleton."""
    nodes = _nodes(model)
    inside = [f"{a} and {b}" for k, a in enumerate(parts) for b in parts[k + 1:] if _overlap(model, (a,), (b,))]
    boned = [n for n in parts if any("skin" in nodes[k] for k in _meshes_under(nodes, (n,)))]
    if inside:
        errors.append(f"{at}: {', '.join(inside)} share meshes (one is under the other), so they cannot fall apart")
    if boned:
        errors.append(f"{at}: {', '.join(boned)} bend with a skeleton, so they cannot fall by themselves; let the "
                      "whole model fall, or give each its own model")
    return not inside and not boned


def gltf_json(path: Path) -> dict:
    """A glTF's JSON: the whole .gltf file, or the first chunk of a .glb (read alone, not the model's data).
    Raises ValueError for neither. Read once while the file is unchanged, as a check or a compile asks often: the
    result is shared, so read it, never change it."""
    st = Path(path).stat()
    return _gltf_json(str(path), st.st_mtime_ns, st.st_size, st.st_ino)


@functools.lru_cache(maxsize=16)
def _gltf_json(path: str, _mtime: int, _size: int, _inode: int) -> dict:
    with open(path, "rb") as f:
        head = f.read(20)
        if head[:4] == b"glTF":
            length, kind = int.from_bytes(head[12:16], "little"), head[16:20]
            if kind != b"JSON":
                raise ValueError("its first chunk is not JSON")
            data = f.read(length)
        else:
            data = head + f.read()
    out = json.loads(data.decode("utf-8-sig"))  # a byte-order mark, as some editors write, is not an error
    if not isinstance(out, dict):
        raise ValueError("not a glTF object")  # noqa: TRY004 - callers catch ValueError for every bad file
    return out


def first_clip(model: Path) -> Clip | None:
    """The first animation of a model that Blender can find (see _gltf_clip), whose first pose the model stands in
    unless the shot plays one; None for a model with none, or one not readable (which the shot's check has said)."""
    try:
        names = _clip_names(gltf_json(model))
    except (OSError, ValueError):
        return None
    return next((c for c in (_gltf_clip(model, n, "", []) for n in names) if c is not None), None)


def _numberless(name: str) -> str:
    return re.sub(r"\.\d+$", "", name)


def _clip_names(doc: dict) -> list[str]:
    """Each animation as manimvox names it: its own name, or #N (from 0) when the file gives none."""
    animations = doc.get("animations")
    return [a.get("name") if isinstance(a, dict) and isinstance(a.get("name"), str) and a.get("name") else f"#{k}"
            for k, a in enumerate(animations if isinstance(animations, list) else [])]


def _gltf_clip(model: Path, want: object, at: str, errors: list[str]) -> Clip | None:
    """The animation `want` names (its name, #N, or true for a model's only one), with its span in seconds: the
    sampler inputs' min and max, which glTF requires."""
    try:
        doc = gltf_json(model)
    except (OSError, ValueError) as e:
        errors.append(f"{at}: {model.name} is not a readable glTF: {e}")
        return None
    names = _clip_names(doc)
    if not names:
        errors.append(f"{at}: {model.name} has no animations to play; turn, move or scale move a model that has none")
        return None
    if want is True and len(names) == 1:
        k = 0
    elif isinstance(want, str) and want in names:
        k = names.index(want)
    else:
        many = " (it has more than one, so name it)" if want is True else ""
        errors.append(f"{at} must be one of {model.name}'s animations: {', '.join(names)}{many}; got {want!r}")
        return None
    # Blender finds the animation by its name, numbering a taken one (Walk.001, and Run.1 as Run.001), so two
    # names alike but for such a number cannot be told apart there
    alike = [n for n in names if _numberless(n) == _numberless(names[k])]
    if len(alike) > 1:
        errors.append(f"{at}: {model.name} has animations {', '.join(alike)}, which Blender cannot tell apart; give "
                      "each a name of its own (not one ending in .NUMBER) in the model")
        return None
    anim, accessors = doc["animations"][k], doc.get("accessors") or []
    try:
        inputs = [accessors[s["input"]] for s in anim["samplers"]]
        lo, hi = min(float(a["min"][0]) for a in inputs), max(float(a["max"][0]) for a in inputs)
    except (KeyError, IndexError, TypeError, ValueError):
        errors.append(f"{at}: {model.name}'s animation {names[k]} gives no times (sampler inputs need min and max)")
        return None
    named = isinstance(anim, dict) and isinstance(anim.get("name"), str) and bool(anim["name"])
    return Clip(start=lo, length=max(0.0, hi - lo), index=k, name=names[k] if named else None)


def _bone_key(name: str) -> str:
    """A bone's name compared loosely: no prefix such as mixamorig:, no case, nothing but letters and digits."""
    return re.sub(r"[^a-z0-9]", "", name.rsplit(":", 1)[-1].lower())


def bvh_header(path: Path) -> tuple[list[str], int, float]:
    """A BVH file's joints (the root first), its frame count and its seconds per frame. Raises ValueError."""
    joints, frames, step = [], None, None
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            words = line.split()
            if words[:1] in (["ROOT"], ["JOINT"]) and len(words) >= 2:
                joints.append(" ".join(words[1:]))
            elif words[:1] == ["Frames:"] and len(words) == 2:
                frames = int(words[1])
            elif words[:2] == ["Frame", "Time:"] and len(words) == 3:
                step = float(words[2])
                break
    if not joints or frames is None or step is None or frames < 1 or not 0 < step < 10:
        raise ValueError("no HIERARCHY with joints, or no MOTION with Frames and Frame Time")
    return joints, frames, step


def _bvh_clip(model: Path, item: dict, at: str, root: Path, number, inside, errors: list[str]) -> Clip | None:
    """A BVH file on the model's skeleton: each BVH joint paired with a bone of the model, by `bones` or by name."""
    path = inside(item.get("bvh"), f"{at}.bvh", MOTION_TYPES)
    face = number(item.get("face"), f"{at}.face", -360, 360, 0.0)
    if path is None:
        return None
    try:
        joints, frames, step = bvh_header(path)
    except (OSError, ValueError) as e:
        errors.append(f"{at}.bvh: {path.name} is not a readable BVH file: {e}")
        return None
    try:
        doc = gltf_json(model)
        nodes = doc.get("nodes") or []
        names = [nodes[j].get("name") or f"node{j}"
                 for j in dict.fromkeys(j for s in doc.get("skins") or [] for j in s.get("joints") or [])]
        bones = list(dict.fromkeys(names))
        skins = [{nodes[j].get("name") or f"node{j}" for j in s.get("joints") or []} for s in doc.get("skins") or []]
    except (OSError, ValueError, IndexError, TypeError, AttributeError) as e:
        errors.append(f"{at}: {model.name} is not a readable glTF: {e}")
        return None
    if not bones:
        errors.append(f"{at}: {model.name} has no skeleton (a glTF skin) to put the motion on")
        return None
    # Blender renames a bone whose name another bone has (Bone.001) or that is over 63 bytes, so no pair can name it
    renamed = {n for n in names if names.count(n) > 1 or len(n.encode()) > 63}
    given = item.get("bones")
    if given is None:
        keyed: dict[str, list[str]] = {}
        for b in bones:
            if b not in renamed:
                keyed.setdefault(_bone_key(b), []).append(b)
        mine = {k: bs[0] for k, bs in keyed.items() if len(bs) == 1}  # two bones of one loose name: neither, unsure
        pairs = [(j, mine[_bone_key(j)]) for j in joints if _bone_key(j) in mine]
        taken = [b for _, b in pairs]
        pairs = [(j, b) for j, b in pairs if taken.count(b) == 1]  # two joints of one loose name: neither either
        # the motion goes on one skeleton: the skin with the most bones paired (a body, not a prop's rig)
        best = max(skins, key=lambda sk: sum(b in sk for _, b in pairs))
        pairs = [(j, b) for j, b in pairs if b in best]
        unpaired = tuple(j for j in joints if j not in dict(pairs))
        if not pairs:
            errors.append(f"{at}: no joint of {path.name} has the name of a bone of {model.name}; pair them in "
                          f"bones, such as {{\"{joints[0]}\": \"{bones[0]}\"}} (its joints: "
                          f"{', '.join(joints[:6])}...; the model's bones: {', '.join(bones[:6])}...)")
            return None
    elif not isinstance(given, dict) or not given:
        errors.append(f"{at}.bones must pair BVH joints with the model's bones, such as "
                      f"{{\"{joints[0]}\": \"{bones[0]}\"}}, got {given!r}")
        return None
    else:
        pairs = []
        for j, b in given.items():
            if j not in joints:
                errors.append(f"{at}.bones: {j!r} is not a joint of {path.name} ({', '.join(joints)})")
            elif not isinstance(b, str) or b not in bones:
                errors.append(f"{at}.bones.{j} must be a bone of {model.name} ({', '.join(bones)}), got {b!r}")
            elif b in renamed:
                errors.append(f"{at}.bones.{j}: Blender renames the bone {b} of {model.name} ("
                              f"{'another bone has its name' if names.count(b) > 1 else 'its name is over 63 bytes'}),"
                              " so it cannot be paired; give it a name of its own in the model")
            else:
                pairs.append((j, b))
        taken = [b for _, b in pairs]
        twice = sorted({b for b in taken if taken.count(b) > 1})
        if twice:
            errors.append(f"{at}.bones: {', '.join(twice)} {'is' if len(twice) == 1 else 'are'} given two joints")
        if pairs and not any(all(b in sk for _, b in pairs) for sk in skins):
            errors.append(f"{at}.bones: the bones are of more than one skeleton (glTF skin) of {model.name}; pair "
                          "bones of one")
            return None
        if len(pairs) != len(given) or twice:
            return None
        unpaired = ()  # the shot chose its pairs
    return Clip(start=0.0, length=(frames - 1) * step, bvh=path, bones=tuple(pairs), face=face, frame_time=step,
                unpaired=unpaired)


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
    handheld move is not here but in shaken: it moves the camera itself, once it is aimed."""
    az, dist, elev, slide = 0.0, 1.0, shot.elevation, 0.0
    for m in shot.moves:
        a, b = when.times[m.start], when.times[m.end]
        k = (1.0 if t >= a else 0.0) if b <= a else ease((t - a) / (b - a))  # two marks at one time: a cut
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


def shaken(shot: Shot, when: Timing, t: float) -> list[float]:
    """How far the handheld moves take the camera from where `view` puts it, as shakes.shake_at gives it: each plays
    its recording from its first mark, growing and settling over HANDHELD_RAMP seconds at its ends, the same on every
    render; moves that overlap add up."""
    out = [0.0] * 6
    for m in shot.moves:
        a, b = when.times[m.start], when.times[m.end]
        if m.kind == "handheld" and a < t < b:
            size = m.amount * min(ease((t - a) / HANDHELD_RAMP), ease((b - t) / HANDHELD_RAMP))
            out = [v + size * s for v, s in zip(out, shakes.shake_at(m.shake, t - a))]
    return [round(v, 6) for v in out]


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


def clips_of(shot: Shot, when: Timing, asset: str) -> list[Motion]:
    """The asset's clips in the order they start: by time, and by mark order between marks at one time."""
    order = {m: k for k, m in enumerate(["start", *shot.marks, "end"])}
    return sorted((m for m in shot.motion if m.asset == asset and m.clip),
                  key=lambda m: (when.times[m.start], order[m.start]))


def clip_at(shot: Shot, when: Timing, asset: str, t: float) -> tuple[int, float] | None:
    """Which of the asset's clips poses it at `t`, as its place among them (in the order they start), and the
    clip's own time in seconds; None when no clip plays on it. Before its first clip it stands in that clip's first
    pose, after one ends it holds the pose that clip ended in, until the next."""
    clips = clips_of(shot, when, asset)
    if not clips:
        return None
    k = max([n for n, m in enumerate(clips) if when.times[m.start] <= t], default=0)
    return k, clip_time(clips[k], when, t)


def clip_time(m: Motion, when: Timing, t: float) -> float:
    """The own time, in seconds, that the clip `m` plays is at when the shot is at `t`: its first pose before it
    starts, and after it ends the pose it ended in."""
    a, b = when.times[m.start], when.times[m.end]
    played = (min(max(t, a), b) - a) * m.speed
    length = m.clip.length
    if length <= 0:
        local = 0.0
    elif m.loop:
        local = played % length
        if t >= b and played > 0 and local < 1e-6:  # it ends on a whole loop: it holds the last pose, not the first
            local = length
    else:
        local = min(played, length)
    return round(m.clip.start + local, 6)


def placed_at(shot: Shot, when: Timing, asset: str, t: float) -> list[float]:
    """How the whole asset has moved at `t`: [turn in degrees, right, up, toward the camera (in subject radii),
    scale]. Every turn, move and scale adds its change, eased, between its two marks; scales multiply."""
    turn, x, y, z, scale = 0.0, 0.0, 0.0, 0.0, 1.0
    for m in shot.motion:
        if m.asset != asset or not m.moves:
            continue
        a, b = when.times[m.start], when.times[m.end]
        k = (1.0 if t >= a else 0.0) if b <= a else ease((t - a) / (b - a))  # two marks at one time: a cut
        turn += m.turn * k
        x, y, z = x + m.move[0] * k, y + m.move[1] * k, z + m.move[2] * k
        scale *= m.scale ** k  # at an even rate: each step grows it by the same factor
    return [round(v, 6) for v in (turn, x, y, z, scale)]
