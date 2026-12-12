"""GPU phase 4: previewing a GPU block in a project, and list_blocks for GPU blocks (issue #77, section 9.1)."""
import json
import shutil

import numpy as np
import pytest
from PIL import Image

from manimvox import tools
from manimvox.blocks import add_block, blocks_path
from manimvox.cli import main
from manimvox.gpu import probe
from manimvox.gpu.backend import BackendUnavailable, FrameRejected
from manimvox.scaffold import new_project


class _Fake:
    """Draws every pixel in one colour and remembers each layer it was asked for."""

    name, adapter = "fake", "Fake GPU (test)"

    def __init__(self, fail=None):
        self.layers, self.closed, self.fail = [], False, fail

    def render(self, layers, theme, size, time=0.0, dt=1 / 30, manim=None):
        if self.fail:
            raise self.fail
        self.layers.append((layers[0], time))
        w, h = size
        return bytes((0, 200, 0, 255)) * (w * h)

    def close(self):
        self.closed = True


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("MANIMVOX_EXPERIMENTAL", "gpu")
    return new_project(tmp_path / "video", series="S", voice="fake:tone")


@pytest.fixture
def fake(monkeypatch):
    be = _Fake()
    found = probe.Renderer("fake:test", "fake", "Fake", "Fake GPU", "discrete", True, True, "", 1.0, True)
    monkeypatch.setattr(probe, "select", lambda spec="auto": (found, be))
    return be


def test_preview_draws_the_projects_own_copy_with_the_values(project, fake):
    dest = add_block(project, "nebula-bg")
    r = tools.preview_gpu_block(str(project), "nebula-bg", time=2.5, values=["hue=violet", "intensity=0.7"])
    assert r.path.startswith(str(project / "build" / "gpu_preview" / "nebula-bg@2.5s-")) and r.path.endswith(".png")
    assert r.source == "blocks/nebula-bg" and r.layer == "under" and r.renderer == "fake:test"
    layer, t = fake.layers[0]
    assert t == 2.5 and layer.values["hue"] == "violet" and layer.values["intensity"] == 0.7
    assert layer.shader == (dest / "block.wgsl").read_text() and fake.closed
    px = np.asarray(Image.open(r.path))
    assert px.shape == (720, 1280, 3) and (px[360, 640] == (0, 200, 0)).all()


def test_preview_uses_the_bundled_block_without_a_copy(project, fake):
    r = tools.preview_gpu_block(str(project), "nebula-bg")
    assert r.source == "bundled" and r.path.endswith("nebula-bg@4s.png")


@pytest.mark.parametrize(("block", "values", "match"), [
    ("venn", None, "a Manim block, not a GPU block"),
    ("nebula-bg", ["nope=1"], "no uniform 'nope'"),
    ("nebula-bg", ["hue=accent2"], "unknown theme role"),
    ("nebula-bg", ["hue"], "NAME=VALUE"),
    ("nebula-bg", ["seed=3"], "not a uniform value"),
    ("no-such-block", None, "no-such-block"),
])
def test_preview_refuses_what_a_render_would_before_opening_a_renderer(project, monkeypatch, block, values, match):
    monkeypatch.setattr(probe, "select", lambda spec="auto": pytest.fail("a renderer was opened"))
    with pytest.raises(tools.ToolError, match=match):
        tools.preview_gpu_block(str(project), block, values=values)


def test_preview_needs_the_gpu_feature(project, monkeypatch, fake):
    monkeypatch.delenv("MANIMVOX_EXPERIMENTAL")
    with pytest.raises(tools.ToolError, match="experimental and off"):
        tools.preview_gpu_block(str(project), "nebula-bg")


@pytest.mark.parametrize("err", [BackendUnavailable("no renderer works here"),
                                 FrameRejected("wgpu rejected the shader: line 70")])
def test_preview_turns_a_renderer_failure_into_one_error_and_closes_it(project, monkeypatch, err):
    be = _Fake(fail=err)
    found = probe.Renderer("fake:test", "fake", "Fake", "Fake GPU", "discrete", True, True, "", 1.0, True)
    monkeypatch.setattr(probe, "select", lambda spec="auto": (found, be))
    with pytest.raises(tools.ToolError, match=str(err).split(":")[0]):
        tools.preview_gpu_block(str(project), "nebula-bg")
    assert be.closed and not (project / "build" / "gpu_preview").exists()


