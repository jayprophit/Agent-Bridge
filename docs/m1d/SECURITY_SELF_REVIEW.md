# M1D Security Self-Review Risk Register

**Scope:** Aetherius Phase M1D — Bridge verification gaps and pre-merge assurance.
**Branch:** `investigation/m1d-verification-gates` (based on M1C final head `3277c036...`).
**Basis:** M1C implementation commit `48b67f60...` preserved unchanged; original IDE suite pinned at `14c3315b...` / integration tree `65454c00...`.
**Reviewer status:** ASSISTANT SELF-REVIEW only. This is NOT independent human security approval, code sign-off, or release authorization.
**Preserved M1C guarantees:** default-deny enforcement, exact resource identity, single-use approvals, grant cleanup, filesystem readback, evidence truth, source attestation, platform compatibility.

---

## Method

Each entry lists: area, file:line references, description, reproduction/evidence, current control, remediation, residual risk, and status. File paths are relative to the Agent-Bridge repository root (`workspace/mobile-m1d/repo`) unless prefixed `ide/` (the pinned IDE checkout at `workspace/mobile-m1d/ide`).

Status labels (kept distinct): IDENTIFIED / CONTROLLED / RESIDUAL-ACCEPTED / HARDENING-ITEM. None of these constitute independent approval.

---

## 1. Process-tree termination on timeout

**Risk ID:** M1D-SEC-001
**Area:** Process lifecycle / child reaping
**File:line:** `executor.py:1067-1087` (`do_shell`), `executor.py:1100-1124` (`_do_shell_owner`), `ci/m1c_verify.py:36-50` (`stop()`), `ide/bridge_service.py:157-167` (`BridgeService.stop`)

**Description:** When a shell command exceeds its timeout, `do_shell`/`_do_shell_owner` call `proc.kill()` on the direct child only, then `proc.communicate(timeout=5)` to reap. Grandchild processes spawned by the child are NOT signaled. `ci/m1c_verify.py::stop()` terminates process groups on POSIX (`killpg SIGTERM` then `SIGKILL`) and uses `taskkill /T /F` on Windows, but the per-command Executor path only kills the direct PID.

**Reproduction/evidence:** Launch a shell command that spawns a long-lived grandchild, set a short `shell_timeout_s`, observe that `proc.kill()` ends the child but the grandchild survives (OS-dependent). M1C report notes: "streaming output bounds and full process-tree termination remain suitable M1D hardening items."

**Current control:** Bounded `communicate(timeout=5)` reap after `proc.kill()`; CI-level `stop()` bounds TERM/KILL waits and uses process groups on POSIX. `BridgeService.stop()` uses `terminate()` then `kill()` with a 15s wait.

**Remediation (hardening item, not a blocker):** On timeout, signal the whole process tree (POSIX: kill the process group; Windows: terminate the job/tree) before reaping. Keep the bounded 5s reap so a hung tree cannot block the suite indefinitely.

**Residual risk:** Orphaned grandchild processes may survive a command timeout on the Executor path, consuming CPU/memory until suite end. Low severity in CI (bounded, per-test, isolated), higher on long-running services.

**Status:** HARDENING-ITEM (documented in M1C report; suitable M1D follow-up, not a release blocker).

---

## 2. Output capture bounds

**Risk ID:** M1D-SEC-002
**Area:** Evidence / output capture
**File:line:** `executor.py:261-269` (`Executor.__init__`), `executor.py:1087-1088` (`do_shell` return), `executor.py:1123-1124` (`_do_shell_owner` return), `executor.py:502` (write content cap)

**Description:** Command stdout/stderr are truncated at `self.max_output` (default 8000 chars). `do_write` caps recorded content at `self.max_output * 4`. A long-running command that produces more output than the cap yields truncated evidence; the truncation itself is visible (length check possible) but the tail is lost.

**Reproduction/evidence:** Run a shell command emitting >8000 chars on stdout; observe `stdout` length == 8000 and missing tail. No claim of completeness is made.

**Current control:** Truncation is explicit and bounded (`[: self.max_output]`); callers can detect truncation by comparing lengths. Exit code, pid, command_launched, executed remain accurate.

**Remediation:** No change required for the verification-gap phase. Document the cap as an evidence bound; callers requiring full output must stream externally (out of scope).

**Residual risk:** Truncated output may hide terminal evidence in failure diagnostics. Acceptable for bounded CI; not suitable for forensic full-capture without a separate streaming path.

**Status:** CONTROLLED (explicit bound, documented).

---

## 3. Authorization identity and default-deny

**Risk ID:** M1D-SEC-003
**Area:** Authorization / policy engine
**File:line:** `aether_policy_bridge.py:301-340` (`PolicyEngine.evaluate`), `aether_policy_bridge.py:459-479` (`get_policy_engine`/`reset_policy_engine`), `executor.py:1325-1340` (`_dispatch_inner` policy gate), `service.py:86-101` (`Handler._guard` bearer token)

