"""Bounded M1F verification runner.

Runs explicitly named offline tests under a hard timeout, records honest
counters, verifies key repo files are unchanged by the run, and (with
``--expect-mutations N``) reads the per-mutation evidence emitted by the
mutation harness. It never edits tests or production source and never retries
to manufacture green: one bounded invocation per job.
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
OUT = ROOT / ".ci" / "m1f"
VERIFIED = [
    "tests/test_actions_intake_mutations.py",
    "tests/test_actions_intake.py",
    "tests/test_action_id_uniqueness.py",
    "tests/test_recovery_privacy.py",
    "tests/test_evidence_integrity.py",
    "tests/test_untrusted_input.py",
    "tests/test_cross_process_state.py",
    "tests/test_external_approvals.py",
    "tests/test_m1c_policy_evidence.py",
    "actions.py", "executor.py", "bridge.py", "memory.py", "state.py",
    "checkpoints.py",
]


def _stop(proc: subprocess.Popen) -> None:
    # Do not signal an already-exited/reaped PID. On macOS a reused PID/group
    # can raise PermissionError and mask the real test outcome.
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
        status = "FAIL" if case.find("failure") is not None else \
                 "ERROR" if case.find("error") is not None else \
                 "SKIP" if case.find("skipped") is not None else "PASS"
        out.append({"class": case.get("classname"), "name": case.get("name"),
                    "status": status, "time_s": round(float(case.get("time") or 0.0), 3)})
    return out


def _hashes() -> dict[str, str]:
    return {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in VERIFIED}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    ap.add_argument("--bound-s", type=int, default=900)
    ap.add_argument("--expect-mutations", type=int, default=0)
    ap.add_argument("targets", nargs="+")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    for target in args.targets:
        if not (ROOT / target).exists():
            raise SystemExit(f"missing target: {target}")

    before = _hashes()
    xml = OUT / f"{args.label}.xml"
    raw = OUT / f"{args.label}.raw"
    evidence = OUT / f"{args.label}.mutation-evidence.json"
    env = os.environ.copy()
    expect_n = int(args.expect_mutations or 0)
    if expect_n > 0:
        if evidence.exists():
            evidence.unlink()
        env["M1F_MUTATION_EVIDENCE"] = str(evidence)

    cmd = [sys.executable, "-m", "pytest", *args.targets, "-q", "--no-header",
           "-p", "no:cacheprovider", "--junitxml=" + str(xml)]
    started = time.monotonic()
    with raw.open("wb") as handle:
        proc = subprocess.Popen(cmd, cwd=str(ROOT), env=env, stdout=handle,
                                stderr=subprocess.STDOUT,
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
    unchanged = before == _hashes()
    text = raw.read_text(errors="replace") if raw.exists() else ""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    tail = lines[-1][:400] if lines else ""
    records = None
    if expect_n > 0 and evidence.exists():
        try:
            records = json.loads(evidence.read_text(encoding="utf-8")).get("records")
        except (OSError, ValueError):
            records = None

    ok = (not timed_out and rc == 0 and len(cases) > 0
          and counts.get("FAIL", 1) == 0 and counts.get("ERROR", 1) == 0
          and unchanged)
    if expect_n > 0:
        ok = bool(ok and isinstance(records, list) and len(records) == expect_n and all(
            isinstance(r, dict)
            and r.get("anchor_match_count") == 1
            and r.get("applied") is True
            and r.get("compiled") is True
            and r.get("returncode") == 1
            and r.get("detected") is True
            and not r.get("missing_expected_tests")
            and not [x for x in (r.get("unexpected_errors_or_skips") or [])
                     if "error" in str(x)]
            for r in records))

    summary = {"kind": "M1F-verification", "label": args.label,
               "targets": args.targets, "bound_s": args.bound_s,
               "timed_out": timed_out, "exit_code": rc, "elapsed_s": elapsed,
               "case_count": len(cases), "counts": counts if cases else None,
               "sources_unchanged": unchanged, "raw_tail": tail,
               "expect_mutations": expect_n,
               "mutation_records": records, "ok": ok}
    (OUT / f"{args.label}.summary.json").write_text(
        json.dumps(summary, indent=1) + "\n", encoding="utf-8")
    brief = {k: v for k, v in summary.items() if k != "mutation_records"}
    print("::notice title=M1F verification::" +
          json.dumps(brief, separators=(",", ":")), flush=True)
    if isinstance(records, list):
        for r in records:
            print("M1F-MUTATION " + json.dumps({
                "mutation": r.get("mutation"), "target": r.get("target"),
                "anchor_match_count": r.get("anchor_match_count"),
                "applied": r.get("applied"), "compiled": r.get("compiled"),
                "returncode": r.get("returncode"), "detected": r.get("detected"),
                "targeted_tests": r.get("targeted_tests"),
                "failed_tests": r.get("failed_tests"),
                "missing_expected_tests": r.get("missing_expected_tests"),
                "unexpected_errors_or_skips": r.get("unexpected_errors_or_skips"),
                "duration_s": r.get("duration_s"),
            }, separators=(",", ":")), flush=True)
    print("RESULT:", "PASS" if ok else "FAIL", args.label,
          json.dumps(counts), f"elapsed_s={elapsed}", flush=True)
    for path in (xml, raw):
        try:
            path.unlink()
        except OSError:
            pass
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
