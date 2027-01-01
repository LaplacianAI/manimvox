"""Flamenco, Blender Studio's open render farm manager, as a render target (issue #91 phase 4a).

A Flamenco 3 Manager takes jobs over HTTP (/api/v3), and its workers run Blender on shared storage that this
machine must see as well. manimvox copies the bridge, the job and the project files it reads there, submits a
`manimvox-shot` job (the job type in blender/manimvox_shot.js, which the user copies once into the folder named
"scripts" next to flamenco-manager), and copies each frame back into the shot's cache as it lands. In series.json:

    "shots": {"where": "flamenco", "flamenco": {"manager": "http://farm.local:8080"}}

`storage` (the shared storage's path on this machine) is asked of the Manager when not given. Paths go to the farm
as this machine sees them, with the submitter's platform, as Flamenco's own Blender add-on sends them: the Manager's
two-way variables turn them into each worker's path (internal/manager/api_impl/varrepl.go: at submission every
top-level string setting becomes `{variable}/...`, and each task's command parameters, list elements included, are
expanded for the worker's platform). `worker_storage` sets the workers' path instead; `chunk` is the frames each task renders (10). A job still running when manimvox stops
keeps rendering on the farm, and the same render run again waits for it instead of submitting it twice; stop it in
the Manager's web page. This module only talks to the Manager over HTTP and copies files: it uses no Flamenco or
Blender code."""
from __future__ import annotations

import hashlib
import http.client as http_client
import json
import re
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ..voice import http
from .blender_app import BRIDGE
from .engines import Job, frame_name, write_atomic
from .render import ShotsError, file_digest, settings
from .targets import Drawn, RenderTarget, TargetStatus

JOB_TYPE = "manimvox-shot"
JOB_TYPE_FILE = BRIDGE.parent / "manimvox_shot.js"
STAGE = "manimvox"  # the folder on the shared storage that holds every job manimvox stages
POLL = 10.0  # seconds between looks at a running job
CHUNK = 10
# a cancel-requested job's tasks may still be reading its files, so it runs until it is canceled
RUNNING = frozenset({"queued", "active", "requeueing", "under-construction", "paused", "pause-requested",
                     "cancel-requested"})
STOPPED = frozenset({"failed", "canceled", "construction-failed"})
DONE = frozenset({"completed", "archive-requested", "archiving", "archived"})  # completed, then moved aside
BLIPS = 6  # Manager errors in a row (unreachable, or 5xx) a wait rides out before it stops
PLATFORMS = {"darwin": "darwin", "linux": "linux", "win32": "windows"}  # as Flamenco (Go) names them


class FarmError(ShotsError):
    def __init__(self, message: str, code: int = 0):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Farm:
    manager: str  # the Manager's URL, without a trailing slash
    storage: Path  # the shared storage on this machine
    worker_storage: str  # the same folder as the workers see it
    chunk: int
    wait: float = 1800.0  # seconds a job may wait (queued or paused) with no frame landing; 0 for no limit


