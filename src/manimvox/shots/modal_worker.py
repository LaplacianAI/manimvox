"""What runs in a Modal container for a shot (issue #91 phase 4b): Blender on a few frames of the job.

`make_worker()` returns a function defined inside it, so cloudpickle sends it by value: the container needs only
Python and Blender, not manimvox. It imports nothing outside the standard library, and it starts Blender as a
separate program with the bridge, as this machine does; it never uses Blender's Python API."""
from __future__ import annotations


def make_worker():
    warm: list[bool] = []  # a container keeps this from call to call: empty on its first, which pays for its start

    def container_age(proc: str) -> float:
        """Seconds since this container's first process started; 0 when that cannot be read."""
        import os
        from pathlib import Path

        try:
            up = float(Path(proc, "uptime").read_text().split()[0])
            started = int(Path(proc, "1", "stat").read_text().rpartition(")")[2].split()[19])  # field 22, in ticks
            age = up - started / os.sysconf("SC_CLK_TCK")
        except (OSError, ValueError, IndexError, AttributeError):
            return 0.0
        return age if 0 < age < 3600 else 0.0  # older is the host's own first process, not a container's

    def render_chunk(chunk: str, job: str = "/job", blender: str = "blender", proc: str = "/proc") -> dict:
        """Render the frames `chunk` names (such as 1-4) of the job staged in `job` (bridge.py, job.json and the
        project's files under project/). Returns `frames`, each frame's number and PNG bytes; `startup`, the seconds
        before Blender could draw (the container's start on its first call, reading the job, loading the scene);
        `drawing`, the seconds after; and `error`, why it failed or "". A failure is returned, not raised, as its
        time is billed too."""
        import json
        import subprocess
        import tempfile
        import time
        from pathlib import Path

        t0, boot = time.perf_counter(), 0.0 if warm else container_age(proc)
        warm.append(True)
        frames, error, ready = [], "", None
        try:
            out = Path(tempfile.mkdtemp(prefix="frames-"))
            spec = json.loads((Path(job) / "job.json").read_text(encoding="utf-8"))
            spec.update(root=str(Path(job) / "project"), out=str(out), frames=[])
            local = out / "job.json"
            local.write_text(json.dumps(spec), encoding="utf-8")
            cmd = [blender, "-b", "--factory-startup", "--python-exit-code", "1", "--python",
                   str(Path(job) / "bridge.py"), "--", str(local), "--frames", chunk]
            lines = []
            with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                  errors="replace") as run:
                for line in run.stdout:
                    lines.append(line.rstrip())
                    if ready is None and 'MANIMVOX {"event": "ready"' in line:  # the scene is loaded: it draws now
                        ready = time.perf_counter()
            if run.returncode != 0:
                errors = [ln for ln in lines if ln.startswith("MANIMVOX ") and '"error"' in ln]
                tail = errors or "\n".join(lines).strip().splitlines()[-5:]
                raise RuntimeError(f"Blender failed on frames {chunk}: {' | '.join(tail)[-600:]}")
            frames = [(int(p.stem), p.read_bytes()) for p in sorted(out.glob("[0-9]*.png"))]
        except Exception as e:  # noqa: BLE001 - whatever went wrong, the caller is told it with the time it took
            error = f"{type(e).__name__}: {e}"
        end = time.perf_counter()
        ready = end if ready is None else ready
        return {"frames": frames, "startup": boot + ready - t0, "drawing": end - ready, "error": error}

    return render_chunk
