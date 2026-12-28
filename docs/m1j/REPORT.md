# M1J — Terminal HTTP test reliability, M1I count correction and cumulative review package

Status: **implemented, verified on Ubuntu/Windows/macOS, backed up on the
isolated branch**. Assistant findings are **SELF-REVIEW ONLY**; independent
human security/code review remains **NOT DONE**. No merge, deployment,
release, model training, live-provider execution or mobile execution is
authorized. No new PR was created; PR #1 and PR #2 remain drafts.

## 1. Branch and commit chain

`fix/m1j-terminal-http-reliability`, created from verified M1I head
`e74d11ece87b44843acd7927729bcb0e7b07c00c`:

| Commit | Content |
|---|---|
| `4e810e59e0a6b431c2639218f22e6632d9a39df5` | Terminal API `_api` GET-framing correction; 6 new framing/shutdown tests; `ci/m1j_repro.py`, `ci/m1j_proof.py`, `.github/workflows/m1j-verify.yml` |
| `e9ce67f54045d9ce767ede29750e1756ab810cd2` | Follow-up (test-only): harden `test_supervisor_and_worker_both_dead_recovers_from_checkpoint` race observed in first M1J run; repro HTTPError status capture; add supervised suite ×5 job; add supervised file to verified hashes |
| docs commit (this report, evidence, review package, CI proposal, M1I erratum, handoff §11) | Documentation only |

No production source file was changed in M1J. `client.py`, `service.py`,
`terminal.py` and all HTTP request handling, authorization/approval/
TLS-verification semantics and terminal command restrictions are unchanged.
No existing workflow or dependency lock was modified; `ci.yml` is untouched.

## 2. Diagnosis: the observed Windows failure

Reference failure (preserved): run
https://github.com/jayprophit/Agent-Bridge/actions/runs/50600893550 (M1I
Batch A `ci`, head `a25e8274`), Windows job `156135336998`:
`tests/test_terminal_api.py::TerminalRouteTests::test_create_list_get` —
`ConnectionAbortedError: [WinError 10053]`; 1 failed / 2269 passed / 113
skipped / 55 deselected.

Source facts (inspected, unchanged by M1J):

- Old `tests/test_terminal_api.py::_api` set `data = json.dumps(body or {}).encode()`
  for every method, including GET (Content-Length: 2, body `b"{}"`).
- Production `client.py::AgentRuntimeClient._req` sends a body only for POST.
- `service.py` uses `BaseHTTPRequestHandler` (HTTP/1.0 default, no
  `protocol_version`), sends `Content-Length`, `do_POST` reads `_body()`,
  and `do_GET` never reads a request body; connections are `Connection: close`.

M1J fix (test helper only, `tests/test_terminal_api.py::_api`):

- `body is not None` → JSON-encoded body for any method (explicit bodies honoured);
- else POST/PUT/PATCH → `b"{}"` (preserves the historical helper contract used by existing POST tests);
- else (ordinary GET/DELETE) → `None`: no request body and no `Content-Length`.

All existing `TerminalRouteTests` assertions are unchanged.

New regression tests in `tests/test_terminal_api.py` (file now 10 tests):

- `TerminalHttpFramingTests` (4): GET sends no body and no Content-Length;
  POST/PUT/PATCH preserve JSON bodies; explicit body is honoured for GET;
  production `AgentRuntimeClient.schema()` GET sends no body/Content-Length.
- `TerminalConnectionShutdownTests` (2, real service + raw sockets):
  GET without body closes cleanly with `HTTP/1.0 200` and exact
  Content-Length; raw POST with body is consumed and closes cleanly with
  `HTTP/1.0 201`.

### 2.1 Reproduction status — honest statement

`ci/m1j_repro.py` is read-only diagnostic evidence (always exits 0):
framing observation old vs fixed helper, raw-socket GET-no-body /
GET-with-body / POST-with-body probes, 60 old-style urllib GET-with-body vs
60 GET-without-body controls, and test inventory counts.

Final run (`e9ce67f5`, run `50622725837`, all three OS):

| Probe (all 3 OS identical outcome) | Result |
|---|---|
| raw GET without body | `HTTP/1.0 200`, 165 bytes, clean EOF |
| raw GET with body `{}` | `HTTP/1.0 200`, 165 bytes, **clean EOF, no reset** |
| raw POST with body | `HTTP/1.0 201`, clean EOF |
| urllib old-style GET with body ×60 | `ok:200` ×60 on each OS |
| urllib GET without body ×60 | `ok:200` ×57 + **HTTP 429 rate limited** ×3 (service rate limiter, confirmed locally as `{"ok": false, "error": "rate limited"}`) |

