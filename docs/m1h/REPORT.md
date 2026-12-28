# M1H — Cross-platform failure triage and security-review preparation report

Branch: `investigation/m1h-cross-platform-assurance`, stacked on verified M1G
head `8a01c502b02bc22f57a9fb24b5c2a953d3b092d4`.
Commits: `641e37061623f4deb674d0d230cbd3545a50184c` (triage harness + workflow,
tree `bbcd6be3c3cf0cf7635879133dbd992d98bcb185`), then the docs commit carrying
this report, `docs/m1h/evidence/VERIFICATION.json` and
`docs/m1h/REVIEW_HANDOFF.md`.

**Scope:** investigation and review preparation only. No production source,
original test assertion, existing workflow, dependency lock, protected ref, or
draft PR (#1, #2) was modified. No PR was created; no merge, deploy, release,
training, live-provider call or mobile execution occurred. Independent human
security review has **not** occurred; everything here is assistant analysis
prepared for that review.

---

## 1. Complete failure matrix (Linux and macOS fast suite)

Full fast-suite (`pytest tests -m "not slow"`) results from M1G run
`50587577380`:

| OS | FAIL | PASS | SKIP | deselected | job |
|---|---:|---:|---:|---:|---|
| ubuntu-latest 3.13.18 | **10** | 2245 | 107 | 55 | `156094145064` |
| macos-latest arm64 3.13.17 | **16** | 2239 | 107 | 55 | `156094145141` |
| windows-latest 3.13.17 | 0 | 2253 | 109 | 55 | `156094145166` |

The 26 failing platform-results correspond to **16 distinct test node ids**
(every one of the 10 Linux failures also appears on macOS; macOS has 6 more).
All 16 were then run **individually** on native ubuntu-latest and macos-latest
runners, and again against the unchanged M1F baseline tree
(`git checkout cb4785693aefd5d94cf0a871722c36b062f0d9e1 -- .`) with identical
runner images, Python 3.13, lockfile and per-node command
(`ci/m1h_triage.py`, run `50594685353`, 4 jobs). Native triage outcome:
Ubuntu **10 FAIL / 6 PASS**, macOS **15 FAIL / 1 PASS**.

| # | Node id (short) | Group | Linux native | Linux M1F | macOS native | macOS M1F | Classification |
|---:|---|---|---|---|---|---|---|
| 0 | `test_app_registry…test_records_store_placeholders_not_personal_paths` | C seed | FAIL | FAIL | FAIL | FAIL | Windows-seed assumption in test |
| 1 | `test_ocr_stt_image…test_engine_available` | A OCR | FAIL | FAIL | FAIL | FAIL | Windows-only capability test |
| 2 | `test_ocr_stt_image…test_fixture_roundtrip` | A OCR | FAIL | FAIL | FAIL | FAIL | Windows-only capability test |
| 3 | `test_owner_activation…test_admin_required_without_elevation` | B admin | FAIL | FAIL | FAIL | FAIL | Windows-only capability test |
| 4 | `test_owner_activation…test_admin_gate_end_to_end` | B admin | FAIL | FAIL | FAIL | FAIL | Windows-only capability test |
| 5 | `test_owner_tools…TestProc::test_spawn_status_kill` | E proc | FAIL | FAIL | FAIL | FAIL | **Product portability defect** |
| 6 | `test_owner_tools…TestSysinfo::test_inventory_no_secrets` | D sysinfo | FAIL | FAIL | FAIL | FAIL | **Product portability defect** |
| 7 | `test_progress_semantic…test_normalize_stable` | F normalize | FAIL | FAIL | FAIL | FAIL | **Product portability defect** |
| 8 | `test_v090_phase1…test_wsl_detection_mock` | F WSL | FAIL | FAIL | FAIL | FAIL | Windows-only capability test |
| 9 | `test_v090_phase1…test_windows_paths_conversion` | F exec-env | FAIL | FAIL | FAIL | FAIL | Test fixture host-dependency |
| 10 | `test_hardware_profiler…test_probes_degrade_instead_of_raising` | D hardware | PASS | PASS | FAIL | FAIL | **Product portability defect** |
| 11 | `test_node_routing…test_local_owner_node_from_device_profile` | D node | PASS | PASS | FAIL | FAIL | Product defect — duplicate root of #10 |
| 12 | `test_node_transport…test_tls_version_and_security_mode` | H TLS | PASS | PASS | FAIL | FAIL | Test fixture cert conformance |
| 13 | `test_node_transport…test_https_handshake_pairing_delegation` | H TLS | PASS | PASS | FAIL | FAIL | Test fixture — duplicate root of #12 |
| 14 | `test_owner_tools…TestNet::test_get_real` | I net | PASS* | PASS | PASS* | PASS | **Product portability defect** (timing/precision flake) |
| 15 | `test_supervised_workers…test_killed_worker_is_detected…` | E worker | PASS | PASS | FAIL† | PASS† | Test timing race |

`*` index 14 failed in the full ubuntu fast suite run 1 (11 failures) and the
macOS full suite run 2 (16 failures) but passed in isolated native and
baseline triage — see §2 R10.
`†` index 15 failed native macOS triage (0.64 s) but passed the M1F baseline
triage (1.07 s) with identical file bytes — non-deterministic timing race (§2
R12).
Exact node ids, messages, first locations, excerpts and per-platform fields:
`docs/m1h/evidence/VERIFICATION.json` (`records[]`).

Platform/dependency context captured by the harness:
- Ubuntu 26.04.1, Python 3.13.18, psutil 7.2.2 (`cpu_freq` present), Python
  ssl OpenSSL 3.5.5, `/usr/bin/openssl` 3.5.5, `pwsh` at `/usr/bin/pwsh`, no
  `powershell` binary, `/usr/bin/bash`.
- macOS 26.7.3 arm64, Python 3.13.17, psutil 7.2.2 (**no `cpu_freq`**),
  Python ssl OpenSSL 3.5.9, `/opt/homebrew/bin/openssl` **4.1.1**,
  `/usr/local/bin/powershell` and `pwsh`, `/bin/bash`.
- Windows reference (M1G): 0 failures; `ci` gate success on M1H commit
  (`50594685286`).

## 2. Evidence-based root causes (12 distinct roots for 16 tests)

Production first-failing locations and traceback excerpts are in the evidence
JSON; the logs of run `50594685353` hold the full tracebacks.

- **R1 · index 0 — WORKSTATION SEED + `os.path.expandvars` (Windows syntax).**
  `app_registry.seed_workstation_registry()` describes the 2026-10-05
  *Windows* workstation; the KiCad record stores
  `%LOCALAPPDATA%/Programs/KiCad/10.0/bin/kicad-cli.exe`
  (`app_registry.py:193-195`). `expand_record_paths`
  (`app_registry.py:70-86`) calls `os.path.expandvars`, which expands only
  host-native syntax (`%VAR%` on Windows, `$VAR` on POSIX). On Linux/macOS the
  literal placeholder remains and `os.path.isabs("%LOCALAPPDATA%/…")` is
  False. First failure: `tests/test_app_registry.py:80`. Verdict: **test
  assumption about a Windows-measured seed on POSIX** (line 81 would fail next).
- **R2 · indices 1–2 — WinRT OCR is a Windows-only capability.**
  `multimodal/ocr.py` implements Windows.Media.Ocr through a PowerShell/WinRT
  bridge; `docs/REPRODUCIBLE_SETUP.md` declares “WinRT OCR … Windows-only and
  degrade to honest NOT_INSTALLED elsewhere”. `WindowsOcrTests` asserts
  availability/roundtrip on every OS. Linux result: `powershell` binary absent
  (`[Errno 2]`, only `pwsh` exists); macOS: `powershell` symlink exists but
  WinRT/`System.Drawing` are absent (`reason: 'unknown'`; pwsh New-Object
  error). First failures: `tests/test_ocr_stt_image.py:14` and `:21`. Verdict:
  **test asserts a Windows-only capability; product matches its declared
  NOT_INSTALLED contract**.
- **R3 · indices 3–4 — UAC/admin gate is Windows-only.**
  `owner.requires_admin()` returns False whenever `os.name != "nt"`
  (`owner.py:76-89`; module docstring: “Windows UAC remains authoritative”).
  The tests write to `C:/Windows/System32/drivers/etc/hosts…` and expect
  `ADMIN_REQUIRED`. On POSIX that string is a *relative* path (no leading
  slash), so `Executor._resolve` places it inside the temporary workspace and
  the write succeeds there (no system file touched; no containment breach).
  First failures: `tests/test_owner_activation.py:128` (`assertFalse(r["ok"])`)
  and `:155` (`assertIn("ADMIN_REQUIRED", errs)`). Verdict: **Windows-only
  UAC scenario tested on POSIX**; POSIX owner mode intentionally has no
  path-based elevation gate (also a risk-register item, §6).
- **R4 · indices 5 — `proc` cannot observe a reaped/killed POSIX child.**
  `proc.spawn` discards the `Popen` object (`proc.py:71-79`); `proc_status` on
  POSIX uses `os.kill(pid, 0)` (`proc.py:93-97`), which succeeds for an
  unreaped **zombie**, and nothing calls `waitpid`; `wait_for` therefore polls
  until timeout (15 s observed). Windows `tasklist` omits terminated processes
  so the test passes there. First failure: `tests/test_owner_tools.py:141`
  (`w["exited"]` False). Verdict: **genuine POSIX product defect**
  (liveness reporting + child resource leak).
- **R5 · index 6 — `sysinfo.inventory` uses `Path.drive` on POSIX.**
  `sysinfo.py:64` builds `"drives": [str(d) for d in machine_roots() if
  d.drive]`. `owner.machine_roots()` returns `[Path("/"), home]` on POSIX, but
  `Path.drive == ""` for every POSIX path, so `drives` is always `[]`.
  First failure: `tests/test_owner_tools.py:177`. Verdict: **genuine POSIX
  product defect** (Windows-centric inventory). Related observation:
  `owner.resolve_owner_path`’s `if cand.drive:` guard is inert on POSIX
  (risk register §6).
- **R6 · index 7 — `progress.normalize_error` basename extraction is
  host-dependent (and retains path text on POSIX).**
  `progress.py:40`: `loc = Path(m2.group(1)).name`. On POSIX backslash is not
  a separator, so `Path("C:\\w\\a.py").name == "C:\\w\\a.py"` while Windows
  yields `a.py`. Signatures therefore differ by host and the POSIX signature
  carries `C:\w` text the docstring says should reduce to filename. First
  failure: `tests/test_progress_semantic.py:49`. Verdict: **genuine POSIX
  product portability defect**, with a small privacy improvement side-effect
  for the fix.
- **R7 · index 8 — WSL probing is `sys.platform == "win32"` only.**
  `machine_capability._discover_virtualization()` places all `wsl --status` /
  `wsl -l -v` calls inside `if sys.platform == "win32":`
  (`machine_capability.py:524-581`), so the mocked `subprocess.run` in the
  test is never called on Linux/macOS and `wsl_distros == []`. First failure:
  `tests/test_v090_phase1.py:147`. Verdict: **WSL is a Windows-host capability;
  test assumes Windows host** (native POSIX product behaviour correct).
- **R8 · index 9 — execution-environment test fixture omits the Windows OS
  field.** `execution_environment.discover()` enters the Windows/WSL branch
  only when `sys.platform == "win32" or machine.os.platform == "Windows"`
  (`execution_environment.py:251`). The test fixture models a WSL2 machine but
  leaves `machine.os.platform == ""`, so on POSIX the host branch builds
  `LINUX_NATIVE` / `DARWIN_NATIVE`. First failure:
  `tests/test_v090_phase1.py:199`. Verdict: **test fixture host-dependency**
  (production already supports explicit `machine.os.platform == "Windows"`,
  and `convert_path` is pure string logic). Secondary design observation:
  host `sys.platform` leaks into supplied-machine discovery when the OS field
  is omitted.
- **R9 · indices 10–11 — `HardwareProfiler.profile_cpu` raises on macOS
  (`psutil.cpu_freq` absent).** `device/hardware_profiler.py:53-72` catches
  only `ImportError`; macOS psutil 7.2.2 has no `cpu_freq` attribute
  (`psutil_has_cpu_freq: false`), so `AttributeError` escapes, violating the
  profiler honesty contract (probes degrade, never raise). Index 11 is the
  same root reached through `DeviceProfiler.profile_with_hardware`
  (`device/device_profiler.py:84`). First failing production location:
  `device/hardware_profiler.py:61`; observed via
  `tests/test_hardware_profiler.py:66` and
  `tests/test_node_routing.py::…test_local_owner_node_from_device_profile`.
  Verdict: **genuine macOS product portability defect** (one fix, two tests).
- **R10 · index 14 — `net.http_get` duration rounded to milliseconds.**
  `net.py:73` (and `:63` for HTTPError) returns
  `"duration_s": round(elapsed, 3)`. The test calls a local in-process HTTP
  fixture; a sub-0.5 ms loopback response rounds to `0.0` and
  `assertGreater(r["duration_s"], 0)` (`tests/test_owner_tools.py:78`) fails.
  Observed failing in the full ubuntu run 1 and macOS run 2 suites, passing in
  the other runs and in both isolated triages (macOS triage took a slow
  ~36 s wall window) — the same evidence-precision class as the M1F realtime
  rounding. Verdict: **genuine product evidence-precision defect**
  (timing-dependent, low severity, not external-network dependent).
- **R11 · indices 12–13 — dev TLS fixture lacks RFC 5280 AKI/SKI and depends
  on the host OpenSSL CLI.** `_make_dev_certs()` (`tests/test_node_transport.py:73-104`)
  creates the CA with `openssl req -x509` (`basicConstraints`, `keyUsage`
  only) and the leaf with `x509 -req` (SAN only): no authority/subject key
  identifiers. `_find_openssl()` takes whatever `openssl` is on PATH — on the
  macOS runner `/opt/homebrew/bin/openssl` **4.1.1** (emits a CA AKI) versus
  Ubuntu `/usr/bin/openssl` 3.5.5; the macOS Python ssl (OpenSSL 3.5.9) then
  rejects the chain with `CERTIFICATE_VERIFY_FAILED … Missing Authority Key
  Identifier (_ssl.c:1032)` while Linux Python OpenSSL 3.5.5 accepted the same
  fixture. First failures: `tests/test_node_transport.py:495` and `:501`
  (NODE_OFFLINE; ~50 s each because `_launch_tls` retries silently). Verdict:
  **test fixture certificate-conformance / environment mismatch; product TLS
  verification is strict and correct** (no product defect).
- **R12 · index 15 — supervised-worker “kill mid-run” test has a timing
  race.** The test spawns a real worker, waits for the first heartbeat, then
  `terminate()` and asserts `check_health() == "STALLED"`. The worker writes
  heartbeat 0, transforms 300 000 lines, then final heartbeat + `result.json`.
  On the fast macOS runner the worker finished and wrote `result.json` before
  the parent's `terminate()` landed (`terminate` only kills when
  `proc.poll() is None`), and `check_health()` checks `result.json` first and
  returns `"DONE"` (documented ordering: a completed verified result is DONE).
  Observed `'DONE' != 'STALLED'` in native triage (0.64 s) while the same
  bytes passed the baseline triage (1.07 s). Verdict: **test timing race**
  (not a product defect; the test’s own comment acknowledges the race).

