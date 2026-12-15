"""Models made in Blender from a recipe, phase 5b (issue #91): research/models/NAME.json names a maker (script,
blend or mpfb), and `assets add make:NAME` builds research/assets/NAME.glb once, again only when it changed."""
import json
import re
from pathlib import Path

import pytest

from manimvox import assets
from manimvox.shots import makers
from manimvox.shots.makers import MakerError, age_value, load_recipe


def _project(tmp_path: Path, **recipes) -> Path:
    root = tmp_path / "proj"
    (root / "research" / "models").mkdir(parents=True)
    (root / "series.json").write_text(json.dumps({"series": "T", "experimental": ["shots"]}))
    (root / "research" / "models" / "thing.py").write_text("import bpy\nbpy.ops.mesh.primitive_cube_add()\n")
    for name, recipe in recipes.items():
        (root / "research" / "models" / f"{name}.json").write_text(json.dumps(recipe))
    return root


SCRIPT = {"maker": "script", "file": "research/models/thing.py", "licence": "CC0-1.0", "credit": "Made here"}


def _errors(root: Path, name: str) -> str:
    with pytest.raises(MakerError) as e:
        load_recipe(root, name)
    return str(e.value)


def test_a_recipe_names_its_maker_and_its_files(tmp_path):
    root = _project(tmp_path, gear=SCRIPT, robot={"maker": "blend", "file": "research/models/thing.py",
                                                 "collection": "Robot"})
    r = load_recipe(root, "gear")
    assert (r.maker, r.spec["file"], r.spec["addons"], r.spec["licence"]) == (
        "script", "research/models/thing.py", [], "CC0-1.0")
    assert [p.name for p in r.inputs] == ["gear.json", "thing.py"]
    assert "file: 'research/models/thing.py' must be a .blend file" in _errors(root, "robot")


@pytest.mark.parametrize(("recipe", "match"), [
    ({"maker": "maya"}, "maker must be one of script, blend, mpfb, got 'maya'"),
    ({**SCRIPT, "colour": "red"}, "'colour' not in a script recipe"),
    ({**SCRIPT, "file": "../x.py"}, "is outside the project"),
    ({**SCRIPT, "addons": ["ok", "no way"]}, "addons must be a list of add-on module names"),
    ({**SCRIPT, "reads": ["research/models/none.png"]}, "reads\\[0\\]: 'research/models/none.png' does not exist"),
    ({"maker": "blend", "file": "research/models/thing.py"}, "collection must be a name"),
    ({"maker": "mpfb", "body": {"age": 120}}, "body.age must be years from 1 to 90"),
    ({"maker": "mpfb", "body": {"sex": "other"}}, "body.sex must be \"male\", \"female\" or a number"),
    ({"maker": "mpfb", "body": {"height": 2}}, "body.height must be a number from 0 to 1"),
    ({"maker": "mpfb", "body": {"tail": 1}}, "body: 'tail' not one of sex, age"),
    ({"maker": "mpfb", "rig": "rigify"}, "rig must be one of cmu_mb, mixamo"),
    ({"maker": "mpfb", "clothes": "suit"}, "clothes must be a list of clothes names"),
])
def test_a_recipe_says_everything_wrong_with_it(tmp_path, recipe, match):
    msg = _errors(_project(tmp_path, bad=recipe), "bad")
    assert re.search(match, msg), msg


def test_a_script_reads_any_project_file_even_one_with_no_extension(tmp_path):
    root = _project(tmp_path, gear={**SCRIPT, "reads": ["README", 5]})
    (root / "README").write_text("notes")
    msg = _errors(root, "gear")
    assert "reads[1] must be a file path relative to the project, got 5" in msg and "reads[0]" not in msg


