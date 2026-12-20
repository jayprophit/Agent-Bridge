# Agent-Bridge — Independent security / code review handoff (M1C–M1H)

**Status: PREPARED FOR INDEPENDENT HUMAN REVIEW — NOT INDEPENDENTLY APPROVED.**
This package was assembled by the assistant from verified GitHub state, CI
logs and repository evidence. It is review input, not an approval, not a
merge authorization, and not a release recommendation. No merge, deploy,
release, training, live-provider call or mobile-execution enablement is
authorized by anything in this document.

---

## 1. Scope and commit chain (all stacked on `main`)

`main` (unchanged): `fda42f3f52115df1c8080ecaa84c005ee904af14`

| Phase | Branch | Head | Commits (oldest → newest) | Draft PR |
|---|---|---|---|---|
| M1C | `fix/m1c-bridge-policy-and-evidence` | `3277c036b5c17ea6b58ab09bd0267bc08dbe98e8` | `a5069827`, `fad55d65`, `48b67f60`, docs `3a37b795`, `fe2af6b1`, `3277c036` | #1 (draft) |
| M1D | `investigation/m1d-verification-gates` | `10d100a3bc5ebd421e7946a4e21ac176c3170edc` | `094c8459`, `f45c38d9`, `10d100a3` | #2 (draft) |
| M1E | `fix/m1e-grant-mutation-verification` | `807ab222b0308010c93cfcead2b534c3129c7836` | `8d37c4c0`, `807ab222` | none |
| M1F | `verification/m1f-intake-mutation-proof` | `cb4785693aefd5d94cf0a871722c36b062f0d9e1` | `f5356ca8`, `08967aa5`, `cb478569` | none |
| M1G | `fix/m1g-realtime-and-recovery-reliability` | `8a01c502b02bc22f57a9fb24b5c2a953d3b092d4` | `3a9c4d35`, `523e6b82`, `8a01c502` | none |
| M1H | `investigation/m1h-cross-platform-assurance` | `641e3706…` + docs commit | `641e3706`, docs commit | none |

M1H is investigation-only; it changed no production code, original assertion
or existing workflow. The M1C–M1G stack is what needs independent security
review; M1H adds the cross-platform portability findings in §7.

## 2. Exact production source changes (M1C–M1G)

Only these production files differ from `main` across M1C–M1G (line counts
from the GitHub commits API; exact text via
`git diff main...8a01c502b02bc22f57a9fb24b5c2a953d3b092d4 -- <path>` or the
GitHub compare view):

| File | Commits | + / − | Change summary |
|---|---|---|---|
| `actions.py` | M1C `a5069827` | +11 / −0 | canonical action validation / payload slot conflict handling (D5) |
| `aether_policy_bridge.py` | M1C `a5069827` | +28 / −6 | policy-bridge alignment |
| `bridge.py` | M1C `a5069827`, `fad55d65` | +169 / −126 | approval/grant lifecycle, execution evidence honesty, recovery loader rejection of uncheckable records, fenced untrusted text, idempotency store merge/lock, request cancel |
| `executor.py` | M1C `a5069827`, `fad55d65`, `48b67f60` | +103 / −30 | authority/approval enforcement, effect verification, byte-exact write verification (mockable), protected-prefix path checks, single-use grants |
| `runtime.py` | M1C `a5069827`, `fad55d65` | +5 / −2 | runtime wiring for the above |
| `voice/realtime.py` | M1G `3a9c4d35` | +10 / −3 | `TurnEvidence.latencies_ms` keeps full float-ms precision (was `round(v,2)` which zeroed 1–26 µs TTFT); explicit `None` checks keep missing measurement `0.0`; budget check still on measured values |

M1D, M1E, M1F and M1H: no production source change (M1E repaired a mutation
anchor in `tests/test_approved_grant_mutations.py`; M1F hardened
`tests/test_actions_intake_mutations.py`; M1G changed
`tests/test_realtime.py` +6 precision regressions and
`tests/test_recovery_privacy.py` listener-safe shutdown checks + restart-cycle
test; M1H adds `ci/m1h_triage.py`, `.github/workflows/m1h-triage.yml` and
`docs/m1h/**`). New CI/harness files: `ci/m1c_verify.py`,
`ci/m1c_progress.py`, `ci/m1c_expected_ide_cases.json`, `ci/m1d_*`,
`ci/m1e_proof.py`, `ci/m1f_proof.py`, `ci/m1f_realtime_probe.py`,
`ci/m1g_proof.py`, `ci/m1g_repro.py`, `ci/m1h_triage.py`, workflows
`m1c-verification.yml`, `m1d-diagnostics.yml`, `m1d-offline-proof.yml`,
`m1e-verify.yml`, `m1f-verify.yml`, `m1f-baseline-diag.yml`, `m1g-verify.yml`,
`m1h-triage.yml`. Tests: `tests/test_m1c_policy_evidence.py` (+400),
`tests/test_approved_grant_mutations.py` (+122/−16),
`tests/test_actions_intake_mutations.py` (+116/−10),
`tests/test_realtime.py` (+106), `tests/test_recovery_privacy.py` (+139/−14).
Nothing else in the tree differs from `main` except docs/evidence
(`docs/m1c/**`, `docs/m1d/**`, `docs/m1e/**`, `docs/m1f/**`, `docs/m1g/**`,
`docs/m1h/**`).

