import dataclasses
import json
import shutil
from pathlib import Path

import pytest

from manimvox import tools
from manimvox.blocks import blocks_path
from manimvox.tools import ToolError
from tests.media import make_mp4
from tests.test_audio import write_srt

FIXTURE = Path(__file__).parent / "fixtures" / "hello"


@pytest.fixture
def project(tmp_path):
    d = tmp_path / "hello"
    shutil.copytree(FIXTURE, d)
    return d


def test_new_project_returns_the_folder(tmp_path):
    r = tools.new_project(str(tmp_path / "v"), "Hash Maps, Explained")
    assert r.ok and Path(r.project) == (tmp_path / "v").resolve()
    assert (tmp_path / "v" / "series.json").is_file() and "FACTS.md" in r.next


def test_new_project_refuses_an_existing_project(project):
    with pytest.raises(ToolError, match="already holds a project"):
        tools.new_project(str(project), "Again")


def test_tools_read_the_project_argument_not_the_working_folder(project, tmp_path, monkeypatch):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)  # no series.json here or above
    r = tools.check(str(project / "episodes"), "theme")  # a folder inside the project
    assert r.ok and r.check == "theme" and r.summary == "theme check: ok"
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))  # Windows expanduser
    assert tools.check("~/hello", "theme").ok


def test_check_theme_reports_failures_as_a_result(project):
    data = json.loads((project / "series.json").read_text(encoding="utf-8"))
    data["theme"]["muted"] = "#22262A"
    (project / "series.json").write_text(json.dumps(data), encoding="utf-8")
    r = tools.check(str(project), "theme")
    assert not r.ok and any("muted" in f for f in r.findings) and r.summary.endswith("failure(s)")


def test_check_rejects_an_unknown_check(project):
    with pytest.raises(ToolError, match="theme, layout, audio or edit"):
        tools.check(str(project), "colour")


def test_check_layout_needs_an_episode(project):
    with pytest.raises(ToolError, match="needs an episode"):
        tools.check(str(project), "layout")


def test_check_layout_before_a_draft_says_to_draft(project):
    with pytest.raises(ToolError, match="manimvox draft"):
        tools.check(str(project), "layout", "ep01")


def test_check_audio_reports_a_missing_render(project):
    r = tools.check(str(project), "audio", "ep01")
    assert not r.ok and r.check == "audio" and r.summary.startswith("audio check: FAILED")


def test_check_audio_prints_the_pace(project):
    (project / "out").mkdir()
    make_mp4(project / "out" / "ep01_hello.mp4", 4.0)
    write_srt(project / "out" / "ep01_hello.srt",
              [(0.2, 1.8, "one two three four"), (2.2, 3.8, "five six seven eight")])
    r = tools.check(str(project), "audio", "ep01")
    assert r.ok
    assert "pace: 150 words a minute" in r.notes
    assert not any(n.startswith("warning") for n in r.notes)


def test_check_audio_warns_when_the_pace_is_too_fast(project):
    (project / "out").mkdir()
    make_mp4(project / "out" / "ep01_hello.mp4", 4.0)
    write_srt(project / "out" / "ep01_hello.srt",
              [(0.2, 1.8, "one two three four five six"), (2.2, 3.8, "seven eight nine ten eleven twelve")])
    r = tools.check(str(project), "audio", "ep01")
    assert r.ok  # a warning, not a failure
    assert "pace: 225 words a minute" in r.notes
    assert any("lower speed in series.json to 0.73" in n for n in r.notes)


def test_check_audio_keeps_the_suggestion_inside_the_voices_speeds(project):
    conf = json.loads((project / "series.json").read_text(encoding="utf-8"))
    conf["voice"] = "gnani:Kaveri"  # accepts 0.85 to 1.15
    (project / "series.json").write_text(json.dumps(conf), encoding="utf-8")
    (project / "out").mkdir()
    make_mp4(project / "out" / "ep01_hello.mp4", 5.0)
    write_srt(project / "out" / "ep01_hello.srt",  # 12 words in 3.6 seconds: 200 a minute, 165 would need 0.82
              [(0.2, 2.0, "one two three four five six"), (2.2, 4.0, "seven eight nine ten eleven twelve")])
    r = tools.check(str(project), "audio", "ep01")
    assert r.ok and "pace: 200 words a minute" in r.notes
    assert any("lower speed in series.json to 0.85, the slowest gnani:Kaveri allows" in n for n in r.notes)