def test_the_modules_a_script_imports_count_as_what_it_is_made_from(tmp_path):
    root = _project(tmp_path, gear=SCRIPT)
    models = root / "research" / "models"
    (models / "thing.py").write_text("import bpy, math\nfrom helpers import size\nimport numpy as np\n")
    (models / "helpers.py").write_text("from shapes.cog import teeth\nsize = 2\n")
    (root / "shapes").mkdir()
    (root / "shapes.py").write_text("teeth = 12\n")  # found at the project root
    r = load_recipe(root, "gear")
    assert [p.name for p in r.inputs] == ["gear.json", "thing.py", "helpers.py", "shapes.py"]
    first = r.digest(root)
    (root / "shapes.py").write_text("teeth = 16\n")
    assert load_recipe(root, "gear").digest(root) != first  # a change two imports away builds it again
    (models / "thing.py").write_text("from parts.arm import build\nfrom . import local\n")
    (models / "parts").mkdir()
    (models / "parts" / "__init__.py").write_text("")
    (models / "parts" / "arm.py").write_text("from .joint import j\n")
    (models / "parts" / "joint.py").write_text("j = 1\n")
    (models / "local.py").write_text("x = 1\n")
    (models / "thing.py").write_text("from parts.arm import build\nfrom . import local\nfrom shared import tools\n")
    (models / "shared").mkdir()
    (models / "shared" / "tools.py").write_text("t = 1\n")  # a plain folder, no __init__.py
    got = [p.relative_to(models).as_posix() for p in load_recipe(root, "gear").inputs[2:]]
    assert sorted(got) == ["local.py", "parts/__init__.py", "parts/arm.py", "parts/joint.py", "shared/tools.py"]
    (models / "parts" / "arm.py").write_text("import common\n")  # absolute: where Python looks, not beside arm.py
    (models / "parts" / "common.py").write_text("")
    (root / "common.py").write_text("")
    got = [p.relative_to(root).as_posix() for p in load_recipe(root, "gear").inputs[2:]]
    assert "common.py" in got and "research/models/parts/common.py" not in got


def test_a_file_that_goes_away_while_checking_is_a_one_line_refusal(tmp_path, monkeypatch):
    root = _project(tmp_path, gear=SCRIPT)
    real = makers.load_recipe

    def vanishing(root, name):
        r = real(root, name)
        r.inputs[1].unlink()  # gone between the check and the digest
        return r

    monkeypatch.setattr(makers, "load_recipe", vanishing)
    with pytest.raises(assets.AssetError, match="make:gear: cannot read .*thing.py"):
        assets.plan(root, "make:gear")


def test_no_recipe_and_a_bad_name_say_so(tmp_path):
    root = _project(tmp_path)
    assert "no recipe research/models/none.json; write one naming its maker" in _errors(root, "none")
    assert "'../x' is not a model name" in _errors(root, "../x")


def test_a_human_is_described_by_body_and_assets(tmp_path):
    root = _project(tmp_path, ana={"maker": "mpfb", "body": {"sex": "female", "age": 34, "african": 1},
                                   "hair": "ponytail01", "clothes": ["female_casualsuit01", "shoes02"]})
    s = load_recipe(root, "ana").spec
    assert s["body"]["gender"] == 0.0 and s["body"]["years"] == 34 and s["body"]["race"] == {
        "african": 1.0, "asian": 0.0, "caucasian": 0.0}
    assert (s["skin"], s["hair"], s["eyebrows"], s["clothes"], s["rig"]) == (
        "young_african_female", "ponytail01", "eyebrow001", ["female_casualsuit01", "shoes02"], "cmu_mb")
    assert [age_value(y) for y in (1, 11, 25, 90)] == [0.0, 0.1875, 0.5, 1.0]


