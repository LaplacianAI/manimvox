"""The bloodshot engine (issue #91): a shot as the scene Bloodshot draws, what it refuses, and building and running its
program. A stand-in program runs the whole pipeline here; the test marked `bloodshot` draws with the real one."""
import json
import math
import plistlib
import runpy
import sys
import threading
import types

import numpy as np
import pytest
from PIL import Image

from manimvox.shots import bloodshot_app as app
from manimvox.shots import engines
from manimvox.shots.bloodshot_app import BloodshotError
from manimvox.shots.bloodshot_scene import missing
from manimvox.shots.render import ShotsError, preview_shot, render_shot
from manimvox.shots.shot import load_shot, timing

HDR = b"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n-Y 1 +X 8\n" + bytes((1, 2, 3, 128)) * 8


def _mesh(extra=None, **attributes):
    return [{"primitives": [{"attributes": {"POSITION": 0, "NORMAL": 1, **attributes}, **(extra or {})}]}]


def _glb(path, nodes=None, lo=(-1, 0, -1), hi=(1, 4, 1), **doc):
    """A .glb of boxes from `lo` to `hi`, one to each node: only its JSON, which is all manimvox reads."""
    nodes = nodes or [{"mesh": 0, "name": "box"}]
    doc = {"asset": {"version": "2.0"}, "nodes": nodes, "scenes": [{"nodes": list(range(len(nodes)))}],
           "meshes": _mesh({"material": 0} if "materials" in doc else None),
           "accessors": [{"bufferView": 0, "min": list(lo), "max": list(hi)}, {"bufferView": 0}],
           "buffers": [{"byteLength": 4}], **doc}
    text = json.dumps(doc).encode()
    text += b" " * (-len(text) % 4)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"glTF" + (2).to_bytes(4, "little") + (20 + len(text)).to_bytes(4, "little")
                     + len(text).to_bytes(4, "little") + b"JSON" + text)


def _project(tmp_path, shot=None, **glb):
    root = tmp_path / "p"
    (root / "shots").mkdir(parents=True, exist_ok=True)
    (root / "series.json").write_text(json.dumps({"title": "T", "experimental": ["shots"]}))
    _glb(root / "research" / "assets" / "m.glb", **glb)
    (root / "research" / "assets" / "sky.hdr").write_bytes(HDR)
    spec = {"assets": {"m": {"file": "research/assets/m.glb"}}, "world": {"hdri": "research/assets/sky.hdr"}}
    (root / "shots" / "demo.json").write_text(json.dumps({**spec, **(shot or {})}))
    return root


def _scene(root, times=(0.0,), quality="preview", length=1.0):
    shot = load_shot(root, "demo")
    job = engines.BloodshotEngine().compile(shot, timing(shot, length=length), engines.QUALITIES[quality],
                                            list(times), root)
    assert str(root) not in json.dumps(job.input)  # its files are relative, so the cache key is the same anywhere
    return job.input


def _v(d):
    return np.array([d["x"], d["y"], d["z"]])


# ---- the scene -------------------------------------------------------------------------------------------------
def test_models_are_scaled_together_and_stand_on_the_ground(tmp_path):
    m = np.array(_scene(_project(tmp_path))["models"][0]["matrix"]).reshape(4, 3)
    k = 2 / (math.sqrt(4 + 16 + 4) / 2)  # its bounding sphere gets radius 2
    assert np.allclose(m[:3], np.eye(3) * k) and np.allclose(m[3], (0, 0, 0))


def test_a_node_moves_turns_and_scales_its_mesh(tmp_path):
    s = math.sqrt(0.5)  # a quarter turn about X lays the box along Z, then its parent lifts it
    nodes = [{"children": [1], "translation": [0, 5, 0]}, {"mesh": 0, "rotation": [s, 0, 0, s], "scale": [2, 2, 2]}]
    root = _project(tmp_path, nodes=nodes, scenes=[{"nodes": [0]}])
    m = np.array(_scene(root)["models"][0]["matrix"]).reshape(4, 3)
    k = 2 / math.sqrt(4 + 4 + 16)  # 4 x 4 x 8 now
    assert np.allclose(m[:3], np.eye(3) * k)
    assert np.allclose(m[3], (0, -3 * k, -4 * k))  # its underside was at 3 and its middle 4 toward the camera
    nodes = [{"mesh": 0, "matrix": [0, 0, 1, 0, 0, 1, 0, 0, -1, 0, 0, 0, 9, 0, 0, 1]}]  # columns: X goes to Z
    m = np.array(_scene(_project(tmp_path, nodes=nodes, hi=(3, 4, 1)))["models"][0]["matrix"]).reshape(4, 3)
    assert np.allclose(m[3] / m[0, 0], (-9, 0, -1))  # its middle was at 9, 1