Remaining groups from the mission list: **G (Node registration/transport)** —
index 11 is node registration via device profiling (root R9) and indices
12–13 are HTTPS loopback transport (root R11); no other node tests failed on
either OS. **I (network / prerequisites)** — `test_get_real` is a local loopback
fixture (R10), not an external-network test; `TestNet::test_timeout_behavior`
(non-routable 10.255.255.1) passed on both native triages; the only missing
prerequisites were `powershell` (Linux OCR) and Windows APIs under `pwsh`
(macOS), both expected by the Windows-only OCR contract; MAT and Ollama are
not involved in any failing test.

## 3. M1F-versus-M1G baseline comparison

- Method: triage workflow job `baseline-triage` checks out M1H head
  (`641e3706`, full history), then runs
  `git checkout cb4785693aefd5d94cf0a871722c36b062f0d9e1 -- .` so every
  M1F-base tracked file (production + tests) is restored while the M1H harness
  remains. Same hosted runner images, same Python 3.13 minor/patches, same
  `requirements-lock.txt`, same 16 node ids, same per-node pytest command and
  timeouts.
- Results (jobs: native ubuntu `156115983388`, native macOS `156115983083`,
  baseline ubuntu `156115983268`, baseline macOS `156115983363`):
  - Ubuntu: native **FAIL 10 / PASS 6**; M1F baseline **FAIL 10 / PASS 6** —
    identical per-node outcomes (indices 0–9 FAIL, 10–15 PASS).
  - macOS: native **FAIL 15 / PASS 1**; M1F baseline **FAIL 14 / PASS 2** —
    indices 0–13 FAIL on both; index 14 PASS on both isolated runs (timing
    flake); index 15 PASS baseline / FAIL native (timing race, identical
    bytes).
