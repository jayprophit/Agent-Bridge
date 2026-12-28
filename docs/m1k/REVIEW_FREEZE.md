# Agent-Bridge — Frozen cumulative review candidate (M1C–M1K)

**Status: FROZEN FOR INDEPENDENT HUMAN SECURITY/CODE REVIEW.**
**Tested: yes (self-tested evidence below). Self-reviewed: yes. Independently
reviewed: NO. Release-ready: NO. Integration authorized: NO.**

This is the frozen inventory replacing/updating the M1C–M1J review package for
the final candidate. It does not claim independent approval. No merge,
deployment, release, training, live-provider call or mobile execution occurred.

## 1. Exact revision inventory (all refs verified against GitHub)

| Item | Commit | Tree |
|---|---|---|
| Base `main` | `fda42f3f52115df1c8080ecaa84c005ee904af14` | `85f23c38ab794df630de281e3e308f630b06ed87` |
| Verified M1K code head (`6131f0e`) | `6131f0ee83e0cdc5fb0cae676d5b4647344d5cb1` | `77603048639c365015f0082540feb1804e97ba3e` |
| M1K docs head | docs commit on `verification/m1k-deterministic-checkpoint-proof` | reported after push |

M1J head `775151f6f0f7eb94ec6aceb3335a2b05a2dbb58f` (tree
`6397edb2c4bba01bdc783e220d3f4320a2899012`) remains unchanged on
`fix/m1j-terminal-http-reliability`.

