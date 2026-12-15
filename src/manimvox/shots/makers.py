"""Models made in Blender from a recipe (issue #91 phase 5b; experimental, feature "shots").

A recipe is `research/models/NAME.json`. `manimvox assets add make:NAME` runs Blender once on it, saves
`research/assets/NAME.glb`, and records its licence and credit like any asset; a shot then uses the file like any
model. Running it again rebuilds the model only when the recipe or a file it reads has changed. Each recipe names
its `maker`:

- `script`: anything Blender can build. `file` is a Blender Python script (in the project) that builds the model in
  an empty scene; `addons` are add-ons it needs enabled (such as "add_mesh_extra_objects", or an extension's
  "bl_ext.blender_org.NAME"); `reads` are the other project files it reads (textures, data), so a change to one
  rebuilds it. The project modules it imports are found and count too. The script runs as the project's own code, like an episode.
- `blend`: a model already made in Blender. `file` is a .blend in the project and `collection` the collection in it
  to save.
- `mpfb`: a realistic human from settings alone, made with MPFB (MakeHuman for Blender, an extension the user
  installs) and MakeHuman's CC0 system assets: `body` (sex, age in years, height, weight, muscle, proportions and
  african, asian, caucasian, each 0 to 1), `skin`, `hair`, `eyebrows`, `eyelashes`, `clothes` (asset names from the
  system assets) and `rig` (default `cmu_mb`, whose bones are named as CMU motion capture's joints).

A `script` or `blend` model is the project's own work: its recipe states `licence` and `credit` (or `assets add`
is given --licence and --credit, which win). An `mpfb` model is CC0, and the build refuses an asset that is not.
What happens inside Blender is not seen before it runs: after a new Blender, MPFB or asset pack, delete the .glb to
build the model again.

What runs inside Blender is `blender/make.py` (GPL-3.0-or-later, like the bridge); this module never uses Blender's
Python API."""
from __future__ import annotations

import hashlib
import json
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

MODELS_DIR = "research/models"
MAKER = Path(__file__).parent / "blender" / "make.py"
# what a model is made by: raised when make.py changes what it makes, so models are built again then, not on every
# change to the file
MAKER_VERSION = 1
NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
MPFB_RIGS = ("cmu_mb", "mixamo", "mixamo_unity", "game_engine", "game_engine_with_breast", "default",
             "default_no_toes")
MPFB_CREDIT = "Human made with MPFB (MakeHuman for Blender), MakeHuman system assets (CC0)"
MPFB_PAGE = "https://static.makehumancommunity.org/mpfb.html"
MPFB_INSTALL = ("install MPFB into Blender: `blender --online-mode --command extension install -s -e mpfb`, then "
                "MakeHuman's system assets (https://static.makehumancommunity.org/assets/assetpacks/"
                "makehuman_system_assets.html) with MPFB's \"load pack from zip file\"; ask the user first")
BODY = ("height", "weight", "muscle", "proportions", "african", "asian", "caucasian")
RECIPE_KEYS = {
    "script": {"maker", "file", "addons", "reads", "licence", "credit"},
    "blend": {"maker", "file", "collection", "reads", "licence", "credit"},
    "mpfb": {"maker", "body", "skin", "hair", "eyebrows", "eyelashes", "clothes", "rig"},
}
MAKERS = tuple(RECIPE_KEYS)


class MakerError(ValueError):
    """A recipe that is not valid, or a build that failed; the message lists what to fix."""


@dataclass(frozen=True)
class Recipe:
    name: str
    maker: str
    spec: dict  # the recipe, its files as paths relative to the project
    inputs: tuple[Path, ...]  # every file the model is built from, the recipe first

    def digest(self, root: Path) -> str:
        """What the model is made from: the recipe (but its licence and credit), each file it reads (its place in the
        project and its bytes) and the maker's version. A change to any rebuilds it."""
        h = hashlib.sha256(f"maker {self.maker} {MAKER_VERSION}\0".encode())
        # the recipe as what it makes: its licence and credit are recorded, not built, so a change to them is not
        shape = {k: v for k, v in self.spec.items() if k not in ("licence", "credit")}
        h.update(json.dumps(shape, sort_keys=True).encode() + b"\0")
        for p in self.inputs[1:]:
            h.update(p.relative_to(Path(root).resolve()).as_posix().encode() + b"\0" + content(p) + b"\0")
        return h.hexdigest()[:16]