**Description:** Policy is default-deny with explicit grants. `PolicyEngine` is a module-global singleton shared by every bridge-facing evaluation. Grants persist across calls unless `reset_policy_engine()` is invoked (a test hook). `_dispatch_inner` gates every mutating action against `policy_resources()` (all targets, not just the first). Bearer token auth on the HTTP service is optional (`cfg.token`); when unset, `_guard` returns the client IP with no auth challenge.

**Reproduction/evidence:** `test_policy_deny_gate.py::PolicyDenyGateTests::test_ungranted_capability_denied_before_execution` confirms an ungranted capability returns `allowed: false, decision: deny` before execution. `test_explicit_grant_allows` and `test_deny_is_subject_scoped` confirm grant semantics.

**Current control:** Default-deny, per-resource gating, opaque command identities (no path collapsing for shell commands), principal captured in `_active_principal` and cleared in `dispatch()` finally (`executor.py:1262`), bearer token when configured.

**Remediation:** No change required. Keep `reset_policy_engine()` restricted to test contexts. Ensure bearer token is configured in production deployments where loopback auth is desired.

**Residual risk:** Global singleton means a grant leaked in one test/call could affect another if `reset_policy_engine()` is not called between isolated evaluations. The test suite resets in `setUp`/`tearDown`. Optional bearer token means unauthenticated loopback access is possible if not configured — acceptable for 127.0.0.1-only binding but documented.

**Status:** CONTROLLED.

---

## 4. Single-use approvals and grant cleanup

**Risk ID:** M1D-SEC-004
**Area:** Approval lifecycle / grant revocation
**File:line:** `executor.py:1221-1265` (`dispatch` idempotency + finally), `executor.py:1262` (`_active_principal = None`), `aether_policy_bridge.py` grant/revoke paths, `ci/m1c_verify.py` (grant cleanup in verify harness)

**Description:** Approvals are single-use: `dispatch()` records mutating results under `action_id` with `_action_fingerprint`; a completed mutation is never re-executed unless the fingerprint matches the requested effect. Replay requires world verification (`_verify_effect`). `_active_principal` is cleared in `dispatch()` finally (covers denial, refusal, cancellation, exception paths). `BridgeService.stop()` and `ci/m1c_verify.py::stop()` bound subprocess termination.

**Reproduction/evidence:** `tests/test_m1c_policy_evidence.py` (M1C regressions) cover single-use approvals, grant cleanup on denial/cancellation/exception, and idempotency fingerprint mismatch (returns `STALE_IDEMPOTENCY_RECORD`, `executed: false`).

**Current control:** Idempotency keyed by action_id + fingerprint; replay only after world confirmation; `_active_principal` cleared in finally; subprocess/process-group termination bounded.

**Remediation:** No change required for M1D. Verify the M1C 40 regressions remain green (they do on Linux/Windows; macOS timing unresolved).

**Residual risk:** The idempotency store is a plain file editable by any process running as this user, so an unverified record is not treated as evidence (`dispatch()` re-verifies before replay). Low risk given re-verification.

**Status:** CONTROLLED.

---

## 5. Symlink confinement / path canonicalization

**Risk ID:** M1D-SEC-005
**Area:** Filesystem confinement
**File:line:** `aether_policy_bridge.py:368-392` (`_canonical_resource` / `canonical_resource`), `aether_policy_bridge.py:325-328` (command dot/traversal deny), `executor.py:39-70` (`Sandbox.resolve`), `executor.py:131-139` (`WorkspaceLock`)

**Description:** Policy canonicalizes resources lexically (forward slashes, `.`/`..` resolution) WITHOUT filesystem access — so on-disk symlinks are not resolved by the policy engine. `Sandbox.resolve()` does realpath-style resolution for executor operations. Commands containing `.` or `..` path segments are denied at the policy gate. Drive-relative, foreign-drive, and UNC namespaces are rejected. Pattern grant characters (`* ? [ ] { }`) are refused as grant targets.

**Reproduction/evidence:** `canonical_resource()` collapses `a/../b` to `b` lexically; `evaluate()` denies any shell command whose resource contains `.`/`..` segments. M1C R1 corrections added refusal of ambiguous command dot/traversal identities and pattern grants.

**Current control:** Lexical canonicalization (no FS symlink following in policy), dot/traversal denial for commands, pattern-char refusal, root-confinement in `Sandbox.resolve`, drive/UNC rejection.

**Remediation:** No change required. Note that policy-time canonicalization cannot detect symlinks created after policy evaluation (TOCTOU); executor-time `Sandbox.resolve` handles real paths.

**Residual risk:** TOCTOU between policy evaluation (lexical) and executor filesystem access (realpath). Mitigated by executor-side `Sandbox.resolve` confinement and default-deny.

