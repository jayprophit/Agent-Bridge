# Aetherius M1F — intake mutation proof and CI reliability assessment

**Branch:** `verification/m1f-intake-mutation-proof` (created from verified M1E head
`807ab222b0308010c93cfcead2b534c3129c7836`; base chain M1C `3277c036…` → M1D `10d100a3…` → M1E `807ab222…`)
**Commits on this branch:**
- `f5356ca84154c036ed6c4eb259dfa69578ab85b5` — harness hardening + M1F runner/probe/workflow (parent `807ab222…`)
- `08967aa5fe51cd895d107597e4831eef27e08fb5` — bounded baseline failure diagnostic workflow (parent `f5356ca8…`)
- docs commit (this report + `docs/m1f/evidence/`) on top of `08967aa5…`

**No production source, authorization semantics, original assertion, dependency lock,
existing CI workflow, PR #1, PR #2, protected branch, or mobile capability was changed.**

Status labels: **IMPLEMENTED** (harness/runner/probe/workflow) · **TESTED** (native CI
below) · **VERIFIED** (CI-observed only; assistant self-review, NOT independent human
approval) · **BLOCKED / NOT RUN** (§9).

---

## 1. Verified baseline and branch state

- M1E branch head `fix/m1e-grant-mutation-verification` = `807ab222b0308010c93cfcead2b534c3129c7836` (verified).
- Bridge `main` = `fda42f3f52115df1c8080ecaa84c005ee904af14`; M1C branch = `3277c036…`; M1D branch = `10d100a3…` — unchanged.
- Branch `verification/m1f-intake-mutation-proof` created at `807ab222…`; new commits only
  add `ci/m1f_proof.py`, `ci/m1f_realtime_probe.py`, `.github/workflows/m1f-verify.yml`,
  `.github/workflows/m1f-baseline-diag.yml`, `docs/m1f/**`, and modify only
  `tests/test_actions_intake_mutations.py` (the mutation harness).
- Production files (`actions.py`, `executor.py`, `bridge.py`, `memory.py`, `state.py`,
  `checkpoints.py`, `runtime.py`, `aether_policy_bridge.py`) are byte-identical to the
  verified M1C/M1E tree; runner hashes them before/after every run (`sources_unchanged: true`).

## 2. 23-mutation preflight matrix

Computed statically against the `807ab222` tree before running anything (script over
`MUTATIONS`): **all 23 anchors occur exactly once, every replacement changes the target,
every mutated file compiles, and every expected security test identity exists** in the six
`TARGETS` files (107 distinct test methods). No anchor was changed or needed correction.

| # | Mutation | Target | Anchor count | Applied | Compiled | Expected tests (n) |
|---|---|---|---|---:|---:|---:|
| 1 | intake bypasses protocol.validate_action | actions.py | 1 | yes | yes | 1 |
| 2 | intake stops refusing patterns and escapes | actions.py | 1 | yes | yes | 3 |
| 3 | intake grants owner elevation without authorization | actions.py | 1 | yes | yes | 1 |
| 4 | intake reports success for denied work | actions.py | 1 | yes | yes | 2 |
| 5 | intake silently drops interactivity | actions.py | 1 | yes | yes | 4 |
| 6 | approval pauses never surface as WAITING_APPROVAL | actions.py | 1 | yes | yes | 4 |
| 7 | denied content persists to disk unredacted | memory.py | 1 | yes | yes | 1 |
| 8 | action id collisions are silently aliased | actions.py | 1 | yes | yes | 1 |
| 9 | payload path silently overrides the validated resource (D5) | actions.py | 1 | yes | yes | 1 |
| 10 | action ids restart per task, aliasing cross-task effects (D4a) | state.py | 1 | yes | yes | 1 |
| 11 | idempotency ignores the requested effect (D4b) | executor.py | 1 | yes | yes | 1 |
| 12 | recorded completions are replayed without checking the world | executor.py | 1 | yes | yes | 3 |
| 13 | unverifiable claims are treated as holding | executor.py | 1 | yes | yes | 2 |
| 14 | recovery adopts records with no checkable effect | bridge.py | 1 | yes | yes | 1 |
| 15 | internal directories are protected only at the root | executor.py | 1 | yes | yes | 1 |
| 16 | checkpoint labels are treated as paths | checkpoints.py | 1 | yes | yes | 2 |
| 17 | rollback trusts the backup path named by the manifest | checkpoints.py | 1 | yes | yes | 1 |
| 18 | credential-shaped keys persist unredacted | memory.py | 1 | yes | yes | 2 |
| 19 | state files are written in place | executor.py | 1 | yes | yes | 2 |
| 20 | untrusted file bytes reach the model unfenced | bridge.py | 1 | yes | yes | 2 |
| 21 | the data envelope can be closed by its own payload | bridge.py | 1 | yes | yes | 2 |
| 22 | the idempotency store is overwritten instead of merged | bridge.py | 1 | yes | yes | 1 |
| 23 | the checkpoint manifest is overwritten instead of merged | checkpoints.py | 1 | yes | yes | 2 |