- M1G changed only `voice/realtime.py`, `tests/test_realtime.py`,
  `tests/test_recovery_privacy.py`, `ci/m1g_proof.py`, `ci/m1g_repro.py`,
  `.github/workflows/m1g-verify.yml`, `docs/m1g/**`. None of the 16 failing
  tests or the production modules implicated in R1–R12 is touched by M1G
  (only `executor.py` was modified earlier in M1C–M1E generally; its
  `_admin_gate` path and `owner.py` are untouched and R3 is the OS gate, not a
  regression).
- **Conclusion: none of the observed failures is introduced by M1G; all 16 are
  inherited at the M1F baseline** (and, for the files untouched across
  M1C–M1G, predate that chain). Two outcomes (indices 14, 15) are
  timing-flaky and flip on load/speed rather than on code.

## 4. Classification summary

| Classification | Indices | Count | Meaning |
|---|---|---:|---|
| Genuine product portability defect (POSIX/macOS) | 5, 6, 7, 10 (+11 duplicate), 14 | 5 roots / 6 tests | Real implementation behaviour wrong on the non-Windows platform |
| Windows-only product capability; test asserts it on every OS | 1, 2, 3, 4, 8 | 5 | Product contract (docs/REPRODUCIBLE_SETUP.md, module docstrings) declares Windows-only; honest NOT_INSTALLED/UNKNOWN observed elsewhere |
| Windows-seed data assumption in test | 0 | 1 | Measured Windows workstation seed + `%VAR%` expansion semantics |
| Test fixture host-dependency | 9 | 1 | Fixture omits `machine.os.platform = "Windows"` |
| Test fixture certificate conformance / OpenSSL environment mismatch | 12, 13 | 1 root / 2 tests | Product TLS verification strict and correct |
| Test timing race | 15 | 1 | Fast host completes workload before the kill |

