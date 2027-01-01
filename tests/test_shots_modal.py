"""Rendering a shot on Modal's cloud GPUs, phase 4b (issue #91). Modal's SDK is replaced by a fake with the calls
manimvox makes (modal 1.7: Image.debian_slim/apt_install/run_commands, Volume.ephemeral/batch_upload,
App.function/run, Function.map); the worker that runs in the container is tested on its own with a fake Blender."""
import io
import json
import os
import sys
import types
from contextlib import contextmanager
from pathlib import Path

import pytest

from manimvox.shots import modal_target, targets
from manimvox.shots.blender_app import BRIDGE
from manimvox.shots.engines import QUALITIES, get_engine
from manimvox.shots.modal_worker import make_worker
from manimvox.shots.render import ShotsError, record_timing, render_shot

SHOT = {"assets": {"thing": {"file": "research/assets/m.glb"}}, "marks": ["open"]}


def _project(tmp_path: Path, **modal) -> Path:
    root = tmp_path / "proj"
    (root / "research" / "assets").mkdir(parents=True)
    (root / "research" / "assets" / "m.glb").write_bytes(b"glTF model bytes")
    (root / "shots").mkdir()
    (root / "shots" / "heart.json").write_text(json.dumps(SHOT))
    shots = {"where": "modal", "modal": modal} if modal else {"where": "modal"}
    (root / "series.json").write_text(json.dumps({"series": "T", "experimental": ["shots"], "shots": shots}))
    return root


class FakeModal(types.ModuleType):
    """The part of Modal's SDK manimvox uses. Its GPUs "render" a frame as the bytes `frame N`."""

    def __init__(self, tmp: Path, signed_in: bool = True):
        super().__init__("modal")
        self.__version__ = "1.7.0"
        self.config = types.SimpleNamespace(config={"token_id": "ak-1", "token_secret": "as-1"} if signed_in else {})
        self.volume_dir = tmp / "volume"
        self.calls: list[str] = []
        self.function_options: dict = {}
        self.image_steps: list = []
        self.fail_after: int | None = None  # the whole map stops (a quota, the app stopping)
        self.fail_parts: set[str] = set()  # these calls fail on their own (Blender failed on them)
        self.lost_parts: set[str] = set()  # Modal stops these, so they never say what they used
        self.builder_seen: list = []
        self.stop_after: int | None = None  # Ctrl-C while the call after these runs
        self.times = (10.0, 20.0)  # each call's start-up and drawing seconds, as the worker sends them
        self.cached: bool | None = None  # whether the image came from Modal's cache, as its own object says
        self.open: list[str] = []  # the app and the Volume, while they last
        self.closed: list[str] = []
        fake = self

        @contextmanager
        def lasting(what, value):
            fake.open.append(what)
            try:
                yield value
            finally:
                fake.open.remove(what)
                fake.closed.append(what)

        class Image:
            @staticmethod
            def debian_slim(python_version):
                fake.image_steps.append(("debian_slim", python_version))
                image = Image()
                if fake.cached is not None:  # as modal 1.7 keeps it, behind its public object
                    image._sync_original_1 = types.SimpleNamespace(_cache_hit=fake.cached)
                return image

            def apt_install(self, *packages):
                fake.image_steps.append(("apt_install", packages))
                return self

            def run_commands(self, *commands):
                fake.image_steps.append(("run_commands", commands))
                return self

        class Batch:
            def put_file(self, src, dest):
                target = fake.volume_dir / dest.lstrip("/")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(src.read() if isinstance(src, io.BytesIO) else Path(src).read_bytes())

        class Volume:
            @staticmethod
            @contextmanager
            def ephemeral():
                fake.volume_dir.mkdir(parents=True, exist_ok=True)
                with lasting("volume", Volume()) as v:
                    yield v

            @contextmanager
            def batch_upload(self):
                yield Batch()

        class Function:
            def __init__(self, fn):
                self.fn = fn

            def map(self, parts, order_outputs=True, return_exceptions=False):
                fake.builder_seen.append(os.environ.get(modal_target.BUILDER_ENV))
                for i, part in enumerate(parts):
                    assert fake.open == ["volume", "app"]
                    if fake.stop_after is not None and i >= fake.stop_after:
                        raise KeyboardInterrupt
                    if fake.fail_after is not None and i >= fake.fail_after:
                        raise RuntimeError("the GPU quota was reached")
                    fake.calls.append(part)
                    startup, drawing = fake.times
                    if part in fake.lost_parts:
                        assert return_exceptions
                        yield TimeoutError("the call ran past its timeout")
                        continue
                    if part in fake.fail_parts:
                        yield {"frames": [], "startup": startup, "drawing": drawing,
                               "error": f"RuntimeError: Blender failed on frames {part}"}
                        continue
                    first, _, last = part.partition("-")
                    yield {"frames": [(n, f"frame {n}".encode()) for n in range(int(first), int(last or first) + 1)],
                           "startup": startup, "drawing": drawing, "error": ""}

        class App:
            def __init__(self, name):
                self.name = name

            def function(self, **options):
                fake.function_options = options
                return Function

            @contextmanager
            def run(self):
                with lasting("app", self):
                    yield self

        self.Image, self.Volume, self.App = Image, Volume, App