## 3. Authorization and trust boundaries (as verified)

- Authority never comes from payload: `owner_mode`, `principal`, `approval`
  and profile escalation are validated against runtime configuration
  (M1C tests); owner activation requires both profile selection and explicit
  `owner_authorized` flag.
- Workspace containment: canonical workspace-root resolution; payload path
  cannot override the validated resource (D5); escapes/globs/absolute refs
  refused (400); `.bridge` internal audit paths protected.
- Action identity: opaque action ids; collisions across fingerprints →
  409; task/session scoping of ids; idempotency requires action fingerprint
  and effect verification before reuse; forged/uncheckable records cannot
  certify an effect and are dropped at recovery.
- Approvals: single-use approval ids, atomic consumption, standing-grant
  revocation across normal/denied/cancelled/exception paths (M1E anchor
  repair verified 8/8 mutations); ASK fail-closed when non-interactive.
- Truthful outcome semantics: `SUCCEEDED / DENIED / FAILED / CANCELLED /
  WAITING_APPROVAL`, blocked-vs-success distinction, verification recomputed
  from the world (not from worker claims); conservative task outcomes; no
  invented success after restart (404 unknown action id).
- Journal/privacy: payload values redacted to SHA-256 digests at persistence
  boundaries; live approval events intentionally carry the content for the
  human decider; verified with canaries across results, events, exports,
  manifests, scorecards, timelines, status and disk.
- Transport/service: `/v1` bound to loopback unless explicitly approved;
  node HTTPS transport verifies certificates (dev-CA fixture only in tests);
  no mTLS requirement by default; verification failures rejected.
- Platform-bounded capabilities (declared in `docs/REPRODUCIBLE_SETUP.md`):
  Windows UAC admin gate (`owner.requires_admin` False on POSIX), WinRT OCR
  (Windows-only, honest NOT_INSTALLED elsewhere), WSL probing (win32 hosts),
  SAPI TTS/Edge CDP (Windows-only). M1H flags that POSIX owner mode has no
  `ADMIN_REQUIRED` path guard and relies on OS DAC — reviewer judgment
  requested (see §9 Q1).

## 4. Execution / effect evidence semantics

- Outcome states distinguish request, authorization, method entry, execution,
  verified effect and replay. `executed` / `effect_verified` /
  `authorization_granted` / `execution_started` are recorded per action.
- Writes verified byte-exact against expected UTF-8 bytes (mockable
  verification hook); forged/absent effect claims refused; recorded
  success re-checked against the world before idempotent reuse; unverifiable
  records audited/rejected; shell records not replayable.
- Realtime latency evidence (`voice/realtime.py`): measured `model_ttft_ms`,
  `first_phrase_ms`, `turn_ms` keep full float millisecond precision; `0.0`
  now means absent/zero measurement, never "rounded down"; `LatencyBudget.check`
  still compares unrounded measured values; budget targets unchanged.
- Recovery/lifecycle evidence (`tests/test_recovery_privacy.py` POSIX/Windows
  listener checks): no longer uses raw `bind()` (TIME_WAIT is not a listener);
  asserts thread termination, closed listening socket (`fileno() == -1`) and
  absence of listeners via POSIX connect-refused or Windows OS TCP table;
  keeps 404-not-invented and persisted-effect assertions; adds repeated
  restart-cycle coverage.

## 5. Security regression coverage (preserved, verified)