def test_a_placed_model_is_sized_turned_and_moved(tmp_path):
    a = {"file": "research/assets/m.glb", "at": [3, 0, 0], "turn": 90, "size": 2}
    b = {"file": "research/assets/m.glb"}
    ma, mb = (np.array(m["matrix"]).reshape(4, 3) for m in _scene(_project(tmp_path, {"assets": {"a": a, "b": b}}))["models"])
    k = mb[0, 0]
    assert np.allclose(ma[2], np.array([0.5, 0, 0]) * k)  # half as big; what faced the camera faces right
    assert np.allclose(ma[3] - mb[3], (3 * k, 0, 0))


def test_the_camera_frames_the_models_and_follows_its_moves(tmp_path):
    moves = [{"from": "start", "to": "end", "move": "orbit", "amount": 90}]
    s = _scene(_project(tmp_path, {"camera": {"lens": 50, "elevation": 0, "moves": moves}}), (0.0, 1.0))
    d = 2 / math.sin(math.atan(36 / 100 * 9 / 16)) * 1.1
    middle = np.array([0, 2 * 2 / math.sqrt(6), 0])
    (first,), (last,) = s["frames"]
    assert np.allclose(_v(first["eye"]), middle + (0, 0, d)) and np.allclose(_v(first["target"]), middle)
    assert np.allclose(_v(last["eye"]), middle + (d, 0, 0)) and first["roll"] == pytest.approx(0)
    assert s["fov"] == pytest.approx(math.degrees(2 * math.atan(36 / 100 * 9 / 16)))


def test_a_final_has_motion_blur_and_a_lone_frame_none(tmp_path):
    root = _project(tmp_path, {"camera": {"moves": [{"from": "start", "to": "end", "move": "dolly", "amount": 1}]}})
    s = _scene(root, (0.4, 0.5, 0.6), "final")
    opens, closes = ([_v(f[i]["eye"])[0] for f in s["frames"]] for i in (0, 1))
    assert opens[0] < closes[0] < opens[1] < closes[1] < opens[2] < closes[2]
    assert all(len(f) == 1 for f in _scene(root, (0.4, 0.5), "draft")["frames"])
    assert len(_scene(root, (0.4,), "final")["frames"][0]) == 1


def test_a_shake_turns_the_camera_but_never_takes_it_underground(tmp_path):
    moves = [{"from": "start", "to": "end", "move": "handheld", "shake": "walk", "amount": 2}]
    root = _project(tmp_path, {"camera": {"elevation": -8.4, "moves": moves}})
    eyes = [f[0] for f in _scene(root, [k / 50 for k in range(51)])["frames"]]
    assert max(abs(e["roll"]) for e in eyes) > 0.1
    heights = [e["eye"]["y"] for e in eyes]  # just over the ground, as the moves put it; the shake goes 0.02 lower
    assert min(heights) == pytest.approx(heights[0]) and 0 < heights[0] < 0.02 < max(heights)


def test_only_a_final_has_depth_of_field_and_a_rack_moves_it(tmp_path):
    a = {"file": "research/assets/m.glb"}
    shot = {"assets": {"near": {**a, "at": [0, 0, 5]}, "far": {**a, "at": [0, 0, -5]}},
            "camera": {"elevation": 0, "dof": {"focus": "near", "fstop": 2},
                       "moves": [{"from": "start", "to": "end", "move": "rack_focus", "focus": "far"}]}}
    root = _project(tmp_path, shot)
    s = _scene(root, (0.0, 1.0), "final")
    assert s["aperture"] == pytest.approx(0.05 / 4) and s["frames"][0][0]["focus"] < s["frames"][1][1]["focus"]
    assert _scene(root)["aperture"] == 0


def test_a_light_preset_gives_its_lamps_sky_and_background(tmp_path):
    root = _project(tmp_path, {"world": {"light": "clinical"}})
    s = _scene(root)
    assert s["sky"] == "interior" and s["background"] == [0.82, 0.86, 0.88] and s["sky_strength"] == 0.8
    lamp = s["lamps"][0]
    u, v, middle = _v(lamp["u"]), _v(lamp["v"]), np.array([0, 2 * 2 / math.sqrt(6), 0])
    toward = middle - _v(lamp["at"])
    assert np.allclose(np.cross(u, v) / 64, toward / np.linalg.norm(toward))  # 8 x 8, shining at the models
    # 600 W over all of it, one-sided: a radiance of W / (pi A)
    assert max(_v(lamp["light"])) == pytest.approx(600 / (math.pi * 64), rel=1e-3)
    sun = _scene(_project(tmp_path, {"world": {"light": "sunset"}}))["lamps"][0]
    assert sun["sun"] and sun["at"]["x"] > 0 > sun["at"]["y"] and sun["angle"] == 0.75


