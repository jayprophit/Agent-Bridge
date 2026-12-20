"""Owner-mode process/application control (stdlib only).

List (via tasklist on Windows), launch, status, wait, terminate.
Windows permission enforcement stays in force; real PIDs/status recorded.
"""
from __future__ import annotations

import os
import shlex
import signal as _signal
import subprocess
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any

# POSIX child registry: only processes this module actually spawned are
# tracked, so reaping/signalling can never touch an unrelated process or a
# PID that was recycled after our child exited. Windows keeps its existing
# tasklist/taskkill behaviour.
_CHILDREN: dict[int, subprocess.Popen] = {}
_REAPED: "OrderedDict[int, int | None]" = OrderedDict()
_REAPED_MAX = 1024
_PROC_LOCK = threading.Lock()


class ProcError(Exception):
    pass


def list_processes(limit: int = 200) -> dict[str, Any]:
    if os.name == "nt":
        try:
            p = subprocess.run(["tasklist", "/FO", "CSV", "/NH"],
                               capture_output=True, text=True, timeout=20,
                               shell=False)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise ProcError(f"process list failed: {e}")
        rows = []
        for line in p.stdout.splitlines()[:limit]:
            parts = [c.strip('"') for c in line.split('","')]
            if len(parts) >= 2:
                rows.append({"image": parts[0], "pid": parts[1],
                             "mem": parts[4] if len(parts) > 4 else ""})
        return {"ok": True, "processes": rows, "count": len(rows)}
    try:
        p = subprocess.run(["ps", "-eo", "pid,comm"], capture_output=True,
                           text=True, timeout=20, shell=False)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ProcError(f"process list failed: {e}")
    rows = []
    for line in p.stdout.splitlines()[1:limit + 1]:
        cells = line.split(None, 1)
        if len(cells) == 2:
            rows.append({"pid": cells[0], "image": cells[1]})
    return {"ok": True, "processes": rows, "count": len(rows)}


def launch(command: str, cwd: str | Path | None = None,
           timeout_s: int = 120) -> dict[str, Any]:
    """Run a command, capturing evidence. Owner profile only (gated upstream)."""
    t0 = time.monotonic()
    try:
        proc = subprocess.run(command, cwd=str(cwd) if cwd else None,
                              capture_output=True, text=True,
                              timeout=timeout_s, shell=True)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "TIMEOUT: process timeout",
                "exit_code": None}
    except OSError as e:
        return {"ok": False, "error": f"launch failed: {e}", "exit_code": None}
    return {"ok": proc.returncode == 0, "command": command,
            "cwd": str(cwd or Path.cwd()),
            "exit_code": proc.returncode,
            "stdout": (proc.stdout or "")[:8000],
            "stderr": (proc.stderr or "")[:8000],
            "duration_s": round(time.monotonic() - t0, 3),
            "pid": None}


def _remember_reaped(pid: int, exit_code: int | None) -> None:
    with _PROC_LOCK:
        _REAPED[int(pid)] = exit_code
        _REAPED.move_to_end(int(pid))
        while len(_REAPED) > _REAPED_MAX:
            _REAPED.popitem(last=False)


def _reaped_info(pid: int) -> tuple[bool, int | None]:
    with _PROC_LOCK:
        key = int(pid)
        if key in _REAPED:
            return True, _REAPED[key]
    return False, None


def _tracked_child(pid: int) -> subprocess.Popen | None:
    with _PROC_LOCK:
        return _CHILDREN.get(int(pid))


def _untrack_child(pid: int) -> None:
    with _PROC_LOCK:
        _CHILDREN.pop(int(pid), None)


def _peek_exited_unreaped(pid: int) -> bool:
    """True when our tracked child exited but its status is unreaped.

    Uses waitid(WNOWAIT) so the child stays a zombie (state
    ``exited_unreaped``) for the caller to observe/reap; returns False on
    platforms without that facility (the child is then reaped via Popen).
    """
    if not all(hasattr(os, name) for name in
               ("waitid", "WNOWAIT", "P_PID", "WEXITED", "WNOHANG")):
        return False
    try:
        info = os.waitid(os.P_PID, int(pid),
                         os.WEXITED | os.WNOHANG | os.WNOWAIT)
    except (ChildProcessError, OSError, ValueError):
        return False
    return bool(info is not None and info.si_pid == int(pid))


def _posix_untracked_state(pid: int) -> str:
    """State of a PID this module does not own: running / zombie / exited.

    Never reaps or signals: an untracked PID has no verified identity here.
    """
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return "exited"
    except PermissionError:
        return "running"  # exists but not ours; do not inspect further
    except OSError:
        return "exited"
    # A zombie still answers kill(pid, 0) but is no longer running. Reading
    # state is observation only; no waitpid is performed on non-children.
    try:
        stat = Path(f"/proc/{int(pid)}/stat")
        if stat.exists():
            data = stat.read_text(encoding="utf-8", errors="replace")
            state = data.rsplit(")", 1)[1].split()[0]
            if state == "Z":
                return "zombie"
    except (OSError, IndexError):
        pass
    try:
        r = subprocess.run(["ps", "-o", "stat=", "-p", str(int(pid))],
                           capture_output=True, text=True, timeout=5,
                           shell=False)
        st = (r.stdout or "").strip()
        if st.startswith("Z"):
            return "zombie"
    except (OSError, subprocess.TimeoutExpired):
        pass
    return "running"