def test_a_model_is_built_once_and_again_only_when_its_recipe_changes(tmp_path, monkeypatch):
    root = _project(tmp_path, gear=SCRIPT)
    built = []

    def fake_build(root, r, dest, timeout=0):
        built.append(r.name)
        dest.write_bytes(b"glTF" + (root / r.spec["file"]).read_bytes())

    monkeypatch.setattr(makers, "build", fake_build)
    p = assets.plan(root, "make:gear")
    assert p.question().startswith(  # the question says that code runs, and which
        "Run the Python script research/models/thing.py in Blender (it can do anything this user can) to make "
        "make:gear and save it as research/assets/gear.glb? Licence CC0-1.0, stated in research/models/gear.json. "
        "Credit: Made here")
    with pytest.raises(assets.AssetError, match="not built: Run the Python script research/models/thing.py in Blender"):
        assets.fetch(root, p, confirm=lambda q: False)
    assets.fetch(root, p, confirm=lambda q: True)
    assert built == ["gear"] and assets.plan(root, "make:gear").present  # unchanged: nothing to build
    facts = (root / "FACTS.md").read_text()
    assert "`research/assets/gear.glb` — research/models/gear.json. Licence: CC0-1.0" in facts and "Made " in facts

    (root / "research" / "models" / "thing.py").write_text("import bpy\nbpy.ops.mesh.primitive_uv_sphere_add()\n")
    again = assets.plan(root, "make:gear")
    assert again.replace and not again.present and "again, as its recipe changed," in again.question()
    assets.fetch(root, again, confirm=lambda q: True)
    assert built == ["gear", "gear"] and b"sphere" in (root / "research" / "assets" / "gear.glb").read_bytes()
    facts2 = (root / "FACTS.md").read_text()
    assert facts2.count("`research/assets/gear.glb`") == 1 and facts2 != facts  # its line says what is there now
    (root / "FACTS.md").write_text(facts2.replace("- [EXTERNAL] `research", "- [EXTERNAL] Our gear, `research")
                                   + "\n- [VERIFIED] the gear in `research/assets/gear.glb` has 24 teeth\n"
                                   + "- [EXTERNAL] `research/assets/other.glb` — derived from `research/assets/gear.glb`\n")
    (root / "research" / "models" / "thing.py").write_text("import bpy  # third\n")
    assets.fetch(root, assets.plan(root, "make:gear"), confirm=lambda q: True)
    facts3 = (root / "FACTS.md").read_text()
    assert "Our gear" not in facts3 and "[VERIFIED] the gear in `research/assets/gear.glb` has 24 teeth" in facts3
    (root / "research" / "models" / "thing.py").write_text("import bpy  # fourth\n")
    assets.fetch(root, assets.plan(root, "make:gear"), confirm=lambda q: True)
    facts4 = (root / "FACTS.md").read_text()  # its own line replaced, not added again; the user's fact kept
    assert facts4.count("- [EXTERNAL] `research/assets/gear") == 1 and facts4 != facts3 and "24 teeth" in facts4
    assert "- [EXTERNAL] `research/assets/other.glb` — derived from" in facts4  # another asset's line is kept

    (root / "research" / "assets" / "gear.glb").write_bytes(b"changed by hand")  # kept while the recipe is the same
    p = assets.plan(root, "make:gear")
    assert p.present
    assets.fetch(root, p, confirm=lambda q: False)
    assert (root / "research" / "assets" / "gear.glb").read_bytes() == b"changed by hand"
    (root / "research" / "assets" / "gear.glb").unlink()
    (root / "research" / "assets" / "gear.glb").write_bytes(b"someone else's")
    (root / "research" / "assets.json").write_text('{"assets": []}')
    with pytest.raises(assets.AssetError, match="already exists and is not the model make:gear made .*: delete it"):
        assets.plan(root, "make:gear")


def test_a_script_checked_out_with_windows_line_endings_is_the_same_script(tmp_path):
    root = _project(tmp_path, gear=SCRIPT)
    script = root / "research" / "models" / "thing.py"
    script.write_bytes(b"import bpy\nbpy.ops.mesh.primitive_cube_add()\n")  # as on macOS or Linux, on any system
    first = load_recipe(root, "gear").digest(root)
    script.write_bytes(b"import bpy\r\nbpy.ops.mesh.primitive_cube_add()\r\n")  # as a Windows checkout has it
    assert load_recipe(root, "gear").digest(root) == first


