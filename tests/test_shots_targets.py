"""Where a shot renders, phase 4a (issue #91): the target registry, the choice of target, the consent asked before a
shot leaves this machine, the estimate, and a Flamenco farm. The farm here is a fake Manager answering Flamenco 3's
API (the shapes in its OpenAPI spec, read 2026-12-14), whose "workers" write the frames on a shared folder."""
import io
import json
import urllib.error
from pathlib import Path

import pytest

from manimvox.confirm import env_agrees
from manimvox.shots import flamenco, targets
from manimvox.shots.blender_app import BRIDGE
from manimvox.shots.engines import QUALITIES
from manimvox.shots.render import ShotsError, estimate, record_timing, render_shot, target_name
from manimvox.voice import http

SHOT = {"assets": {"thing": {"file": "research/assets/m.glb"}}, "marks": ["open"]}


def _project(tmp_path: Path, **shots) -> Path:
    root = tmp_path / "proj"
    (root / "research" / "assets").mkdir(parents=True)
    (root / "research" / "assets" / "m.glb").write_bytes(b"glTF model bytes")
    (root / "shots").mkdir()
    (root / "shots" / "heart.json").write_text(json.dumps(SHOT))
    (root / "series.json").write_text(json.dumps({"series": "T", "experimental": ["shots"], "shots": shots}))
    return root


# ---- choosing a target -----------------------------------------------------------------------------------------


def test_previews_and_drafts_render_here_and_a_final_where_series_json_says(tmp_path):
    root = _project(tmp_path, where="flamenco")
    assert targets.target_names() == ["flamenco", "local", "modal"]
    assert (target_name(root, "draft"), target_name(root, "final")) == ("local", "flamenco")
    assert target_name(root, "draft", "flamenco") == "flamenco"  # asked for by name
    assert target_name(_project(tmp_path / "b"), "final") == "local"
    with pytest.raises(ShotsError, match=r"series.json shots.where: unknown render target 'mars' \(known: flamenco"):
        target_name(_project(tmp_path / "c", where="mars"), "final")
    with pytest.raises(targets.UnknownTarget):
        targets.get_target("mars")


def test_sending_a_shot_away_is_its_own_choice_never_assumed():
    q = "Send shot heart to the Flamenco farm at http://farm:8080?"
    assert not env_agrees(q, {"MANIMVOX_ASSUME_YES": "1", "MANIMVOX_ALLOW_ONLINE": "1"})
    assert env_agrees(q, {"MANIMVOX_ALLOW_UPLOAD": "1"})
    assert not env_agrees("Download the model?", {"MANIMVOX_ALLOW_UPLOAD": "1"})
    from manimvox.tools import _consent

    assert not _consent(True, True)(q) and _consent(False, upload=True)(q)
    assert not _consent(False, upload=True)("Download the model?")


def test_an_estimate_comes_from_this_projects_own_timed_frames(tmp_path):
    root = _project(tmp_path)
    final = QUALITIES["final"]
    assert estimate(root, "blender", final, "flamenco", 240).text() == (
        "240 frames; no frame like these has been timed in this project yet")
    record_timing(root, "blender", final, "local", 800.0, 10)  # 80 s a frame at 1080p
    e = estimate(root, "blender", final, "flamenco", 240)
    assert e.measured == "local" and e.seconds == pytest.approx(240 * 80, rel=1e-3)
    assert e.text() == ("240 frames, about 5.3 h of rendering for one machine as timed on this machine "
                        "(a farm's workers share it)")
    record_timing(root, "blender", final, "flamenco", 200.0, 10)  # the farm's own timing wins
    assert estimate(root, "blender", final, "flamenco", 6).text().startswith("6 frames, about 2 min of rendering for "
                                                                           "one machine as timed on flamenco")


def test_the_flamenco_job_type_is_gpl_like_the_bridge_and_ships_beside_it():
    text = flamenco.JOB_TYPE_FILE.read_text(encoding="utf-8")
    assert text.startswith("// SPDX-License-Identifier: GPL-3.0-or-later")
    assert flamenco.JOB_TYPE_FILE.parent == BRIDGE.parent and "function compileJob(job)" in text
    assert '"--frames", chunk' in text and 'blendfile: ""' in text