def test_unknown_episode_is_a_tool_error(project):
    with pytest.raises(ToolError, match="available: ep01_hello"):
        tools.draft(str(project), "ep07")


@pytest.mark.parametrize("every", [0, -1, float("nan")])
def test_draft_rejects_a_non_positive_every(project, every):
    with pytest.raises(ToolError, match="every must be greater than 0"):
        tools.draft(str(project), "ep01", every=every)


def test_outside_a_project_is_a_tool_error(tmp_path):
    with pytest.raises(ToolError, match="series.json"):
        tools.check(str(tmp_path), "theme")


def test_results_are_plain_json(project):
    r = tools.check(str(project), "theme")
    assert json.loads(json.dumps(dataclasses.asdict(r)))["check"] == "theme"


def test_contact_sheet_without_any_video_says_to_draft(project):
    with pytest.raises(ToolError, match="draft"):
        tools.contact_sheet(str(project), "ep01")


def test_contact_sheet_prefers_the_finished_video(project):
    (project / "out").mkdir(exist_ok=True)
    make_mp4(project / "out" / "ep01_hello.mp4", 3.0)
    r = tools.contact_sheet(str(project), "ep01", every=1)
    assert r.ok and Path(r.video).name == "ep01_hello.mp4" and Path(r.video).parent.name == "out"
    assert r.sheets and all(Path(s).is_file() for s in r.sheets)


