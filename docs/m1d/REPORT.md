# Aetherius M1D — Bridge verification gaps and pre-merge assurance report

## Disposition

M1D sits on isolated branch `investigation/m1d-verification-gates`, cut at the exact
M1C final head `3277c036b5c17ea6b58ab09bd0267bc08dbe98e8`. M1D changes **no product
code, no original test or assertion, no dependency lock and no existing CI workflow**.
PR #1 remains an unchanged draft (`head 3277c036…`). No merge, deployment, release,
training, live-provider call, or mobile execution is implied.

Commits added on the M1D branch:

| Commit | Content |
|---|---|
| `094c845962044ea6384f6a46d05b85b3f7575b62` | bounded diagnostic harness (`ci/m1d_diagnose.py`, `ci/m1d_lifecycle.py`), diagnostic workflow, plan |
| `f45c38d9da380e497fbfe3312d4900886e987322` | diagnosis/risk-register/slow-manifest docs, decoded sanitized evidence, bounded offline proof runner + workflow |
| final docs commit (branch head) | this report and `docs/m1d/evidence/VERIFICATION.json` (docs only) |

Status labels remain separate: **IMPLEMENTED** (M1D harness/docs), **TESTED** (native CI
evidence below), **INDEPENDENTLY VERIFIED** — no (assistant self-review only),
**RELEASE-READY** — no.

## 1. macOS 48-case timeout — diagnosed and closed with native evidence

| Run | Head | Platform | Result | Elapsed |
|---|---|---|---|---:|
| Diagnostic 1 (`50469687647`) | `094c8459…` | ubuntu 26.04, 3.13.18 | **48 PASS / 0 FAIL / 0 SKIP**, identities match, sources unchanged | 23.57s |
| Diagnostic 1 (`50469687647`) | `094c8459…` | macos-26-arm64 26.7.3, 3.13.17 | **48 PASS / 0 FAIL / 0 SKIP**, identities match, sources unchanged | **833.11s** |
| Diagnostic 2 (`50518228778`) | `f45c38d9…` | ubuntu | **48 PASS / 0 FAIL / 0 SKIP** | — |
| Diagnostic 2 (`50518228778`) | `f45c38d9…` | macos-26-arm64 | **48 PASS / 0 FAIL / 0 SKIP**, identities match, sources unchanged | **833.88s** |

Both macOS runs used the unchanged pinned IDE suite (commit `14c3315b…`, integration
tree `65454c00…`) with a 1200s aggregate bound and result-only lifecycle instrumentation.
The previously missing complete macOS 48-case result is now established and reproduced.

**Root cause (measured):** each macOS live case spends ~35.6 seconds inside the IDE
service launch, and ~98% of that is `/health` polling. `/health` (`service.py:175-176`)
calls `rt.health()` (`runtime.py:1170-1194`), which probes Ollama at
`127.0.0.1:11434` with `timeout_s=10` (`runtime.py:1174-1175`) via
`OllamaProviderV2._get` (`compute/ollama_provider_v2.py:492-520`). On the macOS runner
that loopback probe does not fail fast: 184 `/health` requests consumed 722.93s total;
160 client requests hit the IDE fixture's 5-second `urlopen` timeout (`URLError`), and
the eventual success took 1–4s. The IDE fixture polls every 0.5s/1.0s (`start` 1.0s,
`start_injected` 0.5s). One service start therefore costs ~6 timeouts plus a success
≈ 35s; 23 starts ≈ 13.7 minutes. Linux gets an immediate refusal (47 requests, max 44ms).

**Not a hang or a leak:** all 24 stops reported `child_alive:false`, no descendants and
`socket_open:false`. M1C's 180s bound (`ci/m1c_verify.py:114`) only allowed ~4 live
macOS cases, which is exactly what M1C observed.

**Disposition:** closed by measurement. A justified aggregate bound is ≥1200s for the
measured 833s (~1.44× headroom). Optional product hardening (`/health` probe timeout or
decoupling) is recommended as a separate, reviewed change and was **not** applied.
Details: `docs/m1d/DIAGNOSIS.md`, `docs/m1d/evidence/`.

## 2. MAT and model-inventory prerequisite skips — accurately preserved

The two persistent skips are retained honestly on every row; nothing was fabricated:

- `tests.test_policy_deny_gate.MatUnavailableTests::test_unknown_symbol_reports_not_found`
  requires `node` and a pinned `Materials-Atlas-Table-Codex---MAT` checkout with
  `scripts/mat-query-service.mjs`. The canonical repo exists at `94decf16…` with
  `package.json` devDependencies pinned and no committed `node_modules`; a read-only
  checkout requires provenance/version confirmation and separate authorization.