def test_what_a_model_is_made_from_is_its_inputs_where_they_are_and_the_maker_version(tmp_path, monkeypatch):
    root = _project(tmp_path, gear={**SCRIPT, "addons": ["add_mesh_extra_objects"]})
    r = load_recipe(root, "gear")
    first = r.digest(root)
    monkeypatch.setattr(makers, "MAKER", tmp_path / "other_make.py")  # a new manimvox's make.py: no rebuild
    assert r.digest(root) == first
    monkeypatch.setattr(makers, "MAKER_VERSION", makers.MAKER_VERSION + 1)  # one that makes models otherwise: rebuild
    assert r.digest(root) != first
    monkeypatch.undo()
    (root / "research" / "other").mkdir()
    (root / "research" / "other" / "thing.py").write_bytes((root / "research/models/thing.py").read_bytes())
    (root / "research" / "models" / "gear.json").write_text(json.dumps(
        {**SCRIPT, "file": "research/other/thing.py", "addons": ["add_mesh_extra_objects"]}))
    moved = load_recipe(root, "gear")
    assert moved.digest(root) != first  # the same bytes elsewhere are another input
    assert "with the add-ons add_mesh_extra_objects" in assets.plan(root, "make:gear").question()


def test_a_new_licence_or_credit_in_the_recipe_is_recorded_without_a_rebuild(tmp_path, monkeypatch):
    root = _project(tmp_path, gear=SCRIPT)
    monkeypatch.setattr(makers, "build", lambda root, r, dest, timeout=0: dest.write_bytes(b"glTF"))
    assets.fetch(root, assets.plan(root, "make:gear"), confirm=lambda q: True)
    (root / "research" / "models" / "gear.json").write_text(json.dumps({**SCRIPT, "credit": "Made here, by me"}))
    p = assets.plan(root, "make:gear")
    assert p.present and p.credit == "Made here, by me"  # nothing to run again
    assets.fetch(root, p, confirm=lambda q: False)
    assert assets.load(root)[-1]["credit"] == "Made here, by me"


def test_a_rebuild_cut_short_is_built_again_not_refused(tmp_path, monkeypatch):
    root = _project(tmp_path, gear=SCRIPT)
    monkeypatch.setattr(makers, "build", lambda root, r, dest, timeout=0: dest.write_bytes(
        b"glTF" + (root / r.spec["file"]).read_bytes()))
    assets.fetch(root, assets.plan(root, "make:gear"), confirm=lambda q: True)
    (root / "research" / "models" / "thing.py").write_text("import bpy  # changed\n")
    real_replace = assets.os.replace
    monkeypatch.setattr(assets.os, "replace", lambda a, b: (_ for _ in ()).throw(KeyboardInterrupt()))
    facts = (root / "FACTS.md").read_text()
    with pytest.raises(KeyboardInterrupt):  # stopped between the record and the new file
        assets.fetch(root, assets.plan(root, "make:gear"), confirm=lambda q: True)
    monkeypatch.setattr(assets.os, "replace", real_replace)
    assert (root / "FACTS.md").read_text() == facts and "pending" not in assets.load(root)[-1]  # put back
    old = assets.load(root)[-1]["sha256"]
    assets._pending(root, "research/assets/gear.glb", "make:gear", "f" * 64, "r")  # as if the power went before the replace
    assert assets.load(root)[-1]["sha256"] == old  # the record never names a file that is not there
    again = assets.plan(root, "make:gear")  # the old file is still ours: built again
    assert again.replace
    assets.fetch(root, again, confirm=lambda q: True)
    assert b"changed" in (root / "research" / "assets" / "gear.glb").read_bytes()
    assert "pending" not in assets.load(root)[-1] and assets.plan(root, "make:gear").present


def test_a_rebuild_cut_short_after_its_file_is_in_place_is_not_built_again(tmp_path, monkeypatch):
    root = _project(tmp_path, gear=SCRIPT)
    built = []
    monkeypatch.setattr(makers, "build", lambda root, r, dest, timeout=0: built.append(1) or dest.write_bytes(
        b"glTF" + (root / r.spec["file"]).read_bytes()))
    assets.fetch(root, assets.plan(root, "make:gear"), confirm=lambda q: True)
    (root / "research" / "models" / "thing.py").write_text("import bpy  # changed\n")
    real_record = assets.record
    monkeypatch.setattr(assets, "record", lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):  # the new file in place, its record not yet written
        assets.fetch(root, assets.plan(root, "make:gear"), confirm=lambda q: True)
    monkeypatch.setattr(assets, "record", real_record)
    p = assets.plan(root, "make:gear")
    assert p.present and built == [1, 1]  # it is the model of this recipe: nothing to build again
    assets.fetch(root, p, confirm=lambda q: False)
    assert "pending" not in assets.load(root)[-1]


