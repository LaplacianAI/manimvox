"""Run a render engine's program and read what it prints (issue #91; experimental, feature "shots")."""
from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import threading
from collections.abc import Callable


class EngineError(RuntimeError):
    """An engine's program is missing, the wrong version, or failed; the message says which and what to do."""


class NotStarted(EngineError):
    """The program is not there, or the system would not run it."""


def stream(cmd: list[str], on_line: Callable[[str], None], timeout: float | None = None,
           env: dict[str, str] | None = None, cwd: str | None = None) -> int | None:
    """Run `cmd`, giving `on_line` each line it prints (stdout and stderr together), and return its exit code, or None
    when it was stopped for running longer than `timeout` seconds. It ends with this program, whatever ends that.
    Raises NotStarted when it does not start; what `on_line` raises stops the program and is raised as it is."""
    # its own process group, so stopping it also stops anything it started that holds the pipe open; output
    # is read as UTF-8 whatever the locale, and a byte that is not is replaced rather than fatal
    group = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == "win32" else \
        {"start_new_session": True}
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1,
                                encoding="utf-8", errors="replace", env=env, cwd=cwd, **group)
    except OSError as e:
        raise NotStarted(f"{cmd[0]} did not start: {e}") from e
    timed_out = threading.Event()

    def kill() -> None:
        if sys.platform != "win32":
            with contextlib.suppress(ProcessLookupError, PermissionError):  # macOS: it has ended, not yet waited for
                os.killpg(proc.pid, signal.SIGKILL)
        else:  # the whole tree: taskkill /T, then the process itself in case taskkill is missing
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, timeout=30,
                               check=False)
            proc.kill()

    def stop() -> None:  # a hung program prints nothing more, so the deadline is kept apart from the reading
        if proc.poll() is None:  # one that ended just as the deadline came finished in time
            timed_out.set()
            kill()

    timer = threading.Timer(timeout, stop) if timeout is not None else None
    if timer is not None:
        timer.daemon = True
        timer.start()
    # a SIGTERM to manimvox would end it at once and leave the program running in its own session: while the job runs
    # it raises here instead, so the program is stopped like on Ctrl-C (only the main thread may set a handler)
    on_term = sys.platform != "win32" and threading.current_thread() is threading.main_thread()
    if on_term:
        def raise_exit(signum, frame):
            raise SystemExit(128 + signum)

        term = signal.signal(signal.SIGTERM, raise_exit)
    try:
        for line in proc.stdout:
            on_line(line)
        if timer is not None:  # the output has ended: a deadline that comes now no longer counts
            timer.cancel()
        code = proc.wait()
    except BaseException:
        kill()
        proc.wait()
        raise
    finally:
        if timer is not None:
            timer.cancel()
        if on_term:
            signal.signal(signal.SIGTERM, term if term is not None else signal.SIG_DFL)  # None: set outside Python
    return None if timed_out.is_set() else code