**Status:** CONTROLLED.

---

## 6. Replay vs. effect evidence truth

**Risk ID:** M1D-SEC-006
**Area:** Evidence truth / execution outcome reporting
**File:line:** `executor.py:1221-1265` (`dispatch` truth fields), `executor.py:1146-1184` (`_effect_assertion`), `executor.py:1185-1220` (`_verify_effect`), `aether_policy_bridge.py` (decision/evidence fields)

**Description:** `dispatch()` distinguishes `dispatch_requested`, `authorization_granted`, `execution_started`, `command_launched`, `executed`, `effect_verified`, `replayed` as separate fields. Failed launch is not execution; timeout is launched-but-incomplete; nonzero exit is real evidence. Replay returns `executed: false, replayed: true` with world-state verification. `_verify_effect` confirms the recorded effect still holds against the workspace before replay; unverified records are rejected.

**Reproduction/evidence:** M1C 40 regressions (e.g., `tests/test_m1c_policy_evidence.py`) assert exact truth-field combinations for deny, cancel, timeout, replay, and verified-effect cases. `test_a_denial_cannot_be_overturned_afterwards` confirms denial immutability.

**Current control:** Typed refusal facts (`POLICY_DENIED`, `executed: false`), positive operation evidence required before `SUCCEEDED`, replay marked `replayed: true` with verification, byte-exact write verification with newline="" readback.

**Remediation:** No change required; these are M1C guarantees preserved in M1D.

**Residual risk:** `_verify_effect` checks the current workspace state, which could change between the original effect and the replay check (race). Acceptable for single-user CI; documented.

**Status:** CONTROLLED (M1C guarantee preserved).

---

## 7. macOS per-test overhead (timing, not a security defect)

**Risk ID:** M1D-SEC-007
**Area:** Cross-platform behavior / CI orchestration
**File:line:** `ide/bridge_service.py:148-167` (`start` health poll, 1.0s sleep, 90s timeout), `ide/bridge_service.py:178-197` (`start_injected` health poll, 0.5s sleep, 60s timeout), `ci/m1d_diagnose.py` (measurement harness)

**Description:** macOS cases took ~36s each in M1C vs ~1s on Linux/Windows. The M1C 180s aggregate harness bound was insufficient (4 cases completed, 5th setup started). This is a timing/orchestration observation, not a memory-safety or authorization defect. My bounded diagnosis (`ci/m1d_diagnose.py`) measures per-case timing and lifecycle (start, stop, loopback HTTP, child cleanup, socket release) under a 1200s bound to determine whether a production fix or only a justified timeout adjustment is needed.

**Reproduction/evidence:** M1C macOS row: TIMED_OUT after 180s; per-case ~36s. Linux baseline (this diagnosis): 48 PASS in 23.6s, per-case 0.000–3.144s, service start ~1.05s, stop ~3.5ms, all HTTP < 50ms, all stops clean (no children, no sockets).

**Current control:** Bounded health-poll loops (0.5s–1.0s sleeps, 60s–90s timeouts), bounded CI suite timeout (1200s in diagnosis), process-group termination on suite exit.

**Remediation:** Pending macOS diagnosis results. If per-case overhead is in service startup/health polling, consider reducing poll interval or timeout on macOS. If in test body, no product change (tests do real work). Any timeout change requires measured worst-case + cleanup evidence (per M1D decision: do not increase timeout blindly).

**Residual risk:** macOS CI may remain unable to complete 48 cases under a tight aggregate bound. Mitigation: report honest partial outcomes, do not fabricate green.

**Status:** IDENTIFIED / UNRESOLVED (awaiting macOS diagnosis).

---

## 8. Model inventory / Ollama prerequisite

**Risk ID:** M1D-SEC-008
**Area:** External prerequisite / model inventory
**File:line:** `runtime.py:907-928` (`model_inventory`), `runtime.py:1090-1119` (`self_check` ollama check), `tests/test_runtime_v05.py::TestInventoryHistoryDiag::test_inventory_shape`, `compute/ollama_provider_v2.py` (provider adapter)

**Description:** `model_inventory()` queries a REAL local Ollama at `http://127.0.0.1:11434/api/tags` with a 10s timeout. On `ProviderError` it returns `{"ok": False, "models": []}` — never fabricates models. The test skips when there are no models ("the local model runtime has no models to inventory"). `self_check()` allows the ollama check to fail when the runtime is unreachable; all other checks must pass.

**Reproduction/evidence:** No local Ollama/model inventory is available in this iPad environment; the test legitimately SKIPs. Fabricating inventory is prohibited (M1D decision).

**Current control:** Real runtime query, honest `ok: false` on failure, explicit skip when no models, `AETHERIUS_LIVE_OLLAMA=1` opt-in for live proofs (not run without authorization).

