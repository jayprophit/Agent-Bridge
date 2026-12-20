"""M1H bounded cross-platform failure triage (diagnostic only, read-only).

Runs each declared failing node id independently under pytest with a hard
per-node timeout, captures the actual outcome, JUnit failure text, first
failing source location and the platform/dependency context, writes
``.ci/m1h/<label>-<system>.json`` and prints one compact line per node.
It never edits repository source or tests and always exits 0: it records
behaviour on the native runner; it does not gate the candidate.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import signal
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / ".ci" / "m1h"

# The 16 distinct node ids that failed on Ubuntu (10) or macOS (16) in the
# M1G fast-suite runs (run 50587577380 jobs 156094145064 / 156094145141).
NODES = [
    "tests/test_app_registry.py::WorkstationSeedTests::test_records_store_placeholders_not_personal_paths",
    "tests/test_ocr_stt_image.py::WindowsOcrTests::test_engine_available",
    "tests/test_ocr_stt_image.py::WindowsOcrTests::test_fixture_roundtrip",
    "tests/test_owner_activation.py::TestAdminAndEstop::test_admin_gate_end_to_end",
    "tests/test_owner_activation.py::TestAdminAndEstop::test_admin_required_without_elevation",
    "tests/test_owner_tools.py::TestProc::test_spawn_status_kill",
    "tests/test_owner_tools.py::TestSysinfo::test_inventory_no_secrets",
    "tests/test_progress_semantic.py::TestProgressTracker::test_normalize_stable",
    "tests/test_v090_phase1.py::TestMachineProfile::test_wsl_detection_mock",
    "tests/test_v090_phase1.py::TestExecutionEnvironments::test_windows_paths_conversion",
    "tests/test_hardware_profiler.py::HardwareProfilerHonestyTests::test_probes_degrade_instead_of_raising",
    "tests/test_node_routing.py::NodeRegistryLocalNodeTests::test_local_owner_node_from_device_profile",
    "tests/test_node_transport.py::HttpsLoopbackTests::test_https_handshake_pairing_delegation",
    "tests/test_node_transport.py::HttpsLoopbackTests::test_tls_version_and_security_mode",
    "tests/test_owner_tools.py::TestNet::test_get_real",
    "tests/test_supervised_workers.py::TestSupervisedLifecycle::test_killed_worker_is_detected_reconciled_and_retried_to_verified",
]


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


def _env_info() -> dict:
    info = {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "system": platform.system(),
        "machine": platform.machine(),
        "sys_platform": sys.platform,
        "os_name": os.name,
    }
    try:
        import ssl
        info["ssl_openssl"] = ssl.OPENSSL_VERSION
    except Exception as exc:  # pragma: no cover
        info["ssl_openssl"] = f"error: {type(exc).__name__}"
    try:
        import psutil
        info["psutil_version"] = getattr(psutil, "__version__", "?")
        info["psutil_has_cpu_freq"] = hasattr(psutil, "cpu_freq")
    except Exception as exc:  # pragma: no cover
        info["psutil_version"] = f"error: {type(exc).__name__}"
    for tool in ("python", "python3", "powershell", "pwsh", "openssl", "bash", "git"):
        info[f"which_{tool}"] = shutil.which(tool)
    ossl = shutil.which("openssl")
    if ossl:
        try:
            r = subprocess.run([ossl, "version"], capture_output=True, text=True,
                               timeout=15)
            info["openssl_version"] = (r.stdout or r.stderr or "").strip()[:200]
        except Exception as exc:  # pragma: no cover
            info["openssl_version"] = f"error: {type(exc).__name__}"
    try:
        r = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(ROOT),
                           capture_output=True, text=True, timeout=15)
        info["git_head"] = r.stdout.strip()
        r = subprocess.run(["git", "diff", "--name-only"], cwd=str(ROOT),
                           capture_output=True, text=True, timeout=15)
        info["git_diff_files"] = len([ln for ln in r.stdout.splitlines() if ln.strip()])
    except Exception as exc:  # pragma: no cover
        info["git_head"] = f"error: {type(exc).__name__}"
    return info


def _run_node(node: str, index: int, bound_s: int) -> dict:
    label = node.replace("/", "_").replace("::", "__")
    xml = OUT / f"node-{index}-{label}.xml"
    cmd = [sys.executable, "-m", "pytest", node, "-q", "--no-header",
           "-p", "no:cacheprovider", "--tb=long", "--junitxml=" + str(xml)]
    started = time.monotonic()
    with open(os.devnull, "wb") as devnull:
        proc = subprocess.Popen(
            cmd, cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            **({"start_new_session": True} if os.name != "nt" else {}))
    timed_out = False
    out_text = ""
    try:
        raw, _ = proc.communicate(timeout=bound_s)
        rc = proc.returncode
        out_text = raw.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        rc = None
        timed_out = True
        _stop(proc)
        try:
            raw = proc.stdout.read() if proc.stdout else b""
            out_text = (raw or b"").decode("utf-8", "replace")
        except Exception:
            out_text = ""
    elapsed = round(time.monotonic() - started, 3)

    rec = {"index": index, "node": node, "exit_code": rc,
           "timed_out": timed_out, "duration_s": elapsed,
           "outcome": None, "error_line": "", "message": "",
           "first_location": "", "failure_text": "",
           "counts": None, "stdout_tail": out_text[-2500:]}
    if xml.exists():
        try:
            root = ET.parse(xml).getroot()
            cases = list(root.iter("testcase"))
            counts = {"PASS": 0, "FAIL": 0, "ERROR": 0, "SKIP": 0}
            for case in cases:
                failure = case.find("failure")
                error = case.find("error")
                if failure is not None:
                    counts["FAIL"] += 1
                    text = (failure.text or "")[-6000:]
                    rec["status"] = "FAIL"
                    rec["message"] = (failure.get("message") or "")[:600]
                    rec["failure_text"] = text
                elif error is not None:
                    counts["ERROR"] += 1
                    text = (error.text or "")[-6000:]
                    rec["status"] = "ERROR"
                    rec["message"] = (error.get("message") or "")[:600]
                    rec["failure_text"] = text
                elif case.find("skipped") is not None:
                    counts["SKIP"] += 1
                    rec["status"] = "SKIP"
                    rec["message"] = (case.find("skipped").get("message") or "")[:300]
                else:
                    counts["PASS"] += 1
                    rec["status"] = "PASS"
            rec["counts"] = counts
            rec["outcome"] = rec.get("status")
            if rec["failure_text"]:
                import re
                locs = re.findall(r"^([^\s:]+\.py):(\d+):", rec["failure_text"],
                                  re.MULTILINE)
                if locs:
                    rec["first_location"] = f"{locs[-1][0]}:{locs[-1][1]}"
                lines = [ln for ln in rec["failure_text"].splitlines() if ln.strip()]
                rec["error_line"] = lines[-1][:500] if lines else ""
            elif rec["outcome"] == "SKIP":
                rec["error_line"] = rec["message"]
        finally:
            try:
                xml.unlink()
            except OSError:
                pass
    else:
        rec["outcome"] = "TIMEOUT" if timed_out else "NO_JUNIT"
    return rec


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    ap.add_argument("--bound-s", type=int, default=300)
    ap.add_argument("--only", default="", help="comma-separated 0-based indices")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    indices = ([int(x) for x in args.only.split(",") if x.strip()]
               if args.only else list(range(len(NODES))))
    env = _env_info()
    records = []
    for i in indices:
        rec = _run_node(NODES[i], i, args.bound_s)
        records.append(rec)
        print("M1H-TEST " + json.dumps({
            "index": i, "node": rec["node"], "outcome": rec["outcome"],
            "exit_code": rec["exit_code"], "counts": rec["counts"],
            "duration_s": rec["duration_s"],
            "first_location": rec["first_location"],
            "error_line": rec["error_line"][:300],
            "message": rec["message"][:300],
        }, separators=(",", ":")), flush=True)
        if rec["failure_text"]:
            tb = rec["failure_text"][-1500:]
            print("M1H-TRACEBACK-BEGIN " + str(i), flush=True)
            print(tb, flush=True)
            print("M1H-TRACEBACK-END " + str(i), flush=True)
    counts = {}
    for rec in records:
        counts[rec["outcome"]] = counts.get(rec["outcome"], 0) + 1
    summary = {
        "kind": "M1H-cross-platform-triage", "label": args.label,
        "env": env, "node_count": len(records), "outcomes": counts,
        "records": records,
    }
    path = OUT / f"{args.label}-{platform.system().lower()}.json"
    path.write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
    print("M1H-SUMMARY " + json.dumps({
        "label": args.label, "system": env["system"], "python": env["python"],
        "outcomes": counts, "env": {k: env.get(k) for k in (
            "platform", "sys_platform", "os_name", "psutil_version",
            "psutil_has_cpu_freq", "ssl_openssl", "openssl_version",
            "which_python", "which_powershell", "which_pwsh", "which_openssl",
            "which_bash", "git_head", "git_diff_files")},
    }, separators=(",", ":")), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