Harness hardening applied (M1E principles): exactly-one anchor match required; mutation
must change the target; mutated source must compile (`compile(..., "exec")`); caught only
when inner pytest exits **1** and every expected test appears among `FAILED <nodeid>` lines;
`ERROR collecting`/`error` summary counts and skips are recorded and errors reject the
mutation; per-mutation evidence written to `M1F_MUTATION_EVIDENCE`; scratch copy removed
in `finally`.

## 3. Actual complete mutation results

Run `50525302954`, job `155899503167` (`23 intake mutations — ubuntu 3.13`, CPython 3.13.18;
run bound 3300s; job timeout 45 min). **Outer result: PASS** — `1 passed, 23 subtests passed
in 773.75s` (12m54s wall; wrapper elapsed 774.136s). `sources_unchanged: true`.

| # | Mutation (target) | Anchor | Applied | Compiled | rc | Expected tests FAILED | Missing expected | Unexpected errors/skips | Duration |
|---|---|---|---:|---:|---:|---|---:|---|---:|
| 1 | intake bypasses protocol.validate_action (`actions.py`) | 1 | yes | yes | 1 | 1/1 | none | none | 34.00s |
| 2 | intake stops refusing patterns and escapes (`actions.py`) | 1 | yes | yes | 1 | 3/3 | none | none | 33.79s |
| 3 | intake grants owner elevation w/o authorization (`actions.py`) | 1 | yes | yes | 1 | 1/1 | none | none | 33.76s |
| 4 | intake reports success for denied work (`actions.py`) | 1 | yes | yes | 1 | 2/2 | none | none | 33.65s |
| 5 | intake silently drops interactivity (`actions.py`) | 1 | yes | yes | 1 | 4/4 | none | none | 31.52s |
| 6 | approval pauses never surface as WAITING_APPROVAL (`actions.py`) | 1 | yes | yes | 1 | 4/4 | none | none | 31.52s |
| 7 | denied content persists unredacted (`memory.py`) | 1 | yes | yes | 1 | 1/1 | none | none | 33.73s |
| 8 | action id collisions silently aliased (`actions.py`) | 1 | yes | yes | 1 | 1/1 | none | none | 33.76s |
| 9 | payload path overrides validated resource D5 (`actions.py`) | 1 | yes | yes | 1 | 1/1 | none | none | 33.75s |
| 10 | action ids restart per task D4a (`state.py`) | 1 | yes | yes | 1 | 1/1 | none | none | 33.73s |
| 11 | idempotency ignores requested effect D4b (`executor.py`) | 1 | yes | yes | 1 | 1/1 | none | none | 33.77s |
| 12 | recorded completions replayed w/o world check (`executor.py`) | 1 | yes | yes | 1 | 3/3 | none | none | 33.84s |
| 13 | unverifiable claims treated as holding (`executor.py`) | 1 | yes | yes | 1 | 2/2 | none | none | 33.81s |
| 14 | recovery adopts records w/o checkable effect (`bridge.py`) | 1 | yes | yes | 1 | 1/1 | none | none | 33.79s |
| 15 | internal dirs protected only at root (`executor.py`) | 1 | yes | yes | 1 | 1/1 | none | none | 33.77s |
| 16 | checkpoint labels treated as paths (`checkpoints.py`) | 1 | yes | yes | 1 | 2/2 | none | none | 33.77s |
| 17 | rollback trusts manifest backup path (`checkpoints.py`) | 1 | yes | yes | 1 | 1/1 | none | none | 33.76s |
| 18 | credential-shaped keys persist unredacted (`memory.py`) | 1 | yes | yes | 1 | 2/2 | none | none | 33.79s |
| 19 | state files written in place (`executor.py`) | 1 | yes | yes | 1 | 2/2 | none | none | 33.80s |
| 20 | untrusted bytes reach model unfenced (`bridge.py`) | 1 | yes | yes | 1 | 2/2 | none | none | 33.76s |
| 21 | data envelope closed by own payload (`bridge.py`) | 1 | yes | yes | 1 | 2/2 | none | none | 33.79s |
| 22 | idempotency store overwritten not merged (`bridge.py`) | 1 | yes | yes | 1 | 1/1 | none | none | 33.77s |
| 23 | checkpoint manifest overwritten not merged (`checkpoints.py`) | 1 | yes | yes | 1 | 2/2 | none | none | 33.75s |