@pytest.fixture
def modal(tmp_path, monkeypatch):
    fake = FakeModal(tmp_path)
    monkeypatch.setitem(sys.modules, "modal", fake)
    return fake


def test_modal_says_what_is_missing_before_anything_is_sent(tmp_path, monkeypatch):
    t, blender = targets.get_target("modal"), get_engine("blender")
    root = _project(tmp_path)
    assert targets.target_names() == ["flamenco", "local", "modal"]
    assert t.status(root, get_engine("fake")).detail == "Modal renders Blender jobs; this shot's engine is fake"
    monkeypatch.setitem(sys.modules, "modal", None)  # not installed
    assert "install manimvox[modal]" in t.status(root, blender).detail
    monkeypatch.setitem(sys.modules, "modal", FakeModal(tmp_path, signed_in=False))
    st = t.status(root, blender)
    assert not st.ready and "run `modal token new`" in st.detail
    monkeypatch.setitem(sys.modules, "modal", FakeModal(tmp_path))
    st = t.status(root, blender)
    assert st.ready and st.detail == "Modal 1.7.0: up to 10 L40S GPUs at $1.99 an hour each, Blender 5.3.1"
    assert "must be one of T4, L4" in t.status(_project(tmp_path / "b", gpu="K80"), blender).detail
    assert "shots.modal.gpus must be a whole number" in t.status(_project(tmp_path / "c", gpus=0), blender).detail


def test_a_final_on_modal_asks_first_with_the_price(tmp_path, modal):
    root = _project(tmp_path, gpu="L4")
    asked = []
    with pytest.raises(ShotsError, match="not sent: Send shot heart to Modal"):
        render_shot(root, "heart", "final", engine="blender", length=0.2, confirm=lambda q: asked.append(q) or False)
    assert ("up to 10 L4 GPUs on Modal at $0.74 an hour each, billed by the second, so the total is not known "
            "before it runs; a call still running after 60 min (shots.modal.timeout) is stopped") in asked[0]
    assert not modal.calls
    record_timing(root, "blender", QUALITIES["final"], "local", 600.0, 10)  # 60 s a frame here, at 1080p
    with pytest.raises(ShotsError):
        render_shot(root, "heart", "final", engine="blender", length=0.2, confirm=lambda q: asked.append(q) or False)
    assert "about $0.07 if a L4 is as quick as this machine (it is usually quicker), plus each GPU's" in asked[1]  # 6 frames x 60 s at $0.74 an hour


def test_a_final_on_modal_stages_the_job_and_brings_every_frame_back(tmp_path, modal):
    root = _project(tmp_path, chunk=4, gpus=3)
    notes = []
    r = render_shot(root, "heart", "final", engine="blender", length=0.2, confirm=lambda q: True, note=notes.append)
    assert (r.frames, r.drawn, r.device) == (6, 6, "Modal, up to 2 L40S GPUs")
    assert [p.read_bytes() for p in sorted(r.path.glob("*.png"))] == [f"frame {n}".encode() for n in range(1, 7)]
    assert "-blender-modal-" in r.path.name and modal.calls == ["1-4", "5-6"]
    o = modal.function_options
    assert (o["gpu"], o["max_containers"], o["serialized"], o["include_source"]) == ("L40S", 3, True, False)
    assert set(o["volumes"]) == {"/job"} and o["timeout"] == 60 * 60
    v = modal.volume_dir
    assert (v / "bridge.py").read_bytes() == BRIDGE.read_bytes()
    assert (v / "project" / "research" / "assets" / "m.glb").read_bytes() == b"glTF model bytes"
    spec = json.loads((v / "job.json").read_text())
    assert spec["models"] == {"thing": "research/assets/m.glb"} and spec["engine"] == "cycles" and spec["frames"] == []
    steps = dict(modal.image_steps)
    assert steps["debian_slim"] == f"{sys.version_info[0]}.{sys.version_info[1]}"
    assert any("download.blender.org/release/Blender5.3/blender-5.3.1-linux-x64.tar.xz" in c
               for c in steps["run_commands"])
    assert any("6 of 6 frames back" in n for n in notes)
    assert render_shot(root, "heart", "final", engine="blender", length=0.2, confirm=lambda q: pytest.fail("asked")
                       ).drawn == 0  # cached


