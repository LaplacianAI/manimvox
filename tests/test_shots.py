"""Realistic 3D shots, phase 1 (issue #91): the shot schema, its timing and camera, the engines, and renders that
are cached and resumed. The `fake` engine runs the whole pipeline without Blender; the tests marked `blender` use
the real one and are skipped without it."""
import json
from pathlib import Path

import pytest

from manimvox.shots import engines, render
from manimvox.shots.render import ShotsError, check_shot, preview_shot, render_shot
from manimvox.shots.shot import ShotError, load_shot, parse_shot, timing, view


def _project(tmp_path: Path, shot: dict | None = None, name: str = "demo", **series) -> Path:
    (tmp_path / "series.json").write_text(json.dumps({"series": "T", "experimental": ["shots"], **series}))
    (tmp_path / "research" / "assets").mkdir(parents=True, exist_ok=True)
    (tmp_path / "research" / "assets" / "m.glb").write_bytes(b"glTF model bytes")
    (tmp_path / "shots").mkdir(exist_ok=True)
    shot = shot if shot is not None else {
        "assets": {"thing": {"file": "research/assets/m.glb"}},
        "camera": {"moves": [{"from": "open", "to": "close", "move": "orbit", "amount": 90}]},
        "marks": ["open", "close"]}
    (tmp_path / "shots" / f"{name}.json").write_text(json.dumps(shot))
    return tmp_path


def _errors(tmp_path, shot: dict) -> str:
    with pytest.raises(ShotError) as e:
        parse_shot(shot, _project(tmp_path), "x")
    return str(e.value)


MODEL = {"thing": {"file": "research/assets/m.glb"}}


def test_a_shot_reads_with_its_defaults(tmp_path):
    shot = load_shot(_project(tmp_path), "demo")
    assert shot.assets == {"thing": (tmp_path / "research/assets/m.glb").resolve()}
    assert (shot.hdri, shot.lens, shot.ground, shot.focus) == ("studio", 50.0, True, None)
    assert shot.marks == ("open", "close") and shot.moves[0].kind == "orbit"


@pytest.mark.parametrize(("shot", "says"), [
    ({}, "'assets' must name at least one model"),
    ({"assets": MODEL, "keys": []}, "'keys' not in shot version 1"),
    ({"assets": {"thing": {"file": "../outside.glb"}}}, "outside the project"),
    ({"assets": {"thing": {"file": "/etc/passwd.glb"}}}, "relative to the project"),
    ({"assets": {"thing": {"file": "C:\\models\\m.glb"}}}, "relative to the project"),
    ({"assets": {"thing": {"file": "\\\\server\\share\\m.glb"}}}, "relative to the project"),
    ({"assets": {"thing": {"file": "research/assets/gone.glb"}}}, "does not exist"),
    ({"assets": {"thing": {"file": "series.json"}}}, "must be a .glb or .gltf file"),
    ({"assets": {"Thing!": {"file": "research/assets/m.glb"}}}, "not an asset id"),
    ({"assets": MODEL, "world": {"hdri": "mars"}}, "world.hdri must be one of"),
    ({"assets": MODEL, "world": {"hdri": "../sky.exr"}}, "outside the project"),
    ({"assets": MODEL, "camera": {"lens": 1}}, "camera.lens must be a number from 8 to 300"),
    ({"assets": MODEL, "camera": {"lens": True}}, "camera.lens must be a number"),
    ({"assets": MODEL, "camera": {"dof": {"focus": "nope"}}}, "camera.dof.focus must name an asset (thing)"),
    ({"assets": MODEL, "marks": ["a", "a"]}, "'a' is listed twice"),
    ({"assets": MODEL, "marks": ["start"]}, "a mark every shot already has"),
    ({"assets": MODEL, "camera": {"moves": [{"from": "start", "to": "end", "move": "spin"}]}},
     "move must be one of orbit, push_in, pull_out, crane"),
    ({"assets": MODEL, "camera": {"moves": [{"from": "start", "to": "nope", "move": "orbit"}]}},
     "to must be a mark (start, end)"),
    ({"assets": MODEL, "marks": ["a"], "camera": {"moves": [{"from": "a", "to": "start", "move": "orbit"}]}},
     "must come after 'from'"),
    ({"assets": MODEL, "camera": {"moves": [{"from": "start", "to": "end", "move": "push_in", "amount": 1}]}},
     "amount must be a number from 0 to 0.9"),
    ({"assets": MODEL, "world": {"strength": 500}}, "world.strength must be a number from 0 to 100"),
    ({"assets": MODEL, "world": {"rotation": "90"}}, "world.rotation must be a number"),
    ({"assets": MODEL, "camera": {"moves": [{"from": "start", "to": "end", "move": ["orbit"]}]}},
     "move must be one of orbit"),
    ({"assets": MODEL, "camera": {"moves": [{}]}}, "camera.moves[0].move must be one of"),
    ({"assets": {"thing": {}}}, "assets.thing.file must be a file path"),
    ({"assets": {**MODEL, "other": {}}}, "assets.other.file must be a file path"),
    ({"assets": {"thing": []}}, "assets.thing must be an object"),
    ({"assets": MODEL, "camera": {"lens": 10 ** 400}}, "camera.lens must be a number from 8 to 300"),
    ({"assets": MODEL, "marks": ["2"]}, "'2' looks like a time in seconds"),
])
def test_a_bad_shot_says_what_is_wrong(tmp_path, shot, says):
    assert says in _errors(tmp_path, shot)