**Not all “other-part” failures are harmless:** six of the sixteen (indices
5, 6, 7, 10/11, 14) identify genuine, bounded product portability defects on
Linux/macOS. The other ten are test-contract/fixture/race issues; none is a
security-control failure, and the TLS finding is the verification stack
correctly rejecting a non-conformant *test* chain.

## 5. Prioritized minimal patch proposals (for M1I authorization — NOT applied)

| Pri | Kind | File(s) | Minimal change | Fixes | Risk |
|---|---|---|---|---|---|
| P1 | product | `device/hardware_profiler.py:53-72` | Guard optional psutil attributes (`getattr(psutil,"cpu_freq",None)`) and catch `(AttributeError, OSError, RuntimeError)` per optional probe; keep default `frequency_mhz` 0.0 | 10, 11 (macOS) | very low |
| P1 | product | `proc.py:71-113` | Track spawned `Popen`; POSIX zombie-aware liveness (`os.waitpid(pid, WNOHANG)` for own children; `ps -o stat=` / `/proc/<pid>/stat` state `Z` → dead) and bounded reap in `terminate`/`wait_for` | 5 (Linux, macOS) | low; must keep signal targeting exact pid |
| P1 | test fixture | `tests/test_node_transport.py:73-104` | Add SKI/AKI + leaf CA:FALSE/keyUsage/EKU in `_make_dev_certs`; keep `test_unverified_client_rejected`; no verification relaxation | 12, 13 (macOS) | positive (RFC 5280); keep security checks |
| P2 | product | `progress.py:40` | Platform-independent basename: `re.split(r"[\\/]", path)[-1]` or `PureWindowsPath(path).name` | 7 (both) | low; changes POSIX signatures (privacy-positive) |
| P2 | product | `sysinfo.py:64` | Portable drives/roots enumeration (`d.drive or str(d)`, deduped; POSIX yields `/`) | 6 (both) | low |
| P2 | product | `net.py:63,73` | Preserve duration precision (raw float or `round(...,6)`) | 14 (flake; both) | low |
| P2 | test | `tests/test_app_registry.py:74-81` | Keep placeholder hygiene cross-platform; gate `%LOCALAPPDATA%` expansion/isabs assertions to `win32` (or dual-syntax product change under review) | 0 (both) | low |
| P2 | test | `tests/test_owner_activation.py` (class `TestAdminAndEstop`) | Gate the two denial tests to `win32`; keep admin_state honesty + emergency-stop cross-platform; document POSIX owner semantics | 3, 4 (both) | low; risk-register note |
| P2 | test | `tests/test_ocr_stt_image.py` (class `WindowsOcrTests`) | Gate WinRT engine tests to `win32` citing docs/REPRODUCIBLE_SETUP.md; keep NOT_INSTALLED contract assertions | 1, 2 (both) | low |
| P2 | test | `tests/test_v090_phase1.py:117-149` | Gate `test_wsl_detection_mock` to `win32` (preferred optional: extract pure WSL parsers and test cross-platform) | 8 (both) | low |
| P2 | test | `tests/test_v090_phase1.py:191-205` | Fixture: set `machine.os = OSInfo(platform="Windows", architecture="x86_64")` before `discover`; verify Windows branch has no host deps | 9 (both) | low |
| P2 | test | `tests/test_supervised_workers.py:68-95` | Widen mid-run window (e.g. `make_input(2_000_000+)`) and assert precondition (`alive()` and `result.json` absent) before `terminate`; if completed first, fail fast with diagnostic | 15 (macOS) | low |

