# M1G — Realtime precision and recovery-test reliability report

Branch: `fix/m1g-realtime-and-recovery-reliability`, stacked on M1F head
`cb4785693aefd5d94cf0a871722c36b062f0d9e1`. No merge, deployment, release,
training, live-provider call or mobile execution was performed. Independent
human security review remains required; assistant analysis is self-review only.

## 1. Exact root cause of each issue

### 1.1 Realtime evidence precision (`tests/test_realtime.py::PipelineTests::test_streaming_starts_tts_before_full_response`)

- `voice/realtime.py` measured the fixture-driven first-token latency with
  `t0 = time.monotonic(); ms = lambda: (time.monotonic() - t0) * 1000.0`
  (lines 294-295). That measured TTFT is genuinely **positive but
  microsecond-scale**: M1F probes over 400 samples each reported raw
  `model_ttft_ms` min/median/max of 0.001279/0.001543/0.009142 ms (Linux),
  0.0030/0.0032/0.0258 ms (Windows), 0.000958/0.001125/0.006833 ms (macOS),
  0.001375/0.001458/0.007209 ms (iPadOS) with **0/1600 exact zeros**.
- At line 373, `TurnEvidence(latencies_ms={k: round(v, 2) for k, v in lat.items()}, …)`
  rounded those values to two decimal places of a millisecond. Any raw
  value `< 0.005 ms` became `0.0`, so
  `assertGreater(ev.latencies_ms["model_ttft_ms"], 0.0)` (line 143 of the
  test) failed (`AssertionError: 0.0 not greater than 0.0`) whenever the
  measurement was rounded down — an evidence/precision defect, **not** a
  zero-duration computation or clock-resolution failure.
- The same rounding applied to `first_phrase_ms`, `avatar_event_ms`, and
  `turn_ms` (the last two large, so unaffected in practice).
- Consumers audited across the repository: `TurnEvidence.to_dict()` →
  `session.metrics` (only counted via `RealtimeSession.to_dict()["turns"]`),
  `scripts/run_realtime_acceptance.py` (writes the v0.8 report values),
  `ci/m1f_realtime_probe.py` (diagnostic), `tests/test_realtime.py`.
  `LatencyBudget.check(lat)` runs **before** rounding (unchanged).

### 1.2 Recovery test socket reliability (`tests/test_recovery_privacy.py::TestRestartBoundary::test_restarted_service_does_not_invent_outcomes`)

- The service sends `Connection: close` (`service.py:359`) and closes the
  connection first, so after the HTTP exchanges the closed 4-tuples sit in
  **TIME_WAIT** on the server port. `HTTPServer.allow_reuse_address = 1`
  (`SO_REUSEADDR`) lets `serve(rt2, "127.0.0.1", port)` rebind.
- The test's final cleanup line (line 52) then did a raw
  `with socket.socket() as s: s.bind(("127.0.0.1", port))` — a plain bind
  with **no address reuse**. On Linux/macOS, `bind()` fails with EADDRINUSE
  when a TIME_WAIT socket exists on the port even though **no socket is
  listening**. This was not a listener check: TIME_WAIT is a historical
  connection state, not an active listener. The comment claimed it prevented
  "tearDown double-close noise"; teardown (`LiveIntake.close()` → idempotent
  `shutdown()`/`server_close()` + `rmtree`) never needed it.
- Cross-platform socket semantics measured deterministically by
  `ci/m1g_repro.py` after a real HTTP server close:

  | OS | plain `bind()` after close | `connect()` to closed port | rebind (`SO_REUSEADDR`) |
  |---|---|---|---|
  | Linux (ubuntu 26.04) | `OSError errno=98` EADDRINUSE | `ConnectionRefusedError errno=111` | OK |
  | macOS arm64 (26.7.3) | `OSError errno=48` EADDRINUSE | `ConnectionRefusedError errno=61` | OK |
  | iPadOS 3.14.7 | `OSError errno=48` EADDRINUSE | `ConnectionRefusedError errno=61` | OK |
  | Windows Server 2025 | **OK** | **`TimeoutError`** (closed loopback port does not RST; SYN is retried) | OK |

  So the raw bind was an invalid port-reuse assertion on POSIX, while
  connect-refused cannot be used on Windows.

