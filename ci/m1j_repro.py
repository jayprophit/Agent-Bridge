"""M1J read-only terminal HTTP framing and connection-shutdown diagnostics.

Runs against the real in-process Agent-Bridge service (no repository
mutation, no external network):

1. Request-framing observation for the old test helper (GET with body
   ``b"{}"``) versus the corrected helper (GET without body) and POST.
2. Raw-socket probes against the real HTTP/1.0 ``Connection: close`` server:
   GET without body, GET with body, POST with body; each read to EOF and
   classified as clean EOF or a socket error (e.g. ConnectionResetError).
3. Repeated urllib probes: 60 old-style GET-with-body requests and 60
   GET-without-body control requests against ``/v1/terminal/sessions``.
4. Test inventory for ``tests/test_m1i_portability.py`` and
   ``tests/test_terminal_api.py`` (source ``def test_`` count and pytest
   ``--collect-only`` count).

Writes ``.ci/m1j/repro-<system>.json`` and prints compact result lines;
always exits 0 because this job records evidence and never gates the fix.
"""
from __future__ import annotations

import json
import platform
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / ".ci" / "m1j"


def _framing_observation() -> dict:
    def describe(method, data):
        req = urllib.request.Request(
            f"http://127.0.0.1:9/example", data=data, method=method,
            headers={"Content-Type": "application/json"})
        return {"method": method, "data_bytes": len(req.data) if req.data else 0,
                "headers": sorted(k for k, _ in req.header_items())}
    return {
        "old_helper_get": describe("GET", b"{}"),
        "fixed_helper_get": describe("GET", None),
        "old_helper_post": describe("POST", b"{}"),
        "fixed_helper_post_with_body": describe("POST", b'{"a": 1}'),
    }


def _collect_inventory() -> dict:
    out = {}
    for rel in ("tests/test_m1i_portability.py", "tests/test_terminal_api.py"):
        src = (ROOT / rel).read_text(encoding="utf-8")
        methods = re.findall(r"^\s+def (test_\w+)\(", src, re.MULTILINE)
        r = subprocess.run([sys.executable, "-m", "pytest", rel,
                            "--collect-only", "-q", "--no-header",
                            "-p", "no:cacheprovider"],
                           cwd=str(ROOT), capture_output=True, text=True,
                           timeout=180)
        nodes = [ln.strip() for ln in (r.stdout or "").splitlines()
                 if "::test_" in ln]
        out[rel] = {"source_test_methods": len(methods),
                    "source_test_names": methods,
                    "pytest_collected": len(nodes),
                    "collect_exit_code": r.returncode}
    return out


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(ROOT))
    from runtime import AgentRuntime, RuntimeConfig
    from service import serve

    tmp = Path(tempfile.mkdtemp(prefix="m1j_repro_"))
    srv = None
    result = {"kind": "M1J-terminal-http-reproduction",
              "platform": platform.platform(), "system": platform.system(),
              "python": platform.python_version(),
              "framing": _framing_observation(), "inventory": {}}
    try:
        rt = AgentRuntime(RuntimeConfig(allowed_workspace_roots=[str(tmp)]))
        srv = serve(rt, "127.0.0.1", 0)
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()

        def raw(method, path, body=b""):
            s = socket.create_connection(("127.0.0.1", port), timeout=5)
            head = (f"{method} {path} HTTP/1.1\r\n"
                    f"Host: 127.0.0.1:{port}\r\n"
                    "Content-Type: application/json\r\n")
            if body:
                head += f"Content-Length: {len(body)}\r\n"
            s.sendall((head + "Connection: close\r\n\r\n").encode() + body)
            chunks = b""
            error = None
            try:
                while True:
                    chunk = s.recv(4096)
                    if not chunk:
                        break
                    chunks += chunk
            except OSError as exc:
                error = f"{type(exc).__name__}:{getattr(exc, 'errno', None)}"
            finally:
                s.close()
            first = chunks.split(b"\r\n", 1)[0].decode("latin1")
            return {"bytes": len(chunks), "status_line": first,
                    "clean_eof": error is None, "error": error}

        result["raw_probes"] = {
            "get_no_body": raw("GET", "/v1/terminal/sessions"),
            "get_with_body": raw("GET", "/v1/terminal/sessions", b"{}"),
            "post_with_body": raw("POST", "/v1/terminal/sessions", b"{}"),
        }

        def urllib_probe(with_body: bool) -> str:
            data = b"{}" if with_body else None
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/v1/terminal/sessions",
                data=data, method="GET",
                headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=10) as resp:
                    resp.read()
                return f"ok:{resp.status}"
            except urllib.error.HTTPError as exc:
                detail = exc.read()[:120].decode("utf-8", "replace")
                return f"HTTP:{exc.code}:{detail}"
            except Exception as exc:  # noqa: BLE001
                return f"{type(exc).__name__}:{getattr(exc, 'errno', None)}"

        result["urllib_old_get_with_body_x60"] = dict(
            Counter(urllib_probe(True) for _ in range(60)))
        result["urllib_get_no_body_x60"] = dict(
            Counter(urllib_probe(False) for _ in range(60)))
        result["inventory"] = _collect_inventory()
    finally:
        if srv is not None:
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:
                pass
        shutil.rmtree(tmp, ignore_errors=True)

    path = OUT / f"repro-{platform.system().lower()}.json"
    path.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    brief = {k: result[k] for k in
             ("kind", "system", "python", "raw_probes",
              "urllib_old_get_with_body_x60", "urllib_get_no_body_x60")}
    brief["inventory_counts"] = {
        k: {"source_test_methods": v["source_test_methods"],
            "pytest_collected": v["pytest_collected"]}
        for k, v in result["inventory"].items()}
    print("::notice title=M1J terminal HTTP reproduction::" +
          json.dumps(brief, separators=(",", ":")), flush=True)
    print("REPRO", result["system"],
          "raw_get_no_body_clean=", result["raw_probes"]["get_no_body"]["clean_eof"],
          "raw_get_with_body_clean=", result["raw_probes"]["get_with_body"]["clean_eof"],
          "raw_get_with_body_error=", result["raw_probes"]["get_with_body"]["error"],
          "old_get_with_body=", result["urllib_old_get_with_body_x60"],
          "get_no_body=", result["urllib_get_no_body_x60"], flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
