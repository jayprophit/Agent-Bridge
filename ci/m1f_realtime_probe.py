"""Read-only diagnostic for the realtime ``model_ttft_ms`` timing assertion.

Does not modify source or tests. Reproduces the fixture-driven streaming turn
from tests/test_realtime.py in-process many times, records the raw monotonic
interval used for ``model_ttft_ms`` and the rounded value returned in
``TurnEvidence``, samples monotonic clock granularity, writes full sample data
under ``.ci/m1f/`` and prints one compact JSON notice line.
"""
from __future__ import annotations

import json
import platform
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / ".ci" / "m1f"
ITERATIONS = 400


def _clock_info() -> dict:
    out = {}
    for name in ("monotonic", "perf_counter", "perf_counter_ns", "time"):
        try:
            info = time.get_clock_info(name)
            out[name] = {"resolution_s": info.resolution,
                         "monotonic": info.monotonic,
                         "implementation": info.implementation,
                         "adjustable": info.adjustable}
        except Exception as exc:  # pragma: no cover - platform dependent
            out[name] = {"error": type(exc).__name__}
    return out


def _granularity_ns(n: int = 20000) -> dict:
    diffs: list[float] = []
    prev = time.monotonic()
    for _ in range(n):
        cur = time.monotonic()
        if cur != prev:
            diffs.append((cur - prev) * 1e9)
            prev = cur
    return {"calls": n, "nonzero_changes": len(diffs),
            "min_nonzero_ns": round(min(diffs), 1) if diffs else None,
            "median_nonzero_ns": round(statistics.median(diffs), 1) if diffs else None}


def main() -> int:
    from voice import realtime as rt
    OUT.mkdir(parents=True, exist_ok=True)

    raw_samples: list[float] = []
    reported_samples: list[float] = []
    call_counts: list[int] = []
    exact_zero_raw = 0
    rounded_zero_reported = 0
    failures: list[dict] = []

    for _ in range(ITERATIONS):
        sess = rt.RealtimeSession(agent_session_id="agent-1")
        seen: list[str] = []

        def avatar_fn(ev, payload, _seen=seen):
            _seen.append(ev)

        def tts_fn(text):
            return {"ok": True, "first_audio_ms": 5.0}

        pipe = rt.RealtimePipeline()
        calls: list[float] = []
        real_mono = time.monotonic

        def rec():
            value = real_mono()
            calls.append(value)
            return value

        time.monotonic = rec
        try:
            ev = pipe.run_streaming_turn(
                sess, ["hel", "hello"],
                ["Hello ", "world. ", "Second sentence."],
                tts_fn=tts_fn, avatar_fn=avatar_fn)
        finally:
            time.monotonic = real_mono

        if len(calls) < 4:
            failures.append({"kind": "unexpected_monotonic_call_count",
                             "calls": len(calls)})
            continue
        raw_ttft_ms = (calls[3] - calls[0]) * 1000.0
        reported = float(ev.latencies_ms["model_ttft_ms"])
        raw_samples.append(raw_ttft_ms)
        reported_samples.append(reported)
        call_counts.append(len(calls))
        if calls[3] == calls[0]:
            exact_zero_raw += 1
        if reported == 0.0:
            rounded_zero_reported += 1
            if len(failures) < 20:
                failures.append({"raw_ttft_ms": raw_ttft_ms,
                                 "reported_model_ttft_ms": reported,
                                 "calls": len(calls)})

    def stats(values: list[float]) -> dict:
        if not values:
            return {"count": 0}
        return {"count": len(values), "min": min(values),
                "median": statistics.median(values), "max": max(values)}

    result = {
        "kind": "M1F-realtime-probe",
        "platform": platform.platform(),
        "system": platform.system(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "iterations": ITERATIONS,
        "clock_info": _clock_info(),
        "monotonic_granularity": _granularity_ns(),
        "monotonic_calls_per_turn": {"min": min(call_counts) if call_counts else None,
                                     "max": max(call_counts) if call_counts else None},
        "raw_ttft_ms": stats(raw_samples),
        "reported_model_ttft_ms": stats(reported_samples),
        "raw_exact_zero_count": exact_zero_raw,
        "reported_zero_count": rounded_zero_reported,
        "assertion_gt_zero_failures": rounded_zero_reported,
        "sample_failures": failures,
    }
    (OUT / f"realtime-probe-{platform.system().lower()}.json").write_text(
        json.dumps(result, indent=1) + "\n", encoding="utf-8")
    brief = {k: result[k] for k in
             ("kind", "system", "python", "iterations", "monotonic_granularity",
              "raw_ttft_ms", "reported_model_ttft_ms", "raw_exact_zero_count",
              "reported_zero_count")}
    brief["clock_monotonic"] = result["clock_info"].get("monotonic")
    brief["clock_perf_counter"] = result["clock_info"].get("perf_counter")
    print("::notice title=M1F realtime probe::" +
          json.dumps(brief, separators=(",", ":")), flush=True)
    if result["sample_failures"]:
        print("SAMPLE-FAILURES " +
              json.dumps(result["sample_failures"][:5], separators=(",", ":")),
              flush=True)
    print("PROBE-RESULT", platform.system(), "iterations=", ITERATIONS,
          "raw_min=", result["raw_ttft_ms"].get("min"),
          "raw_median=", result["raw_ttft_ms"].get("median"),
          "raw_exact_zero=", exact_zero_raw,
          "reported_zero=", rounded_zero_reported, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