## 2. Changes made (file · line)

- `voice/realtime.py` (commit `3a9c4d35`)
  - lines 360-362: `lat["model_ttft_ms"] = ttft if ttft is not None else 0.0`
    and the equivalent explicit `None` check for `first_phrase_ms` — a missing
    first token / first phrase stays `0.0`; a measured positive duration is
    preserved.
  - lines 376-380: `TurnEvidence(latencies_ms=dict(lat), …)` — no rounding.
    Full float millisecond precision preserved; a genuinely zero measurement
    stays `0.0` (nothing fabricated, no delays, no minimum positive value).
  - Budget check (line 376 area, `session.budget.check(lat)`) untouched and
    still evaluates measured unrounded values; other latency entries and
    units unchanged.
- `tests/test_realtime.py` (commit `3a9c4d35`)
  - Added `_FakeMonotonic` and `PrecisionRegressionTests` (lines 169-271):
    - `test_microsecond_ttft_is_not_rounded_to_zero` — 41 ns-per-call clock,
      asserts raw TTFT (`calls[3]-calls[0]`) is 0.000123 ms (> 0, < 0.005),
      equal to `ev.latencies_ms["model_ttft_ms"]` and recorded in
      `session.metrics`, budget OK, state IDLE.
    - `test_precision_boundaries_are_preserved` — boundaries 0.000041,
      0.0000417, 0.004999, 0.005, 0.005001, 0.009, 0.01, 0.05 ms; each
      preserved exactly and > 0.
    - `test_zero_measurement_is_reported_zero_not_fabricated` — zero-step
      clock gives exactly 0.0 (no manufactured positive).
    - `test_missing_first_token_is_zero_not_positive` — empty token stream
      gives `model_ttft_ms == 0.0`, `first_phrase_ms == 0.0`, 0 phrases.
    - `test_budget_compares_unrounded_measurable_values` — budget check
      compares unrounded ms values.
    - `test_repeated_real_clock_runs_all_keep_positive_ttft` — 200 real-clock
      iterations, each `model_ttft_ms == raw` and `> 0.0`.
  - Original `test_streaming_starts_tts_before_full_response` and its
    `assertGreater(..., 0.0)` assertion are **unchanged**.
- `tests/test_recovery_privacy.py` (commits `3a9c4d35`, refined in `523e6b82`)
  - Removed the raw `bind()` tail (was lines 49-52).
  - Added helpers (lines 26-98): `_shutdown(srv, thread)` — `shutdown()`,
    `server_close()`, `thread.join(10)`; `_netstat_listeners(output, port)` —
    parses `netstat -ano -p tcp` rows; `_os_listeners(port)`;
    `_assert_no_listener(test, port)` — POSIX: loopback `connect()` must
    raise `ConnectionRefusedError` (retries transient errors under a 5 s
    deadline); Windows (`os.name == "nt"`, where connect times out instead):
    the OS TCP table must show zero `LISTENING` rows for the port;
    `_assert_released(...)` — thread not alive, `srv.socket.fileno() == -1`,
    no listener.
  - `test_restarted_service_does_not_invent_outcomes` (lines 100-128): still
    asserts original write SUCCEEDED, restarted service returns 404 for the
    old in-memory action id (honest absence, not invented success), persisted
    `rc.txt` survives; now also asserts the original and replacement service
    threads terminated, their listening sockets are closed, and no listener
    remains after each shutdown (checked twice: after original stop and after
    replacement stop). No `SO_REUSEADDR` or broad port-reuse options added.
  - New `TestRestartCycles.test_repeated_restart_cycles_release_each_listener`
    (lines 131-176): four consecutive service lifetimes on the same port
    after the fixture service — each serves a write over the same workspace,
    reports its own effect, then is shut down with thread/socket/no-listener
    assertions; a final fresh service returns 404 for all four earlier
    action ids while all four files persist. This strengthens, not weakens,
    recovery and resource-cleanup verification.