def test_the_sky_the_ground_and_the_samples(tmp_path):
    world = {"hdri": "research/assets/sky.hdr", "rotation": 30}
    s = _scene(_project(tmp_path, {"world": world}), quality="final")
    assert s["sky_rotation"] == pytest.approx(math.radians(60)) and s["samples"] == 64  # it starts from +Z, not +X
    assert s["floor"][0] == 0 and s["floor"][1] >= 20  # under the models, and past the frame
    assert _scene(_project(tmp_path, {"world": {**world, "ground": False}}))["floor"] == []


def test_a_lamp_of_no_size_gives_no_light_as_in_blender(tmp_path):
    lamp = {"azimuth": 0, "elevation": 45, "power": 600}
    root = _project(tmp_path, {"world": {"light": "mine"}})
    lamps = [{**lamp, "size": 0}, {**lamp, "size": 1}, {**lamp, "kind": "sun", "size": 0}]
    (root / "shots" / "presets.json").write_text(json.dumps({"lights": {"mine": {"lamps": lamps}}}))
    assert [lamp["sun"] for lamp in _scene(root)["lamps"]] == [False, True]


def test_a_material_preset_replaces_the_models_own(tmp_path):
    a = {"file": "research/assets/m.glb"}
    shot = {"assets": {"a": {**a, "material": "glass"}, "b": {**a, "material": "blood", "color": "#ffffff"}, "c": a}}
    glass, blood, own = (m["material"] for m in _scene(_project(tmp_path, shot))["models"])
    assert glass[0]["glass"] == 1 and glass[0]["ior"] == 1.45 and own == []
    assert blood[0]["coat"] == 0.6 and _v(blood[0]["albedo"]).tolist() == [1, 1, 1]


# ---- what it cannot draw ---------------------------------------------------------------------------------------
def _finish(name, **settings):
    return {"name": name, "pbrMetallicRoughness": {"roughnessFactor": 0.05}, "extensions": {f"KHR_materials_{k}": v for k, v in settings.items()}}


GLASS = {"transmission": {"transmissionFactor": 0.5}}
MAPPED = _mesh({"material": 0}, TEXCOORD_0=1)
FROST = {"pbrMetallicRoughness": {"roughnessFactor": 0.4}}
RED = {"pbrMetallicRoughness": {"baseColorFactor": [1, 0, 0, 1]}}