def test_every_fault_is_listed_at_once(tmp_path):
    text = _errors(tmp_path, {"assets": MODEL, "camera": {"lens": 1, "elevation": 99}, "marks": "x"})
    assert "camera.lens" in text and "camera.elevation" in text and "marks must be a list" in text


def test_a_missing_shot_lists_those_there(tmp_path):
    with pytest.raises(ShotError, match=r"no shot shots/nope.json \(shots here: demo\)"):
        load_shot(_project(tmp_path), "nope")
    with pytest.raises(ShotError, match="not a shot name"):
        load_shot(tmp_path, "../series")


def test_marks_are_spaced_unless_placed(tmp_path):
    shot = load_shot(_project(tmp_path), "demo")
    assert timing(shot).times == {"start": 0.0, "open": 2.0, "close": 4.0, "end": 6.0}
    t = timing(shot, {"open": 0.5}, length=3)
    assert t.times == {"start": 0.0, "open": 0.5, "close": 1.5, "end": 3.0}  # a length shares itself out
    assert timing(shot, length=3).times == {"start": 0.0, "open": 1.0, "close": 2.0, "end": 3.0}
    assert t.at("close") == 1.5 and t.at("1.25") == 1.25 and t.at(3) == 3
    for bad in ({"close": 1, "open": 2}, {"nope": 1}):
        with pytest.raises(ShotError):
            timing(shot, bad)
    with pytest.raises(ShotError, match="not before its last mark"):
        timing(shot, {"close": 2}, length=1)
    with pytest.raises(ShotError, match="outside the shot"):
        t.at(9)
    with pytest.raises(ShotError, match="not a mark of this shot"):
        t.at("middle")


def test_moves_ease_between_their_marks_and_add_up(tmp_path):
    shot = parse_shot({"assets": MODEL, "marks": ["a", "b"], "camera": {"elevation": 10, "moves": [
        {"from": "a", "to": "b", "move": "orbit", "amount": 90},
        {"from": "a", "to": "b", "move": "push_in", "amount": 0.5},
        {"from": "start", "to": "b", "move": "crane", "amount": 20}]}}, _project(tmp_path), "x")
    when = timing(shot)  # a at 2 s, b at 4 s, end at 6 s
    assert view(shot, when, 0) == view(shot, when, 0.0) and view(shot, when, 0).azimuth == 0
    assert view(shot, when, 2).distance == 1 and view(shot, when, 2).azimuth == 0
    mid = view(shot, when, 3)
    assert mid.azimuth == 45 and mid.distance == 0.75  # half way, eased symmetrically
    assert view(shot, when, 2.2).azimuth < 90 * 0.1  # slow in
    end = view(shot, when, 6)
    assert (end.azimuth, end.distance, end.elevation) == (90, 0.5, 30)  # held after the move
    cut = timing(shot, {"a": 1, "b": 1})  # two marks at one time: the move is a cut at that time
    assert view(shot, cut, 0.99).azimuth == 0 and view(shot, cut, 1).azimuth == 90