No proposal weakens an assertion, disables verification, fabricates
system-information, forces elevation, or suppresses failures; platform gating
is only proposed where the product capability is explicitly Windows-only in a
declared contract, and every gated test must be replaced/augmented with
honest cross-platform assertions of the non-Windows result
(NOT_INSTALLED/UNKNOWN/False) and reported skip counts.

## 6. Security impact assessment

- **No security-control failure found in any of the 16 tests.** Specifics:
  - R3/POSIX admin: POSIX owner mode has no `ADMIN_REQUIRED` guard; this is by
    design (UAC is Windows-only) and pre-existing. It does not elevate
    privilege (process runs as its own OS user). The failing test’s write
    landed inside its temp workspace, not in a system path. Flag for
    independent human judgment whether POSIX owner mode should gain a
    root-owned-path warning/guard.
  - R5/POSIX `resolve_owner_path`: `if cand.drive:` guard is inert on POSIX
    (drive always empty); owner-mode scope relies on absolute-path resolution.
    Flag for review; do not change authorization logic inside this triage.
  - R11/TLS: product verification is strict; the failure is the dev *test*
    certificate chain lacking AKI/SKI under OpenSSL 3.5.9 / CLI 4.1.1. The
    proposed fixture fix strengthens RFC 5280 conformance and must keep
    `test_unverified_client_rejected` (no cafile → rejected) and mTLS defaults
    unchanged. No `verify=False`, no trust-store edits.
  - R6/`normalize_error`: the fix removes drive/directory text from POSIX
    signatures (privacy-positive) and restores stable loop-detection grouping;
    signature change may alter historical grouping — record in review.
  - R4/`proc` and R9/`hardware_profiler`, R5/`sysinfo`, R10/`net`: no
    authorization or containment decisions are involved; preserve honest
    unknown/default values and signal-targeting exact pid.