- `ci/m1g_proof.py` (new; `3a9c4d35`, failure-message diagnostics `523e6b82`):
  bounded repeated-run runner — declared `--repeat N`, hard per-run timeout,
  junit PASS/FAIL/ERROR/SKIP counters, failure messages, source-hash
  before/after checks over the verified file set, fails if **any** declared
  repetition is not clean (no retries-to-green).
- `ci/m1g_repro.py` (new, `3a9c4d35`): read-only base reproduction; runs the
  reverted base tests 5× each and the deterministic socket-semantics probe;
  always exits 0 (evidence only, never gates the fixed candidate).
- `.github/workflows/m1g-verify.yml` (new, `3a9c4d35`): jobs
  `base-reproduction` (3 OS, `fetch-depth: 0`, restores the three files from
  `cb478569`), `realtime-targeted` (21 tests × 10 runs), `recovery-targeted`
  (11 tests × 5 runs), `intake-baseline` (6 target files), `security-baseline`
  (65 tests), `intake-mutations` (M1F harness, `--expect-mutations 23`),
  `fast-suite` (`tests -m "not slow"`) — all on ubuntu/windows/macos
  (mutations ubuntu 3.13). Retains 21-day artifacts and verifies
  `git diff --exit-code` after every non-repro job.
- Not changed: `service.py` and all production server binding, policy,
  approval and execution code; `requirements-lock.txt`; existing workflows
  (`ci.yml`, `m1f-*.yml`, `m1e-*.yml`, …); `bridge.py`, `executor.py`,
  `memory.py`, `state.py`, `checkpoints.py`, `actions.py`; PR #1/#2;
  protected refs.

## 3. Cross-platform compatibility assessment

- Realtime precision: pure Python arithmetic; no OS-specific behaviour.
  In-memory fake clock gives deterministic boundary tests on every runner;
  real-clock repeated test passed 10 suite repetitions (21 tests each) on
  ubuntu 3.13.18, windows 3.13.17 and macOS 26.7.3 arm64 (3.13.17).
- Recovery listener check: deliberately uses **socket semantics, not port
  reuse tricks**.
  - POSIX (Linux, macOS, iPadOS): a fresh loopback `connect()` receives RST →
    `ConnectionRefusedError` iff no listener accepts, regardless of TIME_WAIT
    entries; verified on ubuntu, macOS and iPadOS.
  - Windows: loopback connect to a closed port does not RST (observed
    `TimeoutError`), so the check reads the OS TCP table via `netstat -ano
    -p tcp` and requires no `LISTENING` row for that exact port. TIME_WAIT
    rows are ignored because they are not listeners. `_netstat_listeners`
    parsing was unit-checked locally against a synthetic table (LISTENING on
    other ports, TIME_WAIT on the same port).
  - Cleanup ordering: `shutdown()` (waits for `serve_forever` exit) →
    `server_close()` (closes listen socket) → `thread.join(10)` →
    assertions (thread dead, fileno -1, no listener). On Windows this matters
    because `SO_REUSEADDR` (set by `HTTPServer`) can allow socket hijacking,
    so rebind success alone is NOT proof of cleanup; the explicit thread,
    closed-socket and OS-table checks are.
- Windows-specific first implementation failure is preserved: run
  `50585437418` failed with `TimeoutError('timed out')` in both restart tests
  (helper assumed POSIX connect-refused); corrected in `523e6b82`.

## 4. Repeated-run evidence — realtime precision