def test_a_modal_render_stopped_halfway_keeps_its_frames_and_renders_only_the_rest(tmp_path, modal):
    root = _project(tmp_path, chunk=2)
    modal.fail_after = 1
    with pytest.raises(ShotsError, match="Modal: RuntimeError: the GPU quota was reached; the frames already back "
                                         "are kept"):
        render_shot(root, "heart", "final", engine="blender", length=0.2, confirm=lambda q: True)
    modal.fail_after, modal.calls = None, []
    r = render_shot(root, "heart", "final", engine="blender", length=0.2, confirm=lambda q: True)
    assert r.drawn == 4 and modal.calls == ["3-4", "5-6"]


def test_the_picture_does_not_depend_on_which_gpu_draws_it(tmp_path, modal):
    t, blender = targets.get_target("modal"), get_engine("blender")
    a = t.fingerprint(_project(tmp_path / "a", gpu="L4"), blender)
    assert a == t.fingerprint(_project(tmp_path / "b", gpu="H100"), blender)
    assert a != t.fingerprint(_project(tmp_path / "c", blender="4.5.17"), blender)
    assert modal_target.blender_url("4.5.17") == (
        "https://download.blender.org/release/Blender4.5/blender-4.5.17-linux-x64.tar.xz")


# ---- the worker in the container -------------------------------------------------------------------------------


def test_the_worker_goes_to_modal_by_value_and_runs_without_manimvox(tmp_path):
    import subprocess

    cloudpickle = pytest.importorskip("modal._vendor.cloudpickle")
    (tmp_path / "worker.pkl").write_bytes(cloudpickle.dumps(make_worker()))
    (tmp_path / "job").mkdir()
    (tmp_path / "job" / "job.json").write_text("{}")  # staged: the worker gets as far as starting Blender
    # a Python where manimvox cannot be imported, as in the container: the worker loads and runs
    code = ("import sys, pickle; sys.modules['manimvox'] = None\n"
            "f = pickle.loads(open(sys.argv[1], 'rb').read())\n"
            "if f('1', job=sys.argv[2], blender='no-such-blender')['error'].startswith('FileNotFoundError'):\n"
            "    print('ran')")
    got = subprocess.run([sys.executable, "-I", "-c", code, str(tmp_path / "worker.pkl"), str(tmp_path / "job")],
                         capture_output=True, text=True, cwd=tmp_path, check=False)
    assert got.stdout.strip() == "ran", got.stderr


pytestmark_posix = pytest.mark.skipif(sys.platform == "win32", reason="a fake Blender as a script needs a POSIX shell")

FAKE_BLENDER = """#!{python}
import json, sys, time
from pathlib import Path
args = sys.argv[sys.argv.index("--") + 1:]
job = json.loads(Path(args[0]).read_text())
first, _, last = args[2].partition("-")
time.sleep(job.get("load", 0))
if not job.get("fail"):
    print('Read scene MANIMVOX {{"event": "ready", "ms": 1}}', flush=True)
time.sleep(job.get("draw", 0))
if job.get("fail"):
    print('MANIMVOX {{"event": "error", "message": "no CUDA device"}}')
    sys.exit(1)
for n in range(int(first), int(last or first) + 1):
    Path(job["out"], f"{{n:05d}}.png").write_bytes(f"{{n}} of {{job['root']}}".encode())
"""