@pytest.mark.slow
def test_draft_through_the_tool(project, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    r = tools.draft(str(project), "ep01", every=2)
    assert r.ok and Path(r.video).is_file() and r.sheets and r.summary == "layout check: ok"
    assert tools.check(str(project), "layout", "ep01").ok


SRT = "1\n00:00:00,500 --> 00:00:02,500\nHello there\n"


def two_rendered(d):
    conf = json.loads((d / "series.json").read_text(encoding="utf-8"))
    conf["episodes"].append({"n": 2, "stem": "ep02_more", "cls": "More", "title": "More"})
    (d / "series.json").write_text(json.dumps(conf), encoding="utf-8")
    (d / "out").mkdir(exist_ok=True)
    for stem, secs in (("ep01_hello", 1.0), ("ep02_more", 2.0)):
        make_mp4(d / "out" / f"{stem}.mp4", secs)
        (d / "out" / f"{stem}.srt").write_text(SRT, encoding="utf-8")


def test_every_command_has_a_tool_or_is_shell_only():
    from manimvox.cli import build_parser

    names = {f.__name__ for f in tools.TOOLS}
    assert set(build_parser()._sub.choices) == set(tools.COMMANDS) | tools.SHELL_ONLY
    assert set(tools.COMMANDS.values()) <= names and len(names) == len(tools.TOOLS) == 26


def test_list_blocks(monkeypatch):
    monkeypatch.delenv("MANIMVOX_EXPERIMENTAL", raising=False)
    r = tools.list_blocks()
    by = {b.name: b for b in r.blocks}
    assert r.ok and by["bug-grid"].import_line == "from blocks.bug_grid import bug_grid, light"
    assert "nebula-bg" not in by and by["bug-grid"].kind == "manim"  # GPU blocks only with the feature on
    monkeypatch.setenv("MANIMVOX_EXPERIMENTAL", "gpu")
    assert {b.name: b for b in tools.list_blocks().blocks}["nebula-bg"].kind == "gpu"


def test_list_blocks_works_in_a_folder_with_no_project_yet(tmp_path, monkeypatch):
    monkeypatch.delenv("MANIMVOX_EXPERIMENTAL", raising=False)
    r = tools.list_blocks(project=str(tmp_path))
    assert r.ok and "venn" in {b.name for b in r.blocks} and "nebula-bg" not in {b.name for b in r.blocks}


def _turn(project, name, on):
    from manimvox.experimental import set_feature

    set_feature(project, name, on)  # what `manimvox experimental on|off` does; no agent tool can


def test_list_blocks_shows_gpu_blocks_when_the_project_turns_the_feature_on(project, monkeypatch):
    monkeypatch.delenv("MANIMVOX_EXPERIMENTAL", raising=False)
    assert "nebula-bg" not in {b.name for b in tools.list_blocks(project=str(project)).blocks}
    _turn(project, "gpu", True)
    assert "nebula-bg" in {b.name for b in tools.list_blocks(project=str(project)).blocks}


def test_experimental_lists_and_set_feature_toggles_in_series_json(project, monkeypatch):
    import json

    monkeypatch.delenv("MANIMVOX_EXPERIMENTAL", raising=False)
    f = project / "series.json"
    before = json.loads(f.read_text(encoding="utf-8"))
    r = tools.experimental(str(project))
    assert [(x.name, x.on, x.where) for x in r.features] == [("gpu", False, ""), ("shots", False, "")]
    assert r.unknown == []
    _turn(project, "gpu", True)
    r = tools.experimental(str(project))
    assert r.features[0].on and r.features[0].where == "series.json"
    after = json.loads(f.read_text(encoding="utf-8"))
    assert after.pop("experimental") == ["gpu"] and after == before  # every other key kept
    _turn(project, "gpu", True)  # turning it on twice lists it once
    assert json.loads(f.read_text(encoding="utf-8"))["experimental"] == ["gpu"]
    monkeypatch.setenv("MANIMVOX_EXPERIMENTAL", "gpu")
    assert tools.experimental(str(project)).features[0].where == "series.json and MANIMVOX_EXPERIMENTAL"
    monkeypatch.delenv("MANIMVOX_EXPERIMENTAL")
    _turn(project, "gpu", False)
    assert not tools.experimental(str(project)).features[0].on
    assert "experimental" not in json.loads(f.read_text(encoding="utf-8"))  # the key goes when the list is empty


def test_the_experimental_tool_can_only_list():
    import inspect

    assert list(inspect.signature(tools.experimental).parameters) == ["project"]  # no model can flip the gate


def test_set_feature_refuses_an_unknown_feature(project):
    from manimvox.experimental import set_feature

    with pytest.raises(ValueError, match="unknown experimental feature 'warp'"):
        set_feature(project, "warp", True)


def test_experimental_reports_unknown_names_and_a_bad_value(project):
    import json

    f = project / "series.json"
    data = json.loads(f.read_text(encoding="utf-8"))
    f.write_text(json.dumps({**data, "experimental": ["gpu", "old-thing"]}), encoding="utf-8")
    assert tools.experimental(str(project)).unknown == ["old-thing"]  # ignored, not an error
    f.write_text(json.dumps({**data, "experimental": "gpu"}), encoding="utf-8")
    with pytest.raises(tools.ToolError, match="'experimental' must be a list of feature names"):
        tools.experimental(str(project))


def test_experimental_lists_outside_a_project(tmp_path, monkeypatch):
    monkeypatch.setenv("MANIMVOX_EXPERIMENTAL", "gpu")
    for where in (str(tmp_path), None):
        f = tools.experimental(where).features[0]
        assert f.on and f.where == "MANIMVOX_EXPERIMENTAL"


def test_a_subfolder_sees_its_projects_features_everywhere(project, monkeypatch):
    """The tools, the CLI and the spike all look the project up the same way: a subfolder sees its project."""
    from manimvox.experimental import enabled, here

    monkeypatch.delenv("MANIMVOX_EXPERIMENTAL", raising=False)
    _turn(project, "gpu", True)
    sub = project / "episodes"
    sub.mkdir(exist_ok=True)
    monkeypatch.chdir(sub)
    assert enabled("gpu", here()) and tools.experimental(str(sub)).features[0].on
    assert "nebula-bg" in {b.name for b in tools.list_blocks(project=str(sub)).blocks}


def test_feature_names_ignore_case(project, monkeypatch):
    import json

    from manimvox.experimental import enabled

    monkeypatch.setenv("MANIMVOX_EXPERIMENTAL", " GPU ")
    assert enabled("gpu") and enabled("Gpu")
    monkeypatch.delenv("MANIMVOX_EXPERIMENTAL")
    f = project / "series.json"
    f.write_text(json.dumps({**json.loads(f.read_text(encoding="utf-8")), "experimental": ["Gpu"]}), encoding="utf-8")
    assert enabled("gpu", project) and tools.experimental(str(project)).unknown == []
    _turn(project, "GPU", False)  # turns off the "Gpu" entry too
    assert "experimental" not in json.loads(f.read_text(encoding="utf-8"))


def test_set_feature_writes_through_a_link_and_waits_for_a_lock(tmp_path):
    import json
    import threading

    from manimvox.experimental import set_feature

    shared = tmp_path / "shared"
    shared.mkdir()
    (shared / "series.json").write_text(json.dumps({"title": "x"}), encoding="utf-8")
    proj = tmp_path / "proj"
    proj.mkdir()
    try:
        (proj / "series.json").symlink_to(shared / "series.json")
    except OSError:
        pytest.skip("no symbolic links here")
    set_feature(proj, "gpu", True)
    assert (proj / "series.json").is_symlink()  # the link is kept and the shared file changed
    assert json.loads((shared / "series.json").read_text(encoding="utf-8"))["experimental"] == ["gpu"]

    lock = shared / "series.json.lock"
    lock.touch()  # another change holds the file
    threading.Timer(0.3, lock.unlink).start()
    set_feature(proj, "gpu", False)  # waits for it, then goes on
    assert "experimental" not in json.loads((shared / "series.json").read_text(encoding="utf-8"))
    assert not lock.exists()


def test_a_list_that_is_not_all_names_turns_nothing_on(project, monkeypatch):
    import json

    from manimvox.experimental import enabled, project_features

    monkeypatch.delenv("MANIMVOX_EXPERIMENTAL", raising=False)
    f = project / "series.json"
    f.write_text(json.dumps({**json.loads(f.read_text(encoding="utf-8")), "experimental": ["gpu", 5]}),
                 encoding="utf-8")
    assert project_features(project) == set() and not enabled("gpu", project)  # load_project refuses it too


def test_set_feature_refuses_a_series_json_that_is_not_an_object_and_keeps_the_mode(tmp_path):
    import json
    import os
    import stat

    from manimvox.experimental import set_feature

    f = tmp_path / "series.json"
    f.write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="must hold a JSON object"):
        set_feature(tmp_path, "gpu", True)
    f.write_text(json.dumps({"title": "x"}), encoding="utf-8")
    os.chmod(f, 0o644)
    mode = stat.S_IMODE(f.stat().st_mode)  # 0o644, or 0o666 on Windows, which has no such bits
    assert set_feature(tmp_path, "gpu", True) == ["gpu"]
    assert stat.S_IMODE(f.stat().st_mode) == mode and json.loads(f.read_text(encoding="utf-8"))["title"] == "x"
    assert [p.name for p in tmp_path.iterdir()] == ["series.json"]  # no temporary file left behind