- Preserved guarantees from M1C–M1G untouched by M1H: 48/48 IDE integration,
  8/8 approval-grant mutation, 23/23 intake mutation, 65-test security
  baseline, 108/108 intake baseline (all 3 OS), realtime ×10 / recovery ×5
  (all 3 OS). M1H commit also passed the existing Windows `ci` fast gate
  (run `50594685286`, success).
- Risk register entries carried into the review handoff: POSIX owner-mode
  admin guard (R3), inert drive guard (R5), signature change (R6), TLS fixture
  policy (R11), plus previously recorded M1D/M1F items (macOS `/health` probe
  coupling noted in M1D; Windows-only fast gate in `ci.yml`).

## 7. Diagnostic test results (bounded, native hosted platforms)

Run `50594685353` — workflow `m1h-triage.yml` — conclusion **success** (4/4
jobs), 07:07:27Z–07:10:28Z:

| Job | Runner | Outcome | Artifact (size, sha256) |
|---|---|---|---|
| native ubuntu | ubuntu-latest | FAIL 10 / PASS 6 | `17353475249`, 4855 B, `sha256:fb50f017…091e24` |
| native macOS | macos-latest | FAIL 15 / PASS 1 | `17353795142`, 6982 B, `sha256:491a280c…c89d6` |
| M1F baseline ubuntu | ubuntu-latest | FAIL 10 / PASS 6 | `17353460787`, 4872 B, `sha256:36738e5b…84ee` |
| M1F baseline macOS | macos-latest | FAIL 14 / PASS 2 | `17353805062`, 6560 B, `sha256:1a1bb923…1bd80` |