@pytest.mark.parametrize("glb, fault", [
    ({"materials": [{"name": "pane", "alphaMode": "BLEND"}]}, r"see-through materials \(pane\)"),
    ({"nodes": [{"mesh": 0, "skin": 0}]}, "a skeleton"),
    ({"animations": [{"channels": [], "samplers": []}]}, "export the model without them"),
    ({"nodes": [{"mesh": 0}, {"mesh": 0, "name": "flame", "scale": [1e-5] * 3}]}, r"shrunk to nothing \(flame\)"),
    ({"meshes": [{"name": "crate", "primitives": [{"attributes": {"POSITION": 0}}]}]}, r"no normals \(crate\)"),
    ({"extensionsUsed": ["KHR_lights_punctual"]}, "use a light preset"),
    ({"extensionsUsed": ["KHR_texture_transform", "KHR_materials_ior"]}, r"does not read \(KHR_texture_transform\)"),
    ({"extensionsRequired": ["ACME_shape"]}, r"does not read \(ACME_shape\)"),
    ({"scenes": []}, "it has no scene"),
    ({"meshes": [{"name": "wire", "primitives": [{"attributes": {"POSITION": 0}, "mode": 1}]}]}, r"lines.*\(wire\)"),
    ({"meshes": [{**_mesh()[0], "weights": [0, 0.5]}]}, "shape keys that are on"),
    ({"nodes": [{"mesh": 0, "weights": [1]}]}, "shape keys that are on"),
    ({"nodes": [{"mesh": 0}, {"name": "helper", "scale": [0, 0, 0]}]}, r"shrunk to nothing \(helper\)"),
    ({"materials": [{**_finish("pane", **GLASS), **RED}]}, r"coloured glass \(pane\)"),
    ({"materials": [{**_finish("pane", **GLASS), "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}],
      "meshes": MAPPED}, r"coloured glass \(pane\)"),
    ({"materials": [_finish("pane", **GLASS)], "meshes": _mesh({"material": 0}, COLOR_0=1)},
     r"coloured glass \(pane\)"),
    ({"materials": [_finish("shine", specular={"specularColorFactor": [2, 2, 2]})]}, r"reflections.*\(shine\)"),
    ({"materials": [_finish("gem", ior={"ior": 3.5})]}, r"reflections.*\(gem\)"),
    ({"materials": [{"name": "pixels", "emissiveTexture": {"index": 0}}], "meshes": MAPPED,
      "textures": [{"source": 0, "sampler": 0}], "samplers": [{"magFilter": 9728}]}, r"hard-edged pixels \(pixels\)"),
    ({"textures": [{"extensions": {}}]}, "not PNG or JPEG"),
    ({"meshes": _mesh({"targets": [{"POSITION": 2}]}),
      "accessors": [{"bufferView": 0, "min": [0, 0, 0], "max": [1, 1, 1]}, {"bufferView": 0}, {"count": 3}]},
     r"\): shape keys; apply them, or export the model without them; draw"),
    ({"nodes": [{"mesh": 0, "scale": [1e-3] * 3}], "lo": (-2e4, 0, -2e4), "hi": (2e4, 4e4, 2e4)},
     "units are too small"),
    ({"materials": [{**_finish("ice", **GLASS), **FROST}]}, r"frosted glass \(ice\)"),
    ({"materials": [_finish("ruby", **GLASS, volume={"attenuationDistance": 1, "attenuationColor": [1, 0, 0]})]},
     r"coloured glass \(ruby\)"),
    ({"materials": [{"doubleSided": True, **_finish("jar", **GLASS, volume={"thicknessFactor": 1})}]},
     r"double-sided \(jar\)"),
    ({"materials": [{**_finish("ice", **GLASS), "pbrMetallicRoughness": {"metallicRoughnessTexture": {"index": 0}}}],
      "meshes": MAPPED}, r"finish.*\(ice\)"),
    ({"materials": [_finish("silk", sheen={"sheenColorTexture": {"index": 0}})], "meshes": MAPPED},
     r"finish.*\(silk\)"),
    ({"materials": [{"name": "wall", "occlusionTexture": {"index": 0, "texCoord": 1}}], "meshes": MAPPED},
     r"second UV map \(wall\)"),
    ({"materials": [{"normalTexture": {"index": 0}}], "meshes": _mesh({"material": 0})}, "no UV map"),
    ({"meshes": _mesh(COLOR_0=1)}, "vertex colours with no material"),
    ({"accessors": [{"min": [0, 0, 0], "max": [1, 1, 1]}, {"bufferView": 0}]}, "sparse or compressed"),
    ({"accessors": [{"bufferView": 0, "sparse": {}, "min": [0, 0, 0], "max": [1, 1, 1]}, {"bufferView": 0}]},
     "sparse or compressed"),
    ({"buffers": [{"byteLength": 4, "uri": "m.bin"}]}, "outside the file"),
    ({"images": [{"bufferView": 0, "mimeType": "image/webp"}]}, "not PNG or JPEG"),
    ({"lo": (-4e4, 0, -4e4), "hi": (4e4, 8e4, 4e4)}, "units are too small for its size"),
    ({"nodes": [{"name": "empty"}]}, "no mesh in the model"),
    ({"hi": (-1, 0, -1)}, "the models have no size"),
    ({"accessors": []}, "not a whole glTF model"),
])
def test_a_model_it_cannot_draw_is_refused_by_name(tmp_path, glb, fault):
    root = _project(tmp_path, **glb)
    with pytest.raises(ShotsError, match=f"bloodshot engine cannot draw shot demo: .*{fault}.*--engine blender"):
        preview_shot(root, "demo", engine="bloodshot")


def test_a_model_it_reads_whole_is_drawn(tmp_path):
    clear = {"pbrMetallicRoughness": {"baseColorFactor": [1, 1, 1, 0.2], "roughnessFactor": 0}, "normalTexture": {"index": 0}}
    coat = {"clearcoatFactor": 1, "clearcoatNormalTexture": {"index": 0}}
    root = _project(tmp_path, materials=[{**_finish("pane", **GLASS, clearcoat=coat, ior={"ior": 1.4}), **clear},
                                         {**RED, "occlusionTexture": {"index": 0}},
                                         {"alphaMode": "BLEND"}],  # which nothing wears
                    meshes=[{**_mesh({"material": 0}, TEXCOORD_0=1)[0], "weights": [0]},
                            *_mesh({"material": 1}, TEXCOORD_0=1, COLOR_0=1)],
                    textures=[{"source": 0, "sampler": 0}], samplers=[{"magFilter": 9729}], images=[{"bufferView": 0, "mimeType": "image/png"}],
                    extensionsUsed=["KHR_materials_transmission", "KHR_materials_clearcoat", "KHR_materials_ior",
                                    "KHR_materials_variants", "ACME_notes"])
    assert missing(load_shot(root, "demo")) == []


def test_a_preset_it_would_draw_in_the_wrong_colour_is_refused(tmp_path):
    a = {"file": "research/assets/m.glb"}
    shot = {"assets": {"a": {**a, "material": "glass"}, "b": {**a, "material": "glass", "color": "#e03030"},
                       "c": {**a, "material": "plastic", "color": "#e03030"}}}
    fault, = missing(load_shot(_project(tmp_path, shot, materials=[{**_finish("pane", **GLASS), **RED}]), "demo"))
    assert fault.startswith("asset b") and "coloured glass" in fault  # a preset replaces the model's own red glass
    (tmp_path / "3" / "p" / "shots").mkdir(parents=True)
    frost = {"materials": {"frost": {"like": "glass", "roughness": 0.5}, "clear": {"like": "glass", "roughness": 0.1}}}
    (tmp_path / "3" / "p" / "shots" / "presets.json").write_text(json.dumps(frost))
    shot = {"assets": {"a": {**a, "material": "frost"}, "b": {**a, "material": "clear"}}}
    fault, = missing(load_shot(_project(tmp_path / "3", shot), "demo"))
    assert fault.startswith("asset a") and "frosted glass" in fault
    shot = {"assets": {"a": {**a, "material": "plastic"}, "b": a}}
    painted = _project(tmp_path / "2", shot, materials=[{}], meshes=_mesh({"material": 0}, COLOR_0=1))
    fault, = missing(load_shot(painted, "demo"))
    assert fault.startswith("asset a") and "vertex colours" in fault


def test_effects_motion_and_xray_are_refused(tmp_path):
    a = {"file": "research/assets/m.glb"}
    shot = {"assets": {"a": {**a, "material": "xray"}, "b": a}, "marks": ["go"],
            "effects": [{"asset": "b", "emit": "smoke", "from": "start", "to": "go"}],
            "motion": [{"asset": "b", "from": "start", "to": "go", "turn": 90}]}
    faults = missing(load_shot(_project(tmp_path, shot), "demo"))
    assert len(faults) == 3 and "only moves the camera" in faults[0] and "xray" in faults[2]
    assert missing(load_shot(_project(tmp_path / "ok"), "demo")) == []


# ---- the program -----------------------------------------------------------------------------------------------
posix = pytest.mark.skipif(sys.platform == "win32", reason="the stand-ins are scripts")

PROGRAM = """#!{python}
import json, os, sys
from pathlib import Path
from PIL import Image
args = dict(zip(sys.argv[1::2], sys.argv[2::2]))
scene = json.load(open(os.environ["MANIMVOX_SCENE"]))
assert Path(scene["sky"]).is_file() and Path(scene["models"][0]["file"]).is_file()
assert os.environ["BLOODSHOT_DENOISE"] == "oidn" and "BLOODSHOT_SPP" not in os.environ
size = tuple(int(v) for v in args["--size"].split("x"))
assert not any(v % 2 for v in size)
out = Path(args["--stills"]); out.mkdir(parents=True, exist_ok=True)
trap = Path({trap!r})
for f in args["--at"].split(","):
    n = int(f[1:])
    if trap.is_file() and str(n) in trap.read_text().split():
        left = trap.read_text().split(); left.remove(str(n)); trap.write_text(" ".join(left))
        print("bloodshot error [ErrorKind.Host]: frame %d: {fault}" % n, flush=True); sys.exit(1)
    Image.new("RGB", size, (n, 0, 0)).save(out / f"f{{n}}.png")
    print(f"stills: wrote {{out}}/f{{n}}.png at 00:00.000", flush=True)
"""


@pytest.fixture
def bloodshot(tmp_path, monkeypatch):
    """A stand-in for Bloodshot's source folder: its build command makes a program that draws flat frames."""
    root = tmp_path / "bloodshot"
    for d in ("src/core", "scripts", "pkg", ".toolchain/blood-0.0.23-x/bin"):
        (root / d).mkdir(parents=True)
    (root / "src/core/a.blood").write_text("a")
    (root / ".toolchain/blood-0.0.23-x/bin/blood").write_text("")
    trap = tmp_path / "trap"
    fault = "GPU canvas post-pass failed: Impacting Interactivity"
    (tmp_path / "program").write_text(PROGRAM.format(python=sys.executable, trap=str(trap), fault=fault))
    (tmp_path / "program").chmod(0o755)
    (root / "scripts/bloodshot").write_text(
        'test "$1 $2" = "build manimvox_shot" || exit 2\ntest -f src/examples/flagship/manimvox_shot.blood || exit 3\n'
        f'echo x >> builds\nmkdir -p target && cp "{tmp_path}/program" target/manimvox_shot\n')
    lib = tmp_path / "libOpenImageDenoise.dylib"
    lib.write_text("")
    monkeypatch.setenv("BLOODSHOT_OIDN_LIB", str(lib))
    monkeypatch.setenv("BLOODSHOT_SPP", "1")
    monkeypatch.setenv("MANIMVOX_BLOODSHOT", str(root))
    monkeypatch.setattr(app, "SOURCE", app.source_digest(root))
    monkeypatch.setattr(app.sys, "platform", "darwin")
    monkeypatch.setattr(app.platform, "machine", lambda: "arm64")
    return root


@posix
def test_it_builds_its_program_once_and_draws_every_frame(tmp_path, bloodshot):
    root, notes = _project(tmp_path), []
    r = render_shot(root, "demo", "draft", engine="bloodshot", length=7, size=(33, 20), note=notes.append)
    assert r.drawn == 70 and r.device == "Bloodshot on Metal"  # more than one batch
    last = Image.open(r.path / "00070.png")
    assert last.size == (33, 20) and last.getpixel((0, 0))[0] == 69  # an odd size is cut from an even one
    assert any("building" in n for n in notes) and not (r.path / ".job").exists()
    p = preview_shot(root, "demo", engine="bloodshot")
    assert Image.open(p.path).size == (960, 540) and (bloodshot / "builds").read_text() == "x\n"
    assert preview_shot(root, "demo", engine="bloodshot").drawn == 0
    assert engines.get_engine("bloodshot").status().ready


@posix
def test_a_frame_macos_stopped_is_drawn_again_and_one_that_fails_twice_is_reported(tmp_path, bloodshot):
    root = _project(tmp_path)
    (tmp_path / "trap").write_text("3 5")
    assert render_shot(root, "demo", "draft", engine="bloodshot", length=1, size=(32, 18)).drawn == 10
    (tmp_path / "trap").write_text("4 4 4")
    with pytest.raises(BloodshotError, match="failed at frame 5: bloodshot error .*Impacting Interactivity"):
        render_shot(root, "demo", "draft", engine="bloodshot", length=0.9, size=(32, 18))
    (tmp_path / "trap").unlink()
    r = render_shot(root, "demo", "draft", engine="bloodshot", length=0.9, size=(32, 18))
    assert r.drawn == 5  # the four before it were kept


@posix
def test_a_fault_that_is_not_the_gpus_is_told_at_once_and_leaves_nothing_behind(tmp_path, bloodshot):
    program = tmp_path / "program"
    program.write_text(program.read_text().replace("GPU canvas post-pass failed", "cannot read the scene"))
    (tmp_path / "trap").write_text("4")  # drawn if tried again
    root = _project(tmp_path)
    with pytest.raises(BloodshotError, match="failed at frame 5: .*cannot read the scene"):
        render_shot(root, "demo", "draft", engine="bloodshot", length=1, size=(32, 18))
    assert not list((root / "build").rglob(".job*"))


@posix
def test_two_renders_at_once_build_the_program_once(bloodshot):
    script = bloodshot / "scripts/bloodshot"
    script.write_text("sleep 0.3\n" + script.read_text())
    made = []
    both = [threading.Thread(target=lambda: made.append(app.build(bloodshot))) for _ in range(2)]
    for t in both:
        t.start()
    for t in both:
        t.join()
    assert made == [app.built(bloodshot)] * 2 and (bloodshot / "builds").read_text() == "x\n"


@posix
def test_a_sky_that_cannot_be_had_is_told_before_the_build(tmp_path, bloodshot, monkeypatch):
    monkeypatch.setattr(app, "_blender", lambda: tmp_path / "none.app")
    with pytest.raises(BloodshotError, match="the sky 'studio' comes with Blender"):
        preview_shot(_project(tmp_path, {"world": {}}), "demo", engine="bloodshot")
    assert not (bloodshot / "builds").exists()


@posix
def test_a_full_disk_is_not_told_as_a_program_that_did_not_start(tmp_path, bloodshot, monkeypatch):
    def full(*_):
        raise OSError("the disk is full")
    monkeypatch.setattr(app, "_keep", full)
    with pytest.raises(OSError, match="^the disk is full"):
        preview_shot(_project(tmp_path), "demo", engine="bloodshot")


@posix
def test_a_build_that_fails_says_why(tmp_path, bloodshot):
    (bloodshot / "scripts/bloodshot").write_text("echo 'error: 1 definition(s) refused'; exit 1\n")
    with pytest.raises(BloodshotError, match="could not build .*manimvox_shot.blood: error: 1 definition"):
        preview_shot(_project(tmp_path), "demo", engine="bloodshot")


def test_only_its_own_version_set_up_on_a_mac_will_do(tmp_path, bloodshot, monkeypatch):
    assert app.require_bloodshot() == bloodshot.resolve()
    own = bloodshot / "src/examples/mine.blood"  # a user's own film is not Bloodshot's source
    own.parent.mkdir()
    own.write_text("mine")
    assert app.require_bloodshot() == bloodshot.resolve()
    (bloodshot / "src/core/a.blood").write_text("newer")
    with pytest.raises(BloodshotError, match="not the source of Bloodshot 0.1.1"):
        app.require_bloodshot()
    (bloodshot / "src/core/a.blood").write_text("a")
    (bloodshot / "pkg").rmdir()
    with pytest.raises(BloodshotError, match="run ./scripts/bloodshot setup in"):
        app.require_bloodshot()
    monkeypatch.setenv("MANIMVOX_BLOODSHOT", str(tmp_path))
    with pytest.raises(BloodshotError, match="is not Bloodshot's source folder"):
        app.require_bloodshot()
    monkeypatch.delenv("MANIMVOX_BLOODSHOT")
    st = engines.get_engine("bloodshot").status()
    assert not st.ready and "set MANIMVOX_BLOODSHOT" in st.detail
    monkeypatch.setattr(app.platform, "machine", lambda: "x86_64")
    with pytest.raises(BloodshotError, match="only on Macs with Apple silicon"):
        app.require_bloodshot()


def test_the_denoiser_and_the_studio_skies_come_with_blender(tmp_path, monkeypatch):
    blender = tmp_path / "Blender.app"
    exe, lib = blender / "Contents/MacOS/Blender", blender / "Contents/Resources/lib/libOpenImageDenoise.dylib"
    sky = blender / "Contents/Resources/5.3/datafiles/studiolights/world/city.exr"
    for p in (exe, lib, sky):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("")
    monkeypatch.setenv("MANIMVOX_BLENDER", str(exe))
    monkeypatch.delenv("BLOODSHOT_OIDN_LIB", raising=False)
    monkeypatch.setattr(app, "HOMEBREW", tmp_path / "none")
    assert app.denoiser().samefile(lib) and app.studio_sky("city").samefile(sky)
    monkeypatch.setenv("BLOODSHOT_OIDN_LIB", "own.dylib")
    (tmp_path / "own.dylib").write_text("")
    monkeypatch.chdir(tmp_path)
    assert app.denoiser() == (tmp_path / "own.dylib").resolve()  # the program runs in another folder
    monkeypatch.delenv("BLOODSHOT_OIDN_LIB")
    lib.unlink()
    with pytest.raises(BloodshotError, match="install Blender, or set BLOODSHOT_OIDN_LIB"):
        app.denoiser()
    with pytest.raises(BloodshotError, match="the sky 'night' comes with Blender"):
        app.studio_sky("night")


def test_the_cache_key_has_the_program_the_sky_converter_and_blenders_version(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "_blender", lambda: tmp_path)  # none there yet
    seen = [engines.BloodshotEngine().fingerprint()]
    for name in ("PROGRAM", "SKY"):
        (tmp_path / name).write_text("changed")
        monkeypatch.setattr(app, name, tmp_path / name)
        seen.append(engines.BloodshotEngine().fingerprint())
    (tmp_path / "Contents").mkdir()
    for version in ("5.3.1", "5.4.0"):
        (tmp_path / "Contents" / "Info.plist").write_bytes(plistlib.dumps({"CFBundleShortVersionString": version}))
        seen.append(engines.BloodshotEngine().fingerprint())
    assert len(set(seen)) == 5


def test_an_exr_sky_becomes_a_mirrored_radiance_file(tmp_path, monkeypatch):
    """sky.py with a stand-in for bpy: what it writes, read back."""
    wide, high = 130, 2  # a row longer than one run
    sky = np.random.default_rng(1).uniform(0, 1, (high, wide, 3)) * np.geomspace(1e-3, 1e3, wide)[:, None]
    sky[0, 0], sky[1, 1] = 0, (np.inf, 1, 1)
    from_below = np.dstack([sky[::-1], np.ones((high, wide))]).astype(np.float32)

    class Pixels:
        def foreach_get(self, out):
            out[:] = from_below.ravel()

    img = types.SimpleNamespace(size=(wide, high), pixels=Pixels())
    images = types.SimpleNamespace(load=lambda _path: img)
    monkeypatch.setitem(sys.modules, "bpy", types.SimpleNamespace(data=types.SimpleNamespace(images=images)))
    out, job = tmp_path / "out.hdr", tmp_path / "job.json"
    job.write_text(json.dumps({"sky": "in.exr", "to": str(out)}))
    monkeypatch.setattr(sys, "argv", ["blender", "--", str(job)])
    runpy.run_path(str(app.SKY))

    head, _, data = out.read_bytes().partition(b"-Y 2 +X 130\n")
    assert head == b"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n"
    rows, at = [], 0
    for _ in range(high):
        assert data[at:at + 4] == bytes((2, 2, 0, wide))
        at, row = at + 4, b""
        while len(row) < 4 * wide:
            row, at = row + data[at + 1:at + 1 + data[at]], at + 1 + data[at]
        rows.append(np.frombuffer(row, np.uint8).reshape(4, wide).T.astype(float))
    assert at == len(data)
    got = np.stack(rows)
    got = got[..., :3] * 2.0 ** (got[..., 3:] - 136)
    want = np.minimum(sky, 65504)[:, ::-1]
    assert np.all(np.abs(got - want) <= want.max(axis=-1, keepdims=True) / 128)


def test_an_hdr_sky_is_mirrored_by_its_size_line_alone(tmp_path):
    turned = app.mirrored_hdr(HDR)
    assert turned == HDR.replace(b"+X", b"-X") and app.mirrored_hdr(turned) == HDR
    with pytest.raises(ValueError, match="not a Radiance"):
        app.mirrored_hdr(b"no picture")
    root = _project(tmp_path)
    kept = app.sky_file("research/assets/sky.hdr", root)
    assert kept.read_bytes() == turned and kept.is_relative_to(root / "build")


# ---- the real one ----------------------------------------------------------------------------------------------
@pytest.mark.bloodshot
@pytest.mark.blender
def test_bloodshot_draws_a_shot_as_cycles_does(tmp_path):
    """Lamps, a studio sky, the ground, a placed, a recoloured and a glowing model, an orbit with a shake: the two
    finals differ by little, and by far less than either does from the same shot seen a little further round."""
    st = engines.get_engine("bloodshot").status()
    if not st.ready:
        pytest.skip(st.detail)
    trimesh = pytest.importorskip("trimesh")
    a = {"file": "research/assets/m.glb"}
    moves = [{"from": "start", "to": "end", "move": "orbit", "amount": 60},
             {"from": "start", "to": "end", "move": "handheld", "shake": "walk", "amount": 1}]
    root = _project(tmp_path, {"assets": {"a": {**a, "material": "plastic", "color": "#c0392b"},
                                          "b": {**a, "at": [2, 0, 0.5], "turn": 30, "size": 1.5, "material": "bone"},
                                          "c": {**a, "at": [-2, 0, 0.5], "size": 1.5, "material": "glow"}},
                               "world": {"light": "studio"}, "camera": {"moves": moves}})
    glow = {"like": "plastic", "color": "#2e86c1", "emission_strength": 0.1}  # weak: its own colour and shading stay
    (root / "shots" / "presets.json").write_text(json.dumps({"materials": {"glow": glow}}))
    box = trimesh.creation.box(extents=(1, 2, 0.6))
    box.unmerge_vertices()  # a face's own normal at every corner
    box.export(root / "research" / "assets" / "m.glb", include_normals=True)
    draw = lambda engine: render_shot(root, "demo", "final", engine=engine, length=0.2, size=(320, 180)).path
    ours, cycles = (np.stack([np.asarray(Image.open(p / f"{n:05d}.png").convert("RGB"), dtype=float)
                              for n in (2, 5)]) for p in (draw("bloodshot"), draw("blender")))
    gap = lambda x, y: math.sqrt(((x - y) ** 2).mean())
    assert max(gap(ours[0], cycles[0]), gap(ours[1], cycles[1])) < 8
    assert gap(ours[0], ours[1]) > 2 * max(gap(ours[0], cycles[0]), gap(ours[1], cycles[1]))