TEXT = (".py", ".json", ".txt", ".csv", ".md")  # files whose line endings depend on the checkout, not the content


def content(path: Path) -> bytes:
    """What a file holds, for telling whether it changed: a text file with its line endings made "\\n", so a project
    checked out on Windows (CRLF) makes the same models as on macOS or Linux."""
    data = path.read_bytes()
    return data.replace(b"\r\n", b"\n") if path.suffix.lower() in TEXT else data


def recipe_path(root: Path, name: str) -> Path:
    if not NAME.fullmatch(name):
        raise MakerError(f"{name!r} is not a model name: lowercase letters, digits, - and _, starting with a letter "
                         "or digit")
    return Path(root) / MODELS_DIR / f"{name}.json"


def load_recipe(root: Path, name: str) -> Recipe:
    """The recipe `research/models/NAME.json`, checked: every fault is listed at once (MakerError)."""
    from .shot import file_in

    root = Path(root).resolve()
    path = recipe_path(root, name)
    if not path.is_file():
        raise MakerError(f"no recipe {MODELS_DIR}/{name}.json; write one naming its maker ({', '.join(MAKERS)})")
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError as e:
        raise MakerError(f"{MODELS_DIR}/{name}.json is not valid JSON: {e}") from None
    if not isinstance(raw, dict):
        raise MakerError(f"{MODELS_DIR}/{name}.json must be a JSON object")
    maker = raw.get("maker")
    if maker not in RECIPE_KEYS:
        raise MakerError(f"{MODELS_DIR}/{name}.json: maker must be one of {', '.join(MAKERS)}, got {maker!r}")
    errors: list[str] = []
    extra = sorted(set(raw) - RECIPE_KEYS[maker])
    if extra:
        errors.append(f"{', '.join(map(repr, extra))} not in a {maker} recipe ({', '.join(sorted(RECIPE_KEYS[maker]))})")
    spec: dict = {"maker": maker}
    inputs = [path]

    def rel(p: Path) -> str:
        return p.relative_to(root).as_posix()

    def text(key: str, *, required: bool = False) -> str | None:
        v = raw.get(key)
        if v is None and not required:
            return None
        if not isinstance(v, str) or not v.strip() or not v.isprintable():
            errors.append(f"{key} must be {'a name' if required else 'a name or null'}, got {v!r}")
            return None
        return v.strip()

    if maker in ("script", "blend"):
        types = (".py",) if maker == "script" else (".blend",)
        found = file_in(root, raw.get("file"), "file", types, errors)
        if found:
            inputs.append(found)
            spec["file"] = rel(found)
        reads = raw.get("reads", [])
        if not isinstance(reads, list):
            errors.append(f"reads must be a list of project files, got {reads!r}")
            reads = []
        spec["reads"] = []
        for k, r in enumerate(reads):
            got = file_in(root, r, f"reads[{k}]", (Path(str(r)).suffix.lower(),), errors)  # any kind of file
            if got:
                inputs.append(got)
                spec["reads"].append(rel(got))
        for key in ("licence", "credit"):
            v = raw.get(key, "")
            if not isinstance(v, str):
                errors.append(f"{key} must be text, got {v!r}")
            spec[key] = v.strip() if isinstance(v, str) else ""
    if maker == "script" and "file" in spec:  # the project modules it imports count as files it reads
        listed = set(inputs)
        inputs += [m for m in imported(root / spec["file"], root) if m not in listed]
    if maker == "script":
        addons = raw.get("addons", [])
        if not isinstance(addons, list) or not all(isinstance(a, str) and re.fullmatch(r"[A-Za-z_][\w.]*", a)
                                                   for a in addons):
            errors.append(f"addons must be a list of add-on module names (such as \"add_mesh_extra_objects\"), "
                          f"got {addons!r}")
            addons = []
        spec["addons"] = list(addons)
    if maker == "blend":
        spec["collection"] = text("collection", required=True)
    if maker == "mpfb":
        spec.update(_mpfb(raw, errors, text))
    if errors:
        raise MakerError(f"{MODELS_DIR}/{name}.json is not valid:\n" + "\n".join(f"  - {e}" for e in errors))
    return Recipe(name, maker, spec, tuple(inputs))