def spawn(command: str, cwd: str | Path | None = None) -> dict[str, Any]:
    """Launch a detached process, returning its real PID."""
    try:
        proc = subprocess.Popen(command, cwd=str(cwd) if cwd else None,
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, shell=True)
    except OSError as e:
        raise ProcError(f"spawn failed: {e}")
    if os.name != "nt":
        # Retain the Popen handle for our own child so status/terminate/wait
        # operate on the verified child object, never merely on a PID number.
        with _PROC_LOCK:
            _CHILDREN[proc.pid] = proc
    return {"ok": True, "pid": proc.pid, "command": command}


def proc_status(pid: int) -> dict[str, Any]:
    pid = int(pid)
    if os.name == "nt":
        try:
            p = subprocess.run(["tasklist", "/FI", f"PID eq {pid}",
                                "/FO", "CSV", "/NH"],
                               capture_output=True, text=True, timeout=15,
                               shell=False)
            alive = str(pid) in p.stdout
        except (OSError, subprocess.TimeoutExpired):
            alive = False
        return {"ok": True, "pid": pid, "alive": alive}
    child = _tracked_child(pid)
    if child is not None:
        # Our own child: distinguish running, exited-unreaped and exited.
        if _peek_exited_unreaped(pid):
            return {"ok": True, "pid": pid, "alive": False,
                    "state": "exited_unreaped", "tracked": True}
        rc = child.poll()  # reaps our own child if it has exited
        if rc is None:
            return {"ok": True, "pid": pid, "alive": True,
                    "state": "running", "tracked": True}
        _untrack_child(pid)
        _remember_reaped(pid, rc)
        return {"ok": True, "pid": pid, "alive": False,
                "state": "exited", "exit_code": rc, "tracked": True}
    known, code = _reaped_info(pid)
    if known:
        return {"ok": True, "pid": pid, "alive": False,
                "state": "exited", "exit_code": code, "tracked": True}
    state = _posix_untracked_state(pid)
    return {"ok": True, "pid": pid, "alive": state == "running",
            "state": state}


def terminate(pid: int) -> dict[str, Any]:
    """Terminate an owner-authorized process. OS permissions still apply.

    For a child this runtime spawned on POSIX the retained Popen handle is
    used (signal via handle + bounded wait + reap), so a reused PID can never
    be signalled. Untracked PIDs keep the original owner-mode behaviour.
    """
    pid = int(pid)
    try:
        if os.name == "nt":
            p = subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                               capture_output=True, text=True, timeout=20,
                               shell=False)
            return {"ok": p.returncode == 0, "pid": pid,
                    "output": (p.stdout or p.stderr or "")[:1000]}
        child = _tracked_child(pid)
        if child is not None:
            if _peek_exited_unreaped(pid):
                rc = child.poll()
                _untrack_child(pid)
                _remember_reaped(pid, rc)
                return {"ok": True, "pid": pid, "state": "exited",
                        "exit_code": rc, "tracked": True}
            if child.poll() is None:
                child.terminate()  # SIGTERM through the handle we own
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    try:
                        child.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        return {"ok": False, "pid": pid,
                                "error": "terminate failed: child did not exit"}
            rc = child.poll()
            _untrack_child(pid)
            _remember_reaped(pid, rc)
            return {"ok": True, "pid": pid, "state": "terminated",
                    "exit_code": rc, "tracked": True}
        os.kill(pid, _signal.SIGTERM)
        return {"ok": True, "pid": pid, "state": "signalled"}
    except (OSError, ProcessLookupError) as e:
        return {"ok": False, "error": f"terminate failed: {e}"}


def wait_for(pid: int, timeout_s: int = 60) -> dict[str, Any]:
    pid = int(pid)
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout_s:
        status = proc_status(pid)
        if not status.get("alive"):
            state = status.get("state")
            exit_code = status.get("exit_code")
            child = _tracked_child(pid)
            if child is not None:
                # Reap the child we spawned so no zombie is left behind.
                rc = child.poll()
                if rc is None:
                    time.sleep(0.1)
                    continue
                _untrack_child(pid)
                _remember_reaped(pid, rc)
                state, exit_code = "exited", rc
            return {"ok": True, "pid": pid, "exited": True,
                    "state": state, "exit_code": exit_code,
                    "duration_s": round(time.monotonic() - t0, 3)}
        time.sleep(0.1)
    return {"ok": False, "pid": pid, "exited": False,
            "error": "TIMEOUT waiting for process"}