**Remediation:** None required — document as a legitimate external-proof skip. Live-provider/model tests require separate authorization and a real runtime.

**Residual risk:** Environments without Ollama cannot exercise the inventory path; coverage gap is explicit and declared, not hidden.

**Status:** CONTROLLED (legitimate skip, documented).

---

## 9. MAT prerequisite / external checkout

**Risk ID:** M1D-SEC-009
**Area:** External prerequisite / MAT checkout
**File:line:** `tests/test_policy_deny_gate.py:37-43,127` (`_mat_root`, `MatUnavailableTests`), `tests/test_e2e_mat_to_genesis.py:27-33` (MAT + Genesis host resolution)

**Description:** The MAT test requires `node` and a sibling `Materials-Atlas-Table-Codex---MAT` checkout containing `scripts/mat-query-service.mjs`. It skips when either is absent. The MAT repository (`jayprophit/Materials-Atlas-Table-Codex---MAT`) exists publicly at commit `94decf16...`, with `package.json` pinning devDependencies (ajv ^8.17.1, ajv-formats ^3.0.1, yaml ^2.6.1) and no committed `node_modules`. The e2e MAT→Genesis test additionally requires a `genesis_runtime_host` binary.

**Reproduction/evidence:** Neither node, a MAT checkout, nor a Genesis host binary is provisioned in this environment; both tests SKIP. No fabrication of prerequisites/results.

**Current control:** `_mat_root()` validates `MAT_ROOT` or sibling checkout with the required query service; `shutil.which("node")` check; skip on absence. README/docs confirm exactly one canonical MAT repo.

**Remediation:** Read-only pinned MAT checkout may be provisioned only if provenance and supported revision are established. Node installation and live MAT queries require separate authorization.

**Residual risk:** Cross-repository data-scale proof cannot run without provisioning; explicit skip preserves honesty.

**Status:** CONTROLLED (legitimate skip, documented).

---

## 10. Source attestation / byte verification

**Risk ID:** M1D-SEC-010
**Area:** Supply chain / source integrity
**File:line:** `ci/m1d_diagnose.py` (source hash verification), `docs/m1c/REPORT.md` (integrity section), `SOURCE_VERIFICATION.json`, `evidence/implementation-remote-verification.json`

**Description:** M1C verified all 30 implementation/evidence paths matched remote bytes exactly (SHA-256 + Git blob IDs). My M1D diagnosis verifies: (a) repo source files unchanged between pre/post run, (b) pinned IDE tree `65454c00...` unchanged, (c) expected 48-case identity match. The three M1C implementation commits are unsigned; GitHub-generated documentation commits are platform-signed (PGP verified).

**Reproduction/evidence:** `ci/m1d_diagnose.py` asserts `ide_tree == "65454c00..."` and recomputes source hashes post-run; Linux run confirmed `sources_unchanged: true`, `identities_match: true`.

**Current control:** SHA-256 file hashes, Git blob ID matching, `git diff --exit-code` on repo and IDE checkout in CI.

**Remediation:** Continue verifying remote bytes for any M1D changes before considering a draft PR.

**Residual risk:** Unsigned implementation commits (M1C) — platform-signed docs commits only. Not a code defect; documented limitation.

**Status:** CONTROLLED.

---

## Summary

| ID | Area | Status | Residual risk |
|----|------|--------|---------------|
| M1D-SEC-001 | Process-tree termination | HARDENING-ITEM | Orphaned grandchildren on command timeout |
| M1D-SEC-002 | Output capture bounds | CONTROLLED | Truncated output hides terminal evidence |
| M1D-SEC-003 | Authorization / default-deny | CONTROLLED | Global singleton grant persistence |
| M1D-SEC-004 | Single-use approvals / cleanup | CONTROLLED | Editable idempotency store (re-verified) |
| M1D-SEC-005 | Symlink / path confinement | CONTROLLED | TOCTOU lexical vs realpath |
| M1D-SEC-006 | Replay / effect truth | CONTROLLED | Workspace race on replay verify |
| M1D-SEC-007 | macOS overhead | UNRESOLVED | Awaiting diagnosis |
| M1D-SEC-008 | Model inventory / Ollama | CONTROLLED | Legitimate skip (no inventory) |
| M1D-SEC-009 | MAT prerequisite | CONTROLLED | Legitimate skip (no checkout/node) |
| M1D-SEC-010 | Source attestation | CONTROLLED | Unsigned impl commits |

**Conclusion:** No M1D security defect has been confirmed that weakens M1C guarantees. The only open item is M1D-SEC-007 (macOS timing), which is an orchestration/timing question pending the bounded macOS diagnosis. All entries are ASSISTANT SELF-REVIEW — independent human security review is required before any integration decision (per M1C PR #1 stop condition, still applicable to M1D).