def _registry(tmp_path, name):
    root = tmp_path / "team"
    shutil.copytree(blocks_path() / "venn", root / name)
    data = json.loads((root / name / "block.json").read_text(encoding="utf-8"))
    (root / name / "block.json").write_text(json.dumps({**data, "name": name}), encoding="utf-8")
    return root


def test_list_blocks_takes_a_root_and_names_the_source(tmp_path):
    team = _registry(tmp_path, "my-chart")
    r = tools.list_blocks(str(team))
    assert [b.name for b in r.blocks] == ["my-chart"] and r.blocks[0].source == str(team.resolve())
    assert tools.list_blocks().blocks[0].source == str(blocks_path())


def test_list_blocks_takes_several_roots_first_one_winning(tmp_path):
    import os

    team = _registry(tmp_path, "venn")
    r = tools.list_blocks(f"{team}{os.pathsep}{blocks_path()}")
    by = {b.name: b for b in r.blocks}
    assert by["venn"].source == str(team.resolve()) and by["bug-grid"].source == str(blocks_path())
    assert len([b for b in r.blocks if b.name == "venn"]) == 1


def test_add_block_takes_a_root(project, tmp_path):
    team = _registry(tmp_path, "my-chart")
    r = tools.add_block(str(project), ["my-chart"], root=str(team))
    assert r.added[0].source == str(team.resolve()) and (project / "blocks" / "my_chart.py").is_file()
    with pytest.raises(ToolError, match="force=True"):
        tools.add_block(str(project), ["my-chart"], root=str(team))
    assert tools.add_block(str(project), ["my-chart"], force=True, root=str(team)).ok