| Suite | Result | Where |
|---|---|---|
| 48/48 IDE integration (Linux, Windows, macOS; macOS reproduced twice) | preserved (M1C/M1D evidence; not rerun in M1H — files untouched) | `docs/m1c/`, `docs/m1d/` |
| 40 M1C policy/evidence regressions (`tests/test_m1c_policy_evidence.py`) | 40/40 on ubuntu/windows/macos (M1C/M1D/M1E); part of the 65 baseline | M1C run 50463516973; M1D 50518228865 |
| 25 approval tests (`tests/test_external_approvals.py`) | pass | M1F/M1G baselines |
| 65 security baseline (25 + 40) | success on ubuntu/windows/macos in M1G run 50587577380 (65 PASS at M1F) | M1G jobs 156094145129 / 156094144903 / 156094145201 |
| 8/8 approved-grant mutation proof | 8/8 caught after anchor repair (M1E) | M1E `docs/m1e/` |
| 23/23 intake mutation proof | 23/23 caught on M1F base (twice, run 50525302954 & 50527639521) and on corrected M1G candidate (run 50587577380 job 156094145089); harness requires exact-one anchor, applied+compiled mutation, inner rc=1, expected tests among FAILED nodeids, no error/skip substitution | `docs/m1f/`, `docs/m1g/` |
| 108/108 intake baseline (6 files) | 108 PASS / 0 FAIL on ubuntu/windows/macos (M1G run 50587577380) | M1G report |
| Realtime precision | 21 tests × 10 declared runs clean on all 3 OS (30/30); base reproduced 5/5 fail ubuntu+macOS, local iPadOS fail→pass | `docs/m1g/` |
| Recovery lifecycle | 11 tests × 5 declared runs clean on all 3 OS (15/15; 75 restart-cycle listener checks); base reproduced 5/5 fail ubuntu+macOS; Windows helper defect from run 50585437418 preserved and fixed in 523e6b82 | `docs/m1g/` |
| Existing `ci` Windows fast gate | success on M1G head (50587577378), M1G docs (50589121169), M1H head (50594685286); fast suite windows 2253 PASS / 0 FAIL / 109 SKIP / 55 deselected | runs above |
| Historical failures preserved | 50585437418 (M1G run 1: Windows listener helper failure), 50585437294 (ci fail), 50587577380 (overall fail: 2 pre-existing non-Windows fast-suite jobs), M1F/M1E failures | GitHub runs |

## 6. Outstanding risk register (for reviewer)

1. **POSIX owner mode has no admin/system-path guard** (UAC is Windows-only;
   `owner.requires_admin` False on POSIX; `resolve_owner_path` drive guard
   inert because `Path.drive == ""`). Owner mode relies on OS DAC. Decide
   whether a POSIX warning/guard contract is required.
2. **Windows-only CI gate**: `ci.yml` fast gate runs on windows-latest only;
   non-Windows fast suites are red (10 Linux / 16 macOS) and are not gates.
3. **Portability defects found in M1H** (no fixes authorized yet; §7):
   hardware profiler macOS `cpu_freq` AttributeError; `proc` POSIX zombie/
   reaping; `progress.normalize_error` host-dependent basename (also retains
   path text on POSIX); `sysinfo.inventory` empty drives on POSIX;
   `net.http_get` `duration_s` rounded to 0.0 for sub-ms loopback responses.
4. **Test-contract/fixture/race issues**: Windows-only capability tests run
   everywhere (OCR, UAC admin, WSL mock, Windows-seed app registry); exec-env
   fixture omits OS platform; dev TLS cert fixture lacks AKI/SKI and depends on
   host OpenSSL CLI version; supervised-worker kill test races on fast hosts.
5. **Host OpenSSL variation** (Python ssl 3.5.5 Linux vs 3.5.9 macOS; CLI
   3.5.5 vs 4.1.1) changes test fixture behaviour — fixture conformance must
   not mask real TLS verification (it did not: verification correctly failed).
6. **Unprovisioned release proofs/prerequisites**: full/slow suite NOT RUN;
   MAT checkout and real Ollama model inventory absent (persistent skips);
   mutation proofs run on ubuntu-3.13 only; macOS `/health` probe coupling
   noted in M1D remains optional follow-up review work.
7. **Trust boundary notes**: `/v1` loopback binding with explicit public-bind
   guard; token/owner flags flow only from runtime configuration; no live
   provider calls performed in any phase; IDE integration and approval-grant
   harnesses unaffected by M1G/M1H.

## 7. Known portability defects & M1H triage summary

Full matrix, evidence, root causes, classifications, patch proposals and
per-test regression requirements: `docs/m1h/REPORT.md` and
`docs/m1h/evidence/VERIFICATION.json`; evidence artifacts preserved 21 days
from runs `50594685353` (triage) and `50587577380` (M1G).

- 26 failing platform results → **16 distinct tests**, **12 root causes**.
- **6 genuine product portability defects** (indices 5 `proc` zombie/reaping;
  6 `sysinfo` drives; 7 `progress.normalize_error`; 10+11 hardware profiler
  macOS `cpu_freq`; 14 `net.http_get` duration rounding).
