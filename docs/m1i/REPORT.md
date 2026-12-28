# M1I — Cross-platform corrections and three-OS verification report

Status: **implemented, verified on Ubuntu/Windows/macOS, backed up on the
isolated branch**. Assistant findings are **SELF-REVIEW ONLY**; independent
human security/code review remains **NOT DONE**. No merge, deployment,
release, model training, live-provider execution or mobile execution is
authorized. No new PR was created; PR #1 and PR #2 remain drafts.

## 1. Current branch and commit chain

`fix/m1i-cross-platform-portability` (created at verified M1H head
`60b0cf4e7c4a311311f97c5751c5fa7c4a0c3b7b`):

| Commit | Group | Content |
|---|---|---|
| `a25e8274364958df5a27cd169f8a727aaad8504f` | Batch A (parent `60b0cf4e`, tree `4b3f83fc…`) | A1–A6 product/fixture corrections, `tests/test_m1i_portability.py`, `ci/m1i_proof.py`, `.github/workflows/m1i-verify.yml` |
| `d5dda1ec45e4c0f0f8ba47d27fa6fc31fcf152a6` | Batch B (parent `a25e8274`) | B1–B6 test contracts, fixtures and supervised-worker race hardening; no production source change |
| docs commit (this report, evidence, handoff update) | Docs | `docs/m1i/REPORT.md`, `docs/m1i/evidence/VERIFICATION.json`, updated `docs/m1h/REVIEW_HANDOFF.md` §10 |

Protected refs re-verified unchanged: `main` `fda42f3f…`, M1C `3277c036…`,
M1D `10d100a3…`, M1E `807ab222…`, M1F `cb478569…`, M1G `8a01c502…`, M1H
`60b0cf4e…`. PR #1/#2 open drafts, untouched.

## 2. Batch A correction matrix (genuine product defects)