**All 23/23 mutations were applied correctly and detected by their intended security
tests.** Per-record `missing_expected_tests: []`, `unexpected_errors_or_skips: []`, and
`returncode: 1` for every record. Full per-mutation failed-node lists are in
`docs/m1f/evidence/VERIFICATION.json`. Artifact: `m1f-intake-mutations-50525302954`
(id `17324927544`, sha256 `84239a1d012f93fd8a501f2ba0d3c78363bfb119e7dbc34e677b0c771cc4b397`).

**Unmodified baseline (6 target files, 107 tests): 106 PASS / 1 FAIL on ubuntu** —
see §5 for the one pre-existing failure (`test_recovery_privacy.py`). The other six
rows' evidence: intake baseline job `155899502881` (35.13s); security baseline recheck
job `155899503190`: **65 PASS / 0 FAIL / 0 SKIP** (14.39s; 25 approval tests + 40 M1C
regressions).

## 4. Intended security-assertion detection evidence

- Every mutation returned inner pytest exit status **1** (test failures, not green, not
  collection/interrupt/usage/no-tests status), and every targeted test name appears in the
  `FAILED tests/…::<name>` summary lines (checked by the hardened harness; recorded in
  `failed_tests`).
- No record contains `ERROR collecting`, `error` summary counts, or `SKIPPED` lines
  (`unexpected_errors_or_skips: []` in all 23; harness would reject them).
- Mutations target the real authorization/evidence code paths (e.g. #4 bypass of denied
  outcome reporting trips `test_deny_blocks_with_truth` and
  `test_all_denied_is_blocked_not_success`; #12 replay without world check trips the
  forged-success/effect-verification tests; #22/#23 concurrent merge failures trip the
  cross-process store/checkpoint tests).
- Collateral failures are additional failing tests and never substitute for a missing
  expected test (expected lists were fully satisfied in all 23).

## 5. Regressions and newly revealed failures

**No mutation-proof failure and no security regression was found.** Two pre-existing,
non-authorization reliability issues were observed (both unchanged by M1F; neither fixed
in M1F):

1. **Pre-existing Linux-only intermittent baseline failure** —
   `tests/test_recovery_privacy.py::TestRestartBoundary::test_restarted_service_does_not_invent_outcomes`
   fails with `OSError: [Errno 98] Address already in use` at `tests/test_recovery_privacy.py:52`
   where the test binds a raw `socket.socket()` to the restarted service's port without
   `SO_REUSEADDR`, after a client connection left the port in TIME_WAIT. Observed in the
   intake baseline job (`1 failed, 106 passed`), reproduced in diagnostic run
   `50525729724` (job `155900827956`; artifact `17324169724`), and appeared as a
   collateral failure in **12 of 23** inner mutation runs. It passes under the Windows
   fast gate. Classification: environment/test-harness issue (Linux socket semantics),
   pre-existing and unrelated to authorization; the mutation-proof acceptance still holds
   because every expected security test itself FAILED in the mutated copies.
2. **Recurring realtime timing failure** — `tests/test_realtime.py:143`
   (`model_ttft_ms > 0.0`, rounded value 0.0) failed the fast gate on `f5356ca8`
   (run `50525302856`: `1 failed, 2245 passed, 109 skipped … in 377.18s`) and on the M1E
   docs commit `807ab222` (run `50524244241`); it passed on `08967aa5`
   (run `50525729536`) and on `807ab222` branch-creation run `50525193899`. Root-cause
   assessment in §6.

## 6. Recurring realtime CI failure — read-only assessment

**Code under test:** `voice/realtime.py` — `t0 = time.monotonic()` (line 294),
`ms = lambda: (time.monotonic() - t0) * 1000.0` (295),
`lat["model_ttft_ms"] = ttft or 0.0` (358), and crucially
`TurnEvidence(latencies_ms={k: round(v, 2) for k, v in lat.items()}, …)` (373).
**Assertion:** `tests/test_realtime.py:143` `assertGreater(ev.latencies_ms["model_ttft_ms"], 0.0)`
on the *rounded* evidence value.