- Fixed candidate, `m1g-verify` run `50587577380` (head `523e6b82`,
  `ci/m1g_proof.py --repeat 10 tests/test_realtime.py`, 21 tests/run):
  - ubuntu-latest job `156094145191`: **10/10 runs clean** (success)
  - windows-latest job `156094145160`: **10/10 runs clean** (success)
  - macos-latest job `156094145110`: **10/10 runs clean** (success)
  - = 30/30 suite runs, 630 test executions, 0 failures, 0 errors, 0 skips;
    `sources_unchanged: true`; artifacts and sha256 in evidence JSON.
- Fixed candidate run 1 (`3a9c4d35`): same ×10 success on all three OS before
  the Windows recovery-helper correction.
- Base reproduction (unmodified base `cb478569`): ubuntu 5/5 runs failed,
  macOS 5/5 runs failed (same assertion), Windows 0/5 failed (intermittent
  nature: no sub-0.005 ms raw TTFT in those 5 Windows runs; M1F probe showed
  395/400 Windows samples rounded to 0.0).
- Local iPadOS 3.14.7: pre-fix `tests/test_realtime.py` failed
  (`AssertionError: 0.0 not greater than 0.0`, reproduced twice); post-fix
  full realtime+recovery files passed 32 tests twice. iOS cannot spawn
  subprocesses, so `m1g_proof.py` repetition runs only on CI runners.

## 5. Repeated-run evidence — socket lifecycle / recovery

- Fixed candidate `m1g-verify` run `50587577380` (`--repeat 5
  tests/test_recovery_privacy.py`, 11 tests/run incl. restart-cycle test with
  5 listener-release checks per run):
  - ubuntu job `156094145179`: **5/5 clean**; windows job `156094145207`:
    **5/5 clean**; macOS job `156094145123`: **5/5 clean** → 15/15 runs, 165
    test executions, 0 failures/errors/skips, 75 restart-cycle lifetime
    checks (25 per OS) all released their listeners.
- Fixed candidate run 1 (`3a9c4d35`): ubuntu and macOS 5/5 clean; Windows
  failed on run 1 of 5 with `TimeoutError('timed out')` (preserved in run
  `50585437418`; cause and fix in §1.2/§3); after `523e6b82` all 5 Windows
  runs succeeded.
- Base reproduction: ubuntu 5/5 failed (EADDRINUSE probe, errno 98), macOS
  5/5 failed (errno 48); Windows 0/5 failed (plain bind works with TIME_WAIT
  there). Local iPadOS pre-fix failure `OSError: [Errno 48] Address already
  in use` at `tests/test_recovery_privacy.py:52`; post-fix passes.
- Evidence: `docs/m1g/evidence/repro_ipados.txt`,
  `docs/m1g/evidence/VERIFICATION.json`.

## 6. Complete intake baseline (6 target files)

Unmodified baseline over `tests/test_actions_intake.py`,
`tests/test_action_id_uniqueness.py`, `tests/test_recovery_privacy.py`,
`tests/test_evidence_integrity.py`, `tests/test_untrusted_input.py`,
`tests/test_cross_process_state.py` (107 tests in M1F, **108** now with the
added restart-cycle test):

| OS (Python 3.13) | Result | Job |
|---|---|---|
| ubuntu-latest 3.13.18 | **108 PASS / 0 FAIL / 0 ERROR / 0 SKIP** (success) | 156094145180 |
| windows-latest 3.13.17 | **108 PASS / 0 FAIL / 0 ERROR / 0 SKIP** (success) | 156094145079 |
| macos-latest arm64 3.13.17 | **108 PASS / 0 FAIL / 0 ERROR / 0 SKIP** (success) | 156094145040 |

(The M1F pre-existing EADDRINUSE baseline failure is gone: baseline now clean
on all three OS, which is why the 23-mutation proof was rerun — §7.)
Run 1 (`3a9c4d35`): ubuntu and macOS succeeded; Windows failed via the
recovery helper issue.