def test_a_recipe_put_back_after_a_cut_short_rebuild_is_built_again(tmp_path, monkeypatch):
    root = _project(tmp_path, gear=SCRIPT)
    monkeypatch.setattr(makers, "build", lambda root, r, dest, timeout=0: dest.write_bytes(
        b"glTF" + (root / r.spec["file"]).read_bytes()))
    a = (root / "research" / "models" / "thing.py").read_text()
    assets.fetch(root, assets.plan(root, "make:gear"), confirm=lambda q: True)
    (root / "research" / "models" / "thing.py").write_text("import bpy  # B\n")
    real_record = assets.record
    monkeypatch.setattr(assets, "record", lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):  # B's model in place, not yet recorded
        assets.fetch(root, assets.plan(root, "make:gear"), confirm=lambda q: True)
    monkeypatch.setattr(assets, "record", real_record)
    (root / "research" / "models" / "thing.py").write_text(a)  # back to A
    p = assets.plan(root, "make:gear")
    assert p.replace and not p.present  # the file there is B's, not A's
    assets.fetch(root, p, confirm=lambda q: True)
    assert b"# B" not in (root / "research" / "assets" / "gear.glb").read_bytes()


def test_a_licence_given_for_a_recipe_wins_over_the_recipes(tmp_path):
    root = _project(tmp_path, gear={**SCRIPT, "licence": "CC-BY-4.0"})
    p = assets.plan(root, "make:gear", licence="CC0-1.0")
    assert (p.licence, p.licence_basis) == ("CC0-1.0", "stated by the agent")


def test_a_new_licence_or_credit_for_a_made_model_is_recorded_without_a_rebuild(tmp_path, monkeypatch):
    root = _project(tmp_path, gear={**SCRIPT, "licence": "", "credit": ""})
    built = []
    monkeypatch.setattr(makers, "build", lambda root, r, dest, timeout=0: built.append(1) or dest.write_bytes(b"g"))
    assets.fetch(root, assets.plan(root, "make:gear", licence="CC0-1.0", credit="Me"), confirm=lambda q: True)
    p = assets.plan(root, "make:gear", licence="CC-BY-4.0", credit="Me, CC BY")
    assert p.present
    assets.fetch(root, p, confirm=lambda q: False)  # nothing to build, so nothing to ask
    entry = assets.load(root)[-1]
    assert built == [1] and (entry["licence"], entry["credit"]) == ("CC-BY-4.0", "Me, CC BY")
    assert "Licence: CC-BY-4.0" in (root / "FACTS.md").read_text()


def test_a_makehuman_pack_licence_is_cc0_however_it_is_written():
    import ast

    source = (Path(makers.__file__).parent / "blender" / "make.py").read_text()
    wanted = [n for n in ast.parse(source).body if (isinstance(n, ast.FunctionDef) and n.name == "is_cc0") or (
        isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "CC0_WORDS" for t in n.targets))]
    space: dict = {"re": re}
    exec(compile(ast.Module(wanted, []), "make.py", "exec"), space)  # noqa: S102 - make.py needs Blender to import
    assert all(space["is_cc0"](t) for t in ("CC0", "cc0", "CC-0", "CC0-1.0", "CC0 1.0 Universal",
                                             "Public Domain (CC0)", "CC0 1.0 Public Domain Dedication",
                                             "Creative Commons Zero", "Creative Commons Zero (CC0)"))
    assert not any(space["is_cc0"](t) for t in ("", "CC-BY-4.0", "CC BY-SA", "AGPL", "CC-BY (CC0 for geometry)",
                                                 "CC0 + CC-BY", "CC0 not applicable", "Public Domain"))