def test_frames_go_to_the_farm_in_ranges_of_a_chunk():
    assert flamenco.chunks([1, 2, 3, 4, 5, 9, 10, 12], 3) == "1-3;4-5;9-10;12"
    assert flamenco.chunks([7], 10) == "7"


# ---- a Flamenco farm -------------------------------------------------------------------------------------------


class _Reply(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Manager:
    """A Flamenco 3 Manager: its job type, jobs submitted, and workers that render them onto the shared storage."""

    def __init__(self, storage: Path, job_type: bool = True, finish: str = "completed", render_frames: bool = True):
        self.storage, self.job_type, self.finish, self.render_frames = storage, job_type, finish, render_frames
        self.jobs: dict[str, dict] = {}
        self.polls = 0

    def __call__(self, req, timeout=None):
        url = req.full_url.removeprefix("http://farm:8080")
        method = req.get_method()
        if url == "/api/v3/version":
            return self._json({"version": "3.9.3", "shortversion": "3.9", "name": "Flamenco", "git": "x"})
        if url.startswith("/api/v3/configuration/shared-storage/users/"):
            return self._json({"location": str(self.storage), "audience": "users", "platform": "darwin",
                               "shamanEnabled": False})
        if url == "/api/v3/configuration":
            return self._json({"storageLocation": str(self.storage), "shamanEnabled": False, "isFirstRun": False})
        if url == "/api/v3/jobs/type/manimvox-shot":
            if not self.job_type:
                raise urllib.error.HTTPError(req.full_url, 404, "not found", {}, io.BytesIO(b"no such job type"))
            return self._json({"name": "manimvox-shot", "label": "manimvox shot", "settings": [], "etag": "e1"})
        if url == "/api/v3/jobs" and method == "POST":
            body = json.loads(req.data)
            jid = f"job-{len(self.jobs) + 1}"
            self.jobs[jid] = {"body": body, "status": "queued"}
            return self._json({"id": jid, **body})
        if url.startswith("/api/v3/jobs/") and url.endswith("/tasks"):
            return self._json({"tasks": [{"id": "t1", "name": "frames 1-10", "status": "failed"}]})
        if url.startswith("/api/v3/tasks/t1/logtail"):
            return _Reply(b'Blender 4.5\nMANIMVOX {"event": "error", "message": "no GPU on this worker"}\n')
        if url.startswith("/api/v3/jobs/"):
            job = self.jobs.get(url.rsplit("/", 1)[1])
            if job is None:
                raise urllib.error.HTTPError(req.full_url, 404, "not found", {}, io.BytesIO(b""))
            self.polls += 1
            if job["status"] == "queued":
                job["status"] = "active"
            elif job["status"] == "active":
                self._work(job)
                job["status"] = self.finish
            return self._json({"id": url.rsplit("/", 1)[1], "status": job["status"]})
        raise AssertionError(f"unexpected {method} {url}")

    def _work(self, job):
        """The workers: each task renders its frames into the job's out folder, as the bridge does."""
        if not self.render_frames:
            return
        settings = job["body"]["settings"]
        spec = json.loads(Path(settings["job"]).read_text())
        for chunk in settings["chunks"].split(";"):
            first, _, last = chunk.partition("-")
            for n in range(int(first), int(last or first) + 1):
                Path(spec["out"], f"{n:05d}.png").write_bytes(f"frame {n}".encode())

    @staticmethod
    def _json(obj):
        return _Reply(json.dumps(obj).encode())


@pytest.fixture
def farm(tmp_path, monkeypatch):
    storage = tmp_path / "farm"
    storage.mkdir()
    m = Manager(storage)
    monkeypatch.setattr(http, "_urlopen", m)
    monkeypatch.setattr(flamenco, "POLL", 0)
    return m


def _farm_project(tmp_path, **flam):
    return _project(tmp_path, where="flamenco", flamenco={"manager": "http://farm:8080", "chunk": 4, **flam})


def test_flamenco_says_what_is_missing_before_anything_is_sent(tmp_path, farm):
    from manimvox.shots.engines import get_engine

    t, blender = targets.get_target("flamenco"), get_engine("blender")
    st = t.status(_project(tmp_path), blender)
    assert not st.ready and 'add "flamenco": {"manager": "http://<host>:8080"}' in st.detail
    root = _farm_project(tmp_path / "a")
    assert t.status(root, get_engine("fake")).detail == "Flamenco renders Blender jobs; this shot's engine is fake"
    farm.job_type = False
    st = t.status(root, blender)
    assert not st.ready and "has no manimvox-shot job type: copy" in st.detail and str(flamenco.JOB_TYPE_FILE) in st.detail
    farm.job_type = True
    st = t.status(root, blender)
    assert st.ready and st.detail == f"Flamenco 3.9.3 at http://farm:8080, shared storage {farm.storage} " \
                                     f"(on the workers: {farm.storage})"
    assert not t.status(_farm_project(tmp_path / "b", storage=str(tmp_path / "gone")), blender).ready
    bad = _project(tmp_path / "c", flamenco={"manager": "ftp://farm"})
    assert "must be the Manager's http(s) URL" in t.status(bad, blender).detail


def test_a_final_on_the_farm_asks_first_and_says_what_is_sent(tmp_path, farm):
    root = _farm_project(tmp_path)
    asked = []
    with pytest.raises(ShotsError, match=r"not sent: Send shot heart to the Flamenco farm at http://farm:8080") as e:
        render_shot(root, "heart", "final", engine="blender", length=0.2, confirm=lambda q: asked.append(q) or False)
    assert "the blender job and 1 project file (0.0 MB) to render 6 frames" in asked[0]
    assert "allow_upload=true" in str(e.value) and not farm.jobs  # nothing submitted


def test_a_final_on_the_farm_renders_there_and_its_frames_come_back(tmp_path, farm):
    root = _farm_project(tmp_path)
    notes = []
    r = render_shot(root, "heart", "final", engine="blender", length=0.2, confirm=lambda q: True, note=notes.append)
    assert (r.frames, r.drawn, r.device) == (6, 6, "Flamenco farm at http://farm:8080")
    assert [p.read_bytes() for p in sorted(r.path.glob("*.png"))] == [f"frame {n}".encode() for n in range(1, 7)]
    (job,) = farm.jobs.values()
    body = job["body"]
    assert (body["type"], body["type_etag"], body["settings"]["chunks"]) == ("manimvox-shot", "e1", "1-4;5-6")
    stage = Path(body["settings"]["job"]).parent
    assert not stage.exists()  # cleaned up once the frames are back
    assert any("farm job job-1 submitted" in n for n in notes) and any("6 of 6 frames back" in n for n in notes)
    again = render_shot(root, "heart", "final", engine="blender", length=0.2, confirm=lambda q: pytest.fail("asked"))
    assert again.drawn == 0 and len(farm.jobs) == 1  # cached: nothing sent again
    # a farm's time includes its queue and the staging: only this machine's renders are timed
    assert estimate(root, "blender", QUALITIES["final"], "flamenco", 1).seconds is None


def test_the_farm_gets_the_bridge_the_job_and_the_files_with_paths_as_the_workers_see_them(tmp_path, farm):
    root = _farm_project(tmp_path, worker_storage="/mnt/render")
    farm.render_frames = False
    staged = {}

    def look(job):  # what the workers would find, before the job ends
        settings = job["body"]["settings"]
        local = farm.storage / Path(settings["job"]).relative_to("/mnt/render").parent
        staged["job"] = json.loads((local / "job.json").read_text())
        staged["bridge"] = (local / "bridge.py").read_bytes()
        staged["model"] = (local / "project" / "research" / "assets" / "m.glb").read_bytes()
        staged["settings"] = settings

    farm._work = look
    with pytest.raises(ShotsError, match="the farm job finished, but 6 frames never reached"):
        render_shot(root, "heart", "final", engine="blender", length=0.2, confirm=lambda q: True)
    assert staged["bridge"] == BRIDGE.read_bytes() and staged["model"] == b"glTF model bytes"
    s = staged["settings"]
    assert s["bridge"].startswith("/mnt/render/manimvox/proj-") and s["bridge"].endswith("/bridge.py")
    assert staged["job"]["root"] == s["job"].removesuffix("/job.json") + "/project"
    assert staged["job"]["out"] == s["job"].removesuffix("/job.json") + "/frames"
    assert staged["job"]["models"] == {"thing": "research/assets/m.glb"}  # relative to the root above


def test_a_failed_farm_job_says_why_from_its_log(tmp_path, farm):
    farm.finish, farm.render_frames = "failed", False
    with pytest.raises(ShotsError, match=r"the farm job job-1 failed: task frames 1-10: .*no GPU on this worker"):
        render_shot(_farm_project(tmp_path), "heart", "final", engine="blender", length=0.2, confirm=lambda q: True)


def test_a_farm_job_still_running_is_waited_for_not_sent_twice(tmp_path, farm):
    root = _farm_project(tmp_path)
    farm.render_frames = False

    def stop(*a):
        raise KeyboardInterrupt

    farm._work = stop  # manimvox is stopped while the farm renders
    with pytest.raises(KeyboardInterrupt):
        render_shot(root, "heart", "final", engine="blender", length=0.2, confirm=lambda q: True)
    (jid,) = farm.jobs
    farm.jobs[jid]["status"] = "queued"  # still on the farm: active at the next look, done at the one after
    del farm._work  # the farm goes on and finishes
    farm.render_frames = True
    notes = []
    r = render_shot(root, "heart", "final", engine="blender", length=0.2, confirm=lambda q: True, note=notes.append)
    assert r.drawn == 6 and len(farm.jobs) == 1
    assert any(f"farm job {jid} for these frames is still running" in n for n in notes)


def test_an_episode_final_on_a_farm_asks_only_for_shots_to_render_and_once(tmp_path, monkeypatch, farm):
    from manimvox import runner

    pr = _helpers("test_shots_episode")._episode(tmp_path, 's = self.shot("demo")')
    conf = json.loads((pr.root / "series.json").read_text())
    conf["shots"] = {"engine": "blender", "where": "flamenco", "flamenco": {"manager": "http://farm:8080"}}
    (pr.root / "series.json").write_text(json.dumps(conf))

    def down(req, timeout=None):  # nothing asks the farm before Manim: its frames may all be cached
        raise urllib.error.URLError(ConnectionRefusedError("refused"))

    monkeypatch.setattr(http, "_urlopen", down)
    seen = {}
    monkeypatch.setattr(runner, "_render", lambda *a, **k: seen.setdefault("args", a))
    asked = []
    runner.render_episode(pr, pr.episode("ep01"), "final", None, note=lambda s: None,
                          confirm=lambda q: asked.append(q) or False)
    assert seen["args"][10] == "flamenco" and not asked
    once = seen["args"][11]  # what each shot's render asks through
    q = "Send shot demo to the Flamenco farm at http://farm:8080? It sends ..."
    assert once(q) is False and once(q.replace("demo", "other")) is False
    assert len(asked) == 1 and asked[0].endswith("The answer covers this episode's other shots too.")
    assert once("Download the model?") is False and len(asked) == 2  # other questions are asked as ever

def _helpers(name: str):
    import importlib.util

    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(f"{name}.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.blender
def test_a_farm_worker_running_the_job_types_command_renders_only_its_frames(tmp_path, farm):
    """The workers run real Blender with exactly the command manimvox_shot.js builds, on the files staged."""
    import re
    import subprocess

    from PIL import Image

    shots = _helpers("test_shots")
    shots._blender()
    pytest.importorskip("trimesh")
    from manimvox.shots.blender_app import require_blender

    blender = str(require_blender()[0])
    root = _farm_project(tmp_path, chunk=1)
    (root / "shots" / "heart.json").write_text(json.dumps(
        {"assets": {"thing": {"file": "research/assets/m.glb"}},
         "camera": {"moves": [{"from": "start", "to": "end", "move": "orbit", "amount": 60}]}}))
    shots._test_model(root / "research" / "assets" / "m.glb")
    js = flamenco.JOB_TYPE_FILE.read_text(encoding="utf-8")
    args = re.search(r"args: \[(.*?)\],\s*\}", js, re.DOTALL).group(1)
    assert [a.strip() for a in args.replace("\n", " ").split(",")] == [
        '"--factory-startup"', '"--python-exit-code"', '"1"', '"--python"', "settings.bridge", '"--"',
        "settings.job", '"--frames"', "chunk"]

    def work(job):  # each task: {blender} {blenderArgs} <args>, blenderArgs being Flamenco's default "-b -y"
        settings = job["body"]["settings"]
        for chunk in settings["chunks"].split(";"):
            cmd = [blender, "-b", "-y", "--factory-startup", "--python-exit-code", "1", "--python",
                   settings["bridge"], "--", settings["job"], "--frames", chunk]
            subprocess.run(cmd, check=True, capture_output=True, timeout=600)

    farm._work = work
    r = render_shot(root, "heart", "draft", engine="blender", where="flamenco", length=0.2, confirm=lambda q: True)
    a, b = (Image.open(r.path / f"{n:05d}.png").convert("RGB") for n in (1, 2))
    assert r.frames == 2 and a.size == (854, 480) and a.tobytes() != b.tobytes()  # each task drew its own frame
    assert farm.jobs["job-1"]["body"]["settings"]["chunks"] == "1;2"



def test_status_and_the_command_show_where_shots_render_and_ask_before_sending(tmp_path, farm, monkeypatch, capsys):
    from manimvox import tools
    from manimvox.cli import main

    root = _farm_project(tmp_path)
    st = tools.shots_status(str(root))
    assert st.where == "flamenco" and [t.name for t in st.targets] == ["flamenco", "local", "modal"]
    assert st.targets[0].ready and st.targets[0].remote and not st.targets[1].remote
    monkeypatch.chdir(root)
    monkeypatch.delenv("MANIMVOX_ALLOW_UPLOAD", raising=False)
    main(["shots", "status"])
    out = capsys.readouterr().out
    assert "where shots render:" in out and "* flamenco ok  Flamenco 3.9.3 at http://farm:8080" in out
    assert main(["shots", "render", "heart", "--quality", "final", "--engine", "blender", "--length", "0.2"]) == 1
    assert "error: not sent: Send shot heart to the Flamenco farm" in capsys.readouterr().err and not farm.jobs
    with pytest.raises(Exception, match="not sent: Send shot heart"):
        tools.render_shot(str(root), "heart", "final", length=0.2)
    monkeypatch.setenv("MANIMVOX_ALLOW_UPLOAD", "1")
    assert main(["shots", "render", "heart", "--quality", "final", "--engine", "blender", "--length", "0.2"]) == 0
    assert "6 drawn" in capsys.readouterr().out and len(farm.jobs) == 1


def test_a_job_no_worker_takes_stops_after_the_farms_wait_and_is_picked_up_later(tmp_path, farm, monkeypatch):
    root = _farm_project(tmp_path, wait=0.0001)  # minutes: at once
    farm.render_frames = False
    stuck = farm.__call__

    def never_starts(req, timeout=None):  # the job stays queued: no worker is free
        if req.get_method() == "GET" and "/api/v3/jobs/job-" in req.full_url:
            return Manager._json({"status": "queued"})
        return stuck(req, timeout)

    monkeypatch.setattr(http, "_urlopen", never_starts)
    with pytest.raises(ShotsError, match=r"farm job job-1 has been queued for 0.0001 min with no frame landing.*run the "
                                         r"same render again to wait for it"):
        render_shot(root, "heart", "final", engine="blender", length=0.2, confirm=lambda q: True)
    monkeypatch.setattr(http, "_urlopen", farm)  # a worker is free now
    farm.render_frames = True
    r = render_shot(root, "heart", "final", engine="blender", length=0.2, confirm=lambda q: True)
    assert r.drawn == 6 and list(farm.jobs) == ["job-1"]  # the same job, not a second one


def test_with_every_frame_back_a_job_with_tasks_still_waiting_keeps_its_folder(tmp_path, farm, monkeypatch):
    root = _farm_project(tmp_path)
    real = farm.__call__

    def leftover(req, timeout=None):  # the frames are all there, but a task of the job is still queued
        got = real(req, timeout)
        if req.get_method() == "GET" and req.full_url.endswith("/api/v3/jobs/job-1") and farm.polls >= 2:
            return Manager._json({"status": "queued"})
        return got

    monkeypatch.setattr(http, "_urlopen", leftover)
    notes = []
    r = render_shot(root, "heart", "final", engine="blender", length=0.2, confirm=lambda q: True, note=notes.append)
    stage = Path(farm.jobs["job-1"]["body"]["settings"]["job"]).parent
    assert r.drawn == 6 and (stage / "bridge.py").is_file()  # its queued task still reads it
    assert any("still has tasks waiting" in n and str(stage) in n for n in notes)


def test_a_cached_farm_final_is_reused_while_the_farm_is_down(tmp_path, farm, monkeypatch):
    root = _farm_project(tmp_path)
    render_shot(root, "heart", "final", engine="blender", length=0.2, confirm=lambda q: True)

    def down(req, timeout=None):
        raise urllib.error.URLError(ConnectionRefusedError("refused"))

    monkeypatch.setattr(http, "_urlopen", down)
    monkeypatch.setattr(targets.get_target("flamenco"), "status",
                        lambda root, engine: targets.TargetStatus(True, "as it was"))
    assert render_shot(root, "heart", "final", engine="blender", length=0.2).drawn == 0


def test_a_manager_older_than_3_5_is_refused(tmp_path, farm, monkeypatch):
    from manimvox.shots.engines import get_engine

    real = farm.__call__
    monkeypatch.setattr(http, "_urlopen", lambda req, timeout=None: Manager._json({"version": "3.4.1"})
                        if req.full_url.endswith("/api/v3/version") else real(req, timeout))
    st = targets.get_target("flamenco").status(_farm_project(tmp_path), get_engine("blender"))
    assert not st.ready and "is 3.4.1; manimvox needs Flamenco 3.5 or later" in st.detail


def test_where_is_checked_even_for_an_episode_with_no_shots(tmp_path, monkeypatch):
    from manimvox import runner

    pr = _helpers("test_shots_episode")._episode(tmp_path, "pass")
    monkeypatch.setattr(runner, "_render", lambda *a, **k: tmp_path / "out.mp4")
    with pytest.raises(runner.RenderError, match="unknown render target 'mars'"):
        runner.render_episode(pr, pr.episode("ep01"), "final", None, note=lambda s: None, where="mars")
    notes = []
    runner.render_episode(pr, pr.episode("ep01"), "final", None, note=notes.append, where="flamenco")
    assert any("shows none, so it changes nothing" in n for n in notes)



def test_a_moment_without_the_manager_is_ridden_out(tmp_path, farm, monkeypatch):
    real, blips = farm.__call__, []

    def flaky(req, timeout=None):  # the Manager restarts while the job renders
        if req.full_url.endswith("/api/v3/jobs/job-1") and len(blips) < 2:
            blips.append(1)
            raise urllib.error.URLError(ConnectionRefusedError("refused"))
        return real(req, timeout)

    monkeypatch.setattr(http, "_urlopen", flaky)
    monkeypatch.setattr(flamenco.time, "sleep", lambda s: None)
    notes = []
    r = render_shot(_farm_project(tmp_path), "heart", "final", engine="blender", length=0.2, confirm=lambda q: True,
                    note=notes.append)
    assert r.drawn == 6 and sum("trying again" in n for n in notes) == 2


def test_a_job_the_farm_could_not_build_points_at_the_job_type(tmp_path, farm):
    farm.finish, farm.render_frames = "construction-failed", False
    with pytest.raises(ShotsError, match=r"construction failed \(check the manimvox-shot job type"):
        render_shot(_farm_project(tmp_path), "heart", "final", engine="blender", length=0.2, confirm=lambda q: True)


def test_a_job_being_cancelled_keeps_its_files_until_it_is_cancelled(tmp_path, farm, monkeypatch):
    real, states = farm.__call__, iter(["cancel-requested", "cancel-requested", "canceled"])
    seen = []

    def cancelling(req, timeout=None):  # every frame is back, then the user cancels the job's leftover tasks
        got = real(req, timeout)
        if req.full_url.endswith("/api/v3/jobs/job-1") and farm.polls >= 2:
            stage = Path(farm.jobs["job-1"]["body"]["settings"]["job"]).parent
            seen.append(stage.is_dir())
            return Manager._json({"status": next(states)})
        return got

    monkeypatch.setattr(http, "_urlopen", cancelling)
    r = render_shot(_farm_project(tmp_path), "heart", "final", engine="blender", length=0.2, confirm=lambda q: True)
    stage = Path(farm.jobs["job-1"]["body"]["settings"]["job"]).parent
    assert r.drawn == 6 and seen == [True, True, True] and not stage.exists()  # gone once canceled


def test_a_state_manimvox_does_not_know_is_waited_out_and_archived_is_done(tmp_path, farm, monkeypatch):
    real, states = farm.__call__, iter(["rebalancing", "archive-requested"])

    def newer(req, timeout=None):  # a newer Flamenco's state, then the job is archived once complete
        got = real(req, timeout)
        if req.full_url.endswith("/api/v3/jobs/job-1") and farm.polls >= 2:
            return Manager._json({"status": next(states)})
        return got

    monkeypatch.setattr(http, "_urlopen", newer)
    r = render_shot(_farm_project(tmp_path), "heart", "final", engine="blender", length=0.2, confirm=lambda q: True)
    assert r.drawn == 6 and len(farm.jobs) == 1


def test_finals_on_a_farm_are_ready_without_blender_here(tmp_path, farm, monkeypatch):
    from manimvox import tools
    from manimvox.cli import main
    from manimvox.shots import engines

    root = _farm_project(tmp_path)
    monkeypatch.setattr(engines.BlenderEngine, "status", lambda self: engines.EngineStatus(False, "no Blender"))
    assert tools.shots_status(str(root)).ready
    monkeypatch.chdir(root)
    assert main(["shots", "status"]) == 0
    monkeypatch.setattr(engines.BlenderEngine, "status", lambda self: engines.EngineStatus(True, "Blender"))
    farm.job_type = False
    assert not tools.shots_status(str(root)).ready and main(["shots", "status"]) == 1


def test_a_refused_farm_render_leaves_no_cache_folder(tmp_path, farm):
    root = _farm_project(tmp_path)
    with pytest.raises(ShotsError, match="not sent"):
        render_shot(root, "heart", "final", engine="blender", length=0.2)
    assert not (root / "build" / "shots" / "heart").exists() or not any((root / "build/shots/heart").iterdir())


def test_rendering_on_the_farm_keeps_this_machines_frames_and_back(tmp_path, farm, monkeypatch):
    from manimvox.shots import engines

    root = _farm_project(tmp_path)
    monkeypatch.setattr(engines.BlenderEngine, "status", lambda self: engines.EngineStatus(True, "here"))
    monkeypatch.setattr(engines.BlenderEngine, "fingerprint", lambda self: "blender here")
    monkeypatch.setattr(engines.BlenderEngine, "run", lambda self, job, root, out, frames, progress=None: [
        (out / f"{n:05d}.png").write_bytes(b"local") for n in frames] and "here")
    here = render_shot(root, "heart", "final", engine="blender", where="local", length=0.2)
    there = render_shot(root, "heart", "final", engine="blender", length=0.2, confirm=lambda q: True)
    assert here.path.is_dir() and there.path.is_dir() and here.path != there.path
    assert "-blender-flamenco-" in there.path.name
    assert render_shot(root, "heart", "final", engine="blender", where="local", length=0.2).drawn == 0


def test_paths_go_to_the_farm_as_this_machine_sees_them(tmp_path, farm, monkeypatch):
    real = farm.__call__
    monkeypatch.setattr(http, "_urlopen", lambda req, timeout=None: Manager._json(
        {"storageLocation": "/srv/flamenco", "shamanEnabled": False, "isFirstRun": False})
        if req.full_url.endswith("/api/v3/configuration") else real(req, timeout))
    f = flamenco.farm(_farm_project(tmp_path))
    assert f.worker_storage == str(farm.storage)  # not the Manager's own path: two-way variables map it
    assert flamenco.farm(_farm_project(tmp_path / "b", worker_storage="/mnt/render")).worker_storage == "/mnt/render"


def test_shots_status_lists_the_targets_even_with_a_bad_where(tmp_path, monkeypatch, capsys):
    from manimvox.cli import main

    monkeypatch.chdir(_project(tmp_path, where="mars"))
    assert main(["shots", "status"]) == 1
    out = capsys.readouterr()
    assert "where shots render:" in out.out and "unknown render target 'mars'" in out.err


def test_a_quick_render_still_leaves_a_timing(tmp_path):
    root = _project(tmp_path)
    record_timing(root, "fake", QUALITIES["draft"], "local", 0.0001, 10)  # far under a millisecond a frame
    assert estimate(root, "fake", QUALITIES["draft"], "local", 10).seconds > 0


def test_without_blender_a_local_render_says_why_as_status_does(tmp_path, monkeypatch):
    from manimvox.shots import blender_app

    def missing():
        raise blender_app.BlenderError("Blender was not found: install Blender 4.2 or later")

    monkeypatch.setattr(blender_app, "require_blender", missing)
    from manimvox.shots.engines import get_engine

    get_engine("blender")._found = None
    with pytest.raises(ShotsError, match="Blender was not found"):
        render_shot(_project(tmp_path), "heart", "final", engine="blender", length=0.2)

