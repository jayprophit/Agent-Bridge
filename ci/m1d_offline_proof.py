"""Bounded offline proof runner for M1D.

Runs a small, explicitly named set of offline tests (mutation proof and/or the
40 M1C regressions) under a hard bound, and reports honest counters. It does not
edit original tests, does not touch the network or a model runtime, and does not
re-run to manufacture green: one bounded invocation per job.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / ".ci" / "m1d-proof"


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
    out = []
    for case in ET.parse(xml).getroot().iter("testcase"):
        status = "FAIL" if case.find("failure") is not None else \
                 "ERROR" if case.find("error") is not None else \
                 "SKIP" if case.find("skipped") is not None else "PASS"
        out.append({"class": case.get("classname"), "name": case.get("name"),
                    "status": status, "time_s": round(float(case.get("time") or 0.0), 3)})
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    ap.add_argument("--bound-s", type=int, default=1500)
    ap.add_argument("targets", nargs="+")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)

    for target in args.targets:
        if not (ROOT / target).exists():
            raise SystemExit(f"missing target: {target}")

    verified = list(args.targets)
    def hashes() -> dict[str, str]:
        return {t: hashlib.sha256((ROOT / t).read_bytes()).hexdigest() for t in verified}
    before = hashes()

    xml = OUT / f"{args.label}.xml"
    raw = OUT / f"{args.label}.raw"
    cmd = [sys.executable, "-m", "pytest", *args.targets, "-q", "--no-header",
           "-p", "no:cacheprovider", "--junitxml=" + str(xml)]
    started = time.monotonic()
    with raw.open("wb") as handle:
        proc = subprocess.Popen(cmd, cwd=str(ROOT), stdout=handle,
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
    counts = {s: sum(c["status"] == s for c in cases) for s in ("PASS", "FAIL", "ERROR", "SKIP")}
    unchanged = before == hashes()
    text = raw.read_text(errors="replace") if raw.exists() else ""
    tail = re.sub(r"\s+", " ", text[-400:]) if text else ""
    summary = {"kind": "M1D-offline-proof", "label": args.label, "targets": args.targets,
               "bound_s": args.bound_s, "timed_out": timed_out, "exit_code": rc,
               "elapsed_s": elapsed, "case_count": len(cases), "counts": counts if cases else None,
               "cases": cases, "sources_unchanged": unchanged,
               "raw_tail_sha256": hashlib.sha256(text.encode()).hexdigest()}
    (OUT / f"{args.label}.json").write_text(json.dumps(summary, indent=1) + "\n")
    print("::notice title=M1D offline proof::" + json.dumps(
        {k: v for k, v in summary.items() if k != "cases"}, separators=(",", ":")), flush=True)
    ok = (not timed_out and rc == 0 and counts.get("FAIL", 1) == 0
          and counts.get("ERROR", 1) == 0 and unchanged and len(cases) > 0)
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