def test_a_shot_is_at_most_ten_minutes(tmp_path):
    shot = load_shot(_project(tmp_path), "demo")
    with pytest.raises(ShotError, match="at most 600 s"):
        timing(shot, length=100000)


def test_the_engines_are_registered_like_voice_engines():
    assert {"blender", "bloodshot", "fake"} <= set(engines.engine_names())
    with pytest.raises(engines.UnknownEngine, match="known: blender, bloodshot, fake"):
        engines.get_engine("octane")
    assert engines.get_engine("fake") is engines.get_engine("fake")


def test_a_render_needs_the_feature(tmp_path, monkeypatch):
    from manimvox.experimental import ExperimentalOff

    root = _project(tmp_path, experimental=[])
    monkeypatch.delenv("MANIMVOX_EXPERIMENTAL", raising=False)
    with pytest.raises(ExperimentalOff):
        render_shot(root, "demo", engine="fake")


def test_a_draft_renders_every_frame_then_comes_from_the_cache(tmp_path):
    root = _project(tmp_path)
    r = render_shot(root, "demo", "draft", engine="fake")
    assert r.frames == 60 and r.drawn == 60  # 6 s at 10 fps
    files = sorted(r.path.glob("*.png"))
    assert [f.name for f in files[:2]] == ["00001.png", "00002.png"] and len(files) == 60
    assert r.path.parent == root / "build" / "shots" / "demo" and r.path.name.startswith("draft-")
    again = render_shot(root, "demo", "draft", engine="fake")
    assert again.path == r.path and again.drawn == 0


def test_an_interrupted_render_goes_on_from_its_whole_frames(tmp_path):
    root = _project(tmp_path)
    r = render_shot(root, "demo", "draft", engine="fake")
    first = (r.path / "00001.png").read_bytes()
    for n in (5, 6, 60):
        (r.path / f"{n:05d}.png").unlink()
    (r.path / ".00005.part.png").write_bytes(b"cut short")
    notes = []
    again = render_shot(root, "demo", "draft", engine="fake", note=notes.append)
    assert again.drawn == 3 and "57 of 60 frames already rendered" in notes[0]
    assert not list(r.path.glob(".*.part.png"))
    assert (r.path / "00001.png").read_bytes() == first


def test_the_cache_key_follows_the_shot_its_files_and_its_timing(tmp_path):
    root = _project(tmp_path)
    a = render_shot(root, "demo", "draft", engine="fake", length=1)
    (root / "research" / "assets" / "m.glb").write_bytes(b"another model")
    b = render_shot(root, "demo", "draft", engine="fake", length=1)
    assert b.path != a.path and b.drawn == b.frames and not a.path.exists()  # only the latest frames are kept
    c = render_shot(root, "demo", "draft", engine="fake", times={"open": 0.2}, length=1)
    assert c.path != b.path
    final = render_shot(root, "demo", "final", engine="fake", length=0.5)
    assert final.frames == 15 and c.path.exists()  # another quality leaves the draft alone


def test_frames_follow_the_camera(tmp_path):
    from PIL import Image

    root = _project(tmp_path)
    r = render_shot(root, "demo", "draft", engine="fake")
    start, end = (Image.open(r.path / f"{n:05d}.png") for n in (1, r.frames))
    assert start.size == (854, 480) and start.tobytes() != end.tobytes()


def test_a_preview_is_one_frame_at_a_mark_or_a_time_and_is_cached(tmp_path):
    from PIL import Image

    root = _project(tmp_path)
    p = preview_shot(root, "demo", "close", engine="fake")
    assert p.drawn == 1 and p.path.suffix == ".png" and Image.open(p.path).size == (960, 540)
    assert preview_shot(root, "demo", "close", engine="fake").drawn == 0
    assert preview_shot(root, "demo", "4", engine="fake").path == p.path  # close is at 4 s
    other = preview_shot(root, "demo", "start", engine="fake", out=tmp_path / "look.png")
    assert other.path == tmp_path / "look.png" and other.path.read_bytes() != p.path.read_bytes()
    assert not list((root / "build" / "shots" / "demo").glob(".preview-*"))  # its work folder is gone