def _call(manager: str, method: str, path: str, body: dict | None = None, timeout: float = 30) -> object:
    data = None if body is None else json.dumps(body).encode()
    headers = {"User-Agent": http.USER_AGENT, "Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(manager + path, data=data, method=method, headers=headers)
    try:
        with http._urlopen(req, timeout=timeout) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        try:
            detail = e.read().decode("utf-8", "replace").strip()[:300]
        except Exception:  # noqa: BLE001
            detail = ""
        raise FarmError(f"the Flamenco Manager at {manager} refused {method} {path} (HTTP {e.code})"
                        + (f": {detail}" if detail else ""), e.code) from None
    except (OSError, http_client.HTTPException) as e:
        reason = http.untrusted(e) or f"{type(e).__name__}: {getattr(e, 'reason', e)}"
        raise FarmError(f"the Flamenco Manager at {manager} cannot be reached: {reason}") from None
    if not raw.strip():
        return None
    try:
        return json.loads(raw)
    except ValueError:
        raise FarmError(f"the Flamenco Manager at {manager} sent something that is not JSON for {path}") from None


def _options(root: Path) -> dict:
    value = settings(root).get("flamenco")
    if value is None:
        raise ShotsError('Flamenco is not set up: add "flamenco": {"manager": "http://<host>:8080"} to series.json\'s '
                         '"shots" object')
    if not isinstance(value, dict):
        raise ShotsError(f"series.json shots.flamenco must be an object such as {{\"manager\": \"http://farm:8080\"}}, "
                         f"got {value!r}")
    manager = value.get("manager")
    p = urllib.parse.urlparse(manager) if isinstance(manager, str) else None
    if p is None or p.scheme not in ("http", "https") or not p.netloc or p.query or p.fragment:
        raise ShotsError(f"series.json shots.flamenco.manager must be the Manager's http(s) URL, such as "
                         f"http://farm.local:8080, got {manager!r}")
    chunk = value.get("chunk", CHUNK)
    if not isinstance(chunk, int) or isinstance(chunk, bool) or chunk < 1:
        raise ShotsError(f"series.json shots.flamenco.chunk must be a whole number of frames, 1 or more, got {chunk!r}")
    wait = value.get("wait", 30)
    if not isinstance(wait, (int, float)) or isinstance(wait, bool) or wait < 0:
        raise ShotsError(f"series.json shots.flamenco.wait must be the minutes a job may wait for a worker (0 for "
                         f"no limit), got {wait!r}")
    for key in ("storage", "worker_storage"):
        if key in value and not (isinstance(value[key], str) and value[key].strip()):
            raise ShotsError(f"series.json shots.flamenco.{key} must be a folder path, got {value[key]!r}")
    return {**value, "manager": manager.rstrip("/"), "chunk": chunk, "wait": float(wait) * 60}


def farm(root: Path) -> Farm:
    """The farm series.json names, its storage paths filled in from the Manager where not given."""
    o = _options(root)
    storage, worker = o.get("storage"), o.get("worker_storage")
    if storage is None:
        platform = PLATFORMS.get(sys.platform, sys.platform)
        got = _call(o["manager"], "GET", f"/api/v3/configuration/shared-storage/users/{platform}")
        storage = got.get("location") if isinstance(got, dict) else None
    if worker is None:  # as this machine sees it: Flamenco's two-way variables give each worker its own path
        worker = storage
    if not storage or not worker:
        raise ShotsError(f"the Flamenco Manager at {o['manager']} did not say where its shared storage is: set "
                         "shots.flamenco.storage (its path on this machine) and worker_storage (on the workers)")
    return Farm(o["manager"], Path(storage).expanduser(), str(worker).rstrip("/\\"), o["chunk"], o["wait"])


def _older(version: str, least: tuple[int, int]) -> bool:
    m = re.match(r"v?(\d+)\.(\d+)", version)
    return bool(m) and (int(m.group(1)), int(m.group(2))) < least


def chunks(frames: list[int], size: int) -> str:
    """Frames as ranges of at most `size` frames each, one task per range: 1-10;11-20;25."""
    runs: list[list[int]] = []
    for n in sorted(set(frames)):
        if runs and n == runs[-1][-1] + 1 and len(runs[-1]) < size:
            runs[-1].append(n)
        else:
            runs.append([n])
    return ";".join(f"{r[0]}-{r[-1]}" if len(r) > 1 else str(r[0]) for r in runs)


def _stage_name(root: Path) -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", root.name).strip("-")[:40] or "project"
    return f"{slug}-{hashlib.sha256(str(root).encode()).hexdigest()[:10]}"


def _same(src: Path, dest: Path) -> bool:
    return dest.is_file() and dest.stat().st_size == src.stat().st_size and file_digest(dest) == file_digest(src)


def _copy(src: Path, dest: Path) -> None:
    if _same(src, dest):
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(dest, lambda p: shutil.copyfile(src, p))


class FlamencoTarget(RenderTarget):
    name = "flamenco"
    description = "a Flamenco render farm (Blender Studio's open render manager) you run"
    remote = True

    def status(self, root, engine):
        if engine.name != "blender":
            return TargetStatus(False, f"Flamenco renders Blender jobs; this shot's engine is {engine.name}")
        try:
            f = farm(root)
            version = _call(f.manager, "GET", "/api/v3/version")
            try:
                _call(f.manager, "GET", f"/api/v3/jobs/type/{JOB_TYPE}")
            except FarmError as e:
                if e.code != 404:
                    raise
                return TargetStatus(False, f"the Flamenco Manager at {f.manager} has no {JOB_TYPE} job type: copy "
                                           f"{JOB_TYPE_FILE} into the folder named scripts next to flamenco-manager")
        except ShotsError as e:
            return TargetStatus(False, str(e))
        v = version.get("version", "?") if isinstance(version, dict) else "?"
        if _older(v, (3, 5)):  # blender-render took no Python script without a .blend until 3.5
            return TargetStatus(False, f"the Flamenco Manager at {f.manager} is {v}; manimvox needs Flamenco 3.5 "
                                       "or later")
        if not f.storage.is_dir():
            return TargetStatus(False, f"the farm's shared storage {f.storage} is not on this machine: mount it, or "
                                       "set shots.flamenco.storage to where it is")
        return TargetStatus(True, f"Flamenco {v} at {f.manager}, shared storage {f.storage} "
                                  f"(on the workers: {f.worker_storage})")

    def fingerprint(self, root, engine):
        # the workers' Blender, not this machine's (which need not have one): known only as the farm it is on
        manager = _options(root)["manager"]  # no call to the farm: a cached final is reused while it is down
        return f"blender on flamenco {manager} bridge {hashlib.sha256(BRIDGE.read_bytes()).hexdigest()[:16]}"

    def destination(self, root):
        f = farm(root)
        return f"the Flamenco farm at {f.manager} (copied to its shared storage {f.storage})"

    def run(self, engine, job, root, out, frames, progress=lambda _: None):
        f = farm(root)
        stage = f.storage / STAGE / _stage_name(root) / out.name
        worker = "/".join([f.worker_storage, STAGE, _stage_name(root), out.name])
        out.mkdir(parents=True, exist_ok=True)
        running = _running(f, stage)  # before taking frames: a job that ends in between leaves them all there
        todo = _take(stage / "frames", out, frames)  # frames an earlier run's job finished meanwhile
        ended = True
        if running:  # waited for even when every frame is back: its folder goes only once it has ended
            progress(f"shots: farm job {running} for these frames is still running; waiting for it")
            todo, ended = _wait(f, running, stage, out, todo, progress)
        if todo:
            _stage_files(job, root, stage, worker)
            jid = _submit(f, job, root, out.name, worker, todo)
            # whole or not at all, at once: a rerun finds the job by it instead of submitting a second one
            write_atomic(stage / "job-id", lambda p: p.write_text(jid, encoding="utf-8"))
            progress(f"shots: farm job {jid} submitted to {f.manager}: {len(todo)} frames in tasks of {f.chunk}")
            todo, ended = _wait(f, jid, stage, out, todo, progress)
        if todo:
            raise ShotsError(f"the farm job finished, but {len(todo)} frames never reached {stage / 'frames'} "
                             f"(first: {todo[0]}); see the job's task logs in the Manager's web page")
        if ended:
            shutil.rmtree(stage, ignore_errors=True)  # every job that used it has ended
        else:  # its queued tasks still read the files: they stay until the job ends
            progress(f"shots: every frame is back, but the farm job still has tasks waiting; {stage} stays until "
                     "it ends: cancel the job in the Manager's web page, then delete that folder")
        return Drawn(f"Flamenco farm at {f.manager}")


def _take(src: Path, out: Path, frames: list[int]) -> list[int]:
    """Copy each finished frame of `frames` from the shared storage into the cache, whole; return those still to
    come. The bridge writes a frame by a temporary name and then renames it, so one that is there is whole."""
    todo = []
    for n in frames:
        if (out / frame_name(n)).is_file():
            continue
        there = src / frame_name(n)
        if there.is_file():
            write_atomic(out / frame_name(n), lambda p, there=there: shutil.copyfile(there, p))
        else:
            todo.append(n)
    return todo


def _running(f: Farm, stage: Path) -> str:
    """The job an earlier run submitted for this stage, if it is still queued or rendering."""
    try:
        jid = (stage / "job-id").read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    if not jid:
        return ""
    try:
        got = _call(f.manager, "GET", f"/api/v3/jobs/{urllib.parse.quote(jid)}")
    except FarmError as e:
        if e.code == 404:  # deleted on the farm
            return ""
        raise
    status = got.get("status") if isinstance(got, dict) else None
    # a state manimvox does not know (a newer Flamenco's) counts as running: waited for, never submitted twice
    return jid if status not in STOPPED | DONE else ""


def _stage_files(job: Job, root: Path, stage: Path, worker: str) -> None:
    """The bridge, the job and the project files it reads, under `stage` on the shared storage, with every path in
    the job as the workers see it."""
    project = stage / "project"
    for p in job.files:
        try:
            rel = Path(p).relative_to(root)  # as the job names it (a link is copied as the file it leads to)
        except ValueError:
            raise ShotsError(f"{p} is not inside the project ({root}), so it cannot be sent to the farm; copy it "
                             "into the project") from None
        _copy(Path(p), project / rel)
    _copy(BRIDGE, stage / "bridge.py")
    data = {**job.input, "root": f"{worker}/project", "out": f"{worker}/frames", "frames": []}
    (stage / "frames").mkdir(parents=True, exist_ok=True)
    write_atomic(stage / "job.json", lambda p: p.write_text(json.dumps(data, indent=2), encoding="utf-8"))


def _submit(f: Farm, job: Job, root: Path, label: str, worker: str, todo: list[int]) -> str:
    kind = _call(f.manager, "GET", f"/api/v3/jobs/type/{JOB_TYPE}")
    body = {
        "name": f"manimvox {root.name} {label}",
        "type": JOB_TYPE,
        "priority": 50,
        "submitter_platform": PLATFORMS.get(sys.platform, sys.platform),
        "settings": {"bridge": f"{worker}/bridge.py", "job": f"{worker}/job.json", "chunks": chunks(todo, f.chunk)},
        "metadata": {"project": root.name, "frames": str(len(todo)), "engine": job.engine,
                     "quality": job.quality.name},
    }
    if isinstance(kind, dict) and kind.get("etag"):
        body["type_etag"] = kind["etag"]
    got = _call(f.manager, "POST", "/api/v3/jobs", body)
    jid = got.get("id") if isinstance(got, dict) else None
    if not isinstance(jid, str) or not jid:
        raise FarmError(f"the Flamenco Manager at {f.manager} took the job but gave no job id")
    return jid


def _wait(f: Farm, jid: str, stage: Path, out: Path, todo: list[int],
          progress: Callable[[str], None]) -> tuple[list[int], bool]:
    """Copy frames back as they land until the job ends; return the frames still missing, and whether the job
    ended (when every frame is back, tasks still rendering are waited for, and tasks only queued are not). A job
    that failed or
    was cancelled stops with the end of a failed task's log, unless every frame is already back. A job that waits
    (queued or paused) with no frame landing for the farm's `wait` stops with a ShotsError, and stays on the farm:
    the same render run again waits for it."""
    total, shown = len(todo), -1
    idle = time.monotonic()  # since the last frame landed, or the job last rendered
    told, blips = idle, 0
    while True:
        todo = _take(stage / "frames", out, todo)
        if total - len(todo) != shown:
            shown, idle = total - len(todo), time.monotonic()
            progress(f"shots: farm: {shown} of {total} frames back")
        try:
            got = _call(f.manager, "GET", f"/api/v3/jobs/{urllib.parse.quote(jid)}")
            blips = 0
        except FarmError as e:
            blips += 1
            if (e.code and e.code < 500) or blips >= BLIPS:
                raise
            progress(f"shots: {e}; trying again")  # a Manager restarting, or the network dropping, for a moment
            time.sleep(max(POLL, 5.0))
            continue
        status = got.get("status") if isinstance(got, dict) else None
        if status in DONE:
            todo = _take(stage / "frames", out, todo)
            if total - len(todo) != shown:
                progress(f"shots: farm: {total - len(todo)} of {total} frames back")
            return todo, True
        if status in STOPPED:
            if not todo:  # every frame is back: what else the job did does not matter
                return todo, True
            hint = " (check the manimvox-shot job type in the Manager's scripts folder)" \
                if status == "construction-failed" else ""
            raise ShotsError(f"the farm job {jid} {status.replace('-', ' ')}{hint}{_failure(f, jid)}; fix it and "
                             "render again, which renders only the frames still missing")
        # a state manimvox does not know (a newer Flamenco's) is waited out like a queued job: frames still land,
        # and `wait` ends it if none do
        if not todo and status not in ("active", "cancel-requested"):  # every frame is back; what is left only
            return todo, False  # waits for a worker (one being cancelled is waited for: it ends soon)
        now = time.monotonic()
        if status in ("active", "cancel-requested"):
            idle = now  # rendering, or stopping: not waiting for a worker
        elif f.wait > 0 and now - idle >= f.wait:
            raise ShotsError(f"the farm job {jid} has been {status} for {f.wait / 60:g} min with no frame landing "
                             "(no worker free, or it is paused in the Manager's web page); it stays on the farm: "
                             "run the same render again to wait for it, or cancel it in the Manager's web page")
        if now - told >= 300:
            told = now
            progress(f"shots: farm job {jid} is {status}: {shown} of {total} frames back")
        time.sleep(POLL)


def _failure(f: Farm, jid: str) -> str:
    """The end of the log of the job's first failed task, or ''."""
    try:
        got = _call(f.manager, "GET", f"/api/v3/jobs/{urllib.parse.quote(jid)}/tasks")
        tasks = got.get("tasks", []) if isinstance(got, dict) else []
        failed = next((t for t in tasks if isinstance(t, dict) and t.get("status") == "failed"), None)
        if failed is None:
            return ""
        req = urllib.request.Request(f"{f.manager}/api/v3/tasks/{urllib.parse.quote(str(failed.get('id')))}/logtail",
                                     headers={"User-Agent": http.USER_AGENT})
        with http._urlopen(req, timeout=30) as r:
            tail = r.read().decode("utf-8", "replace").strip().splitlines()
    except (ShotsError, OSError, http_client.HTTPException):
        return ""
    lines = [ln for ln in tail if "MANIMVOX" in ln and '"error"' in ln] or tail[-3:]
    return f": task {failed.get('name', failed.get('id'))}: {' | '.join(lines)[-400:]}" if lines else ""