Isolated per-node timings ranged 0.2–2 s for most tests; notable slower ones:
`proc` kill test 15–16 s (zombie wait timeout), `node_transport` tests ~50 s
each on macOS (setUpClass retry loop under TLS verify failure), `TestNet`
~0.8 s Linux / ~36 s macOS (first-import/startup variance), supervised kill
0.6–1.1 s. `git diff --exit-code` was clean after every native triage job (no
repository mutation; `sources_unchanged: true`). Full records are in
`docs/m1h/evidence/VERIFICATION.json`; full tracebacks are in the run job logs
and 21-day artifacts. `ci` on `641e3706` (Windows fast gate): success.

## 8. Independent-review handoff package

`docs/m1h/REVIEW_HANDOFF.md` — **prepared for independent human review, not
independently approved.** It contains: M1C–M1G commit chain and branch heads;
exact production source changes per commit (files/lines); authorization and
trust boundaries; execution/effect evidence semantics; security regression
coverage; outstanding risk register (including new M1H items); skipped and
unexecuted release proofs; known portability defects with pointers to this
triage; diff, hashes and reproducible commands; and the questions requiring
independent human judgment.

Commit chain summary (base `main` `fda42f3f…`):
- M1C `fix/m1c-bridge-policy-and-evidence` @ `3277c036`: `a5069827`,
  `fad55d65`, `48b67f60` (+ docs `3a37b795`, `fe2af6b1`, `3277c036`) —
  production: `actions.py +11`, `aether_policy_bridge.py +28/-6`,
  `bridge.py +169/-126`, `executor.py +103/-30`, `runtime.py +5/-2`; tests
  `tests/test_m1c_policy_evidence.py` +400; harness/workflow additions.
- M1D `investigation/m1d-verification-gates` @ `10d100a3`: `094c8459`,
  `f45c38d9`, `10d100a3` — harness/docs only.
- M1E `fix/m1e-grant-mutation-verification` @ `807ab222`: `8d37c4c0`,
  `807ab222` — test harness anchor repair (`tests/test_approved_grant_mutations.py +122/-16`), docs; no production change.
- M1F `verification/m1f-intake-mutation-proof` @ `cb478569`: `f5356ca8`,
  `08967aa5`, `cb478569` — harness/tests/docs only; no production change.
- M1G `fix/m1g-realtime-and-recovery-reliability` @ `8a01c502`: `3a9c4d35`,
  `523e6b82`, `8a01c502` — production `voice/realtime.py +10/-3`; tests
  `tests/test_realtime.py +106`, `tests/test_recovery_privacy.py +139/-14`;
  harness/workflow/docs.