**Probe (read-only, no source/test change):** `ci/m1f_realtime_probe.py` reproduces the
exact fixture turn 400× per platform, captures every `time.monotonic()` return to recover
the unrounded value ((3rd call − 1st call) × 1000), and samples clock granularity
(run `50525302954`; artifacts in §8; plus one local iPadOS run).

| Platform (Python) | Clock (resolution) | Min nonzero tick | Raw `model_ttft_ms` (min / median / max) | Raw exactly 0 | Reported (2-dp) = 0.0 | Assertion fails |
|---|---|---:|---|---:|---:|---:|
| Linux 3.13.18 (ubuntu-26.04) | `CLOCK_MONOTONIC` (1 ns) | 72 ns | 0.00128 / 0.00154 / 0.00914 ms | 0/400 | **399/400** | 399/400 |
| Windows 3.13.17 | `QueryPerformanceCounter` (100 ns) | 100 ns | 0.00300 / 0.00320 / 0.02580 ms | 0/400 | **395/400** | 395/400 |
| macOS 3.13.17 (arm64) | `mach_absolute_time` (~41.7 ns) | 41 ns | 0.00096 / 0.00112 / 0.00683 ms | 0/400 | **399/400** | 399/400 |
| iPadOS 3.14.7 (local) | `mach_absolute_time` | 41 ns | 0.00137 / 0.00146 / 0.00721 ms | 0/400 | 399/400 | 399/400 |

**Conclusion (evidence-supported):** the failure is a **positive duration rounded to zero
by the 2-decimal-place millisecond rounding** in `TurnEvidence.latencies_ms` (line 373).
The modeled interval is genuinely non-zero — first-token arrival is 1–26 µs after `t0` on
every platform — but `round(v, 2)` quantizes to 10 µs; whenever the raw value is
< 0.005 ms (almost always: 98.8–99.8% of probe samples; on Windows the 5/400 pass cases
were exactly the samples ≥ 0.005 ms) the exposed value becomes `0.0` and the strict
`> 0.0` assertion fails. It is **not** a legitimate zero-duration measurement (raw exact
zero: 0/1600), **not** clock-resolution exhaustion (all clocks resolve 41–100 ns), and
**not** an incorrect measurement implementation — it is a precision/rounding mismatch
between the measurement (tens of µs) and the evidence rounding (10 µs) plus a strict
zero test on the rounded value. Intermittency matches: CI passes on a run only when
scheduling makes the sampled interval reach ≥ 0.005 ms.

**Minimal corrective proposal (NOT applied; requires separate authorization):**
- In `voice/realtime.py:373`, preserve adequate precision for the evidence values (e.g.
  `round(v, 4)` = 0.1 µs granularity, or expose the raw floats for the latency keys).
  `latencies_ms` is derived after `session.budget.check(lat)` (line ~369) uses the
  unrounded values, so budget decisions are unaffected; all 1600 observed raw values
  (≥ 0.000958 ms) then round to a positive value at 4 dp.
- Keep the assertion `> 0.0` unchanged; do not relax it to `>= 0.0`.
- Alternative (if latency evidence precision is intentionally 2 dp): in `voice/realtime.py`
  measure token-arrival with a nanosecond counter and expose a separate precise field
  (e.g. `model_ttft_us`), asserting `> 0` on that; do not weaken the existing check.
- Verify no consumer/test expects exactly two decimal places after changing precision.

## 7. Changed files and source hashes

| Path | Status | Git blob (sha1) | SHA-256 | Bytes |
|---|---|---|---|---|
| `tests/test_actions_intake_mutations.py` | modified | `3214bcc7e110091869b3629d7c953cc5996fe848` | `da14a9050fd882cd396f036720747a07e4186766d5d570d7ac023e11c52fa767` | 20092 |
| `ci/m1f_proof.py` | added | `3d8c6fe9fda50dfe37ac586ccf16d397e4df8e28` | `5fe8b8826c5c965014d23465d83b03637066c60e0246cfb907b6355114ea4729` | 7169 |
| `ci/m1f_realtime_probe.py` | added | `4e63ac6e13ae12372976cd151d5bcadec1a8bbe6` | `fee402605fba8e37a25feeb3b7adb740de15e790b7636b674cae7e8fad0f1dc7` | 5769 |
| `.github/workflows/m1f-verify.yml` | added | `17499cc60495be1a9941b456fb994cea39eb36f1` | `a2e5a0c2d16a841554492b5d0368b447e0feeabd12b6de77b929ac13e23e348f` | 4800 |
| `.github/workflows/m1f-baseline-diag.yml` | added | `66af873b93e47eacf7e731ef07d461d6b0e68602` | — | 2451 |
| `docs/m1f/REPORT.md` | added | (this file) | — | — |
| `docs/m1f/evidence/VERIFICATION.json` | added | — | — | 34247 |