MAKE_PY_SHA = "9a5452c1d34a699f"


def test_a_change_to_make_py_decides_whether_models_are_built_again():
    import hashlib

    sha = hashlib.sha256(makers.content(Path(makers.__file__).parent / "blender" / "make.py")).hexdigest()[:16]
    assert sha == MAKE_PY_SHA, (
        f"blender/make.py changed (now {sha}): if the change alters the models it makes, raise "
        f"makers.MAKER_VERSION (now {makers.MAKER_VERSION}) so they are built again; then set MAKE_PY_SHA to {sha}")


def test_a_script_model_needs_a_licence_and_a_human_is_cc0(tmp_path, monkeypatch):
    root = _project(tmp_path, gear={**SCRIPT, "licence": "", "credit": ""},
                    ana={"maker": "mpfb", "body": {"sex": "male"}})
    with pytest.raises(assets.AssetError, match="the licence is unknown"):
        assets.plan(root, "make:gear")
    assert assets.plan(root, "make:gear", licence="CC-BY-4.0", credit="Me").licence == "CC-BY-4.0"
    p = assets.plan(root, "make:ana")
    assert (p.licence, p.licence_basis) == ("CC0-1.0", "detected from MPFB in Blender")
    assert p.credit.startswith("Human made with MPFB")


def test_making_models_is_experimental(tmp_path):
    root = _project(tmp_path, gear=SCRIPT)
    (root / "series.json").write_text(json.dumps({"series": "T"}))
    with pytest.raises(Exception, match="experimental and off"):
        assets.plan(root, "make:gear")


# ---- in Blender ------------------------------------------------------------------------------------------------


