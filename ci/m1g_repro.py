"""M1G read-only reproduction of the two reliability defects on M1F base.

The M1G verification workflow checks out this branch and then restores
``voice/realtime.py``, ``tests/test_realtime.py`` and
``tests/test_recovery_privacy.py`` from the M1F base commit
``cb4785693aefd5d94cf0a871722c36b062f0d9e1`` (unmodified base sources)
before running this script. It never edits repository files. It records
what the base sources actually do:

1. ``tests/test_realtime.py`` repeated 5 times (rounding of a positive
   microsecond-scale TTFT to 0.0: intermittent failure);
2. ``tests/test_recovery_privacy.py::TestRestartBoundary`` repeated 5
   times (raw ``bind()`` of the just-closed port with TIME_WAIT entries:
   intermittent EADDRINUSE on Linux/macOS);
3. a deterministic loopback probe: after a real HTTP exchange and server
   shutdown, compare a plain ``bind()``, a connect attempt and a
   ``SO_REUSEADDR`` rebind.

It writes evidence under ``.ci/m1g/`` and always exits 0: this job records
base behaviour and never gates the fixed candidate.
"""
from __future__ import annotations

import json
import platform
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / ".ci" / "m1g"
BASE = "cb4785693aefd5d94cf0a871722c36b062f0d9e1"
REPEAT = 5


def _pytest(target: str, label: str, index: int) -> dict:
    xml = OUT / f"repro-{label}-{index}.xml"
    cmd = [sys.executable, "-m", "pytest", target, "-q", "--no-header",
           "-p", "no:cacheprovider", "--junitxml=" + str(xml)]
    started = time.monotonic()
    try:
        proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True,
                              text=True, timeout=180)
        rc = proc.returncode
        out = proc.stdout + proc.stderr
    except subprocess.TimeoutExpired:
        rc = None
        out = "TIMEOUT"
    elapsed = round(time.monotonic() - started, 3)
    cases = []
    if xml.exists():
        for case in ET.parse(xml).getroot().iter("testcase"):
            failing = case.find("failure")
            if failing is None:
                failing = case.find("error")
            cases.append({
                "node": f"{case.get('classname', '')}::{case.get('name', '')}",
                "status": ("FAIL" if case.find("failure") is not None else
                           "ERROR" if case.find("error") is not None else
                           "SKIP" if case.find("skipped") is not None else
                           "PASS"),
                "message": ((failing.get("message") or "")[:200]
                            if failing is not None else ""),
            })
    counts = {s: sum(c["status"] == s for c in cases)
              for s in ("PASS", "FAIL", "ERROR", "SKIP")}
    lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
    try:
        xml.unlink()
    except OSError:
        pass
    return {"iteration": index, "target": target, "exit_code": rc,
            "elapsed_s": elapsed, "counts": counts,
            "failing": [c for c in cases if c["status"] != "PASS"],
            "tail": lines[-1][:300] if lines else ""}


def _socket_probe() -> dict:
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class H(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            body = b'{"ok": true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    srv.daemon_threads = True
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    statuses = []
    try:
        for _ in range(2):
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/",
                                        timeout=5) as r:
                statuses.append(r.status)
    finally:
        srv.shutdown()
        srv.server_close()
        th.join(5)
    result = {"port": port, "http_statuses": statuses,
              "thread_alive": th.is_alive(),
              "listen_socket_fileno": srv.socket.fileno(),
              "client_got_reuseaddr_on_server":
                  bool(getattr(ThreadingHTTPServer, "allow_reuse_address", 0))}
    try:
        with socket.socket() as s:
            s.bind(("127.0.0.1", port))
        result["plain_bind_after_close"] = "OK"
    except OSError as exc:
        result["plain_bind_after_close"] = (
            f"{type(exc).__name__} errno={exc.errno}: {exc}")
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=2.0):
            result["connect_after_close"] = "ACCEPTED"
    except OSError as exc:
        result["connect_after_close"] = f"{type(exc).__name__} errno={exc.errno}"
    try:
        again = ThreadingHTTPServer(("127.0.0.1", port), H)
        result["rebind_with_allow_reuse_address"] = "OK"
        again.server_close()
    except OSError as exc:
        result["rebind_with_allow_reuse_address"] = (
            f"{type(exc).__name__} errno={exc.errno}: {exc}")
    return result


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    realtime = [_pytest("tests/test_realtime.py", "realtime", i)
                for i in range(1, REPEAT + 1)]
    recovery = [_pytest(
        "tests/test_recovery_privacy.py::TestRestartBoundary", "recovery", i)
        for i in range(1, REPEAT + 1)]
    probe = _socket_probe()
    result = {
        "kind": "M1G-base-reproduction",
        "base": BASE,
        "base_restored_files": ["voice/realtime.py", "tests/test_realtime.py",
                                "tests/test_recovery_privacy.py"],
        "platform": platform.platform(), "system": platform.system(),
        "machine": platform.machine(), "python": platform.python_version(),
        "repeat": REPEAT,
        "realtime": {"runs": realtime,
                     "runs_rc0": sum(1 for r in realtime if r["exit_code"] == 0),
                     "runs_failed": sum(1 for r in realtime
                                        if r["exit_code"] not in (0, None))},
        "recovery": {"runs": recovery,
                     "runs_rc0": sum(1 for r in recovery if r["exit_code"] == 0),
                     "runs_failed": sum(1 for r in recovery
                                        if r["exit_code"] not in (0, None))},
        "socket_probe": probe,
    }
    (OUT / f"repro-{platform.system().lower()}.json").write_text(
        json.dumps(result, indent=1) + "\n", encoding="utf-8")
    brief = {"kind": result["kind"], "system": result["system"],
             "base": BASE,
             "realtime_runs_failed": result["realtime"]["runs_failed"],
             "recovery_runs_failed": result["recovery"]["runs_failed"],
             "socket_probe": probe}
    print("::notice title=M1G base reproduction::" +
          json.dumps(brief, separators=(",", ":")), flush=True)
    print("REPRO", result["system"],
          "realtime_failed=", result["realtime"]["runs_failed"],
          "of", REPEAT,
          "recovery_failed=", result["recovery"]["runs_failed"],
          "of", REPEAT, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