## 7. Security baseline and mutation results

- 65 security baseline (`tests/test_external_approvals.py` 25 +
  `tests/test_m1c_policy_evidence.py` 40): **success on ubuntu, windows and
  macos** in run `50587577380` (jobs `156094145129`, `156094144903`,
  `156094145201`); wrapper requires exit 0 with zero FAIL/ERROR and unchanged
  sources. (M1F measured 65 PASS / 0 FAIL / 0 SKIP.)
- **23-mutation intake proof on the corrected candidate** (M1F harness
  unchanged; `ci/m1f_proof.py --expect-mutations 23`, bound 3300 s):
  job `156094145089`, ubuntu 3.13, **success**, 05:46:18Z → 06:00:15Z
  (~14 min). The wrapper exits 0 only if the outer pytest exits 0 with no
  failures/errors, tracked sources are unchanged, and every one of the 23
  records has `anchor_match_count == 1`, `applied == true`,
  `compiled == true`, `returncode == 1`, `detected == true`,
  `missing_expected_tests == []`, and no error entries in
  `unexpected_errors_or_skips`. Per-mutation record detail is in artifact
  `m1g-intake-mutations-50587577380` (id `17350438904`) and the source
  `M1F-MUTATION` log lines. Run 1 (`3a9c4d35`) also had the 23-mutation job
  succeed (job `156087543924`, 05:20:59 → 05:35:32).
- Preserved evidence not rerun: 8/8 approved-grant mutation proof (M1E,
  `fix/m1e-grant-mutation-verification` @ `807ab222`) and 48/48 IDE
  integration (M1C/M1D). Neither harness touches `voice/realtime.py`,
  `tests/test_realtime.py` or `tests/test_recovery_privacy.py`; `bridge.py`
  and IDE/approval code are byte-identical to base, so they are unaffected.

## 8. Fast CI results

- Repository `ci` workflow, **windows-latest fast gate** (same command as
  before: `pytest tests -m "not slow"`):
  - run `50585437294` (head `3a9c4d35`, before Windows helper fix):
    **failure** — `2 failed, 2251 passed, 109 skipped, 55 deselected,
    367.45s`; the two failures were the new listener check on Windows
    (`TimeoutError('timed out')`), retained as historical failed evidence.
  - run `50587577378` (head `523e6b82`): **success**.
  - cross-check `m1g-verify` fast-suite windows job `156094145166`:
    **2253 PASS / 0 FAIL / 0 SKIP-error / 109 SKIP / 55 deselected**
    (05:46:09 → 05:52:51, 402 s) — the two previously failing tests now pass.
  - run `50585430394` (branch-creation push on base `cb478569`): success
    (Windows runner; M1F base realtime can pass there — consistent with the
    intermittent base behaviour).
  - full/slow job: **skipped by workflow event condition — NOT RUN**
    (unchanged `ci.yml`).