@pytest.mark.blender
def test_blender_makes_a_model_from_a_script_and_from_a_blend(tmp_path):
    from manimvox.shots.blender_app import require_blender
    from manimvox.shots.shot import gltf_json

    from .test_shots import _blender

    _blender()
    root = _project(tmp_path)
    (root / "research" / "models" / "gear.py").write_text(
        "import bpy\n"
        "from helpers import RADIUS\n"  # a module of its own, beside it
        "bpy.ops.mesh.primitive_cylinder_add(radius=RADIUS)\n"
        "o = bpy.context.object\n"
        "o.keyframe_insert('rotation_euler', frame=1)\n"
        "o.rotation_euler.z = 1\n"
        "o.keyframe_insert('rotation_euler', frame=24)\n"
        "o.animation_data.action.name = 'Spin'\n"
        "bpy.ops.mesh.primitive_cube_add(location=(3, 0, 0))\n"
        "bpy.context.object.hide_set(True)\n"  # hidden in the viewport, still rendered: part of the model
        "bpy.ops.object.camera_add()\n"  # not a model: left out
        "import sys\n"
        "sys.exit(0)\n")  # a script that ends so has finished
    (root / "research" / "models" / "helpers.py").write_text("RADIUS = 2\n")
    (root / "research" / "models" / "gear.json").write_text(json.dumps(
        {**SCRIPT, "file": "research/models/gear.py", "reads": ["research/models/helpers.py"]}))
    makers.build(root, load_recipe(root, "gear"), root / "gear.glb")
    doc = gltf_json(root / "gear.glb")
    assert [a["name"] for a in doc["animations"]] == ["Spin"] and len(doc["meshes"]) == 2  # its clip goes with it
    (root / "research" / "models" / "gear.py").write_text("import sys\nsys.exit('no steel left')\n")
    with pytest.raises(MakerError, match="research/models/gear.py stopped: no steel left"):
        makers.build(root, load_recipe(root, "gear"), root / "none.glb")
    (root / "research" / "models" / "gear.py").write_text("import bpy\n\nbpy.data.objects['Missing']\n")
    with pytest.raises(MakerError, match=r"KeyError: .*Missing.* \(at .*gear\.py, line 3\)"):  # where it failed
        makers.build(root, load_recipe(root, "gear"), root / "none.glb")

    import subprocess

    blender, _v = require_blender()
    subprocess.run([str(blender), "-b", "--factory-startup", "--python-expr",
                    ("import bpy\n"
                    "bpy.ops.wm.read_factory_settings(use_empty=True)\n"
                    "c = bpy.data.collections.new('Robot'); bpy.context.scene.collection.children.link(c)\n"
                    "bpy.ops.mesh.primitive_monkey_add(); o = bpy.context.object\n"
                    "[col.objects.unlink(o) for col in o.users_collection]; c.objects.link(o)\n"
                    f"bpy.ops.wm.save_as_mainfile(filepath={str(root / 'research/models/robot.blend')!r})\n")],
                   capture_output=True, check=True, timeout=300)
    (root / "research" / "models" / "robot.json").write_text(json.dumps(
        {"maker": "blend", "file": "research/models/robot.blend", "collection": "Robot", "licence": "CC0-1.0",
         "credit": "Me"}))
    makers.build(root, load_recipe(root, "robot"), root / "robot.glb")
    assert len(gltf_json(root / "robot.glb")["meshes"]) == 1
    subprocess.run([str(blender), "-b", "--factory-startup", "--python-expr", (
                    "import bpy\n"
                    "bpy.ops.wm.read_factory_settings(use_empty=True)\n"
                    "body = bpy.data.collections.new('Character'); bpy.context.scene.collection.children.link(body)\n"
                    "rigs = bpy.data.collections.new('Rigs'); bpy.context.scene.collection.children.link(rigs)\n"
                    "rig = bpy.data.objects.new('Rig', bpy.data.armatures.new('rig')); rigs.objects.link(rig)\n"
                    "m = bpy.data.objects.new('Mesh', bpy.data.meshes.new('m')); body.objects.link(m)\n"
                    "bpy.ops.mesh.primitive_cube_add(); m.data = bpy.context.object.data\n"
                    "bpy.data.objects.remove(bpy.context.object)\n"
                    "m.parent = rig; m.modifiers.new('rig', 'ARMATURE').object = rig\n"
                    f"bpy.ops.wm.save_as_mainfile(filepath={str(root / 'research/models/char.blend')!r})\n")],
                   capture_output=True, check=True, timeout=300)
    (root / "research" / "models" / "char.json").write_text(json.dumps(
        {"maker": "blend", "file": "research/models/char.blend", "collection": "Character", "licence": "CC0-1.0",
         "credit": "Me"}))
    makers.build(root, load_recipe(root, "char"), root / "char.glb")  # its rig, in another collection, comes too
    assert {"Mesh", "Rig"} <= {n["name"] for n in gltf_json(root / "char.glb")["nodes"]}
    (root / "research" / "models" / "robot.json").write_text(json.dumps(
        {"maker": "blend", "file": "research/models/robot.blend", "collection": "Arm"}))
    with pytest.raises(MakerError, match="robot.blend has no collection 'Arm' \\(it has: Robot\\)"):
        makers.build(root, load_recipe(root, "robot"), root / "arm.glb")