def _staged(tmp_path, **extra):
    job = tmp_path / "job"
    (job / "project").mkdir(parents=True)
    (job / "bridge.py").write_text("# the bridge")
    (job / "job.json").write_text(json.dumps({"track": [[0, 1, 0, 0]] * 4, **extra}))
    blender = tmp_path / "blender"
    blender.write_text(FAKE_BLENDER.format(python=sys.executable))
    blender.chmod(0o755)
    return job, blender


@pytestmark_posix
def test_the_worker_renders_its_frames_with_blender_and_returns_them(tmp_path):
    job, blender = _staged(tmp_path)
    got = make_worker()("2-3", job=str(job), blender=str(blender))
    assert got["frames"] == [(2, f"2 of {job / 'project'}".encode()), (3, f"3 of {job / 'project'}".encode())]
    assert got["error"] == ""


@pytestmark_posix
def test_the_worker_times_its_start_up_apart_from_its_drawing(tmp_path):
    job, blender = _staged(tmp_path, load=0.3, draw=0.6)
    (tmp_path / "proc" / "1").mkdir(parents=True)
    (tmp_path / "proc" / "uptime").write_text("112.50 90.00\n")
    ticks = os.sysconf("SC_CLK_TCK")  # the container's first process started 100 s after the machine, 12.5 s ago
    (tmp_path / "proc" / "1" / "stat").write_text("1 (a (b) c) S" + " 0" * 18 + f" {100 * ticks} 0 0\n")
    work = make_worker()
    first = work("1", job=str(job), blender=str(blender), proc=str(tmp_path / "proc"))
    assert first["startup"] >= 12.5 + 0.3 and first["drawing"] >= 0.6
    again = work("2", job=str(job), blender=str(blender), proc=str(tmp_path / "proc"))
    assert 0.3 <= again["startup"] < 12.5  # the same container: its start is counted once
    # an age no container has (the host's own first process), or none to read, is left out
    for uptime in ("999999.0 1.0", "nothing"):
        (tmp_path / "proc" / "uptime").write_text(uptime)
        got = make_worker()("1", job=str(job), blender=str(blender), proc=str(tmp_path / "proc"))
        assert 0.3 <= got["startup"] < 12.5


@pytestmark_posix
def test_the_worker_says_why_blender_failed(tmp_path):
    job, blender = _staged(tmp_path, fail=True, load=0.2)
    got = make_worker()("1-2", job=str(job), blender=str(blender))
    assert got["error"].startswith("RuntimeError: Blender failed on frames 1-2: ") and "no CUDA device" in got["error"]
    # it is billed all the same: its time comes back with the error
    assert got["frames"] == [] and got["startup"] >= 0.2 and got["drawing"] == 0


def test_one_failed_call_keeps_the_frames_the_other_gpus_rendered(tmp_path, modal):
    root = _project(tmp_path, chunk=2)
    modal.fail_parts = {"3-4"}
    with pytest.raises(ShotsError, match=r"Modal: 1 of 3 calls failed, the first with RuntimeError: Blender failed on "
                                         r"frames 3-4; the other 4 frames are kept"):
        render_shot(root, "heart", "final", engine="blender", length=0.2, confirm=lambda q: True)
    modal.fail_parts, modal.calls = set(), []
    assert render_shot(root, "heart", "final", engine="blender", length=0.2, confirm=lambda q: True).drawn == 2
    assert modal.calls == ["3-4"]


def test_a_file_outside_the_project_is_refused_before_anything_is_sent(tmp_path, modal):
    root = _project(tmp_path)
    elsewhere = tmp_path / "elsewhere.glb"
    elsewhere.write_bytes(b"glTF")
    with pytest.raises(ShotsError, match=r"elsewhere.glb is outside the project .*copy it into the project"):
        modal_target._remote_paths([elsewhere], root)
    # a project reached through a link is still the project, as is a file named from the project's resolved path
    link = tmp_path / "link"
    link.symlink_to(root)
    model = root / "research" / "assets" / "m.glb"
    assert modal_target._remote_paths([link / "research/assets/m.glb"], link) == [
        (link / "research/assets/m.glb", "/project/research/assets/m.glb")]
    assert modal_target._remote_paths([model.resolve()], link) == [(model.resolve(), "/project/research/assets/m.glb")]
    # a file the job names twice is sent once
    assert modal_target._remote_paths([model, Path("research/assets/m.glb")], root) == [
        (model, "/project/research/assets/m.glb")]
    # a link in the project to a file outside it would send that file: refused too
    (root / "research" / "assets" / "linked.glb").symlink_to(elsewhere)
    with pytest.raises(ShotsError, match=r"linked.glb is outside the project .*\(it links to .*elsewhere.glb\)"):
        modal_target._remote_paths([root / "research/assets/linked.glb"], root)
    assert not modal.volume_dir.exists()