def imported(script: Path, root: Path) -> list[Path]:
    """The project's own modules `script` imports, and those they import: modules and packages beside the script
    or at the project root (beside the importer for a relative import), by the names its imports give (`import a.b`, `from a.b import c`, where c may be a
    module too, and relative imports such as `from .a import b`). A name that is not there is not the project's
    (bpy, math, numpy)."""
    import ast

    def files(folder: Path, parts: list[str]) -> list[Path]:
        """The files a dotted name loads from `folder`: each package's __init__.py on the way, then the module."""
        out, here = [], folder
        for k, part in enumerate(parts):
            if (here / part / "__init__.py").is_file():
                here = here / part
                out.append(here / "__init__.py")
            elif (here / f"{part}.py").is_file():
                out.append(here / f"{part}.py")
                break
            elif (here / part).is_dir() and k < len(parts) - 1:  # a folder with no __init__.py: a namespace, go on
                here = here / part
            else:  # not ours
                break
        return out

    found: list[Path] = []
    todo = [script.resolve()]
    absolute = [script.resolve().parent, Path(root).resolve()]  # where Python looks for `import x` (make.py sets it)
    while todo:
        path = todo.pop()
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError, UnicodeDecodeError):
            continue
        wanted: list[tuple[list[Path], list[str]]] = []
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                wanted += [(absolute, a.name.split(".")) for a in n.names]
            elif isinstance(n, ast.ImportFrom):
                if n.level:  # relative: from the importer's package, up level - 1 folders
                    base = path.parent
                    for _ in range(n.level - 1):
                        base = base.parent
                    bases = [base]
                else:
                    bases = absolute
                mod = n.module.split(".") if n.module else []
                wanted += [(bases, mod + [a.name]) for a in n.names]  # `from a import b`: b may be a module
        for bases, parts in wanted:
            for base in bases:
                got = [p.resolve() for p in files(base, parts)]
                got = [p for p in got if p.is_relative_to(root)]
                if got:
                    for module in got:
                        if module != script.resolve() and module not in found:
                            found.append(module)
                            todo.append(module)
                    break
    return found


def _mpfb(raw: dict, errors: list[str], text) -> dict:
    body = raw.get("body", {})
    if not isinstance(body, dict):
        errors.append(f"body must be an object, got {body!r}")
        body = {}
    unknown = sorted(set(body) - {"sex", "age", *BODY})
    if unknown:
        errors.append(f"body: {', '.join(map(repr, unknown))} not one of sex, age, {', '.join(BODY)}")
    out: dict = {}
    sex = body.get("sex", "male")
    if sex in ("male", "female"):
        out["sex"] = sex
        out["gender"] = 1.0 if sex == "male" else 0.0
    elif isinstance(sex, (int, float)) and not isinstance(sex, bool) and 0 <= sex <= 1:
        out["sex"] = "male" if sex >= 0.5 else "female"
        out["gender"] = float(sex)  # 0 female to 1 male, as MakeHuman has it
    else:
        errors.append(f"body.sex must be \"male\", \"female\" or a number from 0 (female) to 1 (male), got {sex!r}")
    age = body.get("age", 25)
    if isinstance(age, (int, float)) and not isinstance(age, bool) and 1 <= age <= 90:
        out["years"] = float(age)
        out["age"] = age_value(float(age))
    else:
        errors.append(f"body.age must be years from 1 to 90, got {age!r}")
    for key in BODY:
        v = body.get(key, 0.5 if key in ("height", "weight", "muscle", "proportions") else None)
        if v is None:
            continue
        if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 1:
            out[key] = float(v)
        else:
            errors.append(f"body.{key} must be a number from 0 to 1, got {v!r}")
    races = {k: out.pop(k) for k in ("african", "asian", "caucasian") if k in out}
    if races:
        if sum(races.values()) <= 0:
            errors.append("body: african, asian and caucasian cannot all be 0")
        out["race"] = {k: races.get(k, 0.0) for k in ("african", "asian", "caucasian")}
    spec = {"body": out}
    for key, default in (("skin", None), ("hair", None), ("eyebrows", "eyebrow001"), ("eyelashes", "eyelashes01")):
        spec[key] = text(key) if key in raw else default
    if "skin" not in raw and "sex" in out and "years" in out:  # one of the system skins, by age, sex and race
        group = "young" if out["years"] < 35 else "middleage" if out["years"] < 60 else "old"
        race = max(out.get("race") or {"caucasian": 1}, key=lambda k: (out.get("race") or {"caucasian": 1})[k])
        spec["skin"] = f"{group}_{race}_{out['sex']}"
    clothes = raw.get("clothes", [])
    if not isinstance(clothes, list) or not all(isinstance(c, str) and c.strip() for c in clothes):
        errors.append(f"clothes must be a list of clothes names, got {clothes!r}")
        clothes = []
    spec["clothes"] = [c.strip() for c in clothes]
    rig = raw.get("rig", "cmu_mb")
    if rig not in MPFB_RIGS:
        errors.append(f"rig must be one of {', '.join(MPFB_RIGS)}, got {rig!r}")
    spec["rig"] = rig
    return spec