- `tests.test_runtime_v05.TestInventoryHistoryDiag::test_inventory_shape` queries a real
  local Ollama (`127.0.0.1:11434/api/tags`). No legitimate local model inventory exists;
  the test skips explicitly. `self_check()` allows `ollama` to be absent; all other
  checks must pass. Live-provider proofs stay opt-in (`AETHERIUS_LIVE_OLLAMA=1`) and
  were not run.

## 3. Bounded offline full/slow coverage — assessed and run honestly

`docs/m1d/SLOW_SUITE_MANIFEST.md` classifies all 27 slow marks in 15 files:
A offline-safe, B external desktop/CAD/browser/device software, C live model/provider,
D MAT + node, E none prohibited.

Bounded offline proof run `50518228865` (head `f45c38d9…`):

| Job | Result | Time | Notes |
|---|---|---:|---|
| 40 M1C regressions — ubuntu | **40 PASS / 0 FAIL / 0 SKIP** | 5.8s | sources unchanged |
| 40 M1C regressions — windows | **40 PASS / 0 FAIL / 0 SKIP** | 6.2s | sources unchanged |
| 40 M1C regressions — macos | **40 PASS (job success)** | — | sources unchanged |
| 8-mutation approved-grant proof — ubuntu | **FAIL (1 failed, 0 passed)** | 154s | see below |

**Mutation-proof finding (reported, not edited away):** mutation #4 of
`tests/test_approved_grant_mutations.py` ("approval grant is never revoked (standing
capability)") anchors on the pre-M1C text of `bridge.py`. M1C's correction wrapped the
revocation loop in `finally:` (now `bridge.py:1735-1739`), changing its indentation, so
the anchor literal is no longer present. The other 7 anchors still match. The original
test was **not** modified and the job was **not** retried to manufacture green. This is
a test-maintenance drift exposed by M1C, not a demonstrated regression of the M1C
guarantee (the 40 regressions include grant-cleanup checks and pass on 3 platforms).
A reviewed anchor update is recommended as a separate change.

Not run (deliberate, pending authorization/provisioning): the 23-mutation intake proof
(~35–40 min), all external-application/device/browser suites, live model/provider
suites, and the original `full` workflow job (**NOT RUN**; skipped by the unchanged
workflow event condition).

**Existing CI on the M1D branch:** fast gate run `50518228710` (head `f45c38d9…`) —
**2246 passed, 109 skipped, 55 deselected** in 363.7s, success. The earlier run
`50469687494` on `094c8459…` failed only on the known unrelated realtime timing
assertion (`tests/test_realtime.py:143`, `model_ttft_ms` rounded to `0.0`; 2245 passed).
No realtime source/test was changed and no attempt was retried to green.

## 4. Self-review security risk register

`docs/m1d/SECURITY_SELF_REVIEW.md` covers ten areas with file/line references:
process-tree termination (M1D-SEC-001, hardening item), output capture bounds
(SEC-002), default-deny/auth (003), single-use approvals/grant cleanup (004), path and
symlink confinement (005), replay/effect evidence truth (006), macOS timing (007 —
resolved by this phase's diagnosis), Ollama inventory prerequisite (008), MAT
prerequisite (009), source attestation (010). No new M1D security defect was found;
M1C guarantees are preserved. **This is assistant self-review, not independent human
approval.**

## 5. Evidence and integrity

- `docs/m1d/evidence/SUMMARY.json`, `VERIFICATION.json`; decoded diagnostic packets
  `diagnostic-linux.json`, `diagnostic-macos.json` with verified packet SHA-256.
- GitHub artifacts (21-day retention): diagnostics `17302236993`, `17302912141`,
  `17322395538`, `17321594064`; offline proof `17322500504`, `17321822510`,
  `17322061561`, `17321254204` (digests in `docs/m1d/evidence/` JSON).
- Protected refs rechecked unchanged: Bridge `main` `fda42f3f…`, `fix/m1c-…`
  `3277c036…`; IDE `master` `15691f27…`. PR #1: open, draft, head `3277c036…`,
  43 changed files.
- Added M1D source file blob SHAs verified against GitHub commit file SHAs.

## 6. Recommendations / remaining items

1. Separately reviewed update to the stale mutation anchor (#4) in
   `tests/test_approved_grant_mutations.py`, or regenerate the mutation proof against
   current source.
2. Consider decoupling/bounding the Ollama probe in `/health` so a missing local
   runtime cannot stretch health past client poll timeouts (product change; separate review).
3. Provision MAT + a real Ollama inventory (with authorization) to convert the two
   persistent prerequisite skips; run the 23-mutation intake proof when a wider window
   is available.
4. Independent human security/code review before any integration decision.
5. Draft M1D PR: pending explicit confirmation before creation (base
   `fix/m1c-bridge-policy-and-evidence` as a stacked draft; never alters PR #1).

**STOP condition:** keep PR #1 and any M1D draft as drafts. Do not merge, deploy,
release, train, or enable mobile execution on this evidence alone.