def test_the_image_builder_is_pinned_only_while_rendering_and_only_if_the_user_chose_none(tmp_path, modal,
                                                                                         monkeypatch):
    monkeypatch.delenv(modal_target.BUILDER_ENV, raising=False)
    render_shot(_project(tmp_path / "a"), "heart", "final", engine="blender", length=0.07, confirm=lambda q: True)
    assert modal.builder_seen == [modal_target.BUILDER] and modal_target.BUILDER_ENV not in os.environ
    modal.config.config["image_builder_version"] = "2026.10"  # the user's own choice is left alone
    render_shot(_project(tmp_path / "b"), "heart", "final", engine="blender", length=0.07, confirm=lambda q: True)
    assert modal.builder_seen[-1] is None
    # renders in threads share the pin: the first to finish does not take it from the other
    del modal.config.config["image_builder_version"]
    with modal_target._builder(modal):
        with modal_target._builder(modal):
            pass
        assert os.environ[modal_target.BUILDER_ENV] == modal_target.BUILDER
    assert modal_target.BUILDER_ENV not in os.environ


def test_a_python_the_image_cannot_have_is_named_before_the_question(tmp_path, modal, monkeypatch):
    here = f"{sys.version_info[0]}.{sys.version_info[1]}"
    table = {modal_target.BUILDER: ["3.0", "3.0t"], "2026.10": [here]}
    monkeypatch.setitem(sys.modules, "modal._image", types.SimpleNamespace(SUPPORTED_PYTHON_SERIES=table))
    st = targets.get_target("modal").status(_project(tmp_path), get_engine("blender"))
    assert not st.ready and st.detail == (f"Modal's image builder {modal_target.BUILDER} has no Python {here}, which "
                                          "the render's image must have (this machine's): run manimvox with one of 3.0")
    modal.config.config["image_builder_version"] = "2026.10"
    assert targets.get_target("modal").status(_project(tmp_path / "b"), get_engine("blender")).ready


def test_a_call_is_stopped_after_the_timeout_set_in_minutes(tmp_path, modal):
    render_shot(_project(tmp_path, timeout=15), "heart", "final", engine="blender", length=0.07,
                confirm=lambda q: True)
    assert modal.function_options["timeout"] == 15 * 60
    st = targets.get_target("modal").status(_project(tmp_path / "b", timeout=24 * 60 + 1), get_engine("blender"))
    assert "shots.modal.timeout must be a whole number, 1 to 1440" in st.detail


def test_a_frame_this_machine_cannot_write_is_not_called_a_modal_error(tmp_path, modal, monkeypatch):
    def full(path, write):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(modal_target, "write_atomic", full)
    with pytest.raises(ShotsError, match=r"^could not write frame 1 into .*No space left on device"):
        render_shot(_project(tmp_path), "heart", "final", engine="blender", length=0.07, confirm=lambda q: True)


def test_modal_refusing_this_python_says_which_python_the_image_needs(tmp_path, modal):
    def refused(*a, **k):
        raise RuntimeError("Python 3.99 is not supported by the '2025.06' Image builder")

    modal.Image.debian_slim = staticmethod(refused)
    here = f"{sys.version_info[0]}.{sys.version_info[1]}"
    with pytest.raises(ShotsError, match=rf"Image builder \(the image must have this machine's Python, {here}"):
        render_shot(_project(tmp_path), "heart", "final", engine="blender", length=0.07, confirm=lambda q: True)


# ---- what a render used ----------------------------------------------------------------------------------------


def test_a_render_reports_wall_time_billed_gpu_time_cost_and_start_up(tmp_path, modal):
    modal.times, modal.cached = (50.0, 60.0), False  # two calls: 220 s on an L40S at $0.000553 a second
    notes = []
    r = render_shot(_project(tmp_path), "heart", "final", engine="blender", length=0.2, confirm=lambda q: True,
                    note=notes.append)
    assert (r.usage.startup, r.usage.drawing, r.usage.billed) == (100, 120, 220)
    assert r.usage.cost == pytest.approx(220 * 0.000553) and 0 <= r.usage.wall < 30 and r.usage.built is True
    assert notes[-1] == ("shots: modal: 6 frames in 0 s, 3 min 40 s of GPU time billed (about $0.12, CPU and memory "
                         "not included), of which 1 min 40 s start-up; the image was built first, in 0 s")
    cached = render_shot(tmp_path / "proj", "heart", "final", engine="blender", length=0.2)
    assert cached.usage is None  # nothing was rendered, so nothing was spent