def test_preview_applies_the_projects_effects(project, fake):
    conf = json.loads((project / "series.json").read_text())
    conf["post"] = {"gpu": {"enabled": True, "vignette": 0.5}}
    (project / "series.json").write_text(json.dumps(conf))
    tools.preview_gpu_block(str(project), "nebula-bg")
    assert [lay.layer for lay, _t in fake.layers] == ["under", "post"]  # the layer, then the effects pass


def test_the_cli_preview_parses_set_and_writes_out(project, fake, monkeypatch, capsys):
    monkeypatch.chdir(project)
    out = project / "look.png"
    assert main(["gpu", "preview", "nebula-bg", "--set", "hue=teal", "--set", "drift=0.2", "--time", "1",
                 "--out", str(out)]) == 0
    layer, t = fake.layers[0]
    assert layer.values["hue"] == "teal" and layer.values["drift"] == 0.2 and t == 1.0 and out.is_file()
    assert "under layer from" in capsys.readouterr().out
    assert main(["gpu", "preview", "nebula-bg", "--set", "hue"]) == 1
    assert "NAME=VALUE" in capsys.readouterr().err


def test_preview_on_a_real_renderer(project):
    try:
        r = tools.preview_gpu_block(str(project), "nebula-bg", values=["intensity=1"])
    except tools.ToolError as e:
        if "no renderer" in str(e).lower() or "unavailable" in str(e).lower() or "not installed" in str(e).lower():
            pytest.skip(f"no GPU renderer here: {e}")
        raise
    px = np.asarray(Image.open(r.path)).astype(int)
    assert px.std() > 3  # clouds, not a flat ground


def test_list_blocks_filters_by_kind_and_gives_a_gpu_blocks_uniforms(monkeypatch):
    monkeypatch.setenv("MANIMVOX_EXPERIMENTAL", "gpu")
    gpu = tools.list_blocks(kind="gpu").blocks
    assert [b.name for b in gpu] == ["nebula-bg"]
    neb = gpu[0]
    assert neb.layer == "under" and {u["name"] for u in neb.uniforms} == {"intensity", "hue", "drift"}
    assert "show" in neb.events
    manim = tools.list_blocks(kind="manim").blocks
    assert manim and all(b.kind == "manim" and b.layer == "" and b.uniforms == [] for b in manim)
    with pytest.raises(tools.ToolError, match="kind must be"):
        tools.list_blocks(kind="shader")


def test_a_gpu_block_copied_with_a_new_layer_previews_as_that_layer(project, fake):
    dest = project / "blocks" / "glow"
    shutil.copytree(blocks_path() / "nebula-bg", dest)
    data = json.loads((dest / "block.json").read_text())
    (dest / "block.json").write_text(json.dumps({**data, "name": "glow", "layer": "over"}))
    r = tools.preview_gpu_block(str(project), "glow")
    assert r.layer == "over" and r.source == "blocks/glow"


def test_values_parse_numbers_vectors_and_roles():
    from manimvox.gpu.preview import parse_values

    assert parse_values(["a=2", "b=0.5", "c=0.5,0.25", "d=1,2,3", "hue=accent", "e= teal ", "f=-1e-3"]) == {
        "a": 2, "b": 0.5, "c": [0.5, 0.25], "d": [1, 2, 3], "hue": "accent", "e": "teal", "f": -0.001}
    assert parse_values(["a=1_0", "b=nan"]) == {"a": "1_0", "b": "nan"}  # not numbers: refused later as values
    with pytest.raises(ValueError, match="'' in '0.5,0.5,' is not a number"):
        parse_values(["c=0.5,0.5,"])


def test_preview_sets_a_vector_uniform(project, fake):
    dest = project / "blocks" / "spot"
    shutil.copytree(blocks_path() / "nebula-bg", dest)
    data = json.loads((dest / "block.json").read_text())
    data["name"], data["uniforms"] = "spot", [*data["uniforms"], {"name": "center", "type": "vec2", "default": [0, 0]}]
    (dest / "block.json").write_text(json.dumps(data))
    tools.preview_gpu_block(str(project), "spot", values=["center=0.5,0.25"])
    assert fake.layers[0][0].values["center"] == [0.5, 0.25]


def test_preview_file_names_keep_every_digit_of_the_time(project, fake):
    a = tools.preview_gpu_block(str(project), "nebula-bg", time=2.0).path
    b = tools.preview_gpu_block(str(project), "nebula-bg", time=2.0000001).path
    assert a.endswith("nebula-bg@2s.png") and a != b


