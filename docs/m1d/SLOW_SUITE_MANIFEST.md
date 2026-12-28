# M1D Slow-Suite Manifest

**Scope:** `tests/` slow-marked tests under the M1D branch `investigation/m1d-verification-gates`.
**Source:** full tree at `workspace/mobile-m1d/repo` (802 files, M1C final head `3277c036...`).
**CI design (unchanged):** fast gate runs `pytest tests -m "not slow"`; full/slow proof runs `pytest tests` only on `workflow_dispatch`/tags (90 min, Windows). M1D runs only a *bounded, authorized offline subset*; full/slow and live-provider jobs remain NOT RUN unless separately authorized.
**Constraint:** no mobile execution, no live-provider calls, no training, no paid compute, no unrestricted network execution. No fabrication of prerequisites/results.

---

## Classification totals

- Slow-marked test methods/modules: 27 (across 15 files)
- Persistent external-prerequisite skips (honest, declared): 2
  - `tests.test_policy_deny_gate.MatUnavailableTests::test_unknown_symbol_reports_not_found`
  - `tests.test_runtime_v05.TestInventoryHistoryDiag::test_inventory_shape`

---

## Group A — Offline-safe (candidates for bounded offline proof)

These need no installed desktop/CAD/browser/device app, no live model runtime, no network provider, and no MAT checkout. They are real repository proofs, not simulations.

| File | Slow marks | What it proves | Est. cost | Bounded-offline viable? |
|------|-----------|----------------|-----------|-------------------------|
| `tests/test_approved_grant_mutations.py` | whole module (pytestmark) | Approved-action grant + approval channel; grant revocation on deny/cancel/exception; single-use approvals; effect truth (M1C R1/R2 core) | 8 mutations × tens of seconds ≈ minutes | **YES — priority** |
| `tests/test_actions_intake_mutations.py` | whole module (pytestmark) | POST /v1/actions intake: protocol validation, pattern/escape refusal, owner authorization, deny truth, idempotency fingerprinting (D4/D5) | 23 mutations × ~85s ≈ 35–40 min | YES, but exceeds a tight bound; lower priority |
| `tests/test_supervised_workers.py` | 4 methods (lines 331, 409, 470, 529) | Supervised worker lifecycle: real OS worker processes, kill detection, lease-once cleanup, budget timeout, unverified-result refusal | real subprocesses per test | Native only (iPad has no subprocess) |

**Recommended bounded offline subset:** `test_approved_grant_mutations.py` first (8 mutations, minutes, directly exercises M1C grant-cleanup and single-use-approval guarantees). If time and authorization allow, add `test_actions_intake_mutations.py` (35–40 min) as a separate bounded step. `test_supervised_workers.py` is deferred to a native machine.

## Group B — External software (legitimate skip when absent)

Requires an installed desktop/CAD/browser/device application. Skipped honestly when the application is not present. Not run in this iPad environment (no subprocess, no desktop tooling).

| File | Slow marks | Required application | Est. cost |
|------|-----------|----------------------|-----------|
| `tests/test_blender_adapter.py` | 3 (lines 103, 134, 145) | Blender 5.2.2 | E2E render |
| `tests/test_freecad_adapter.py` | 3 (lines 81, 114, 121) | FreeCAD | parametric bracket .FCStd |
| `tests/test_openmodelica_adapter.py` | 1 (line 85) | OpenModelica simulator | first compile ~117s, 600s budget |
| `tests/test_cura_adapter.py` | 1 (line 81) | CuraEngine slicer | STL slice + g-code verify |
| `tests/test_desktop_e2e.py` | whole module | Built IDE bundle + headless Edge | live loopback + browser |
| `tests/test_ui_acceptance.py` | whole module | Headless Edge | UI + screenshots |
| `tests/test_browser.py` | 1 (line 67) | Chromium/Edge | real-browser automation |
| `tests/test_device_runtime.py` | 4 (lines 25, 96, 122, 144) | PowerShell/WMI (Windows) | device enumeration |

**Disposition:** SKIP/NOT RUN in this environment. Each skips cleanly when its application is absent. Provisioning a desktop/CAD/browser/device app on a native machine is a separate authorization.

## Group C — Live model / provider (skip without Ollama)

Requires a real local Ollama at `127.0.0.1:11434`. Queries `/api/tags` and/or `/api/show`; returns honest `ok: false` on failure; never fabricates models or capabilities. Opt-in live proofs via `AETHERIUS_LIVE_OLLAMA=1` (not run without authorization and a real runtime).

| File | Slow marks | What it needs | Disposition |
|------|-----------|---------------|-------------|
| `tests/test_model_lifecycle_leases.py` | 1 (line 541) | Bounded live Ollama residency test | Skips when Ollama unreachable |
| `tests/test_local_team_execution.py` | 4 (lines 64, 174, 306, 333) | Live Ollama runtime | Skips when unavailable |
| `tests/test_runtime_v05.py::TestInventoryHistoryDiag::test_inventory_shape` | not slow-marked | Local model inventory | SKIP — no models (persistent skip) |

**Disposition:** SKIP/NOT RUN — no legitimate local Ollama model inventory is available; fabricated inventory is prohibited.

## Group D — External checkout + node (MAT)

| Test | What it needs | Disposition |
|------|---------------|-------------|
| `tests.test_policy_deny_gate.MatUnavailableTests::test_unknown_symbol_reports_not_found` | `node` + `Materials-Atlas-Table-Codex---MAT` checkout with `scripts/mat-query-service.mjs` | SKIP — node/MAT not provisioned (persistent skip) |

MAT repo provenance established: `jayprophit/Materials-Atlas-Table-Codex---MAT` at commit `94decf16...`, `package.json` pins `ajv ^8.17.1`, `ajv-formats ^3.0.1`, `yaml ^2.6.1`; no committed `node_modules`. A read-only pinned checkout may be provisioned only if provenance/supported revision are confirmed; node installation and live MAT queries need separate authorization.

## Group E — Prohibited-effect

None identified in the slow suite. No slow test requires mobile execution, live-provider calls, training, paid compute, or unrestricted network execution.

---

## Recommended M1D bounded offline run

1. Run `tests/test_approved_grant_mutations.py` alone (8 mutations, minutes). Expect: every mutation causes the named target test(s) to fail (SUITE STILL GREEN = failure of the proof).
2. If passed and authorized, run `tests/test_actions_intake_mutations.py` as a separate bounded step (~35–40 min).
3. Do NOT run Group B/C/D/E without separate authorization and provisioning.
4. Record counts honestly: PASS/FAIL/SKIP per file; do not relabel skips as passes.