def age_value(years: float) -> float:
    """MakeHuman's age, 0 to 1, for an age in years: 1 year is 0, 11 is 0.1875, 25 is 0.5 and 90 is 1."""
    if years <= 11:
        return (years - 1) / 10 * 0.1875
    if years <= 25:
        return 0.1875 + (years - 11) / 14 * 0.3125
    return 0.5 + (years - 25) / 65 * 0.5


def source(root: Path, url: str):
    """The asset `make:NAME` (see assets.plan): built by `make`, never downloaded."""
    from .. import assets
    from ..experimental import require

    root = Path(root).resolve()
    require("shots", root)
    name = url.partition(":")[2].strip()
    try:
        r = load_recipe(root, name)
    except MakerError as e:
        raise assets.AssetError(str(e)) from None

    def make(dest: Path) -> None:
        try:
            build(root, r, dest)
        except MakerError as e:
            raise assets.AssetError(str(e)) from None

    try:
        made_from = r.digest(root)
    except OSError as e:  # a file it reads went away, or cannot be read, since the recipe was checked
        raise assets.AssetError(f"make:{name}: cannot read {e.filename or 'a file it is made from'}: "
                                f"{e.strerror or e}") from None
    if r.maker == "mpfb":
        return assets.Source(url=f"make:{name}", name=f"{name}.glb", page=MPFB_PAGE, licence="CC0-1.0",
                             title=name, credit=MPFB_CREDIT, site="MPFB in Blender", make=make,
                             recipe=made_from, doing="Build a human with MPFB in Blender")
    if r.maker == "script":  # the consent question says that code runs, and which
        addons = f" with the add-ons {', '.join(r.spec['addons'])}" if r.spec["addons"] else ""
        doing = f"Run the Python script {r.spec['file']} in Blender{addons} (it can do anything this user can)"
    else:
        doing = f"Open {r.spec['file']} in Blender"
    return assets.Source(url=f"make:{name}", name=f"{name}.glb", page=f"{MODELS_DIR}/{name}.json",
                         licence=r.spec["licence"], title=name, credit=r.spec["credit"], site="Blender", make=make,
                         recipe=made_from, doing=doing)


def build(root: Path, r: Recipe, dest: Path, timeout: float = 1800) -> list[dict]:
    """Run Blender on the recipe and write the model to `dest`. Returns Blender's events; raises MakerError."""
    from .blender_app import BlenderError, require_blender, run_job

    try:
        blender, _version = require_blender()
    except BlenderError as e:
        raise MakerError(str(e)) from None
    with tempfile.TemporaryDirectory(prefix="manimvox-make-") as work:
        out = Path(work) / "model.glb"
        job = {"maker": r.maker, "spec": r.spec, "root": str(Path(root).resolve()), "out": str(out),
               "mpfb_install": MPFB_INSTALL}
        try:
            events = run_job(job, Path(work), blender, script=MAKER, timeout=timeout)
        except BlenderError as e:
            raise MakerError(f"make:{r.name}: {e}") from None
        if not out.is_file():
            raise MakerError(f"make:{r.name}: Blender wrote no model")
        dest.write_bytes(out.read_bytes())
    return events
