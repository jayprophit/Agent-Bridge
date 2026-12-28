"""Result-only pytest diagnostics for M1D live-loopback lifecycle timing.

This plugin does not alter assertions, timeouts, service behavior or return
values. It records bounded monotonic durations and process/socket cleanup for
the unchanged IDE integration suite. No service logs or request bodies are
retained.
"""
from __future__ import annotations

import json
import os
import socket
import threading
import time
import urllib.request
from pathlib import Path

_OUT = Path(os.environ.get("M1D_LIFECYCLE_FILE", "m1d-lifecycle.jsonl"))
_LOCK = threading.Lock()
_CURRENT = ""
_COUNT = 0
_LIMIT = 6000


def _emit(kind: str, **fields) -> None:
    global _COUNT
    with _LOCK:
        if _COUNT >= _LIMIT:
            return
        _COUNT += 1
        _OUT.parent.mkdir(parents=True, exist_ok=True)
        row = {"kind": kind, "test": _CURRENT, "monotonic": time.monotonic(), **fields}
        with _OUT.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(row, separators=(",", ":")) + "\n")


def pytest_runtest_logstart(nodeid, location):
    global _CURRENT
    _CURRENT = nodeid
    _emit("test_start")


def pytest_runtest_logfinish(nodeid, location):
    _emit("test_finish")
    global _CURRENT
    _CURRENT = ""


def _alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _descendants(pid: int | None) -> list[dict]:
    if not pid:
        return []
    try:
        import psutil
        proc = psutil.Process(pid)
        return [{"pid": child.pid, "name": child.name()[:80]}
                for child in proc.children(recursive=True)[:20]]
    except Exception:
        return []


def _socket_open(endpoint: str) -> bool | None:
    try:
        host_port = endpoint.rsplit("://", 1)[-1]
        host, port = host_port.rsplit(":", 1)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.25)
            return sock.connect_ex((host, int(port))) == 0
    except Exception:
        return None


def pytest_configure(config):
    # Import after the IDE checkout has been placed on sys.path by pytest.
    from integration.bridge_service import BridgeService

    for method_name in ("start", "start_injected"):
        original = getattr(BridgeService, method_name)

        def wrapped(self, *args, __original=original, __name=method_name, **kwargs):
            started = time.monotonic()
            _emit("service_method_start", method=__name)
            try:
                result = __original(self, *args, **kwargs)
                proc = self.proc
                _emit("service_method_finish", method=__name,
                      duration_s=round(time.monotonic() - started, 6),
                      outcome="returned", pid=getattr(proc, "pid", None),
                      child_alive=_alive(getattr(proc, "pid", None)),
                      endpoint=str(result))
                return result
            except BaseException as exc:
                proc = self.proc
                _emit("service_method_finish", method=__name,
                      duration_s=round(time.monotonic() - started, 6),
                      outcome="raised", exception=type(exc).__name__,
                      pid=getattr(proc, "pid", None),
                      child_alive=_alive(getattr(proc, "pid", None)))
                raise

        setattr(BridgeService, method_name, wrapped)

    original_stop = BridgeService.stop

    def stop(self):
        proc = self.proc
        pid = getattr(proc, "pid", None)
        endpoint = str(getattr(self.config, "endpoint", ""))
        before = _descendants(pid)
        started = time.monotonic()
        _emit("service_stop_start", pid=pid, child_alive=_alive(pid),
              descendants=before, socket_open=_socket_open(endpoint))
        try:
            return original_stop(self)
        finally:
            _emit("service_stop_finish", pid=pid,
                  duration_s=round(time.monotonic() - started, 6),
                  child_alive=_alive(pid), descendants=_descendants(pid),
                  socket_open=_socket_open(endpoint))

    BridgeService.stop = stop

    original_urlopen = urllib.request.urlopen

    def urlopen(url, *args, **kwargs):
        raw = getattr(url, "full_url", url)
        text = str(raw)
        track = text.startswith("http://127.0.0.1:")
        started = time.monotonic()
        try:
            response = original_urlopen(url, *args, **kwargs)
            if track:
                path = "/" + text.split("/", 3)[3] if text.count("/") >= 3 else "/"
                _emit("loopback_request", path=path.split("?", 1)[0],
                      duration_s=round(time.monotonic() - started, 6),
                      outcome="returned", status=getattr(response, "status", None))
            return response
        except BaseException as exc:
            if track:
                path = "/" + text.split("/", 3)[3] if text.count("/") >= 3 else "/"
                _emit("loopback_request", path=path.split("?", 1)[0],
                      duration_s=round(time.monotonic() - started, 6),
                      outcome="raised", exception=type(exc).__name__)
            raise

    urllib.request.urlopen = urlopen
