"""Bounded M1J verification runner (repeated runs, honest counters, skips).

Runs explicitly named offline test targets N times under a hard per-run
timeout, records per-run PASS/FAIL/ERROR/SKIP counters plus the identity and
reason of every skipped test and the message of every failure, and verifies
the M1I-relevant source set is unchanged before and after every run. The
repetition count is declared up front and *every* repetition must be clean:
a single failing run fails the job. It never edits tests or production source
and never retries to manufacture green.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import signal
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / ".ci" / "m1j"
VERIFIED = [
    "device/hardware_profiler.py",
    "device/device_profiler.py",
    "proc.py",
    "progress.py",
    "sysinfo.py",
    "net.py",
    "tests/test_node_transport.py",
    "tests/test_m1i_portability.py",
    "tests/test_app_registry.py",
    "tests/test_ocr_stt_image.py",
    "tests/test_owner_activation.py",
    "tests/test_v090_phase1.py",
    "tests/test_supervised_workers.py",
    "tests/test_actions_intake.py",
    "tests/test_action_id_uniqueness.py",
    "tests/test_recovery_privacy.py",
    "tests/test_evidence_integrity.py",
    "tests/test_untrusted_input.py",
    "tests/test_cross_process_state.py",
    "tests/test_external_approvals.py",
    "tests/test_m1c_policy_evidence.py",
    "tests/test_realtime.py",
    "tests/test_actions_intake_mutations.py",
    "ci/m1j_proof.py",
    "ci/m1j_repro.py",
    "tests/test_terminal_api.py",
    "tests/test_supervised_workers.py",
]


def _stop(proc: subprocess.Popen) -> None:
    # The process may already have completed normally (success or failure).
    # Never signal a reaped/exited PID: on macOS a reused PID/group can raise
    # PermissionError and mask the real test result.
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=10, check=False)
    else:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            try:
                proc.terminate()
            except ProcessLookupError:
                pass
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        if os.name != "nt":
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
        else:
            proc.kill()
        proc.wait(timeout=5)


def _parse_junit(xml: Path) -> list[dict]:
    out = []
    for case in ET.parse(xml).getroot().iter("testcase"):
        failed = case.find("failure")
        errored = case.find("error")
        skipped = case.find("skipped")
        status = ("FAIL" if failed is not None else
                  "ERROR" if errored is not None else
                  "SKIP" if skipped is not None else "PASS")
        node = f"{case.get('classname', '')}::{case.get('name', '')}"
        message = ""
        if failed is not None or errored is not None:
            message = ((failed if failed is not None else errored)
                       .get("message") or "")[:300]
        elif skipped is not None:
            message = (skipped.get("message") or "")[:220]
        out.append({"node": node, "status": status, "message": message,
                    "time_s": round(float(case.get("time") or 0.0), 3)})
    return out


def _hashes() -> dict[str, str]:
    return {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest()
            for p in VERIFIED if (ROOT / p).exists()}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    ap.add_argument("--bound-s", type=int, default=600,
                    help="hard timeout for each individual run")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--marker", default="",
                    help="pytest -m marker expression (e.g. 'not slow')")
    ap.add_argument("targets", nargs="+")
    args = ap.parse_args()
    if args.repeat < 1:
        raise SystemExit("--repeat must be >= 1")
    OUT.mkdir(parents=True, exist_ok=True)
    for target in args.targets:
        if not (ROOT / target).exists():
            raise SystemExit(f"missing target: {target}")

    initial = _hashes()
    runs: list[dict] = []
    all_ok = True
    total_started = time.monotonic()
    for run in range(1, args.repeat + 1):
        before = _hashes()
        xml = OUT / f"{args.label}.run{run}.xml"
        raw = OUT / f"{args.label}.run{run}.raw"
        extra = ["-m", args.marker] if args.marker else []
        cmd = [sys.executable, "-m", "pytest", *extra, *args.targets,
               "-q", "--no-header", "-p", "no:cacheprovider",
               "--junitxml=" + str(xml)]
        started = time.monotonic()
        with raw.open("wb") as handle:
            proc = subprocess.Popen(
                cmd, cwd=str(ROOT), stdout=handle, stderr=subprocess.STDOUT,
                **({"start_new_session": True} if os.name != "nt" else {}))
        timed_out = False
        try:
            rc = proc.wait(timeout=args.bound_s)
        except subprocess.TimeoutExpired:
            rc = None
            timed_out = True
        finally:
            _stop(proc)
        elapsed = round(time.monotonic() - started, 3)

        cases = _parse_junit(xml) if xml.exists() else []
        counts = {s: sum(c["status"] == s for c in cases)
                  for s in ("PASS", "FAIL", "ERROR", "SKIP")}
        unchanged = before == _hashes() and _hashes() == initial
        failed_cases = [c["node"] for c in cases if c["status"] == "FAIL"]
        error_cases = [c["node"] for c in cases if c["status"] == "ERROR"]
        failure_messages = {c["node"]: c["message"] for c in cases
                            if c["status"] in ("FAIL", "ERROR")}
        skip_details = [{"node": c["node"], "reason": c["message"]}
                        for c in cases if c["status"] == "SKIP"]
        text = raw.read_text(errors="replace") if raw.exists() else ""
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        tail = lines[-1][:400] if lines else ""
        ok_run = (not timed_out and rc == 0 and len(cases) > 0
                  and counts.get("FAIL", 1) == 0
                  and counts.get("ERROR", 1) == 0 and unchanged)
        runs.append({"run": run, "elapsed_s": elapsed, "timed_out": timed_out,
                     "exit_code": rc, "case_count": len(cases),
                     "counts": counts if cases else None,
                     "sources_unchanged": unchanged, "ok": ok_run,
                     "failed_cases": failed_cases + error_cases,
                     "failure_messages": failure_messages,
                     "skip_details": skip_details,
                     "raw_tail": tail})
        try:
            xml.unlink()
            raw.unlink()
        except OSError:
            pass
        if not ok_run:
            all_ok = False
            break

    total_elapsed = round(time.monotonic() - total_started, 3)
    agg = {s: sum((r["counts"] or {}).get(s, 0) for r in runs)
           for s in ("PASS", "FAIL", "ERROR", "SKIP")}
    summary = {"kind": "M1J-verification", "label": args.label,
               "targets": args.targets, "marker": args.marker,
               "repeat_requested": args.repeat,
               "runs_completed": len(runs),
               "runs_passed": sum(1 for r in runs if r["ok"]),
               "bound_s_per_run": args.bound_s,
               "total_elapsed_s": total_elapsed,
               "aggregate_counts": agg,
               "sources_unchanged": all(r["sources_unchanged"] for r in runs),
               "runs": runs, "ok": all_ok and len(runs) == args.repeat}
    (OUT / f"{args.label}.summary.json").write_text(
        json.dumps(summary, indent=1) + "\n", encoding="utf-8")
    print("::notice title=M1J verification::" +
          json.dumps({k: v for k, v in summary.items() if k != "runs"},
                     separators=(",", ":")), flush=True)
    for r in runs:
        print("M1J-RUN " + json.dumps(
            {k: v for k, v in r.items() if k != "skip_details"},
            separators=(",", ":")), flush=True)
        for sk in r["skip_details"]:
            print("M1J-SKIP " + json.dumps(sk, separators=(",", ":")),
                  flush=True)
    print("RESULT:", "PASS" if summary["ok"] else "FAIL", args.label,
          f"runs={len(runs)}/{args.repeat}", json.dumps(agg),
          f"elapsed_s={total_elapsed}", flush=True)
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