def test_the_engine_comes_from_series_json(tmp_path):
    root = _project(tmp_path, shots={"engine": "fake"})
    assert render_shot(root, "demo", length=0.2).engine == "fake"
    with pytest.raises(ShotsError, match="unknown render engine 'octane'"):
        render_shot(_project(tmp_path, shots={"engine": "octane"}), "demo")
    with pytest.raises(ShotsError, match="'shots' must be an object"):
        render.settings(_project(tmp_path, shots="fake"))


def test_an_engine_that_cannot_render_here_says_why(tmp_path, monkeypatch):
    root = _project(tmp_path)
    monkeypatch.setattr(engines.FakeEngine, "status", lambda self: engines.EngineStatus(False, "no GPU today"))
    with pytest.raises(ShotsError, match="no GPU today"):
        render_shot(root, "demo", engine="fake")


def test_check_warns_about_assets_with_no_licence_on_record(tmp_path):
    root = _project(tmp_path)
    _, warnings = check_shot(root, "demo")
    assert len(warnings) == 1 and "research/assets/m.glb has no source or licence" in warnings[0]
    (root / "research" / "assets.json").write_text(json.dumps({"assets": [{"file": "research/assets/m.glb"}]}))
    assert check_shot(root, "demo")[1] == []


def test_the_blender_job_holds_no_path_outside_the_project(tmp_path):
    root = _project(tmp_path)
    shot = load_shot(root, "demo")
    job = engines.BlenderEngine().compile(shot, timing(shot), engines.QUALITIES["final"], [0.0, 1 / 30], root)
    assert job.input["models"] == {"thing": "research/assets/m.glb"} and job.input["engine"] == "cycles"
    assert str(tmp_path) not in json.dumps(job.input)  # the same job runs from another folder or machine
    assert len(job.input["track"]) == 2 and job.input["motion_blur"] is True and job.input["samples"] == 64


def test_the_cli(tmp_path, monkeypatch, capsys):
    from manimvox.cli import main

    root = _project(tmp_path, shots={"engine": "fake"})
    monkeypatch.chdir(root)
    assert main(["shots", "check", "demo"]) == 0
    out = capsys.readouterr().out
    assert "ok: shot demo: 1 assets, marks open, close, camera moves orbit open->close" in out and "warning:" in out
    assert main(["shots", "preview", "demo", "--at", "open"]) == 0
    assert "at 2 s of 6 s" in capsys.readouterr().out
    assert main(["shots", "render", "demo", "--time", "open=0.1", "--length", "0.5"]) == 0
    assert "5 frames (0.5 s at 10 fps, 854x480)" in capsys.readouterr().out
    assert main(["shots", "render", "demo", "--time", "open"]) == 1
    assert "MARK=SECONDS" in capsys.readouterr().err
    assert main(["shots", "status"]) == 0
    assert "* fake" in capsys.readouterr().out
    assert main(["shots", "preview", "nope"]) == 1
    assert "no shot shots/nope.json" in capsys.readouterr().err


def _blender():
    from manimvox.shots.blender_app import BlenderError, require_blender

    try:
        require_blender()
    except BlenderError as e:
        pytest.skip(str(e))


def _test_model(path: Path) -> Path:
    """A glTF of three PBR objects: metal, plastic and ceramic, so a frame shows reflections and shadows."""
    import numpy as np
    import trimesh
    from trimesh.visual.material import PBRMaterial
    from trimesh.visual.texture import TextureVisuals

    def pbr(mesh, rgb, metal, rough):
        mesh.visual = TextureVisuals(material=PBRMaterial(baseColorFactor=[*rgb, 1.0], metallicFactor=metal,
                                                          roughnessFactor=rough))
        return mesh

    sphere = pbr(trimesh.creation.icosphere(subdivisions=4, radius=0.6), (1.0, 0.77, 0.34), 1.0, 0.18)
    sphere.apply_translation((0, 0, 0.6))
    box = pbr(trimesh.creation.box(extents=(0.8, 0.8, 0.8)), (0.75, 0.08, 0.06), 0.0, 0.45)
    box.apply_translation((1.35, 0.3, 0.4))
    box.unmerge_vertices()  # a face's own normal at every corner: crisp edges
    scene = trimesh.Scene([sphere, box])
    scene.apply_transform(trimesh.transformations.rotation_matrix(np.radians(-90), (1, 0, 0)))  # glTF is Y-up
    path.parent.mkdir(parents=True, exist_ok=True)
    scene.export(path, include_normals=True)
    return path