**The controlled probes did NOT reproduce WinError 10053 on any OS.** The
unread-body/close-reset mechanism is the most plausible inference from the
request framing and the HTTP/1.0 close behaviour, and the helper change
removes that unread-body condition, but this is an inference, not a
demonstrated reproduction; intermittent green runs are not claimed as
proof. The first commit message overstated this as a root cause; this
report supersedes that wording.

## 3. Second issue found and fixed during M1J verification

First M1J verification run `50620408185` (head `4e810e59`) failed the macOS
fast suite on a *different*, pre-existing timing race:

`tests/test_supervised_workers.py::TestSupervisedLifecycle::test_supervisor_and_worker_both_dead_recovers_from_checkpoint`
— `AssertionError: 'DONE' != 'STALLED'` (macOS job `156196541086`; 2282
PASS / 1 FAIL / 112 SKIP in 603.2 s).

Cause: the test used only 300,000 lines and checked `check_health()` after
killing the worker. On a fast runner the worker can finish between the
heartbeat observation and the kill, leaving `result.json` ok=true, so
`check_health()` truthfully returns `DONE`. M1I B6 fixed the same race in
the sibling kill test but left this test at 300,000 lines.

Fix in `e9ce67f5` (test-only, no production code, assertions preserved and
strengthened): `make_input(2_000_000)`, 60 s heartbeat deadline with
failure message, explicit preconditions that the worker is alive,
`result.json` is absent and `check_health() == "RUNNING"` before SIGKILL;
then the original `STALLED` → `recover() == "INTERRUPTED"` → respawn 0 →
verified assertions remain.

## 4. Verification harness

- `ci/m1j_proof.py` — bounded runner (adaptation of the M1I proof runner):
  per-run XML/raw capture, `--repeat`, optional `--marker`, hard per-run
  bound, zero FAIL/ERROR requirement, skip identities/reasons (never counted
  as passes), source-hash check before/after every run, JSON summaries.
- `.github/workflows/m1j-verify.yml` — push paths + `workflow_dispatch`;
  jobs: terminal framing reproduction ×3 OS (evidence only), terminal API
  tests ×30 declared repetitions ×3 OS, supervised worker suite ×5 declared
  repetitions ×3 OS, test inventory/counts ×3 OS, full fast suite ×3 OS,
  108-test intake baseline ×3 OS, 65-test security baseline ×3 OS, 23-mutation
  intake rerun (ubuntu 3.13), executable source-equivalence check for the
  retained M1E 8/8 and intake 23/23 proof inputs. Evidence artifacts retained
  21 days (~2027-01-10); every job also runs `git diff --exit-code`.

## 5. Final verification results (`e9ce67f5`)

Workflow run **`50622725837` — 23/23 jobs success**. Existing `ci` run
`50622725781` (Windows fast gate) **success**; full/slow job skipped —
NOT RUN.

Fast suite (`pytest tests -m "not slow"`, 55 deselected):

| OS (Python 3.13) | PASS | FAIL | ERROR | SKIP | cases | job | time |
|---|---:|---:|---:|---:|---:|---|---|
| ubuntu-latest 3.13.18 | **2283** | 0 | 0 | 112 | 2395 | `156203785663` | 204.3 s |
| windows-latest 3.13.17 | **2278** | 0 | 0 | 117 | 2395 | `156203785647` | 391.5 s |
| macos-26-arm64 3.13.17 | **2283** | 0 | 0 | 112 | 2395 | `156203785621` | 608.5 s |

Difference vs M1I baseline: exactly +6 PASS on each OS (the 6 new terminal
framing/shutdown tests); skip counts unchanged (112 / 117 / 112); same 55
deselected.

Other final results (all jobs success):

- **Terminal API ×30 declared repetitions** (10 tests/run):
  ubuntu `156203785523` 30/30 runs, 300 PASS, 100.1 s;
  windows `156203785636` 30/30, 300 PASS, 118.0 s;
  macos `156203785650` 30/30, 300 PASS, 1150.2 s. Per-repetition M1J-RUN
  lines and artifacts retain every repetition; no failed repetition.