- **10 test-side issues** (Windows-only capability assertions gated by
  documented contract: OCR ×2, UAC admin ×2, WSL mock, app-registry Windows
  seed; fixture OS field; TLS dev-cert AKI/SKI; supervised-worker kill race).
- **No failure introduced by M1G**; all 16 fail on the unchanged M1F baseline
  under equivalent runners/dependencies/node selection (two outcomes flip
  with timing: indices 14, 15).

## 8. Diff, hashes and reproducible commands

- Branch heads/commits: §1. Production diff:
  `git diff main...8a01c502b02bc22f57a9fb24b5c2a953d3b092d4 -- <path>`.
- M1H preserved source hashes (sha256): `ci/m1h_triage.py` 10 612 B
  `6976cf3255798459fd4e36b6a07e30effa1bbd004a4a0d480375138ef273b5cf`;
  `.github/workflows/m1h-triage.yml` 2 541 B
  `61c753352defa60a08c9f7847744d9de22a1072ddfeab8decc081ffb1c05a4bc`;
  `docs/m1h/evidence/VERIFICATION.json` 42 613 B
  `3acf164567749d1e7f1eeb2fb55b58edbf34124ab1ae978080e2ffc4782b0b48`.
- M1G source hashes are in `docs/m1g/evidence/VERIFICATION.json` and
  `docs/m1g/REPORT.md` (e.g. `voice/realtime.py` sha256
  `7d98734a3fcbd623fb06589923819a4f3c375b591d36b15dbe67bd6f8959e883`).
- Reproduce any triaged failure individually:
  `python -m pytest "<node id>" -q --no-header -p no:cacheprovider --tb=long`
- Reproduce triage matrix: `python ci/m1h_triage.py --label native --bound-s 300`
- Baseline comparison: checkout target head, then
  `git checkout cb4785693aefd5d94cf0a871722c36b062f0d9e1 -- .` followed by
  `python ci/m1h_triage.py --label m1f_baseline --bound-s 300`.
- M1G verification: `python ci/m1g_proof.py --label <label> --repeat <N> <targets>`;
  mutation proof: `python ci/m1f_proof.py --expect-mutations 23 --bound-s 3300 tests/test_actions_intake_mutations.py`.
- Windows fast gate command (unchanged `ci.yml`):
  `python -m pytest tests -m "not slow" -q --no-header -p no:cacheprovider`.

## 9. Questions requiring independent human judgment

1. Is POSIX owner mode without a path-based admin/root guard (Windows UAC
   semantics cannot apply) acceptable under OS DAC, and is the inert
   `cand.drive` check in `resolve_owner_path` acceptable or should it be
   replaced by an explicit POSIX scope guard?
2. Should `expand_record_paths` expand `%VAR%` placeholders on POSIX (dual
   syntax) or is the workstation seed contractually Windows-only with gated
   tests?
3. Is explicit platform gating (with honest NOT_INSTALLED/UNKNOWN/False
   cross-platform assertions and explicit skip accounting) acceptable for the
   Windows-only capability tests (WinRT OCR, UAC admin, WSL)? Any objection to
   reporting those as skips in a future non-Windows gate?
4. For WSL and execution-environment tests, is gating to Windows sufficient or
   should WSL parsers / environment discovery be refactored to be host-
   independent and covered on every runner?
5. Should `norm_error`-style signature changes (R6) be accepted given they
   alter historical recurrence grouping while reducing path text retained?
6. Is a raw-float / µs precision policy acceptable for latency/duration
   evidence (`voice/realtime.py`, `net.http_get`) — consistent evidence
   precision across the product?
7. Should the non-Windows fast suites become blocking CI gates once these 16
   issues are corrected, and on which OS/Python matrix (Linux 3.13, macOS
   arm64 3.13, Windows 3.13)?
8. Is the dev TLS fixture AKI/SKI correction sufficient, or should node
   transport tests use a pinned programmatic certificate generator instead of
   host `openssl` CLI?
9. For the supervised-worker race: is hardening the test (larger workload +
   explicit precondition) sufficient, or is any change to `check_health`
   DONE-over-dead-process semantics desired?
10. Are the proposed `proc` reaping changes acceptable from a security
    standpoint (waitpid scope, signal targeting exact pid, no group kills)?
11. Should the 23-mutation intake proof be required beyond ubuntu-3.13 (e.g.
    Windows) before a release decision?
12. What further authorization (if any) is required for M1I fixes, and should
    PR #1 / PR #2 remain drafts until this review completes?