Phase chain: M1C `3277c036` (PR #1 draft), M1D `10d100a3` (PR #2 draft),
M1E `807ab222`, M1F `cb478569`, M1G `8a01c502`, M1H `60b0cf4e`,
M1I `e74d11ec`, M1J `775151f6`, M1K on the isolated verification branch.
No phase branch, PR body, `main`, Genesis, IDE-Workspace or other repository was
modified by M1K. Existing PR #1/#2 remain open drafts.

## 2. Complete cumulative source diff (main → M1K code head)

The complete unified source/test diff against base `main` is frozen in
`docs/m1k/cumulative-source.patch` (25 files, 156,242 bytes, sha256
`5d5917a53afffc5220503199bfc0cabf46f46f6e6de2f2aec60ecf00a72a4b0d`).
It covers 13 production files and 12 test files listed below; it does not
include docs or CI workflows.

Reproduce: `git diff main...6131f0ee83e0cdc5fb0cae676d5b4647344d5cb1 --
actions.py aether_policy_bridge.py bridge.py executor.py runtime.py
voice/realtime.py device/hardware_profiler.py proc.py progress.py sysinfo.py net.py
checkpoints.py tests/test_actions_intake_mutations.py tests/test_app_registry.py
tests/test_approved_grant_mutations.py tests/test_cross_process_state.py
tests/test_m1c_policy_evidence.py tests/test_m1i_portability.py
tests/test_node_transport.py tests/test_ocr_stt_image.py
tests/test_owner_activation.py tests/test_realtime.py
tests/test_recovery_privacy.py tests/test_supervised_workers.py
tests/test_terminal_api.py tests/test_v090_phase1.py`.

### Security-critical production changes (M1C, M1I, M1G; M1E/M1K test-only)

| File | Phase | Reason it is security-critical / behavior |
|---|---|---|
| `actions.py` | M1C | canonical validation; authority cannot come from payload; payload cannot override validated resource (D5); glob/escape refusal |
| `aether_policy_bridge.py` | M1C | policy-bridge alignment for session/workspace grants |
| `bridge.py` | M1C | approval/grant single-use lifecycle and revocation; execution-evidence truth; recovery rejects uncheckable/idempotency-forged records; untrusted text fencing; cross-process idempotency merge under lock |
| `executor.py` | M1C | authority/approval enforcement; whole-effect verification against world; byte-exact write verification; protected internal prefixes at any depth; single-use grants |
| `runtime.py` | M1C | runtime wiring for corrected identity/policy/evidence |
| `voice/realtime.py` | M1G | latency precision (float ms); explicit `None` handling; unchanged budget/security checks |
| `device/hardware_profiler.py` | M1I | optional `psutil/cpu_freq` guards; honest unavailable frequency |
| `proc.py` | M1I | tracked POSIX children identified via Popen handle and reaped; `waitid(WNOWAIT)` state distinction; bounded tombstones; untracked PIDs remain PID-only SIGTERM; Windows unchanged |
| `progress.py` | M1I | platform-independent path-basename stripping in error location; bounds/redaction unchanged |
| `sysinfo.py` | M1I | POSIX root-anchor dedupe; no fabricated devices/home disclosure |
| `net.py` | M1I | raw-float duration for success and HTTPError; timeout/header/TLS checks unchanged |

`checkpoints.py` is **byte-identical to base main**; M1K demonstrates that the
existing lock/re-read/merge behavior is now deterministically tested. No
production file was changed by M1D, M1E, M1F, M1H, M1J or M1K.

### Test changes by phase

- M1C: new `tests/test_m1c_policy_evidence.py` (40 regressions); related test
  updates in `test_app_registry.py`, `test_node_transport.py`,
  `test_ocr_stt_image.py`, `test_owner_activation.py`, `test_v090_phase1.py`.
- M1D–M1H: verification harness/evidence and updates to
  `test_approved_grant_mutations.py` (anchor repair),
  `test_realtime.py`, `test_recovery_privacy.py`, `test_supervised_workers.py`,
  harnesses under `ci/` and workflows under `.github/workflows/`.
- M1I: new `tests/test_m1i_portability.py` (23 tests) and portability guards in
  existing tests.
- M1J: `tests/test_terminal_api.py` helper framing correction + 6 new tests;
  `tests/test_supervised_workers.py` double-crash race hardening; M1J harness.
- M1K: `tests/test_cross_process_state.py` adds the deterministic stale-manifest
  two-process test; `tests/test_actions_intake_mutations.py` adds exact mutation
  filter and narrows mutation #23's required expected test to the deterministic
  test; new M1K verification workflow. No production change.

## 3. Evidence status by requirement

| Requirement | Evidence | Status |
|---|---|---|
| M1J three-OS fast suite | run `50622725837`: ubuntu 2283P/112S, windows 2278P/117S, macos 2283P/112S; 55 deselected; 0 fail/error | TESTED (unchanged production retained) |
| M1J terminal API ×30 ×3 OS | 30/30 each OS, 300 PASS each | TESTED (retained) |
| M1J supervised ×5 ×3 OS | 5/5 each OS | TESTED (retained) |
| 65-test security baseline | M1J all 3 OS; M1K Ubuntu job `156230338739` success | TESTED |
| 109-test intake baseline (M1J 108 + new test) | M1K Ubuntu job `156230338738`: 109 PASS/0 FAIL/0 ERROR/0 SKIP | TESTED |
| Deterministic stale-manifest test ×20 | M1K job `156230338681`: 20/20 runs, 200 PASS/0 FAIL/0 SKIP, 68.26 s | TESTED (Ubuntu) |
| Mutation #23 targeted ×10 | M1K 10/10 jobs success, strict 1-record detection, 37–39 s each | TESTED (Ubuntu) |
| Complete 23-mutation proof | M1K job `156230338521`: 23/23, 849.5 s, strict rule | TESTED (Ubuntu) |
| 8/8 approved-grant mutations | M1E verified; M1J source-equivalence job `156203785627`; inputs unchanged by M1K | TESTED (retained) |
| 48/48 IDE integration (3 OS) | M1C/M1D retained; no later phase touched IDE chain | TESTED (retained) |
| Realtime ×10 / recovery ×5 | M1I final run `50602328119`; no M1J/M1K production touches | TESTED (retained) |
| M1I portability 23 tests | M1J all 3 OS; Windows 19 PASS + 4 declared POSIX SKIP | TESTED |
| Existing `ci` Windows fast gate | M1J `50622725781`; M1K `50631257473` | see final report for M1K `ci` |
| Full/slow release proof | never initiated | **NOT RUN** |
| Independent human review | not performed | **NOT DONE** |

M1K's changed test was executed on Ubuntu 26.04/Python 3.13.18 only. No M1K
cross-OS run of the new barrier test exists; that is an open verification gap,
not a failure hidden.

## 4. Original failures and corrections (preserved, not hidden)

- M1C/M1D/M1E/M1F/M1G/M1H historical failures remain in docs and GitHub.
- M1I reference Windows terminal failure run `50600893550`, job `156135336998`:
  `ConnectionAbortedError: [WinError 10053]` in
  `test_terminal_api::TerminalRouteTests::test_create_list_get`. M1J fixed only
  the test helper GET framing; controlled probes did **not** reproduce
  WinError 10053 on any OS. Causality remains an inference; production HTTP was
  not changed.
- M1J first run `50620408185`: macOS supervised double-crash `DONE != STALLED`
  (fixed test-only in `e9ce67f5`); strict 23-mutation result 22/23 (mutation #23
  missed, inputs byte-identical to M1I). M1J rerun `50622725837`: 23/23.
- M1K first run `50630899794`: two harness-only failures (proof runner rejected
  a pytest node-id target; baseline named nonexistent
  `tests/test_checkpoints.py`), corrected in `6131f0ee`; the 10 targeted
  mutation jobs in that run were already success.
- M1K final run `50631257478`: 14/14 jobs success.

## 5. Skips, unsupported capabilities, external prerequisites

- Fast suite (M1J): 55 slow tests deselected per OS; declared skips 112 on
  Ubuntu/macOS, 117 on Windows (persistent MAT/Ollama/model-inventory and
  platform-dependent capabilities). Skips are never counted as passes.
- Windows: 4 POSIX-only lifecycle tests in `test_m1i_portability.py` skip
  declaratively; POSIX admin contract has no `ADMIN_REQUIRED` gate; Windows UAC
  and WinRT/WSL/OCR paths are Windows-only; non-Windows contract tests assert
  honest unsupported status.
- External prerequisites absent: MAT checkout; real Ollama model inventory; full
  external desktop/CAD/browser/live-model proof; release/tag signing.
- iPadOS app cannot spawn ordinary OS processes; no native iPad subprocess,
  physical-device, live-provider, training, deployment or release claim.

## 6. Unresolved risks and independent-review decisions

1. POSIX owner-mode privilege contract (no `ADMIN_REQUIRED`; relies on OS DAC).
2. Untracked-PID termination remains PID-only SIGTERM; tracked children use Popen
   handle verification. `_REAPED` bounded at 1024.
3. Progress error-signature format changes grouping for Windows-style paths on
   POSIX (reduces disclosure).
4. Raw-float duration convention in `net.http_get` and `voice/realtime.py`.
5. TLS fixture-only change (strict product verification unchanged).
6. Terminal WinError 10053 causal proof absent; accept helper-only inference?
7. New deterministic checkpoint test verified on Ubuntu only; require cross-OS
   execution before integration?
8. M1K mutation #23 targeted and full proof run on Ubuntu only; proof remains
   Ubuntu-3.13 scoped. Mutation detection strictness preserved.
9. Repository governance: `main` has no classic protection (404) and no rules
   (`[]`); no required checks exist. Windows-only `ci.yml` untouched. Three-OS
   gate is a read-only proposal in `docs/m1j/CI_GATE_PROPOSAL.md`.
10. Full/slow release proof NOT RUN; MAT/Ollama absent. All M1I open decisions
    remain open.
11. `docs/m1j/REVIEW_PACKAGE.md` remains the detailed trust-boundary/risk
    narrative; this freeze updates its M1J status and supersedes its note that
    mutation #23 is probabilistic *for the required detection test* on Ubuntu.

## 7. Explicit independent-human-review checklist

- [ ] Review all 11 production file diffs in `cumulative-source.patch`; confirm
      `checkpoints.py` and other production files are unchanged by M1K.
- [ ] Verify exact base/head commit and tree identifiers from GitHub.
- [ ] Confirm no production change in M1K and no assertion weakening; verify
      `git diff` of `tests/test_actions_intake_mutations.py`.
- [ ] Read `test_stale_cross_process_snapshots_merge_deterministically` and the
      `_SynchronizedCheckpointManager` barrier; confirm real OS processes and
      real `WorkspaceLock`/save path are exercised and no sleeps/mocks hide the
      implementation.
- [ ] Inspect mutation #23 failure evidence: required test failed in 10/10
      targeted jobs and in 23/23 full proof; check no runner/error substitution.
- [ ] Decide whether Ubuntu-only execution of the new test and mutation proof is
      sufficient or require Windows/macOS follow-up.
- [ ] Decide terminal WinError 10053 causality acceptance or further Windows
      investigation.
- [ ] Review remaining open product/governance decisions in §6.
- [ ] Confirm branch protection/rules remain unchanged and decide CI gate
      proposal; any protection change requires explicit authorization.
- [ ] Decide scheduling of MAT/Ollama provisioning and full/slow release proof.
- [ ] Explicitly record review decision and integration/release authorization;
      until then status remains NOT independently approved / NOT release-ready.
- [ ] Confirm PR #1/#2 remain drafts and untouched; no new PR was created.

Reviewer commands:
```
git fetch origin
git diff --stat main...origin/verification/m1k-deterministic-checkpoint-proof
git diff main...origin/verification/m1k-deterministic-checkpoint-proof -- \
  actions.py aether_policy_bridge.py bridge.py executor.py runtime.py \
  voice/realtime.py device/hardware_profiler.py proc.py progress.py sysinfo.py net.py \
  checkpoints.py tests/test_cross_process_state.py \
  tests/test_actions_intake_mutations.py
python -m pytest tests/test_cross_process_state.py -q --no-header -p no:cacheprovider
M1F_MUTATION_FILTER="the checkpoint manifest is overwritten instead of merged" \
  python -m pytest tests/test_actions_intake_mutations.py -q --no-header -p no:cacheprovider
python -m pytest tests -m "not slow" -q --no-header -p no:cacheprovider
python ci/m1f_proof.py --label review-mutations --bound-s 3300 --expect-mutations 23 tests/test_actions_intake_mutations.py
python ci/m1j_proof.py --label review-xproc --bound-s 180 --repeat 20 tests/test_cross_process_state.py
```

Final status statement: **TESTED (self) / SELF-REVIEWED / NOT INDEPENDENTLY
REVIEWED / NOT RELEASE-READY / INTEGRATION NOT AUTHORIZED.**