def test_the_tools_name_a_bad_root_and_a_bad_name(project, tmp_path):
    with pytest.raises(ToolError, match="gone"):
        tools.list_blocks(str(tmp_path / "gone"))
    team = _registry(tmp_path, "my-chart")
    with pytest.raises(ToolError, match="no block named"):
        tools.add_block(str(project), ["../team/my-chart"], root=str(team))
    assert not (project / "blocks").exists()


def test_the_tools_refuse_a_name_with_a_trailing_newline(project, tmp_path):
    team = _registry(tmp_path, "my-chart")
    with pytest.raises(ToolError, match="no block named"):
        tools.add_block(str(project), ["my-chart\n"], root=str(team))
    assert not (project / "blocks").exists()


def test_the_tools_ignore_the_blocks_environment_variable(project, tmp_path, monkeypatch):
    team = _registry(tmp_path, "my-chart")
    monkeypatch.setenv("MANIMVOX_BLOCKS", str(team))
    assert "venn" in {b.name for b in tools.list_blocks().blocks}
    assert "my-chart" not in {b.name for b in tools.list_blocks().blocks}
    with pytest.raises(ToolError, match="no block named"):
        tools.add_block(str(project), ["my-chart"])
    monkeypatch.setenv("MANIMVOX_BLOCKS", str(tmp_path / "gone"))
    assert tools.list_blocks().ok  # a bad variable does not break the tools


def test_add_block_copies_and_keeps_edits(project):
    r = tools.add_block(str(project), ["venn"])
    assert r.added[0].import_line == "from blocks.venn import venn" and Path(r.added[0].path).is_file()
    with pytest.raises(ToolError, match="force=True"):
        tools.add_block(str(project), ["venn"])
    assert tools.add_block(str(project), ["venn"], force=True).ok


def test_add_block_checks_every_name_first(project):
    with pytest.raises(ToolError, match="nope"):
        tools.add_block(str(project), ["venn", "nope"])
    assert not (project / "blocks").exists()
    with pytest.raises(ToolError, match="list_blocks"):
        tools.add_block(str(project), [])


def test_join_returns_the_film(project):
    two_rendered(project)
    r = tools.join(str(project))
    assert r.ok and r.episodes == ["ep01_hello", "ep02_more"] and r.seconds == pytest.approx(6, abs=0.3)
    assert Path(r.video).name == "Hello-Explained.mp4" and Path(r.subtitles).is_file()


def test_join_output_is_relative_to_the_project(project, tmp_path, monkeypatch):
    two_rendered(project)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    r = tools.join(str(project), ["ep02", "ep01"], output="films/film.mp4", cards=False)
    assert Path(r.video).resolve() == (project / "films" / "film.mp4").resolve() and Path(r.video).is_file()
    assert not (elsewhere / "films").exists()


def test_join_refuses_to_overwrite_an_episode_whatever_the_case(project):
    two_rendered(project)
    with pytest.raises(ToolError, match="is one of the episodes"):
        tools.join(str(project), output="out/ep01_hello.mp4")
    probe = project / "out" / "EP01_HELLO.MP4"
    if probe.exists():  # a case-insensitive disk (macOS, Windows): the same file by another spelling
        with pytest.raises(ToolError, match="is one of the episodes"):
            tools.join(str(project), output="out/EP01_HELLO.MP4")
        assert (project / "out" / "ep01_hello.srt").is_file()


def test_index_and_package(project):
    two_rendered(project)
    (project / "out" / "ep02_more.mp4").unlink()
    i = tools.index(str(project))
    assert i.ok and i.episodes == 1 and i.skipped == ["ep02_more"] and Path(i.page).is_file()
    (project / "FACTS.md").write_text("# Facts\n", encoding="utf-8")
    p = tools.package(str(project))
    assert p.ok and p.skipped == ["ep02_more"] and p.zips
    assert all(Path(z.path).is_file() and z.megabytes >= 0 and "FACTS.md" in z.note for z in p.zips)