- Cross-platform fast suite included in `m1g-verify` (not previously run on
  non-Windows in this project's CI):
  - ubuntu job `156094145064`: **FAIL 10 / PASS 2245 / SKIP 107**
    (deselected 55; 218.09 s) — all 10 are pre-existing platform-specific
    expectations (Windows OCR/powershell tests, Windows admin/ESTOP,
    Windows drive-path semantics, WSL detection, app-registry seed paths,
    progress path normalisation, owner tools that assume Windows), none
    related to realtime or recovery. Run 1 had 11 failures including a
    network-dependent `test_owner_tools.TestNet::test_get_real` that passed
    in run 2.
  - macOS job `156094145141`: **FAIL 16 / PASS 2239 / SKIP 107**
    (deselected 55; 626.64 s) — all pre-existing platform-specific
    expectations (psutil `cpu_freq` absent on macOS, Windows OCR/powershell,
    Windows admin/ESTOP, Windows paths, node-transport TLS certificate
    verification strictness, supervised-worker timing class), none related to
    realtime or recovery.
  - windows job `156094145166`: **PASS 2253 / SKIP 109** (see above).
  - These non-Windows failures are recorded honestly; not fixed or hidden
    (out of M1G's authorised scope).

## 9. Source and artifact hashes

Final source sha256 (also in `docs/m1g/evidence/VERIFICATION.json`):

| File | Git blob (head `523e6b82`) | sha256 | bytes |
|---|---|---|---|
| `voice/realtime.py` | `770257f51063add90b687b592880a7ff23bc5b07` | `7d98734a3fcbd623fb06589923819a4f3c375b591d36b15dbe67bd6f8959e883` | 14666 |
| `tests/test_realtime.py` | `639f4c03a45f69e4ecbed4e5c089284ce9722b3d` | `b18d5ffcd32eedf8dd95aa9b3fcc28e3a6d59e9f47462bc73a3b50a968c899cc` | 11343 |
| `tests/test_recovery_privacy.py` | `ba881fd41a8115c33d98ed12e84197409ed2096f` | `f699dfa78b259cce927240d409f9f0f738ed0bf569b46313aea7301da05b8878` | 13563 |
| `ci/m1g_proof.py` | `e966e4be368f01e0716911095eca2e524bdb146d` | `ce1891cf803f988156729a24d6ebf7f3bd576cb93704111ca863479221e0a066` | 7580 |
| `ci/m1g_repro.py` | `e5fe68e320d8b9878aeb44dacc681942164250b3` | `1540ee049c8e75d7b233be78a61e447b14858b81106d3d4dd15a21c0a8db8dda` | 7493 |
| `.github/workflows/m1g-verify.yml` | `2136c15713267824519e7147d6769cc570df8e64` | `64a870e2880925d7f881b1de659b2a3dbd092a82302fe7a802d566a25b432679` | 8788 |
| `docs/m1g/evidence/VERIFICATION.json` | — | `f2e90620e17ffb7f7f2e41aa227ae0b142e00feb4b49e7d094604383579c9664` | 18024 |
| `docs/m1g/evidence/repro_ipados.txt` | — | `76b03f4ea9356eb753a09deabb116db90923bc5a51873e2b33c157b4aeb76d7c` | 5898 |

Git blobs for `tests/test_recovery_privacy.py` and `ci/m1g_proof.py` shown are
the final ones from commit `523e6b82` (first-commit blobs:
`b38f682cdfb39c05f0a7afc3999653d99efa7f2d` and
`42db6f667d1945383cf1e844bc8be7af203fc643`).

Artifact digests (21-day retention, ~2027-01-10) — all from run
`50587577380` unless noted, id · size · sha256:

- mutations: `17350438904` · 6339 B · `199b78a8…e2e8d5`
- repro ubuntu/windows/macos: `17349914211` · 1002 B · `a17d3060…` / `17350167619` · 840 B · `04a543cc…` / `17350645933` · 1038 B · `33cba3a8…`
- realtime ubuntu/windows/macos: `17350421643` · 594 B · `1f5dc4d2…` / `17349808379` · 621 B · `58f8031b…` / `17349983879` · 623 B · `16bb4e55…`
- recovery ubuntu/windows/macos: `17350227611` · 602 B · `2e2ce489…` / `17350002683` · 596 B · `1b77b106…` / `17350009519` · 591 B · `bdc2c1c7…`
- intake baseline ubuntu/windows/macos: `17350700994` · 604 B · `58ff2a03…` / `17349748809` · 613 B · `8519a30e…` / `17350790264` · 613 B · `efd67cbd…`
- security baseline ubuntu/windows/macos: `17350117861` · 575 B · `20e6914f…` / `17350277381` · 582 B · `8207c795…` / `17349718991` · 574 B · `da661618…`
- fast-suite ubuntu/windows/macos: `17350306781` · 1512 B · `2594f589…` / `17350087919` · 581 B · `4f19ff84…` / `17350885738` · 2060 B · `8c9b5fd1…`
- full digests are in `docs/m1g/evidence/VERIFICATION.json`; run-1
  reproduction artifacts: ubuntu `17349218307` (`6273e32d…`), windows
  `17349845385` (`98f8874f…`), macOS `17350025465` (`d1058183…`).

## 10. GitHub branch and commits

- Branch: `fix/m1g-realtime-and-recovery-reliability` (created at M1F head
  `cb4785693aefd5d94cf0a871722c36b062f0d9e1`).
- `3a9c4d354aa25da620f443aa9a0a9adc73c1e426` — fix: preserve realtime latency
  precision and make recovery test listener-safe (tree `eda94535…`).
- `523e6b82f88547df643bce0a271ba90b00fe89ac` — fix: Windows-safe no-listener
  check in recovery test; record failure messages (tree `7d32a6f1…`).
- `docs: add M1G report and evidence` — this document commit.
- Runs: M1G verification run 1
  https://github.com/jayprophit/Agent-Bridge/actions/runs/50585437418 (failure,
  preserved); run 2
  https://github.com/jayprophit/Agent-Bridge/actions/runs/50587577380
  (overall failure solely from the two pre-existing non-Windows fast-suite
  jobs; all M1G-targeted jobs success); `ci` `50585437294` (failure,
  preserved) and `50587577378` (success); branch creation push `ci`
  `50585430394` (success). No new PR; PR #1 and PR #2 remain drafts, untouched.
- Protected refs re-verified unchanged: `main` `fda42f3f…`; M1C
  `3277c036…`; M1D `10d100a3…`; M1E `807ab222…`; M1F `cb478569…`.

## 11. Remaining failures and release blockers

- **Blocked:** independent human security/code review (assistant self-review
  only); full/slow release proof (NOT RUN — `ci` full job skipped); MAT
  checkout and real local Ollama inventory (still absent, persistent skips
  remain; nothing fabricated).
- **Observed, out of scope, NOT fixed:** pre-existing platform-dependent fast
  suite failures on ubuntu (10) and macOS (16) — the repository's `ci` gate
  runs fast tests on windows only; these are unrelated to realtime/recovery
  and are preserved as findings for a separate reviewed task. Mutation proof
  remains ubuntu-3.13-only.
- **Fixed and verified:** realtime TTFT precision (30/30 suite repetitions
  across 3 OS clean; base reproduced 5/5 on ubuntu/macOS, local iPadOS
  failure/fix) and recovery restart listener check (15/15 suite repetitions
  across 3 OS clean incl. 75 restart-cycle lifetime checks; base reproduced
  5/5 on ubuntu/macOS, local iPadOS failure/fix; Windows helper defect from
  run 1 fixed and recorded). Intake baseline clean 108/108 on 3 OS; 65
  security baseline clean on 3 OS; 23/23 mutation detection on corrected
  candidate; Windows fast gate (repo `ci`) success.

## 12. Recommendation for M1H

1. Commission an **independent human security/code review** of M1C–M1G (PR
   #1, PR #2 still drafts; this branch has no PR and must not be merged
   without review).
2. Optional, separately scoped: classify and triage the pre-existing
   non-Windows fast-suite failures (ubuntu 10 / macOS 16) before enabling
   any non-Windows CI gate; do not weaken or skip them to force green.
3. Then, only if authorised: provision MAT checkout and local Ollama
   inventory (to clear the two persistent skips) and run the full/slow
   release proof (including the 23-mutation proof in the full gate) on the
   reviewed candidate; take the PR #1 / PR #2 / M1G integration decision.
4. Keep no merge, deployment, release, training, live-provider calls or
   mobile-execution enablement until that review and full proof complete.

*STOP after M1G implementation, verification, GitHub backup and this report.*