- M1H `investigation/m1h-cross-platform-assurance`: `641e3706` + docs commit —
  harness/workflow/docs only; **no production or original test assertion
  change**.

## 9. GitHub branch, commits and source hashes

- Branch: `investigation/m1h-cross-platform-assurance` (created at M1G head
  `8a01c502b02bc22f57a9fb24b5c2a953d3b092d4`).
- `641e37061623f4deb674d0d230cbd3545a50184c` — test: add M1H cross-platform
  failure triage harness and workflow (tree
  `bbcd6be3c3cf0cf7635879133dbd992d98bcb185`).
- Docs commit (this report + evidence + handoff) follows on the same branch.
- Protected refs (`main`, M1C–M1G branches) unchanged; PR #1/#2 remain drafts, untouched.
- Source hashes (sha256): `ci/m1h_triage.py` 10 612 B
  `6976cf3255798459fd4e36b6a07e30effa1bbd004a4a0d480375138ef273b5cf`;
  `.github/workflows/m1h-triage.yml` 2 541 B
  `61c753352defa60a08c9f7847744d9de22a1072ddfeab8decc081ffb1c05a4bc`;
  `docs/m1h/evidence/VERIFICATION.json` 42 613 B
  `3acf164567749d1e7f1eeb2fb55b58edbf34124ab1ae978080e2ffc4782b0b48`.
  The docs commit blob shas are verified against the GitHub commits API after
  push.
- Runs: M1H triage `50594685353` (success); `ci` on `641e3706`
  `50594685286` (success). Preserved historical failures (unchanged):
  `50585437418`, `50585437294`, `50587577380` (two non-Windows fast-suite
  jobs), plus the prior M1F/M1G records.

## 10. Remaining release and integration blockers

- Independent human security/code review of M1C–M1G (and this M1H handoff)
  **not done**.
- Non-Windows fast suite still red: 10 failures on Linux, 16 on macOS
  (6 distinct product portability defects; 10 test-contract/fixture/race
  issues). No non-Windows CI gate exists (`ci.yml` runs fast tests on
  windows-latest only).
- Full/slow release proof **NOT RUN**; MAT checkout and real Ollama inventory
  absent (persistent skips); mutation proofs run on ubuntu-3.13 only.
- PR #1 / PR #2 remain drafts; no M1G or M1H PR exists; no merge authorized.

## 11. Proposed scope for M1I (narrow, review-gated fixes)

1. **Batch A (product portability, high confidence):** R9
   `device/hardware_profiler.py` optional-probe guard; R4 `proc.py` POSIX
   zombie-aware liveness/reaping; R11 test-fixture AKI/SKI (test-only but
   security-positive); R6 `progress.normalize_error` basename; R5
   `sysinfo.inventory` drives; R10 `net.http_get` duration precision. Each
   with focused regressions listed in §5 and unchanged original assertions.
2. **Batch B (test contracts/fixtures, explicit platform gating only with
   declared Windows-only capability):** indices 0, 1, 2, 3, 4, 8, 9, 15 with
   the replacement honest cross-platform assertions and explicit skip
   accounting in reports; no broad skips, no weakened assertions.
3. **Verification:** rerun the full fast suite on ubuntu-latest, windows-latest
   and macos-latest (declared repetitions for timing-sensitive tests), the
   108-test intake baseline, 65 security baseline, 23/23 intake mutation
   (corrected candidate), preserved 8/8 approved-grant mutation and 48/48 IDE
   evidence checks (revalidate only if touched) and the existing Windows `ci`
   gate; report PASS/FAIL/SKIP/deselected counts per OS.
4. Keep MAT/Ollama provisioning and full/slow proof as separate gated tasks;
   keep PRs #1/#2 drafts until independent human review completes; no merge or
   release.

**Status labels:** diagnostics *implemented*, *tested* and *verified* on
ubuntu-latest and macos-latest; baseline comparison *verified*; fixes
*proposed only* (not implemented — not authorized in M1H); independent review
and full/slow release proof **blocked**; MAT/Ollama **blocked**.

*Prepared for independent review — not independently approved. STOP after
investigation, evidence preservation and recommendations.*