def test_preview_sees_a_final_renders_dt(project, monkeypatch, fake):
    from manimvox.gpu.compose import Drawing

    seen = []
    real = Drawing.frame
    monkeypatch.setattr(Drawing, "frame", lambda self, t, dt, rgba=None: seen.append(dt) or real(self, t, dt, rgba))
    tools.preview_gpu_block(str(project), "nebula-bg")
    assert seen == [1 / 30]


def test_list_blocks_of_kind_gpu_says_the_feature_is_off(monkeypatch):
    monkeypatch.delenv("MANIMVOX_EXPERIMENTAL", raising=False)
    with pytest.raises(tools.ToolError, match="experimental and off"):
        tools.list_blocks(kind="gpu")
    assert tools.list_blocks(kind="manim").blocks


def test_preview_of_time_minus_zero_is_time_zero(project, fake):
    assert tools.preview_gpu_block(str(project), "nebula-bg", time=-0.0).path.endswith("nebula-bg@0s.png")


def test_preview_says_when_post_gpu_is_off(project, fake):
    assert "post.gpu is off" in tools.preview_gpu_block(str(project), "nebula-bg").note
    conf = json.loads((project / "series.json").read_text())
    conf["post"] = {"gpu": {"enabled": True}}
    (project / "series.json").write_text(json.dumps(conf))
    assert tools.preview_gpu_block(str(project), "nebula-bg").note == ""


def test_a_project_whose_blocks_folder_is_the_registry_sees_its_own_copy(project, fake, monkeypatch):
    add_block(project, "nebula-bg")
    monkeypatch.setattr("manimvox.blocks.blocks_path", lambda: project / "blocks")
    assert tools.preview_gpu_block(str(project), "nebula-bg").source == "blocks/nebula-bg"


def test_list_blocks_lists_the_rest_when_one_gpu_block_is_broken(tmp_path, monkeypatch):
    monkeypatch.setenv("MANIMVOX_EXPERIMENTAL", "gpu")
    reg = tmp_path / "reg"
    shutil.copytree(blocks_path() / "nebula-bg", reg / "nebula-bg")
    shutil.copytree(blocks_path() / "nebula-bg", reg / "broken")
    data = json.loads((reg / "broken" / "block.json").read_text())
    (reg / "broken" / "block.json").write_text(json.dumps({**data, "name": "broken"}))
    from manimvox.blocks import all_blocks_multi

    listed = {b.name for b in all_blocks_multi([reg])}
    assert listed == {"nebula-bg", "broken"}
    from manimvox import blocks as blocks_mod

    real = blocks_mod.all_blocks_multi

    def then_break(roots):  # listed while valid, then broken before list_blocks reads it again
        found = real(roots)
        (reg / "broken" / "block.json").write_text("{not json")
        return found

    monkeypatch.setattr(blocks_mod, "all_blocks_multi", then_break)
    got = {b.name: b for b in tools.list_blocks(root=str(reg)).blocks}
    assert "block.json could not be read" in got["broken"].error and got["broken"].layer == ""
    assert got["nebula-bg"].uniforms and got["nebula-bg"].error == ""


def test_previews_with_other_values_or_seed_get_their_own_file(project, fake):
    a = tools.preview_gpu_block(str(project), "nebula-bg", time=2).path
    b = tools.preview_gpu_block(str(project), "nebula-bg", time=2, values=["hue=warn"]).path
    c = tools.preview_gpu_block(str(project), "nebula-bg", time=2, values=["hue=teal"]).path
    d = tools.preview_gpu_block(str(project), "nebula-bg", time=2, seed=7).path
    assert a.endswith("nebula-bg@2s.png") and len({a, b, c, d}) == 4
    assert b == tools.preview_gpu_block(str(project), "nebula-bg", time=2, values=["hue=warn"]).path  # stable


def test_a_bad_out_type_is_refused_before_a_renderer_opens(project, monkeypatch, capsys):
    monkeypatch.setattr(probe, "select", lambda spec="auto": pytest.fail("a renderer was opened"))
    monkeypatch.chdir(project)
    assert main(["gpu", "preview", "nebula-bg", "--out", "look"]) == 1
    assert "such as .png" in capsys.readouterr().err and not (project / "look").exists()


def test_effects_are_drawn_only_when_post_gpu_is_on(project, fake):
    conf = json.loads((project / "series.json").read_text())
    conf["post"] = {"gpu": {"enabled": False, "vignette": 0.5}}
    (project / "series.json").write_text(json.dumps(conf))
    r = tools.preview_gpu_block(str(project), "nebula-bg")
    assert [lay.layer for lay, _t in fake.layers] == ["under"] and "leaves its effects out" in r.note