*Prepared for independent review — not independently approved. No merge,
deployment, release, training, live-provider call or mobile execution is
authorized by this package.*

---

## 10. M1I candidate addendum — cross-platform corrections (SELF-REVIEW ONLY)

**Status: prepared for independent human review; NOT independently approved.**
Assistant findings below are self-review only. Independent human security
approval remains NOT DONE and open review decisions remain open (POSIX
privilege contract, process ownership, command execution, identity, TLS,
release authorization). This addendum extends the M1C–M1H handoff above; the
M1H risk register, guarantees and reviewer questions remain in force unless
superseded here. No merge, deployment, release, training, live-provider call
or mobile execution is authorized by M1I evidence.

### 10.1 M1I scope and commit chain

Branch `fix/m1i-cross-platform-portability` (isolated, based on M1H head
`60b0cf4e7c4a311311f97c5751c5fa7c4a0c3b7b`):

- `a25e8274364958df5a27cd169f8a727aaad8504f` — **Batch A**: corrections for
the five genuine product-defect roots from M1H (R4 `proc`, R5 `sysinfo`,
R6 `progress`, R9 `hardware_profiler`, R10 `net`) plus the R11 TLS
fixture-conformance change, focused regressions, `ci/m1i_proof.py` and
`.github/workflows/m1i-verify.yml`.
- `d5dda1ec45e4c0f0f8ba47d27fa6fc31fcf152a6` — **Batch B**: test-side
platform contracts/fixtures (R1 app-registry seed, R2 WinRT OCR, R3 Windows
UAC tests, R7 WSL mock, R8 execution-env fixture, R12 supervised-worker kill
race). No production source changed in Batch B.
- Docs commit: `docs/m1i/REPORT.md`, `docs/m1i/evidence/VERIFICATION.json`,
this addendum. No new PR created; PR #1/#2 unchanged drafts.

### 10.2 M1I production source changes (Batch A)