@pytest.mark.parametrize("cached, said", [(True, "; the image came from the cache"), (None, " start-up")])
def test_a_render_says_whether_the_image_was_built_only_when_modal_does(tmp_path, modal, cached, said):
    modal.cached, notes = cached, []
    r = render_shot(_project(tmp_path), "heart", "final", engine="blender", length=0.07, confirm=lambda q: True,
                    note=notes.append)
    assert notes[-1].endswith(said) and r.usage.built is (None if cached is None else False)


def test_modals_own_image_still_says_whether_it_was_cached():
    """manimvox reads this from the SDK's private object; when a new SDK moves it, the report only leaves it out."""
    sdk = pytest.importorskip("modal")
    image = sdk.Image.debian_slim()
    assert modal_target._image_built(image) is None  # not built yet
    inner = next(v for k, v in vars(image).items() if k.startswith("_sync_original"))
    assert hasattr(type(inner), "_cache_hit")
    inner._cache_hit = True
    assert modal_target._image_built(image) is False


def test_a_failed_calls_time_is_billed_and_a_lost_call_is_named(tmp_path, modal):
    root = _project(tmp_path, chunk=2, timeout=5)
    modal.fail_parts = {"3-4"}
    with pytest.raises(ShotsError, match=r"the other 4 frames are kept.*; 4 frames in \d+ s, 1 min 30 s of GPU time "
                                         r"billed \(about \$0\.05, .*of which 30 s start-up$"):
        render_shot(root, "heart", "final", engine="blender", length=0.2, confirm=lambda q: True)
    # a call Modal stopped never says what it used: it is not counted as nothing
    modal.fail_parts, modal.lost_parts = set(), {"3-4"}
    with pytest.raises(ShotsError, match=r"the first with TimeoutError: the call ran past.*; 0 frames in \d+ s, 0 s of "
                                         r"GPU time billed \(under \$0\.01, .*not counting 1 call that did not report back, each stopped after 5 min"):
        render_shot(root, "heart", "final", engine="blender", length=0.2, confirm=lambda q: True)


def test_nothing_is_left_running_however_a_render_ends(tmp_path, modal):
    def render(root, **kw):
        modal.closed.clear()
        return render_shot(root, "heart", "final", engine="blender", length=0.2, confirm=lambda q: True, **kw)

    render(_project(tmp_path / "ok"))
    assert modal.open == [] and modal.closed == ["app", "volume"]
    modal.fail_parts = {"1-4"}
    with pytest.raises(ShotsError, match="1 of 2 calls failed"):
        render(_project(tmp_path / "failed"))
    assert modal.open == [] and modal.closed == ["app", "volume"]
    modal.fail_parts, modal.fail_after = set(), 1
    with pytest.raises(ShotsError, match=r"quota was reached; .*; 4 frames in .*not counting 1 call"):
        render(_project(tmp_path / "quota"))
    assert modal.open == [] and modal.closed == ["app", "volume"]
    modal.fail_after, modal.stop_after, notes = None, 1, []
    with pytest.raises(KeyboardInterrupt):
        render(_project(tmp_path / "stopped"), note=notes.append)
    assert modal.open == [] and modal.closed == ["app", "volume"]
    assert notes[-1].startswith("shots: modal: stopped; 4 frames in ") and "30 s of GPU time billed" in notes[-1]


def test_the_tool_returns_the_same_figures(tmp_path, modal):
    from manimvox import tools

    modal.times, modal.cached = (50.0, 60.0), True
    r = tools.render_shot(str(_project(tmp_path)), "heart", "final", length=0.2, allow_upload=True)
    assert (r.usage.gpu, r.usage.billed_gpu_seconds, r.usage.startup_seconds, r.usage.gpu_cost_usd,
            r.usage.image_built) == ("L40S", 220, 100, 0.1217, False)
    assert tools.render_shot(str(tmp_path / "proj"), "heart", "final", length=0.2).usage is None
