"""Bounded comparative diagnosis of the unchanged 48-case IDE suite.

The suite and assertions come from the pinned IDE checkout. Raw output is
private and deleted; retained evidence is case identity/status/time, lifecycle
method timing, loopback request timing and process/socket cleanup only.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import platform
import re
import signal
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IDE = ROOT / ".ci" / "ide" / "workspace"
OUT = ROOT / ".ci" / "m1d-sanitized"
PRIVATE = ROOT / ".ci" / "m1d-private"
CORE = ["aether_policy_bridge.py", "executor.py", "bridge.py", "actions.py", "runtime.py"]


def _hashes(folder: Path, paths: list[Path | str]) -> dict[str, str]:
    return {str(p): hashlib.sha256((folder / p).read_bytes()).hexdigest() for p in paths}


def _stop(proc: subprocess.Popen) -> None:
    if os.name == "nt":
        if proc.poll() is None:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=10, check=False)
    else:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        if os.name != "nt":
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        else:
            proc.kill()
        proc.wait(timeout=5)


def _parse_junit(xml: Path) -> list[dict]:
    cases = []
    for case in ET.parse(xml).getroot().iter("testcase"):
        status = "FAIL" if case.find("failure") is not None else \
                 "ERROR" if case.find("error") is not None else \
                 "SKIP" if case.find("skipped") is not None else "PASS"
        row = {"class": case.get("classname"), "name": case.get("name"),
               "status": status, "time_s": float(case.get("time") or 0.0)}
        for tag in ("failure", "error", "skipped"):
            node = case.find(tag)
            if node is not None:
                detail = node.text or ""
                row["exception_type"] = re.sub("[^A-Za-z0-9_.]", "", node.get("type", ""))[:80]
                row["detail_sha256"] = hashlib.sha256(detail.encode()).hexdigest()
        cases.append(row)
    return cases


def _summarize_lifecycle(path: Path) -> dict:
    rows = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
    methods = [r for r in rows if r["kind"] == "service_method_finish"]
    stops = [r for r in rows if r["kind"] == "service_stop_finish"]
    requests = [r for r in rows if r["kind"] == "loopback_request"]
    by_method: dict[str, list[float]] = {}
    for row in methods:
        by_method.setdefault(row["method"], []).append(row["duration_s"])
    by_path: dict[str, list[float]] = {}
    for row in requests:
        by_path.setdefault(row["path"], []).append(row["duration_s"])
    def stats(values: list[float]) -> dict:
        return {"count": len(values), "total_s": round(sum(values), 6),
                "min_s": round(min(values), 6), "max_s": round(max(values), 6),
                "mean_s": round(sum(values) / len(values), 6)}
    return {
        "event_count": len(rows),
        "service_methods": {name: stats(values) for name, values in by_method.items()},
        "service_stops": stats([r["duration_s"] for r in stops]) if stops else {"count": 0},
        "stop_cleanup": [{k: r.get(k) for k in
                          ("test", "pid", "duration_s", "child_alive", "descendants", "socket_open")}
                         for r in stops],
        "loopback_paths": {name: stats(values) for name, values in by_path.items()},
        "slow_loopback_requests": [{k: r.get(k) for k in
                                    ("test", "path", "duration_s", "outcome", "status", "exception")}
                                   for r in requests if r["duration_s"] >= 1.0],
    }


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    PRIVATE.mkdir(parents=True, exist_ok=True)
    ide_paths = [p.relative_to(IDE) for p in (IDE / "integration").rglob("*.py")]
    verified = CORE + ["tests/test_m1c_policy_evidence.py", "ci/m1c_verify.py",
                       "ci/m1c_progress.py", "ci/m1c_expected_ide_cases.json",
                       "requirements-lock.txt"]
    source_before = _hashes(ROOT, verified)
    ide_before = _hashes(IDE, ide_paths)
    tree = subprocess.run(["git", "-C", str(IDE.parent), "rev-parse", "HEAD:workspace/integration"],
                          capture_output=True, text=True, check=True, timeout=15).stdout.strip()
    if tree != "65454c006de82e92b9977ceb536c8800d956ebf3":
        raise RuntimeError("UNCHANGED_IDE_TREE_REQUIRED")

    xml = PRIVATE / "ide.xml"
    lifecycle = PRIVATE / "lifecycle.jsonl"
    raw = PRIVATE / "pytest-output.txt"
    env = os.environ.copy()
    env["AGENT_BRIDGE_ROOT"] = str(ROOT)
    env["PYTHONPATH"] = str(ROOT / "ci")
    env["M1D_LIFECYCLE_FILE"] = str(lifecycle)
    args = [sys.executable, "-m", "pytest", "integration/tests", "-q",
            "-p", "no:cacheprovider", "-p", "m1d_lifecycle",
            "--junitxml=" + str(xml)]
    started = time.monotonic()
    with raw.open("wb") as handle:
        proc = subprocess.Popen(args, cwd=IDE, env=env, stdout=handle,
                                stderr=subprocess.STDOUT,
                                **({"start_new_session": True} if os.name != "nt" else {}))
    timed_out = False
    try:
        rc = proc.wait(timeout=1200)
    except subprocess.TimeoutExpired:
        rc = None
        timed_out = True
    finally:
        _stop(proc)
    elapsed = round(time.monotonic() - started, 6)

    cases = _parse_junit(xml) if xml.exists() else []
    counts = {status: sum(c["status"] == status for c in cases)
              for status in ("PASS", "FAIL", "ERROR", "SKIP")}
    expected = json.loads((ROOT / "ci" / "m1c_expected_ide_cases.json").read_text())
    actual = [".".join(c["class"].split(".")[-2:]) + "::" + c["name"] for c in cases]
    identities_ok = sorted(actual) == expected and len(set(actual)) == 48
    unchanged = source_before == _hashes(ROOT, verified) and ide_before == _hashes(IDE, ide_paths)
    environment = {"os": platform.system(), "release": platform.release(),
                   "machine": platform.machine(), "python": platform.python_version(),
                   "image_os": os.environ.get("ImageOS"),
                   "image_version": os.environ.get("ImageVersion"),
                   "head_sha": os.environ.get("GITHUB_SHA"), "ide_tree": tree}
    result = {"kind": "M1D-macos-diagnosis", "environment": environment,
              "exit_code": rc, "timed_out": timed_out, "elapsed_s": elapsed,
              "counts": counts if cases else None, "case_count": len(cases),
              "identities_match": identities_ok, "sources_unchanged": unchanged,
              "cases": cases, "lifecycle": _summarize_lifecycle(lifecycle)}
    (OUT / "diagnostic.json").write_text(json.dumps(result, indent=2) + "\n")
    print("::notice title=M1D diagnostic::" + json.dumps(
        {k: v for k, v in result.items() if k not in ("cases", "lifecycle")},
        separators=(",", ":")), flush=True)
    packet = json.dumps(result, separators=(",", ":")).encode()
    digest = hashlib.sha256(packet).hexdigest()
    packed = base64.b64encode(zlib.compress(packet, 9)).decode()
    chunks = [packed[n:n + 3400] for n in range(0, len(packed), 3400)]
    if len(chunks) > 7:
        raise RuntimeError("DIAGNOSTIC_NOTICE_BUDGET_EXCEEDED")
    for index, data in enumerate(chunks):
        print("::notice title=M1D diagnostic::" + json.dumps(
            {"kind": "M1D-diagnostic-chunk", "index": index,
             "total": len(chunks), "sha256": digest, "data": data},
            separators=(",", ":")), flush=True)
    for path in (xml, lifecycle, raw):
        try:
            path.unlink()
        except OSError:
            pass
    return 0 if (not timed_out and rc == 0 and counts ==
                 {"PASS": 48, "FAIL": 0, "ERROR": 0, "SKIP": 0}
                 and identities_ok and unchanged) else 1


if __name__ == "__main__":
    raise SystemExit(main())