| File | Change | Security note |
|---|---|---|
| `device/hardware_profiler.py` (`profile_cpu`) | optional psutil probes guarded (`getattr(psutil,"cpu_freq",None)`, per-probe try/except); absent/failing probe leaves honest default `frequency_mhz = 0` | no fabricated values; capability reporting only |
| `proc.py` | POSIX child registry retaining only `Popen` handles this module spawned; `waitid(WNOWAIT)` peek distinguishing `running` / `exited_unreaped` / `exited`; `Popen.poll()` reap for own children; bounded `_REAPED` tombstone (OrderedDict, 1024) for PID-reuse false negatives; `terminate` signals the verified child handle with bounded wait/kill+reap; untracked PIDs keep original behaviour and are never reaped; `wait_for` bounded 0.1 s poll; Windows tasklist/taskkill paths unchanged | no new signal targets (handle-based for own children; exact PID for untracked owner-authorized path); no privilege change; no arbitrary child reaped |
| `progress.py` | new `_error_location_basename` treats `/` and `\` as separators on every host, strips Windows drive/UNC/directory parts, returns only filename, rejects separator-only/`.`/`..`; `normalize_error` uses it (error category, numeric redaction, exit code, 200-char bound unchanged) | reduces path disclosure on POSIX; signature format changes for Windows-style paths on POSIX (historical grouping impact documented) |
| `sysinfo.py` | drives enumeration portable: Windows keeps `str(Path)` drive/home entries; POSIX reports deduplicated root anchor `/` (no home path, no fabricated devices) | no secrets added; no-secret regex unchanged |
| `net.py` | `_elapsed_s` returns raw float seconds for success and HTTPError responses (no ms rounding to 0.0, no artificial minimum); timeout/cancel/max_bytes/header-security behaviour unchanged | evidence precision only |

### 10.3 M1I test/fixture changes (Batch A + Batch B)

- Batch A: `tests/test_node_transport.py:_make_dev_certs` now emits RFC 5280
  conformant disposable CA/leaf (SKI+AKI on both, CA:FALSE, keyUsage,
  serverAuth EKU, SAN). Verification remains strict; no `verify=False`, no
  trust-store change; `test_unverified_client_rejected` retained. New
  `tests/test_m1i_portability.py`: fake-psutil honesty, path/UNC/malformed
  signature cases, drives, net 41 µs boundary + 25 loopback repeats +
  limits/security checks, POSIX real-subprocess lifecycle/reaping/PID-reuse
  tests (class skipped on Windows with explicit reason), TLS fixture extension
  conformance, registry placeholder contract.
- Batch B: `tests/test_app_registry.py` keeps placeholder hygiene and asserts
  platform-honest `%LOCALAPPDATA%` expansion (±isabs);
  `tests/test_ocr_stt_image.py` gates the two WinRT engine tests to win32 and
  adds `OcrUnsupportedPlatformContractTests`; `tests/test_owner_activation.py`
  gates the two UAC denial tests to win32 and adds a POSIX
  `ADMIN_UNKNOWN`/`requires_admin` False contract test;
  `tests/test_v090_phase1.py` gates the WSL mock to win32, adds a non-Windows
  no-`wsl`-probe contract test, and sets `machine.os = OSInfo(platform="Windows")`
  in the WSL fixture; `tests/test_supervised_workers.py` kill test uses a
  2,000,000-line workload and asserts `alive()`, no `result.json` and
  `check_health() == "RUNNING"` before the real `terminate()` (interruption,
  recovery and verified-retry assertions preserved).
- Newly introduced SKIPs (all reported by `ci/m1i_proof.py` with identity and
  reason): Linux/macOS = 5 (`WindowsOcrTests::test_engine_available`,
  `test_fixture_roundtrip`; `TestAdminAndEstop::test_admin_required_without_elevation`,
  `test_admin_gate_end_to_end`; `TestMachineProfile::test_wsl_detection_mock`).
  Windows = 8 (the 4 `ProcPosixLifecycleTests` POSIX-only tests; the 2
  `OcrUnsupportedPlatformContractTests`; `test_posix_admin_state_is_unknown_and_not_faked`;
  `test_wsl_probe_is_not_attempted_on_non_windows_hosts`). No module was
  disabled; every gated capability has an explicit honest cross-platform
  contract check and a declared Windows-only product contract.

### 10.4 M1I verification evidence (run on candidate `d5dda1ec`)

- Workflow run `50602328119` (“M1I cross-platform corrections verification”):
  **all 16 jobs success**. Windows `ci` fast gate run `50602328179`: **success**
  (full/slow job skipped — NOT RUN).
- Full fast suite (`pytest tests -m "not slow"`, `ci/m1i_proof.py`, sources
  unchanged before/after): ubuntu **2277 PASS / 0 FAIL / 0 ERROR / 112 SKIP /
  55 deselected** (2389 cases, 197.5 s); macOS arm64 **2277 / 0 / 0 / 112 / 55**
  (599.3 s); windows **2272 / 0 / 0 / 117 / 55** (387.4 s).
- 108-test intake baseline: success on ubuntu/windows/macos (108 PASS, 0 SKIP).
- 65-test security baseline (25 approval + 40 M1C regressions): success on all
  three OS (65 PASS).
- Realtime precision: 21 tests × 10 declared repetitions clean on all three OS.
- Recovery lifecycle: 11 tests × 5 declared repetitions clean on all three OS.
- 23-mutation intake proof (M1F harness unchanged): success on Batch A
  (`156135337213`, 08:31:58Z) and on the final Batch B candidate
  (`156139883088`, 08:46:54Z), ubuntu 3.13, `--expect-mutations 23` exit 0.
- Preserved M1C–M1G evidence (retained, not rerun — no M1I commit touches the
  corresponding files/harnesses): 48/48 IDE integration (Linux/Windows/macOS),
  8/8 approved-grant mutation proof (M1E; `docs/m1e/`), M1F/M1G intake
  mutation records, M1G realtime/recovery records.
- Historical intermediate failures retained: Batch A run `50600893638`
  (ubuntu fast suite 7 FAIL / 2269 PASS / 107 SKIP; macOS fast suite 8 FAIL /
  2268 PASS / 107 SKIP — exactly the Batch B-pending tests; windows fast suite
  success 2269 PASS / 113 SKIP; 23-mutation job success) and `ci` run
  `50600893550` failure (one unrelated `tests/test_terminal_api.py::TerminalRouteTests::test_create_list_get`
  `ConnectionAbortedError [WinError 10053]`; 1 failed / 2269 passed / 113 skipped).
- Artifacts (21-day retention, ~2027-01-10) from run `50602328119`: fast-suite
  ubuntu `17356303025` sha256 `c61d4aff…e2c3`; windows `17356457670` `7fe46bfa…0a227b`;
  macos `17357100244` `41ff612d…1d07`; intake-mutations `17357250911`
  `8b77946d…aa8e`; intake baseline `17356198177`/`17356770283`/`17355429493`;
  security baseline `17356765317`/`17355728367`/`17356386016`; realtime
  `17355849760`/`17355932937`/`17355519067`; recovery
  `17356630801`/`17356675579`/`17355579282`. Full digests in
  `docs/m1i/evidence/VERIFICATION.json`.

### 10.5 Residual risks / open questions after M1I (self-review only)

1. **POSIX privilege contract remains OPEN (unchanged by M1I):** POSIX owner
   mode has no `ADMIN_REQUIRED` path guard and `resolve_owner_path`’s
   `cand.drive` check is inert on POSIX; OS DAC is relied on. M1I only gates
   the Windows-UAC tests and adds an explicit POSIX `ADMIN_UNKNOWN` contract
   test. No product authorization semantics were changed. Independent human
   decision required.
2. **Process ownership semantics:** POSIX `spawn` now retains child handles
   and reaps only its own children; `terminate` on a tracked child uses the
   verified Popen handle; **untracked** PIDs keep the original owner-authorized
   `os.kill(pid, SIGTERM)` behaviour (existence-checked by the OS, not
   identity-verified beyond PID) — unchanged from before M1I, flagged for
   reviewer judgment. `_REAPED` tombstones are bounded (1024).
3. **Progress signature format change:** on POSIX, Windows-style paths in
   errors now normalize to `@ filename` (previously drive/dir text retained).
   This restores Windows/POSIX signature equality and reduces disclosure, but
   changes historical recurrence grouping for such logs.
4. **Duration precision policy:** `net.http_get` now returns raw float seconds
   (success and HTTPError), consistent with M1G `voice/realtime.py`; consumers
   examined are display/report only (`resultkit` prints it; `tools/router` has
   its own independent rounding). No artificial minimum added.
5. **TLS fixture only:** dev certificates are RFC 5280 conformant; production
   TLS verification, trust policy and negative tests are unchanged.
6. **Observed Windows flake (not caused by M1I code, not fixed):** `test_terminal_api.py::TerminalRouteTests::test_create_list_get`
   failed once on Batch A (`ConnectionAbortedError [WinError 10053]`) and
   passed on Batch A windows fast suite and on final Batch B fast suite and
   `ci`. Likely a pre-existing Windows RST race: the test client sends a body
   on GET while the HTTP/1.0 `Connection: close` server never drains it.
   Recorded honestly; candidate for separate reviewed work.
7. **Not rerun / not executed:** full/slow release proof NOT RUN; MAT checkout
   and real Ollama inventory absent (persistent skips); IDE 48/48 and 8/8
   approved-grant mutation evidence retained by source-equivalence (no M1I
   commit touches those files/harnesses) rather than rerun; mutation proof still
   ubuntu-3.13 only; independent human approval NOT DONE.
8. **New skip accounting:** skip totals rose only by declared platform
   contracts (Linux/macOS 107→112; Windows 109→117, where Windows 109 already
   included the 2 pre-existing “running elevated” admin skips). Skips are
   never presented as passes.

### 10.6 Updated reviewer questions

In addition to §9 above: (a) accept the POSIX owner-mode privilege contract
as-is (OS DAC; no ADMIN_REQUIRED) or authorize a separately reviewed POSIX
guard? (b) accept handle-based termination for spawned children and unchanged
PID-only termination for untracked PIDs? (c) accept the POSIX error-signature
format change? (d) accept raw-float duration precision as the product
convention? (e) should any non-Windows CI job become blocking after M1I
(ubuntu/macos fast suite are green in `m1i-verify` but `ci.yml` still gates on
Windows only)? (f) should the `test_terminal_api` GET-body/Connection-close
race be fixed in M1J as a separate reviewed test/route change? (g) release
and integration authorization remains withheld pending independent review and
the full/slow proof.

---

## 11. M1J candidate addendum — terminal HTTP reliability, erratum, cumulative package (SELF-REVIEW ONLY)

Status: **prepared for independent human review — NOT independently
approved.** M1J branch `fix/m1j-terminal-http-reliability` (base verified
M1I head `e74d11ece87b44843acd7927729bcb0e7b07c00c`; commits `4e810e59`,
`e9ce67f5`, docs commit). **No production source changed**; existing
workflows and dependency locks untouched; PR #1/#2 drafts untouched.

### 11.1 Corrections made in M1J

1. **Terminal test helper framing (test-only):**
   `tests/test_terminal_api.py::_api` no longer sends `b"{}"` with
   Content-Length on ordinary GET/DELETE. Explicit bodies are honoured for
   any method; POST/PUT/PATCH retain their JSON bodies (including historical
   `b"{}"` when body omitted). All existing assertions unchanged. Six new
   tests added: `TerminalHttpFramingTests` (GET no body/Content-Length,
   POST/PUT/PATCH body preservation, explicit body, production
   `AgentRuntimeClient` GET framing) and `TerminalConnectionShutdownTests`
   (raw-socket GET without body clean HTTP/1.0 200 close with exact
   Content-Length; raw POST with body consumed clean 201).
2. **Supervised double-crash test race (test-only):**
   `test_supervisor_and_worker_both_dead_recovers_from_checkpoint` used
   300,000 lines and failed once on macOS in first M1J run `50620408185`
   (`DONE != STALLED`, job `156196541086`) because the worker could finish
   before the kill. Fixed in `e9ce67f5` with 2,000,000 lines, 60 s heartbeat
   deadline + message, and preconditions (alive, no `result.json`,
   `check_health() == "RUNNING"`) before SIGKILL; assertions preserved.
3. **M1I documentation erratum:** `docs/m1i/REPORT.md` §4 corrected from
   "21 tests total" to **23** for `tests/test_m1i_portability.py`
   (source/collected/executed evidence in M1J run `50622725837`; ubuntu 23
   PASS, macos 23 PASS, windows 19 PASS + 4 SKIP). No test code changed.

### 11.2 Evidence and honest caveats

- Final M1J run `50622725837` (head `e9ce67f5`): **23/23 jobs success**;
  existing `ci` run `50622725781` success (full/slow job skipped — NOT RUN).
- Fast suite: ubuntu 2283 PASS/0 FAIL/112 SKIP; windows 2278 PASS/117 SKIP;
  macos 2283 PASS/112 SKIP; 55 deselected. Delta vs M1I: +6 PASS each OS
  (new terminal tests); skips unchanged.
- Terminal API ×30 declared repetitions: 30/30 runs clean on all 3 OS
  (300 PASS each); supervised suite ×5: 5/5 clean on all 3 OS (70 PASS +
  20 SKIP each); inventory counts 23/23/19+4; 108 intake baseline and 65
  security baseline: green on all 3 OS; 23 intake mutations: 23/23 on job
  `156203785553`; source-equivalence job `156203785627` verifies retained
  M1E 8/8 and intake 23/23 proof inputs unchanged since `807ab222` /
  `e74d11ec`.
- **Reproduction caveat:** read-only probes (`ci/m1j_repro.py`) on all 3 OS
  did NOT reproduce `WinError 10053`: raw GET-with-body closed cleanly and
  60 old-style urllib GET-with-body calls were 200 on each OS; GET-no-body
  controls were 57×200 + 3×HTTP 429 rate limited (confirmed locally). The
  unread-body/close-reset mechanism remains the most plausible inference
  from framing and HTTP/1.0 `Connection: close`, not a demonstrated
  reproduction; no production HTTP change was made. The first commit
  message overstated causality; the M1J report supersedes it.
- **First M1J run preserved:** run `50620408185` (head `4e810e59`) 18/20
  jobs success: macOS fast suite 2282 PASS/1 FAIL (supervised race above)
  and strict mutation 22/23 (mutation "checkpoint manifest is overwritten
  instead of merged": inner rc=1 but only
  `test_every_surviving_backup_is_actually_restorable` failed; expected
  `test_concurrent_snapshots_keep_every_file` missing). Inputs/harness
  byte-identical to M1I; this is probabilistic concurrency, not an M1J
  regression. Strict rule unchanged; 23/23 on rerun. First-run `ci`
  `50620408058` success.

### 11.3 Cumulative package and CI gate proposal

- `docs/m1j/REVIEW_PACKAGE.md` consolidates M1C–M1J for independent review
  (commit chain, 11 production files, trust boundaries, evidence, risk
  register, reviewer checklist/commands).
- `docs/m1j/CI_GATE_PROPOSAL.md` is a **read-only, unapplied** three-OS
  required-CI-gate proposal. Read-only checks found `main` currently has no
  classic branch protection (404) and no repository rules (`[]`); `ci.yml`
  remains Windows-only and untouched. Proposed Tier A per-PR checks (3-OS
  fast suite, 65 security baseline, 108 intake baseline, terminal ×30 +
  supervised ×5 with macOS repetition/cadence option), Tier B tag checks
  (mutation proofs, realtime ×10, recovery ×5, source-equivalence/full-slow),
  enforcement settings and phased rollout; all require human approval.

### 11.4 Open questions added by M1J

- Accept helper-only fix + inference for WinError 10053 without controlled
  reproduction, or request further Windows stress investigation?
- Accept strict mutation result 22/23 once and 23/23 rerun, or require
  strengthening the probabilistic concurrency mutation/test separately?
- Approve/decline the CI gate proposal and choose ruleset vs classic
  protection and macOS ×30 cadence.

All §9 and §10 open decisions remain open; release/merge authorization is
withheld; independent human review is NOT DONE.