@pytest.mark.blender
def test_blender_previews_and_drafts_a_shot(tmp_path):
    _blender()
    pytest.importorskip("trimesh")
    from PIL import Image

    root = _project(tmp_path, {"assets": {"thing": {"file": "research/assets/m.glb"}},
                               "camera": {"moves": [{"from": "start", "to": "end", "move": "orbit", "amount": 60}]}})
    _test_model(root / "research" / "assets" / "m.glb")
    p = preview_shot(root, "demo", "start", engine="blender")
    img = Image.open(p.path)
    assert img.size == (960, 540) and len(set(img.convert("L").tobytes())) > 10  # a lit scene, not a flat frame
    assert p.device.startswith("EEVEE on ")
    d = render_shot(root, "demo", "draft", engine="blender", length=0.2)  # 2 frames
    a, b = (Image.open(d.path / f"{n:05d}.png").convert("RGB") for n in (1, 2))
    assert d.frames == 2 and a.size == (854, 480) and a.tobytes() != b.tobytes()  # the camera moved


@pytest.mark.blender
def test_a_model_in_other_units_is_sized_and_lit_like_any_other(tmp_path):
    _blender()
    trimesh = pytest.importorskip("trimesh")
    from PIL import Image
    from trimesh.visual.material import PBRMaterial
    from trimesh.visual.texture import TextureVisuals

    root = _project(tmp_path, {"assets": {"big": {"file": "research/assets/m.glb"}}, "world": {"ground": False}})
    big = trimesh.creation.box(extents=(800, 800, 800))  # a model in millimetres: 0.8 m drawn as 800 units
    big.visual = TextureVisuals(material=PBRMaterial(baseColorFactor=[1.0, 0.0, 0.0, 1.0], roughnessFactor=0.8))
    big.export(root / "research" / "assets" / "m.glb")
    frame = Image.open(preview_shot(root, "demo", engine="blender").path).convert("RGB")
    r, g, b = frame.getpixel((frame.width // 2, frame.height // 2))
    assert r > g + 30 and r > b + 30  # the red box in the middle, lit: not clipped away, not black


def test_the_agent_tools(tmp_path, monkeypatch):
    from manimvox import tools

    root = _project(tmp_path, shots={"engine": "fake"})
    st = tools.shots_status(str(root))
    assert st.engine == "fake" and st.ready and st.shots == ["demo"]
    c = tools.check_shot(str(root), "demo")
    assert c.assets == {"thing": "research/assets/m.glb"} and c.moves == ["orbit open->close 90"]
    assert c.marks == ["open", "close"] and "no source or licence" in c.warnings[0]
    with pytest.raises(tools.ToolError, match="no shot shots/nope.json"):
        tools.check_shot(str(root), "nope")
    p = tools.preview_shot(str(root), "demo", at="open", times=["open=1"])
    assert Path(p.path).is_file() and p.seconds_into_shot == 1 and p.marks["close"] == 3 and not p.cached
    assert "no source or licence" in p.warnings[0]
    r = tools.render_shot(str(root), "demo", length=0.5)
    assert r.frames == 5 and r.drawn == 5 and Path(r.folder, "00005.png").is_file()
    with pytest.raises(tools.ToolError, match="MARK=SECONDS"):
        tools.render_shot(str(root), "demo", times=["open"])
    with pytest.raises(tools.ToolError, match="a shot renders as draft or final"):
        tools.render_shot(str(root), "demo", quality="preview")
    monkeypatch.delenv("MANIMVOX_EXPERIMENTAL", raising=False)
    (tmp_path / "off").mkdir()
    off = _project(tmp_path / "off", experimental=[])
    with pytest.raises(tools.ToolError, match="experimental and off"):
        tools.shots_status(str(off))


def _gltf(root: Path, uris: list[str]) -> None:
    gltf = {"asset": {"version": "2.0"}, "buffers": [{"uri": uris[0], "byteLength": 4}],
            "images": [{"uri": u} for u in uris[1:]] + [{"uri": "data:image/png;base64,AA=="}]}
    (root / "research" / "assets" / "m.gltf").write_text(json.dumps(gltf))


def test_a_gltfs_buffers_and_textures_are_part_of_the_picture(tmp_path):
    root = _project(tmp_path, {"assets": {"thing": {"file": "research/assets/m.gltf"}}})
    assets = root / "research" / "assets"
    (assets / "m.bin").write_bytes(b"1234")
    (assets / "skin tex.png").write_bytes(b"png")
    _gltf(root, ["m.bin", "skin%20tex.png"])
    shot = load_shot(root, "demo")
    assert [p.name for p in shot.parts] == ["m.bin", "skin tex.png"]
    a = render_shot(root, "demo", engine="fake", length=0.2)
    (assets / "skin tex.png").write_bytes(b"another texture")
    b = render_shot(root, "demo", engine="fake", length=0.2)
    assert b.path != a.path and b.drawn == b.frames
    warnings = check_shot(root, "demo")[1]  # only the file the shot names needs a licence record
    assert len(warnings) == 1 and warnings[0].startswith("research/assets/m.gltf has no source or licence")
    for uris, says in ((["gone.bin"], "reads 'gone.bin', which does not exist"),
                       (["../../../x.bin"], "outside the project"),
                       (["https://example.com/m.bin"], "outside the project")):
        _gltf(root, uris)
        with pytest.raises(ShotError, match=says):
            load_shot(root, "demo")


def test_a_failed_render_keeps_the_last_whole_one(tmp_path, monkeypatch):
    root = _project(tmp_path)
    old = render_shot(root, "demo", engine="fake", length=0.3)

    def broken(self, job, root, out, frames, progress=lambda _: None):
        raise ShotsError("the engine fell over")

    monkeypatch.setattr(engines.FakeEngine, "run", broken)
    with pytest.raises(ShotsError):
        render_shot(root, "demo", engine="fake", length=0.5)
    assert len(list(old.path.glob("*.png"))) == 3  # still there, whole
    monkeypatch.undo()
    monkeypatch.setenv("MANIMVOX_EXPERIMENTAL", "shots")
    new = render_shot(root, "demo", engine="fake", length=0.5)
    assert not old.path.exists() and new.path.exists()  # replaced once the new one is whole


def test_only_the_newest_previews_are_kept(tmp_path, monkeypatch):
    root = _project(tmp_path)
    monkeypatch.setattr(render, "KEEP_PREVIEWS", 3)
    stale = root / "build" / "shots" / "demo" / ".preview-cut"
    stale.mkdir(parents=True)
    for t in ("0.1", "0.2", "0.3", "0.4", "0.5"):
        preview_shot(root, "demo", t, engine="fake")
    left = sorted(p.name for p in (root / "build" / "shots" / "demo").glob("preview-*.png"))
    assert len(left) == 3 and not stale.exists()
    first = preview_shot(root, "demo", "0.3", engine="fake").path  # a cached preview used again is kept
    for t in ("0.6", "0.7"):
        preview_shot(root, "demo", t, engine="fake")
    assert first.exists()  # 0.4 and 0.5 went instead


def test_an_unknown_engine_in_series_json_is_named(tmp_path, monkeypatch, capsys):
    from manimvox import tools
    from manimvox.cli import main

    root = _project(tmp_path, shots={"engine": "blendr"})
    monkeypatch.chdir(root)
    assert main(["shots", "status"]) == 1
    assert "series.json shots.engine: unknown render engine 'blendr' (known: blender, bloodshot, fake)" in capsys.readouterr().err
    with pytest.raises(tools.ToolError, match="unknown render engine 'blendr'"):
        tools.shots_status(str(root))


def test_blender_is_looked_up_once_a_call_and_again_when_it_may_have_changed(monkeypatch, tmp_path):
    from manimvox.shots import blender_app

    calls = []
    monkeypatch.setattr(blender_app, "require_blender", lambda: calls.append(1) or (tmp_path / "blender", (5, 3, 1)))
    eng = engines.BlenderEngine()
    assert eng.status().ready and eng.fingerprint().startswith("blender 5.3.1 bridge ") and eng._app()
    assert len(calls) == 1
    monkeypatch.setenv("MANIMVOX_BLENDER", str(tmp_path / "other"))
    eng.status()
    assert len(calls) == 2  # another Blender named
    monkeypatch.setattr(engines.BlenderEngine, "FRESH", 0.0)
    eng.status()
    assert len(calls) == 3  # a minute later: read again, in case it was upgraded