- **Supervised worker suite ×5** (14 collected/run, 10 PASS + 4 SKIP each):
  ubuntu `156203785736` 5/5, 70 PASS/20 SKIP, 29.4 s;
  windows `156203785618` 5/5, 70 PASS/20 SKIP, 56.9 s;
  macos `156203785547` 5/5, 70 PASS/20 SKIP, 34.5 s.
- **M1I portability inventory**: source `def test_` methods = 23 and pytest
  `--collect-only` = 23 on all OS; run results ubuntu 23 PASS/0 SKIP
  (`156203785724`), macos 23 PASS/0 SKIP (`156203785762`), windows
  19 PASS/4 SKIP (`156203785549`, `ProcPosixLifecycleTests`).
  `tests/test_terminal_api.py`: source 10 / collected 10 on all OS.
- **108-test intake baseline**: 108 PASS / 0 SKIP on ubuntu
  (`156203785812`), windows (`156203785878`), macos (`156203785875`).
- **65-test security baseline**: 65 PASS / 0 SKIP on ubuntu
  (`156203785593`), windows (`156203785310`), macos (`156203785587`).
- **23-mutation intake proof** (unchanged M1F harness,
  `--expect-mutations 23`): **23/23** on `156203785553` — outer exit 0,
  `1 passed, 23 subtests passed`, 861.1 s, sources unchanged; env
  `M1F_MUTATION_EVIDENCE` audit requires exact-one anchor, applied+compiled,
  inner rc=1, every expected test among FAILED node ids, no missing expected
  tests, no runner/error/skip substitution.
- **Source equivalence**: job `156203785627` success — M1E proof inputs
  (`bridge.py`, `aether_policy_bridge.py`, `executor.py`, `runtime.py`,
  `actions.py`, `tests/test_approved_grant_mutations.py`,
  `tests/test_external_approvals.py`, `tests/test_m1c_policy_evidence.py`)
  unchanged since `807ab222` (8/8 retained); intake proof inputs unchanged
  since `e74d11ec` (23/23 retained).
- **Local iPadOS sanity** (non-authoritative): `tests/test_terminal_api.py`
  `-k "not exec"` → 9 passed, 1 deselected (no subprocess on iOS);
  `tests/test_m1i_portability.py --collect-only` → 23 tests.

## 6. First M1J run failures preserved (head `4e810e59`)

Run **`50620408185`** (20 jobs: 18 success, 2 failure); `ci` run
`50620408058` success. Failures are retained as evidence:

1. **macOS fast suite** (`156196541086`): 2282 PASS / **1 FAIL** / 112 SKIP
   (2395 cases, 603.2 s) — supervised double-crash race above.
2. **23-mutation job** (`156196541067`): strict **22/23**, not accepted.
   Mutation "the checkpoint manifest is overwritten instead of merged"
   reported `detected: false`: inner rc=1 but only
   `test_every_surviving_backup_is_actually_restorable` failed; expected
   `test_concurrent_snapshots_keep_every_file` did not fail (missing expected
   test). Under the unchanged strict rule this counts as not caught. Inputs
   and harness are byte-identical to M1I; this is a probabilistic concurrency
   mutation, not an M1J regression. It passed 23/23 in the final run
   `50622725837`; both outcomes are reported. The strict rule was not
   weakened and the tests/harness were not changed in M1J.

First-run successes (superseded but preserved): terminal repeated 30/30 on
all 3 OS (300 PASS each); reproduction evidence before HTTPError capture;
inventory 23/23/19+4; 108/65 baselines; ci windows fast gate success.

## 7. M1I documentation correction (no test change)

`docs/m1i/REPORT.md` §4 stated `tests/test_m1i_portability.py (21 tests
total)`. The file has **23** test methods (sum of listed classes:
HardwareProfiler 4 + Progress 7 + Sysinfo 1 + Net 4 + POSIX Proc 4 + TLS 1 +
Registry 2 = 23), confirmed by source count, pytest `--collect-only` and
per-OS runs above. The statement is corrected to 23 with an erratum note;
no M1I test code, assertion or test count elsewhere changed. Other M1I
"21" mentions refer to realtime tests and are unrelated.

## 8. Preserved M1C–M1G security evidence

- **48/48 IDE integration (Linux/Windows/macOS)**: retained from M1C/M1D; no
  M1J commit touches the IDE chain, harness or suite (not rerun).
- **8/8 approved-grant mutation proof (M1E)**: retained; verified
  byte-identical proof inputs by the executable equivalence job.
