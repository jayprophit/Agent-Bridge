# M1D Diagnosis — macOS 48-case timeout

**Branch:** `investigation/m1d-verification-gates`
**Base:** M1C final head `3277c036b5c17ea6b58ab09bd0267bc08dbe98e8`
**Diagnostic commit:** `094c845962044ea6384f6a46d05b85b3f7575b62` (adds `ci/m1d_diagnose.py`, `ci/m1d_lifecycle.py`, `.github/workflows/m1d-diagnostics.yml`, `docs/m1d/PLAN.md`; no product or original-test change)
**Run:** https://github.com/jayprophit/Agent-Bridge/actions/runs/50469687647
**Result:** BOTH ROWS GREEN — Linux **48/48 PASS in 23.57s**, macOS **48/48 PASS in 833.11s**
**IDE checkout (unchanged):** `14c3315bb04c3f62eaf1f54208a22a1910a3e2cd`, integration tree `65454c006de82e92b9977ceb536c8800d956ebf3`

## Method

`ci/m1d_diagnose.py` ran the unchanged pinned IDE suite (`integration/tests`, 48 cases) under
a bounded 1200-second aggregate timeout with result-only instrumentation
(`ci/m1d_lifecycle.py`). The plugin records monotonic durations for
`BridgeService.start` / `start_injected` / `stop`, loopback HTTP requests, child
liveness, descendant processes and socket release. It alters no assertions,
timeouts, service behavior or return values. Source hashes and IDE tree identity
are re-checked after the run.

Sanitized evidence retained under `docs/m1d/evidence/`; compressed notice packet
SHA-256 verified on decode (`linux: 1975bdb1…5bda6fa`, `macos: bf137f57…7dff29d`).

## Results

| Metric | Linux (ubuntu-latest, x86_64, 3.13.18) | macOS (macos-26-arm64, 3.13.17) |
|---|---:|---:|
| Suite total | 23.57s | **833.11s (13m53s)** |
| Counters | 48 PASS / 0 FAIL / 0 SKIP | **48 PASS / 0 FAIL / 0 SKIP** |
| Case identities match | true | true |
| Sources unchanged | true | true |
| `start` (1×) | 1.053s | **35.275s** |
| `start_injected` (22× mean) | 0.527s | **35.611s** (min 35.168, max 36.138) |
| `service_methods` total | 12.64s | **818.72s** |
| `stop` (24× mean) | 3.46ms | 10.87ms (max 23.2ms) |
| `/health` requests | 47, total 0.618s, max 44ms | **184, total 722.93s, mean 3.93s, max 5.098s** |
| Slow loopback requests (≥1s) | 0 | **160** |
| Stop cleanup anomalies (child alive / descendants / socket open) | none | **none** |
| Slowest case | 3.144s | 70.685s (`test_non_interactive_runtime_refuses_explicitly`, two service starts) |
| Other 22 live cases | 0.995–1.454s | 35.3–38.8s |
| Pure-logic cases (25) | ≤0.001s | ≤0.002s |

## Root cause

Every macOS live case spends ~35.6 seconds inside the IDE-side service launch,
and **98% of that is `/health` polling**. The chain:

1. The IDE fixture `BridgeService.start` / `start_injected`
   (`workspace/integration/bridge_service.py`, lines 148–167 and 178–217) waits
   for the child service by calling `urlopen(health_url, timeout=5)` in a loop
   with `time.sleep(1.0)` (start) / `time.sleep(0.5)` (start_injected).
2. The service `/health` handler (`service.py:175-176`) calls `rt.health()`
   (`runtime.py:1170-1194`).
3. `rt.health()` constructs an Ollama provider with `timeout_s=10`
   (`runtime.py:1174-1175`) and calls `prov.list_models()`
   (`providers.py:46-50` → `compute/ollama_provider_v2.py:492-520,536-539`),
   which issues `GET http://127.0.0.1:11434/api/tags` with `timeout=self.timeout`.
4. On the macOS runner there is no Ollama listener, yet the loopback connection
   probe does **not** fail fast: the recorded client-side requests were 160
   `URLError` timeouts at exactly ~5.00s (the client's `timeout=5`) and a final
   success at in-flight durations of 1.0–4.05s. On Linux the same probe fails
   immediately (47 requests, max 44ms).
5. One service start therefore spends ~6 failed 5s-timeouts plus one 1–4s
   success ≈ **35s**. 23 live cases × ~35.6s ≈ 13.7 minutes. It is not a hang,
   and nothing leaks: every one of the 24 stops reported `child_alive:false`,
   empty `descendants`, and `socket_open:false`.

In short: a local dependency probe with a 10s provider timeout sits on the
synchronous `/health` path; the IDE polls it with a shorter (5s) client timeout,
so on a host where loopback:11434 does not refuse fast the start wait multiplies
into ~35s per service.

## Impact on M1C's macOS timeout

The M1C harness (`ci/m1c_verify.py:114`) used a **180-second** aggregate bound
for the whole unchanged IDE suite. At the measured macOS cost (833s), 180s only
allows four complete live cases plus the start of the fifth — exactly what M1C
observed (4 PASS + 5th setup before timeout). The bound was too small for the
measured cost, not evidence of a deadlock or of a failing assertion.

## Disposition

- **Gap closed with native evidence:** the unchanged 48-case IDE suite completes
  **48/48 PASS / 0 FAIL / 0 SKIP on macOS 3.13.17 in 833.11s** under the
  diagnostic's 1200s bound. This is the previously missing complete macOS row.
- **No product code or original assertion changed.** The diagnosis was
  result-only. No M1C guarantee is altered.
- **No blind timeout increase:** the 1200s bound used by the diagnostic is
  justified by measured worst-case (833s) with ~1.44× headroom; documented in
  `docs/m1d/REPORT.md`.
- **Optional hardening (not applied):** the `/health` handler could bound or
  decouple the Ollama probe (e.g., short probe timeout, cached reachability, or
  async probe) so a missing local runtime cannot stretch `/health` past a client
  poll timeout. This is a product behavior change and is left as a
  recommendation for separate review, not part of M1D.

## Evidence

- `docs/m1d/evidence/SUMMARY.json` — head metrics, run/job IDs, artifact IDs/digests, packet SHA-256.
- `docs/m1d/evidence/diagnostic-linux.json` — decoded Linux diagnostic packet.
- `docs/m1d/evidence/diagnostic-macos.json` — decoded macOS diagnostic packet.
- GitHub artifacts (21-day retention):
  - `m1d-diagnostic-ubuntu-latest-50469687647` — artifact `17302236993`, sha256 `b4f27fcf75a661be340642426a229606f3449293878420ce518fca68e06d45d2`, expires 2027-01-09T09:16:35Z
  - `m1d-diagnostic-macos-latest-50469687647` — artifact `17302912141`, sha256 `86eb1bcf80d85782102b4d5d6dca87663f2f5a269cc422f71d347e21a4fd2934`, expires 2027-01-09T09:30:01Z