| ID | Root (M1H) | File · reference | Correction | Regression tests | Verified |
|---|---|---|---|---|---|
| A1 | R9 | `device/hardware_profiler.py` `profile_cpu` (lines 52–85) | `psutil` import in its own try/except; `cpu_count` guarded; optional `cpu_freq` via `getattr(psutil,"cpu_freq",None)` in try/except; absent/failure leaves honest `frequency_mhz = 0`; never guesses | `test_m1i_portability::HardwareProfilerPortabilityTests` (4: missing attr, raising probe, available value, psutil absent); `test_hardware_profiler`, `test_node_routing` | ubuntu/windows/macos |
| A2 | R4 | `proc.py` (registry lines 17–40; helpers 76–170; `spawn/proc_status/terminate/wait_for` 173–289) | POSIX `_CHILDREN` map of `Popen` handles for processes `spawn()` created; `_peek_exited_unreaped` via `waitid(WNOWAIT)` distinguishing `running` / `exited_unreaped` / `exited`; `Popen.poll()` reaps own child; bounded `_REAPED` tombstone (OrderedDict max 1024) guards PID-reuse false negatives; `terminate` signals the verified handle with SIGTERM → bounded wait(5 s) → kill fallback → wait, then reaps; untracked PIDs keep original `os.kill(pid, SIGTERM)` and are never reaped; `wait_for` bounded 0.1 s poll; Windows `tasklist`/`taskkill` branches unchanged | `test_m1i_portability::ProcPosixLifecycleTests` (4 real-subprocess tests: kill+reap+`ChildProcessError` proof, natural exit observed/reaped, `exited_unreaped` state where `waitid(WNOWAIT)` exists, untracked live PID not tracked/reaped) + original `test_owner_tools::TestProc::test_spawn_status_kill` | ubuntu/macos (class explicitly skipped on Windows, original TestProc covers Windows) |
| A3 | R6 | `progress.py` `_error_location_basename` (lines 28–48) used by `normalize_error` (line 71) | Both `/` and `\` treated as separators on every host; Windows drive prefix and UNC/dirs stripped; final filename only; `""` for separator-only/`.`/`..`; detail numeric redaction, error type, exit code and 200-char bound unchanged | `test_m1i_portability::ProgressNormalizationPortabilityTests` (7: drive equality, UNC, mixed/private dirs, POSIX, malformed inputs, drive-relative, category/exit code) + original `test_progress_semantic` | ubuntu/windows/macos |
| A4 | R5 | `sysinfo.py` inventory (lines 47–62) | Windows keeps `str(Path)` drive/home entries; POSIX dedupes root anchor `"/"` only (no home path disclosed, no fabricated devices) | `test_m1i_portability::SysinfoPortabilityTests` + original `test_owner_tools::TestSysinfo::test_inventory_no_secrets` | ubuntu/windows/macos |
| A5 | R10 | `net.py` `_elapsed_s` (lines 35–43), used at lines 72 and 82 | Raw float seconds for success and HTTPError responses; no millisecond rounding to 0.0 and no artificial minimum; timeout/cancel/max_bytes/header-security checks unchanged | `test_m1i_portability::NetDurationPrecisionTests` (4: 25 loopback repeats > 0, 41 µs success boundary, 41 µs 404 boundary, existing limits/security) + original `test_owner_tools::TestNet::test_get_real` | ubuntu/windows/macos |
| A6 | R11 | `tests/test_node_transport.py` `_make_dev_certs` (lines 73–118) | RFC 5280 conformant disposable chain: CA has CA:TRUE, keyCertSign, SKI, AKI(`keyid:always`); leaf has CA:FALSE, digitalSignature/keyEncipherment, serverAuth EKU, SAN `localhost/127.0.0.1`, SKI, AKI(`keyid,issuer`). Verification stays strict; no `verify=False`, no trust-store change; negative tests retained | `test_m1i_portability::TlsFixtureConformanceTests` + all `HttpsLoopbackTests` (incl. `test_unverified_client_rejected`) | ubuntu/windows/macos |

No authorization, privilege, default-deny, grant, single-use approval,
revocation, containment, execution/effect verification, journal or TLS
verification semantics were changed. The POSIX owner-mode privilege contract
(no `ADMIN_REQUIRED`, inert `cand.drive` guard) was **not** changed — it
remains an open independent-review decision.

## 3. Batch B correction matrix and platform skip accounting

| ID | Root (M1H) | File | Correction | New SKIPs |
|---|---|---|---|---|
| B1 | R1 | `tests/test_app_registry.py` | Keeps placeholder-hygiene assertion everywhere; platform-honest expansion (`win32`: `%LOCALAPPDATA%` resolves + `isabs`; POSIX: `%VAR%` stays literal, not `isabs`). `test_m1i_portability::RegistryPlaceholderContractTests` added (2 tests) | none |
| B2 | R2 | `tests/test_ocr_stt_image.py` | `WindowsOcrTests::test_engine_available` / `test_fixture_roundtrip` gated to `win32` (“WinRT OCR (Windows.Media.Ocr via powershell) is Windows-only; see docs/REPRODUCIBLE_SETUP.md”); `test_missing_file_is_not_verified` stays cross-platform; new `OcrUnsupportedPlatformContractTests` asserts non-Windows `present False`, `backend none`, `NOT_INSTALLED`, render `ok False` | non-win: 2; win: 2 (contract tests) |
| B3 | R3 | `tests/test_owner_activation.py` | `TestAdminAndEstop::test_admin_required_without_elevation` / `test_admin_gate_end_to_end` gated to `win32` (“Windows UAC/ADMIN_REQUIRED gate is Windows-only (owner.py); POSIX has no elevation concept”); new `test_posix_admin_state_is_unknown_and_not_faked` asserts `ADMIN_UNKNOWN` + `requires_admin(...)` False; `test_admin_state_honest` + `test_emergency_stop` cross-platform | non-win: 2; win: 1 (contract test; the 2 UAC tests were already skipped on Windows with pre-existing “running elevated” reason) |
| B4 | R7 | `tests/test_v090_phase1.py` | `TestMachineProfile::test_wsl_detection_mock` gated to `win32`; new non-Windows contract test asserts no `wsl` command is invoked and `wsl_distros == []` | non-win: 1; win: 1 |
| B5 | R8 | `tests/test_v090_phase1.py` | `TestExecutionEnvironments::test_windows_paths_conversion` fixture now sets `machine.os = OSInfo(platform="Windows", architecture="x86_64")`; original assertions unchanged | none |
| B6 | R12 | `tests/test_supervised_workers.py` | Kill test uses `make_input(2_000_000)` and asserts `task.alive()`, `result.json` absent and `check_health() == "RUNNING"` **before** the real `terminate()`; interruption → STALLED → recover → INTERRUPTED → retry verified assertions preserved | none |

Newly introduced SKIPs (emitted by `ci/m1i_proof.py` with node id + reason,
never counted as passes):

- **Linux/macOS (5):** `WindowsOcrTests::test_engine_available`,
  `WindowsOcrTests::test_fixture_roundtrip` (WinRT OCR Windows-only);
  `TestAdminAndEstop::test_admin_required_without_elevation`,
  `TestAdminAndEstop::test_admin_gate_end_to_end` (UAC Windows-only);
  `TestMachineProfile::test_wsl_detection_mock` (WSL probing win32-only).
- **Windows (8):** `ProcPosixLifecycleTests` ×4 (POSIX child reaping/zombie
  lifecycle); `OcrUnsupportedPlatformContractTests` ×2 (Windows engine
  behaviour covered by WindowsOcrTests); `TestAdminAndEstop::test_posix_admin_state_is_unknown_and_not_faked`
  (UAC path covered on Windows); `TestMachineProfile::test_wsl_probe_is_not_attempted_on_non_windows_hosts`
  (WSL probing covered on Windows).
- No complete test module was disabled; every gated capability retains a
  declared Windows-only product contract and an honest non-Windows assertion.

## 4. New regression tests

`tests/test_m1i_portability.py` (**23 tests total**; erratum below): HardwareProfilerPortabilityTests
(4), ProgressNormalizationPortabilityTests (7), SysinfoPortabilityTests (1),
NetDurationPrecisionTests (4), ProcPosixLifecycleTests (4; real subprocesses,
POSIX only), TlsFixtureConformanceTests (1), RegistryPlaceholderContractTests
(2). Original assertions for supported platforms are unchanged; Batch B adds
explicit non-Windows contract tests in the OCR/admin/WSL test modules.

> **M1J erratum (2026-12-20):** earlier text said "21 tests total"; the
> actual count is **23** (4+7+1+4+4+1+2 = 23). Confirmed without changing
> tests: source `def test_` methods = 23, pytest `--collect-only` = 23, and
> M1J run `50622725837` executed 23 on ubuntu (23 PASS), macos (23 PASS)
> and windows (19 PASS + 4 declared SKIP in `ProcPosixLifecycleTests`).
> No test code or assertion was modified by this documentation correction.

Local iPadOS check of pure-Python portions (Batch A/B; classes requiring
subprocess/openssl deselected/device-limited): 102 passed; the only 2 local
failures were device-only prerequisites (`do_shell` has no subprocess on iOS;
`python` absent from PATH in the app sandbox). Authoritative results are the
hosted CI runs below.

## 5. Complete Linux, Windows and macOS fast-suite results

Final candidate `d5dda1ec` — workflow run **`50602328119`**, **16/16 jobs
success**; existing Windows `ci` fast gate run `50602328179` **success**
(full/slow job skipped — NOT RUN). Command: `pytest tests -m "not slow"`
(deselect reported by pytest; the m1i runner enforces exit 0, zero FAIL/ERROR
and `git diff --exit-code` source-unchanged checks):

| OS (Python 3.13) | PASS | FAIL | ERROR | SKIP | deselected | cases | job | time |
|---|---:|---:|---:|---:|---:|---:|---|---|
| ubuntu-latest 3.13.18 | **2277** | 0 | 0 | 112 | 55 | 2389 | `156139883072` | 197.5 s |
| windows-latest 3.13.17 | **2272** | 0 | 0 | 117 | 55 | 2389 | `156139883087` | 387.4 s |
| macos-26-arm64 3.13.17 | **2277** | 0 | 0 | 112 | 55 | 2389 | `156139883090` | 599.3 s |

Skip totals: Linux/macOS 107 → 112 (+5 declared platform contracts); Windows
109 → 117 (+8: 4 POSIX proc class, 4 platform-contract tests; Windows 109
already included the two pre-existing “running elevated” admin skips). Skips
are reported separately by identity/reason, never presented as passes.

Other required checks (final run `50602328119`, all jobs success):
- **108-test intake baseline** — success on ubuntu (`156139883026`), windows
  (`156139883066`), macos (`156139883003`): 108 PASS each, 0 SKIP.
- **65-test approval/security baseline** — success on ubuntu
  (`156139883052`), windows (`156139883142`), macos (`156139882981`): 65 PASS
  each, 0 SKIP.
- **Realtime precision repeated-run** — 21 tests × 10 declared repetitions
  clean on ubuntu (`156139883137`), windows (`156139883025`), macos
  (`156139882847`).
- **Recovery lifecycle repeated-run** — 11 tests × 5 declared repetitions
  clean on ubuntu (`156139883181`), windows (`156139883030`), macos
  (`156139883188`).
- **Existing Windows CI workflow** — `ci` run `50602328179` success
  (job `156139882872`, 08:32:25Z–08:39:12Z).
- **Batch A gate (intermediate, retained honestly):** run `50600893638`
  (head `a25e8274`): windows fast suite success (2269 PASS / 113 SKIP);
  ubuntu fast suite 7 FAIL / 2269 PASS / 107 SKIP and macOS 8 FAIL / 2268
  PASS / 107 SKIP — exactly the Batch-B-pending tests (app-registry, OCR ×2,
  admin ×2, WSL, exec-env; macOS additionally the supervised-worker race);
  23-mutation job success; all baselines/realtime/recovery success. Batch A
  `ci` run `50600893550` failed with one unrelated
  `tests/test_terminal_api.py::TerminalRouteTests::test_create_list_get`
  `ConnectionAbortedError [WinError 10053]` (1 failed / 2269 passed / 113
  skipped); it passed on the Batch A windows fast-suite job and on final
  Batch B runs — recorded as an observed pre-existing Windows flake (client
  sends a body on GET while the HTTP/1.0 `Connection: close` server does not
  drain it → RST race), not fixed in M1I.

## 6. Preserved M1C–M1G security evidence

- M1G realtime/recovery corrections: re-verified in this M1I final run
  (realtime ×10 and recovery ×5 clean on all three OS); M1G evidence remains
  in `docs/m1g/`.
- **48/48 IDE integration (Linux, Windows, macOS):** retained from M1C/M1D
  evidence; not rerun — no M1I commit touches the IDE chain, harness or the
  48-case suite.
- **8/8 approved-grant mutation proof (M1E):** retained from `docs/m1e/`; not
  rerun — no M1I commit touches `bridge.py`, `aether_policy_bridge.py`,
  `executor.py`, `runtime.py`, `actions.py`,
  `tests/test_approved_grant_mutations.py`, `tests/test_external_approvals.py`
  or `tests/test_m1c_policy_evidence.py`; those files are byte-identical to
  M1E head `807ab222` (commit file lists for M1F–M1I contain none of them).
- **Intake mutation proof:** 23/23 detected on the corrected candidate
  (final job `156139883088` success 08:46:54Z; also Batch A job
  `156135337213` success 08:31:58Z) using the unchanged M1F harness
  (`--expect-mutations 23` exit-0 gate).
- Historical failing results preserved: M1F/M1G/M1H runs and M1I Batch A run
  `50600893638` / `50600893550` are not deleted or re-run-to-green.

## 7. Mutation-proof results

- 23 intake mutations (M1F harness unchanged): **success** on Batch A and on
  final Batch B candidate, ubuntu 3.13, `ci/m1f_proof.py --expect-mutations 23`
  (wrapper requires outer pytest exit 0, sources unchanged, and all 23 records
  with exact-one anchor, applied, compiled, inner rc=1, expected tests among
  FAILED node ids, no missing expected tests, no runner/skip substitution).
- 8 approved-grant mutations: retained with source-equivalence (see §6); not
  rerun.

## 8. Remaining defects and risks (self-review only)

1. **POSIX owner-mode privilege contract — OPEN (unchanged):** no
   `ADMIN_REQUIRED` path guard on POSIX; `owner.resolve_owner_path`’s
   `cand.drive` check is inert on POSIX. M1I only gates Windows-UAC tests and
   asserts `ADMIN_UNKNOWN`/`requires_admin False` cross-platform. Independent
   human decision required.
2. **Process ownership:** tracked children are terminated/reaped through the
   verified `Popen` handle; untracked PIDs keep the original owner-authorized
   PID-only SIGTERM path (not identity-verified beyond PID) — unchanged,
   flagged for review. `_REAPED` tombstones bounded to 1024.
3. **Error-signature format change:** Windows-style paths normalize to
   `@ filename` on POSIX now (previously retained drive/dir text). Restores
   cross-platform equality and reduces disclosure; historical POSIX grouping
   for such logs changes.
4. **Duration precision convention:** `net.http_get.duration_s` and
   `voice/realtime.py` latencies now return raw floats; consumers examined
   are display/report only; `tools/router` has separate rounding (out of
   scope, untouched).
5. **TLS fixture-only change:** product TLS verification strict and
   unchanged; negative tests retained.
6. **Observed Windows flake:** `test_terminal_api` GET-with-body /
   `Connection: close` RST race observed once on Batch A `ci`; candidate for
   separate reviewed work.
7. **Not rerun / not executed:** full/slow release proof NOT RUN; MAT
   checkout and real Ollama inventory absent (persistent skips); IDE 48/48 and
   8/8 grant-mutation retained by source-equivalence; mutation proof
   ubuntu-3.13 only.

## 9. Changed-file hashes and GitHub links

sha256 (final bytes; full table in `docs/m1i/evidence/VERIFICATION.json`):

| File | Batch | bytes | sha256 |
|---|---|---:|---|
| `device/hardware_profiler.py` | A | 26341 | `11f88c1ca367cc2294eed01cd17de1fa6b89be17e041e7ac6a36d1858a4626eb` |
| `proc.py` | A | 11071 | `ed1991b1cb38fa436bcf38abced11fd499c0d9967cdcc9164cdd4c4a0f765d9b` |
| `progress.py` | A | 6691 | `dc8892c182fe55c9da0864830205c5156e021e3f3146dd0346fef34870f373e9` |
| `sysinfo.py` | A | 3197 | `505b006ed61c47ceec92dedf0f55c3b0386de1d989af98e46a45a15213cca485` |
| `net.py` | A | 4351 | `ec44f81c9fdd82bda7c64b43e7e6775ccb628e43b722ff42cc3f8d2bf52aed4c` |
| `tests/test_node_transport.py` | A | 34233 | `660b5ac1e6222fcfb8be26c8dbc4254041c224c73d70718e8215d44d7b47c4d2` |
| `tests/test_m1i_portability.py` | A+B | 15464 | `8a6703c2ba2910acd3bf3c2573a8ba4548dfe428799f4a5d0b9a9cd698ca2d6c` |
| `ci/m1i_proof.py` | A | 8539 | `0a82ac07dbb97e5b7836464d97ef722793ecda25487e428dc85047f41530272b` |
| `.github/workflows/m1i-verify.yml` | A | 7716 | `5959859b1bf116559929c416474b05bcafa2f603e1735445d7d4533dd9dd52cb` |
| `tests/test_app_registry.py` | B | 4624 | `6e3a03a9c9cac6883ffa133e32d1912ddcad865cf223f8a4e3a630376494f1abe5` |
| `tests/test_ocr_stt_image.py` | B | 6359 | `bc53f4bf930c393102c16b1837de8ccaa173f965e4c491b6d38aaaf1fe898dbc` |
| `tests/test_owner_activation.py` | B | 7937 | `634a09e633c3b54c4592aa138ea3f8daad7cc952e3a43338ff76a07a7cd3f57e` |
| `tests/test_v090_phase1.py` | B | 22227 | `eb272d792c6b40dbb76ebbf4826d1bb1ea6920b3104f3c44b62f5551c67fd48b` |
| `tests/test_supervised_workers.py` | B | 26113 | `5540a7758c8d31e4cb5958313e65f8bc5018c75fa167c9a97da7ff2350ee4f26` |

Artifacts from run `50602328119` (21-day retention, ~2027-01-10): fast suite
`17356303025` `c61d4aff…e2c3` (ubuntu), `17356457670` `7fe46bfa…0a227b`
(windows), `17357100244` `41ff612d…1d07` (macos); mutations `17357250911`
`8b77946d…aa8e`; intake baseline `17356198177`/`17356770283`/`17355429493`;
security baseline `17356765317`/`17355728367`/`17356386016`; realtime
`17355849760`/`17355932937`/`17355519067`; recovery
`17356630801`/`17356675579`/`17355579282`. Full digests in the evidence JSON.

Links: run https://github.com/jayprophit/Agent-Bridge/actions/runs/50602328119
· ci https://github.com/jayprophit/Agent-Bridge/actions/runs/50602328179
· Batch A run https://github.com/jayprophit/Agent-Bridge/actions/runs/50600893638
· Batch A ci https://github.com/jayprophit/Agent-Bridge/actions/runs/50600893550
· commits `a25e8274…`, `d5dda1ec…`, docs commit (head).

## 10. Updated independent-review handoff

`docs/m1h/REVIEW_HANDOFF.md` §10 (“M1I candidate addendum — SELF-REVIEW
ONLY”) added: M1I scope/commit chain, production change table with security
notes, test/fixture changes and skip inventory, final verification evidence
and artifacts, residual risks and open decisions, and updated reviewer
questions (POSIX privilege contract; tracked vs untracked PID termination;
signature-format change; raw-float duration convention; promoting
non-Windows CI gates; separate fix for the `test_terminal_api` race; release
authorization withheld). It is explicitly marked prepared for independent
review, not independently approved; all M1H open decisions remain open.

## 11. Actual release blockers

- Independent human security/code review: **NOT DONE** (assistant self-review
  only).
- Full/slow release proof: **NOT RUN** (`ci` full job skipped).
- MAT checkout and real Ollama model inventory: unprovisioned (persistent
  skips remain); no fabricated prerequisites.
- PR #1/#2 remain drafts; no M1I PR authorized; no merge/deploy/release.
- POSIX privilege/owner-mode contract decision still open; mutation proof
  ubuntu-3.13 only; Windows `test_terminal_api` flake observed once, retained.

## 12. Proposed M1J milestone

1. Independent human security/code review of M1C–M1I (decision on POSIX
   privilege contract, untracked-PID termination, signature-format change,
   duration precision, TLS fixture approach, non-Windows gate promotion).
2. If authorized: make non-Windows fast suites part of the repository gate
   (`ci.yml` matrix decision) — evidence already green in
   `.github/workflows/m1i-verify.yml`; add ubuntu/macos jobs deliberately
   after review.
3. Separately triaged, narrowly scoped fix for the pre-existing
   `test_terminal_api` GET-body/`Connection: close` Windows RST race (test
   client or server drain semantics) with reviewer approval.
4. Authorized provisioning of MAT + local Ollama inventory to clear the two
   persistent skips, then the full/slow release proof on the reviewed
   candidate; final PR #1 / PR #2 / integration decision.
5. Any further cross-platform hardening requested by review.

*SELF-REVIEW ONLY. Prepared for independent human review — not independently
approved. STOP after implementation, verification, GitHub backup and
reporting; no PR creation, merge, deployment, release or mobile execution.*