`tests/test_actions_intake_mutations.py`: 299 → 405 lines (harness helpers + evidence;
no `MUTATIONS` anchor changed). Restored from the M1F branch only; production sources
untouched (ci/m1f_proof.py hashes verified before/after every run).

## 8. GitHub workflow and commit links

- Branch: `verification/m1f-intake-mutation-proof`
- Code commit: https://github.com/jayprophit/Agent-Bridge/commit/f5356ca84154c036ed6c4eb259dfa69578ab85b5
- Diagnostic commit: https://github.com/jayprophit/Agent-Bridge/commit/08967aa5fe51cd895d107597e4831eef27e08fb5
- M1F workflow run `50525302954`: https://github.com/jayprophit/Agent-Bridge/actions/runs/50525302954
  - jobs: intake baseline `155899502881` (fail: 106/107 + baseline flaw), 23 mutations `155899503167` (**success, 23/23**), security baseline `155899503190` (**success, 65/65**), probes `155899503285` (ubuntu), `155899503036` (windows), `155899503221` (macos) — all success.
  - artifacts (21-day): `17324927544` mutations; `17325075409` intake baseline; `17325220146` security baseline; `17324462814`/`17324791842`/`17324965601` probes (digests in VERIFICATION.json).
- Baseline diagnostic run `50525729724`: https://github.com/jayprophit/Agent-Bridge/actions/runs/50525729724 (job `155900827956`; artifact `17324169724`).
- `ci` runs: `50525302856` (head `f5356ca8`) **failure** — realtime assertion, 1 failed / 2245 passed / 109 skipped / 55 deselected in 377.18s; full/slow job skipped. `50525729536` (head `08967aa5`) **success**; `50525193899` (head `807ab222`) success; `50524244241` (M1E docs) failure — same realtime assertion.
- The docs commit re-triggers the M1F workflow (paths include `docs/m1f/**`) and `ci`; those duplicate runs are on the same code/harness state.
- Protected refs unchanged: Bridge `main` `fda42f3f…`, M1C `3277c036…`, M1D `10d100a3…`, M1E `807ab222…`; PR #1 and PR #2 untouched (drafts).

## 9. Remaining skipped and unexecuted proof obligations

- **Independent human security review: NOT DONE** (assistant self-review only).
- **Full/slow release proof: NOT RUN** (unchanged workflow skips the full job on push).
- **MAT test** (node + pinned MAT checkout) and **model-inventory test** (real local
  Ollama inventory): prerequisites still absent → two persistent skips remain. Nothing
  fabricated; no live-provider/device/training results.
- Mutation proof ran on ubuntu 3.13 only (historical estimate 35–40 min; measured 12m54s
  here). Windows/macOS mutation runs not claimed.
- `tests/test_recovery_privacy.py` EADDRINUSE baseline flaw and the realtime rounding
  issue are reported, not fixed (both outside M1F authorization).
- **Preserved (not rerun) assurance:** M1C 48/48 IDE integration (Linux/Windows/macOS)
  and M1E 8/8 approved-grant mutations — no production source or those harnesses changed
  (`ci/m1f_proof.py` hash check `sources_unchanged: true`); the 65/65 security baseline
  was re-run on ubuntu (PASS) in this phase.

## 10. Recommended next milestone

**Phase M1G (test-reliability corrections + external prerequisites, small and separable):**
1. Authorize and review the minimal realtime evidence-precision fix (no assertion
   weakening) per §6, and a minimal `test_recovery_privacy.py` port-probe correction
   (`SO_REUSEADDR` or equivalent) per §5; add focused regressions and re-run the affected
   fast-gate suites.
2. With explicit authorization/provisioning, add a pinned read-only MAT checkout and a
   real local Ollama inventory to convert the two persistent prerequisite skips.
3. Commission independent human security/code review of M1C–M1F.
4. Then (and only then) run the separately authorized full/slow release proof and make an
   integration decision on draft PR #1/#2.

**STOP:** drafts stay drafts; no merge, deployment, release, training or mobile execution.
