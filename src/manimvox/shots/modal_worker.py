"""What runs in a Modal container for a shot (issue #91 phase 4b): Blender on a few frames of the job.

`make_worker()` returns a function defined inside it, so cloudpickle sends it by value: the container needs only
Python and Blender, not manimvox. It imports nothing outside the standard library, and it starts Blender as a
separate program with the bridge, as this machine does; it never uses Blender's Python API."""
from __future__ import annotations


def make_worker():
    def render_chunk(chunk: str, job: str = "/job", blender: str = "blender") -> list[tuple[int, bytes]]:
        """Render the frames `chunk` names (such as 1-4) of the job staged in `job` (bridge.py, job.json and the
        project's files under project/), and return each frame's number and PNG bytes."""
        import json
        import subprocess
        import tempfile
        from pathlib import Path

        out = Path(tempfile.mkdtemp(prefix="frames-"))
        spec = json.loads((Path(job) / "job.json").read_text(encoding="utf-8"))
        spec.update(root=str(Path(job) / "project"), out=str(out), frames=[])
        local = out / "job.json"
        local.write_text(json.dumps(spec), encoding="utf-8")
        cmd = [blender, "-b", "--factory-startup", "--python-exit-code", "1", "--python",
               str(Path(job) / "bridge.py"), "--", str(local), "--frames", chunk]
        done = subprocess.run(cmd, capture_output=True, text=True, errors="replace", check=False)
        if done.returncode != 0:
            errors = [ln for ln in done.stdout.splitlines() if ln.startswith("MANIMVOX ") and '"error"' in ln]
            tail = errors or (done.stdout + done.stderr).strip().splitlines()[-5:]
            raise RuntimeError(f"Blender failed on frames {chunk}: {' | '.join(tail)[-600:]}")
        return [(int(p.stem), p.read_bytes()) for p in sorted(out.glob("[0-9]*.png"))]

    return render_chunk