def test_doctor_rows():
    r = tools.doctor()
    assert r.rows and {row.mark for row in r.rows} <= {"ok", "FAIL", "--"}
    assert r.ok == (not any(row.mark == "FAIL" for row in r.rows))
    assert any(row.what.startswith("charts matplotlib") for row in r.rows)


def test_experimental_command_lists_and_toggles(project, monkeypatch, capsys):
    from manimvox.cli import main

    monkeypatch.delenv("MANIMVOX_EXPERIMENTAL", raising=False)
    monkeypatch.chdir(project)
    assert main(["experimental"]) == 0
    assert capsys.readouterr().out.startswith("gpu      off")
    assert main(["experimental", "on", "gpu"]) == 0
    assert "gpu      on (series.json)" in capsys.readouterr().out
    assert main(["experimental", "on"]) == 2
    assert "needs a feature name" in capsys.readouterr().err
    assert main(["experimental", "off", "gpu"]) == 0
    assert "gpu      off" in capsys.readouterr().out


def test_the_lock_waits_while_windows_is_still_deleting_it(tmp_path, monkeypatch):
    """On Windows, creating a file that is still being deleted raises PermissionError for as long as something holds
    it. While another file can be made beside it, that is a busy lock and is waited for like one; when nothing can
    be made there, or on any other system, the refusal is real and is reported at once, with the system's reason."""
    import time

    from manimvox import experimental as ex

    real, calls = ex.os.open, []

    def busy_twice(path, flags, *a):
        if not str(path).endswith(".lock"):
            return real(path, flags, *a)  # the file _writable makes beside it
        calls.append(path)
        if len(calls) <= 2:
            raise PermissionError(13, "Permission denied", str(path))
        return real(path, flags, *a)

    def denied(path, flags, *a):
        if not str(path).endswith(".lock"):
            return real(path, flags, *a)
        raise PermissionError(13, "Permission denied", str(path))

    monkeypatch.setattr(ex, "_on_windows", lambda: True)  # the Windows path, run on every platform's CI
    monkeypatch.setattr(ex.os, "open", busy_twice)
    with ex._locked(tmp_path / "series.json"):
        assert len(calls) == 3  # waited for the lock, as for one that is held

    monkeypatch.setattr(ex.os, "open", denied)
    asked = []
    monkeypatch.setattr(ex, "_writable", lambda folder: asked.append(folder) or True)  # stays busy: full wait
    t0 = time.monotonic()
    with pytest.raises(ValueError, match="cannot create the lock") as e, ex._locked(tmp_path / "x.json", wait=0.3):
        pass
    assert time.monotonic() - t0 >= 0.3 and isinstance(e.value.__cause__, PermissionError)
    assert len(asked) == 1  # within a second the folder is asked once, not on every 50 ms poll

    (tmp_path / "left.json.lock").write_text("")  # left by a crash (read-only, so creating it is refused): at once
    t0 = time.monotonic()
    with pytest.raises(ValueError, match="left over from a change that stopped"), ex._locked(tmp_path / "left.json"):
        pass
    assert time.monotonic() - t0 < 1

    monkeypatch.setattr(ex, "_writable", lambda folder: False)  # nothing can be made there: at once
    t0 = time.monotonic()
    with pytest.raises(ValueError, match="cannot create the lock .*Permission denied"), \
            ex._locked(tmp_path / "x.json"):
        pass
    assert time.monotonic() - t0 < 1
    monkeypatch.setattr(ex, "_on_windows", lambda: False)
    monkeypatch.setattr(ex, "_writable", lambda folder: pytest.fail("not asked outside Windows"))
    with pytest.raises(ValueError, match="cannot create the lock"), ex._locked(tmp_path / "x.json"):
        pass


def test_draft_returns_what_the_render_noted(project, monkeypatch):
    monkeypatch.setattr("manimvox.checks.sheets.contact_sheets", lambda *a, **k: [])
    monkeypatch.setattr("manimvox.checks.layout.load_layout", lambda p: [])
    monkeypatch.setattr("manimvox.checks.layout.check_layout", lambda layout: [])
    monkeypatch.setattr("manimvox.runner.render_episode",
                        lambda pr, ep, q, v, note=None, **k: note("warning: the GPU layers are left out") or Path("v.mp4"))
    assert tools.draft(str(project), "ep01").notes == ["warning: the GPU layers are left out"]