@pytest.mark.blender
def test_blender_makes_a_human_with_mpfb_whose_bones_take_cmu_motion(tmp_path):
    from manimvox.shots.shot import _bone_key, gltf_json

    from .test_shots import _blender

    _blender()
    root = _project(tmp_path, ana={"maker": "mpfb", "body": {"sex": "female", "age": 30},
                                   "clothes": ["female_casualsuit01"]})
    try:
        makers.build(root, load_recipe(root, "ana"), root / "ana.glb")
    except MakerError as e:
        if "MPFB is not installed" in str(e) or "MPFB has no" in str(e):
            pytest.skip(str(e))
        raise
    doc = gltf_json(root / "ana.glb")
    bones = {doc["nodes"][j]["name"] for s in doc["skins"] for j in s["joints"]}
    cmu = {"Hips", "LeftUpLeg", "LeftLeg", "LeftFoot", "Spine", "Neck", "Head", "LeftArm", "LeftForeArm"}
    assert {_bone_key(b) for b in cmu} <= {_bone_key(b) for b in bones}
    assert not any(m.get("extras", {}).get("targetNames") for m in doc["meshes"])  # its shape is baked in

    def tallest(glb):  # the top of the body mesh (the first), in the file's units: the body settings are kept
        d = gltf_json(glb)
        return d["accessors"][d["meshes"][0]["primitives"][0]["attributes"]["POSITION"]]["max"][1]

    for h in (0.0, 1.0):
        (root / "research" / "models" / f"h{int(h)}.json").write_text(json.dumps(
            {"maker": "mpfb", "body": {"sex": "male", "height": h}}))
        makers.build(root, load_recipe(root, f"h{int(h)}"), root / f"h{int(h)}.glb")
    assert tallest(root / "h1.glb") > tallest(root / "h0.glb") * 1.1
    with pytest.raises(MakerError, match="MPFB has no clothes named 'cape'"):
        (root / "research" / "models" / "ana.json").write_text(json.dumps({"maker": "mpfb", "clothes": ["cape"]}))
        makers.build(root, load_recipe(root, "ana"), root / "cape.glb")


@pytest.mark.blender
def test_blender_leaves_out_what_does_not_render(tmp_path):
    from manimvox.shots.shot import gltf_json

    from .test_shots import _blender

    _blender()
    root = _project(tmp_path)
    (root / "research" / "models" / "scene.py").write_text(
        "import bpy\n"
        "bpy.ops.mesh.primitive_cube_add()\n"  # the model
        "for name, hide_render in (('excluded', False), ('parent', True)):\n"
        "    c = bpy.data.collections.new(name); bpy.context.scene.collection.children.link(c)\n"
        "    c.hide_render = hide_render\n"
        "    inner = c if name == 'excluded' else bpy.data.collections.new('inner')\n"
        "    if inner is not c: c.children.link(inner)\n"
        "    inner.objects.link(bpy.data.objects.new(name + '_mesh', bpy.data.meshes.new(name)))\n"
        "bpy.context.view_layer.layer_collection.children['excluded'].exclude = True\n"
        "both = bpy.data.objects.new('Both', bpy.data.meshes.new('both'))\n"  # in a hidden and a shown collection
        "bpy.data.collections['inner'].objects.link(both); bpy.context.scene.collection.objects.link(both)\n"
        "bpy.ops.mesh.primitive_cube_add(size=0.1); both.data = bpy.context.object.data\n"
        "bpy.data.objects.remove(bpy.context.object)\n"
        "eye = bpy.data.collections.new('eye_off'); bpy.context.scene.collection.children.link(eye)\n"
        "bpy.context.view_layer.layer_collection.children['eye_off'].hide_viewport = True\n"  # rendered, not shown
        "eye.hide_viewport = True\n"
        "bpy.ops.mesh.primitive_cube_add(location=(0, 3, 0)); unseen = bpy.context.object; unseen.name = 'Unseen'\n"
        "[c.objects.unlink(unseen) for c in unseen.users_collection]; eye.objects.link(unseen)\n"
        "bpy.ops.object.armature_add(location=(2, 0, 0)); rig = bpy.context.object; rig.name = 'Rig'\n"
        "rig.hide_render = True\n"  # a rig hidden from renders, as rigs often are: it still bends the mesh
        "bpy.ops.mesh.primitive_cube_add(location=(2, 0, 1)); body = bpy.context.object; body.name = 'Body'\n"
        "body.parent = rig; body.modifiers.new('rig', 'ARMATURE').object = rig\n")
    (root / "research" / "models" / "scene.json").write_text(json.dumps({**SCRIPT, "file": "research/models/scene.py"}))
    makers.build(root, load_recipe(root, "scene"), root / "scene.glb")  # an excluded collection does not stop it
    doc = gltf_json(root / "scene.glb")
    names = {n["name"] for n in doc["nodes"]}
    assert {n["name"] for n in doc["nodes"] if "mesh" in n} == {"Cube", "Body", "Both", "Unseen"} and {"Rig", "Bone"} <= names