- **M1G realtime ×10 / recovery ×5**: retained from M1I verification and
  green in earlier M1C–M1I evidence; M1J commits touch none of those tests
  or product files (not rerun; M1I final run `50602328119` covered them).
- **M1F intake mutation proof**: rerun on M1J candidate (23/23 final run,
  22/23 first run reported truthfully above).

## 9. Residual risks and open items (self-review only)

1. **WinError 10053 causal proof**: controlled probes did not reproduce the
   failure; the fix removes the GET-with-body condition on a helper only.
   No production HTTP change was made (none demonstrated as product defect).
2. **Concurrency mutation is probabilistic**: "checkpoint manifest overwritten
   instead of merged" was not caught once (22/23) and caught on rerun
   (23/23). Independent review should decide whether this mutation or its
   expected concurrency test needs strengthening in separate reviewed work;
   the strict counting rule was preserved.
3. All M1I open decisions remain open and unchanged: POSIX owner-mode
   privilege contract (no `ADMIN_REQUIRED`; `cand.drive` inert on POSIX);
   untracked-PID PID-only termination; progress signature format change;
   raw-float duration convention; TLS fixture-only change; mutation proof
   ubuntu-3.13 only; realtime/recovery/IDE proofs retained rather than
   rerun on M1J.
4. **Unprovisioned release proofs**: full/slow release proof NOT RUN; MAT
   checkout absent (persistent skip); real Ollama inventory absent (many
   persistent skips); no live-provider, merge, deployment or release.
5. **CI enforcement state**: read-only checks found `main` has no classic
   branch protection (GET → 404 "Branch not protected") and no repository
   rules (`GET /rules/branches/main` → `[]`). See
   `docs/m1j/CI_GATE_PROPOSAL.md` (proposal only; nothing changed).

## 10. Files and hashes

sha256 of final M1J code/harness bytes (full record in evidence JSON):

| File | bytes | sha256 |
|---|---:|---|
| `tests/test_terminal_api.py` | 10394 | `1a91162d21374ee85481d8d7d7956fc63eb7d0567f1fcb377699d8c63440ec9f` |
| `tests/test_supervised_workers.py` | 27066 | `231ba14d3d388dd61a5d98ed8ecfb618dd33489efc5de69a820b021a53081660` |
| `ci/m1j_proof.py` | 8636 | `bad77219b7b2d93bf572e2cf0bf08f4c6ea08bbf9c2610e6ca5a553ceb0bf75e` |
| `ci/m1j_repro.py` | 7288 | `19a6a782eb5826b48324d5ee750760eef4dea30b25bc918d0900eb1cd848c3e0` |
| `.github/workflows/m1j-verify.yml` | 11352 | `82c01117d15453b770cbe514cb5fda7e9cf3916f794b296ad61a08c564388112` |

Links: run https://github.com/jayprophit/Agent-Bridge/actions/runs/50622725837
· ci https://github.com/jayprophit/Agent-Bridge/actions/runs/50622725781
· first M1J run https://github.com/jayprophit/Agent-Bridge/actions/runs/50620408185
· first ci https://github.com/jayprophit/Agent-Bridge/actions/runs/50620408058
· reference M1I failure https://github.com/jayprophit/Agent-Bridge/actions/runs/50600893550
· M1I final run https://github.com/jayprophit/Agent-Bridge/actions/runs/50602328119
· PR #1 (draft) https://github.com/jayprophit/Agent-Bridge/pull/1
· PR #2 (draft) https://github.com/jayprophit/Agent-Bridge/pull/2

## 11. Review package and updated handoff

- `docs/m1j/REVIEW_PACKAGE.md` — cumulative M1C–M1J independent-review
  package (SELF-REVIEW ONLY): commit chain, production diff summary,
  trust boundaries, evidence, risks, reviewer checklist and commands.
- `docs/m1j/CI_GATE_PROPOSAL.md` — read-only three-OS required-CI-gate
  proposal; no workflow, branch protection or ruleset change was made.
- `docs/m1h/REVIEW_HANDOFF.md` §11 — M1J addendum and pointer to the
  cumulative package.

## 12. Actual release blockers

- Independent human security/code review: **NOT DONE** (assistant self-review only).
- Full/slow release proof: **NOT RUN**.
- MAT checkout and real Ollama inventory: absent (persistent skips).
- Concurrency mutation caught 22/23 in first run, 23/23 on rerun — independent
  judgment requested; no release recommendation.
- No merge, deployment, release, live-provider call or mobile execution is
  authorized.
