# Aetherius M1E — repair and verification of approval-grant mutation proofs

**Branch:** `fix/m1e-grant-mutation-verification` (created from verified M1D head `10d100a3bc5ebd421e7946a4e21ac176c3170edc`)
**Base chain:** M1C final `3277c036b5c17ea6b58ab09bd0267bc08dbe98e8` → M1D `10d100a3…` → M1E `8d37c4c0271d1de02684f4104ba2cc645d643380` (+ docs commit)
**M1C/M1D drafts untouched:** PR #1 and PR #2 were not modified; no new PR was created.
**No product code, original security assertion, dependency lock, or existing CI workflow changed.**

Status labels (kept distinct): **IMPLEMENTED** (repair + harness + bounded M1E verification files),
**TESTED** (native CI evidence below), **VERIFIED** (CI-observed; assistant self-review only —
no independent human approval), **BLOCKED / NOT RUN** (listed in §9).

---

## 1. Exact original anchor mismatch

Original mutation #4 (M1D fault) used the pre-M1C text of `bridge.py`:

```python
for res_ref in _issued:
            revoke_approved_action_grant(session.session_id, ws_str, act_name,
                                         res_ref)
```

M1C's correction moved revocation into a `finally:` block with a comment and one
extra indentation level (`bridge.py:1735-1739` at `10d100a3`):

```python
        finally:
            # Revoke even when the dispatch/contract/early-exit path raises.
            for res_ref in _issued:
                revoke_approved_action_grant(session.session_id, ws_str, act_name,
                                             res_ref)
```

Measured against the `10d100a3` tree: stale anchor count **0**; current anchor
count **1**. That is why the M1D bounded offline proof reported one failed mutation
(the anchor-missing assertion), not a caught mutation.

## 2. Minimal change and rationale

Only these files were changed/added on the isolated branch (one code commit `8d37c4c0`):

| File | Change |
|---|---|
| `tests/test_approved_grant_mutations.py` | **modified (+122/−16)**: mutation #4 anchor updated to the current `finally:`-indented source. The mutation itself is unchanged in intent — `for res_ref in []:` disables the revocation loop. Harness hardened per the M1E requirements below. |
| `ci/m1e_proof.py` | **new (175 lines)**: bounded runner; enforces `--bound-s`, parses JUnit, hashes key source files before/after, reads per-mutation evidence, prints a summary notice + `RESULT:` line, fails unless all eight records pass. |
| `.github/workflows/m1e-verify.yml` | **new (66 lines)**: baseline + 40 M1C regressions on ubuntu/windows/macos; 8-mutation proof on ubuntu 3.13; bounded (20/45 min); uploads evidence artifacts. |

### Harness requirements implemented in the mutated test

- **Exactly one source-anchor match:** `text.count(old)` must equal `1`; otherwise the
  mutation fails with `"mutation anchor must match exactly once (got N) in <file>"`.
- **Clear failure on a missing/ambiguous anchor** (same message; fails the subtest and
  the aggregate failure list).
- **Mutation actually applied:** `mutated != text` is required.
- **Mutated source remains syntactically valid:** `compile(mutated, path, "exec")` must
  succeed; a `SyntaxError` fails the mutation with the error text.
- **Caught only by a real targeted security-test failure:** the inner pytest process
  must exit **1** (tests failed), must not report `ERROR collecting`/`error` summary
  counts, and each expected test must appear among the `FAILED <nodeid>` short-summary
  lines. A green suite (`rc==0`) or a runner/collection error (`rc!=1`, `error` summary)
  does **not** count as caught.
- **Per-mutation evidence** is written (path from `M1E_MUTATION_EVIDENCE`) with:
  mutation, target file, anchor match count, applied, compiled, targeted tests,
  actual failed node ids, missing expected tests, unexpected errors/skips, return
  code, summary line, duration, and scratch workdir (discarded after each mutation).

No production file was modified; no assertion in `tests/test_external_approvals.py`
was changed.

## 3. Baseline security-test results (unmodified production code)

Targeted approved-grant security suite + 40 M1C regressions,
run `50523337627` on commit `8d37c4c0` (Python 3.13, lockfile-pinned):

| Row | Result | Elapsed | Sources unchanged |
|---|---|---:|---|
| ubuntu-latest | **65 PASS / 0 FAIL / 0 ERROR / 0 SKIP** | 14.80s | true |
| windows-latest | **65 PASS / 0 FAIL / 0 ERROR / 0 SKIP** | 16.56s | true |
| macos-latest | **65 PASS / 0 FAIL / 0 ERROR / 0 SKIP** | 51.50s | true |

65 = `tests/test_external_approvals.py` (25 tests, incl. the approval/grant security
assertions) + `tests/test_m1c_policy_evidence.py` (40 M1C regressions); "18 subtests
passed" on each row.

## 4. Eight-mutation result matrix

Run `50523337627` job `155893347034` (ubuntu-latest, Python 3.13.18), outer result
**PASS** (1 test + 8 subtests, 163.84s; no missing expected tests, no unexpected
errors/skips in any record). Static local pre-check and CI both show anchor count 1 /
applied / compiled for all eight.

| # | Mutation | Target | Anchor count | Applied | Compiled | rc | Targeted test(s) | Detected by expected test(s)? | Duration |
|---|---|---|---|---:|---:|---:|---|---|---:|
| 1 | grant ignores glob characters | `aether_policy_bridge.py` | 1 | yes | yes | 1 | `test_glob_resources_are_never_granted`, `test_a_glob_filename_would_not_become_a_workspace_grant` | yes — both FAILED | 10.10s |
| 2 | grant accepts absolute/namespaced references | `aether_policy_bridge.py` | 1 | yes | yes | 1 | `test_absolute_and_namespaced_references_are_refused` | yes — FAILED (+1 collateral: `test_workspace_escape_is_never_granted`) | 10.08s |
| 3 | grant accepts workspace escapes | `aether_policy_bridge.py` | 1 | yes | yes | 1 | `test_workspace_escape_is_never_granted` | yes — FAILED | 10.08s |
| 4 | approval grant is never revoked (standing capability) | `bridge.py` | 1 | yes | yes | 1 | `test_approval_does_not_leave_a_standing_grant` | **yes — FAILED** | 10.09s |
| 5 | executor stops gating the second resource of move/copy | `executor.py` | 1 | yes | yes | 1 | `test_executor_gates_every_touched_resource`, `test_approved_move_cannot_carry_an_unchecked_destination` | yes — both FAILED | 10.09s |
| 6 | served sessions are always non-interactive (D1 returns) | `runtime.py` | 1 | yes | yes | 1 | `test_ask_pauses_and_surfaces_pending_approval`, `test_approve_executes_the_bounded_action`, `test_deny_is_enforced_and_reported_as_no_effect` | yes — all 3 FAILED (+5 collateral) | 92.61s |
| 7 | interactive sessions allowed without the owner switch | `runtime.py` | 1 | yes | yes | 1 | `test_interactive_session_refused_when_channel_disabled` | yes — FAILED | 10.07s |
| 8 | effect truth always claims success | `bridge.py` | 1 | yes | yes | 1 | `test_deny_is_enforced_and_reported_as_no_effect` | yes — FAILED | 10.08s |

For every mutation: `missing_expected_tests: []`, `unexpected_errors_or_skips: []`.
Collateral failures (mutations 2 and 6) are additional tests that also fail; they do
not replace the targeted detections. Evidence artifact: `17324046772`
(sha256 `d37bb80c03db9ba7138707c457b78b3e24ef6f400d011565d088b2786844d215`).

## 5. Proof that mutations fail for the intended security reasons

- Every mutation returned inner pytest exit status **1** (test-failure status), not 0
  (green), not 2/3/4/5 (collection/runner error), and the short summary recorded for
  each mutation contains the expected `FAILED tests/test_external_approvals.py::…`
  entries naming the targeted security test(s).
- No mutation run reported `ERROR collecting`, `error` counts, or `SKIPPED` entries
  (`unexpected_errors_or_skips: []` for all 8).
- Mutation #4 replaces the *entire revocation loop iterable* with `[]`
  (`for res_ref in []:`), so the post-dispatch revocation of the single-action grant
  never runs. The test it trips is the dedicated standing-grant proof, whose assertion
  is `self.assertFalse(after["allowed"], "an approval left a standing grant behind")`
  — i.e., the failure is the intended security assertion, not an incidental crash.
- Mutations 1–3, 5–8 similarly alter the authorization / refusal / evidence logic at
  the named source anchor and are detected by the corresponding approval-channel
  security tests listed in the matrix.

## 6. Relevant M1C regressions and preserved guarantees

- 40/40 `tests/test_m1c_policy_evidence.py` regressions passed on ubuntu, windows and
  macos inside the 65-PASS baseline rows above.
- Preserved guarantees checked by these runs: exact-resource authorization, single-use
  approvals, revocation on normal and exceptional paths, fail-closed refusals, honest
  command-execution evidence, and real filesystem-effect verification.
- **48/48 IDE integration evidence remains applicable:** M1E changes only a
  slow-marked test file, a new CI wrapper/workflow, and docs. Production source is
  byte-identical to `10d100a3`/`3277c036` (commit `8d37c4c0` touches only
  `tests/test_approved_grant_mutations.py`, `ci/m1e_proof.py`,
  `.github/workflows/m1e-verify.yml`), and the unchanged pinned IDE checkout
  (`14c3315b…`, tree `65454c00…`) is untouched. Existing native evidence therefore
  remains valid: Linux 48/48 (23.57s), macOS 48/48 (833.11s and 833.88s, reproduced
  and re-run), Windows 48/48 (M1C). No re-run was needed because execution of the
  IDE fixture and production bridge did not change.

## 7. Actual CI status (commit `8d37c4c0`)

| Workflow/run | Result |
|---|---|
| M1E approval-grant mutation verification — run `50523337627` | **all 4 jobs success**: mutation proof (ubuntu), baseline+regressions (ubuntu, windows, macos). Artifacts: mutations `17324046772`; baselines `17324300977` (ubuntu), `17324325857` (windows), `17323718564` (macos). |
| `ci` — run `50523337568`, job `155893346828` (fast gate, windows) | **success** — `2246 passed, 109 skipped, 55 deselected … in 400.32s` |
| `ci` full/slow job `155893348476` | **skipped** (unchanged workflow condition) → **NOT RUN** |
| `ci` — run `50523197949` (branch-creation push at `10d100a3`) | fast gate **success**; full/slow `155892917675` skipped |

A docs-only commit (this report + `docs/m1e/evidence/`) follows on the same branch;
it changes no code/test/workflow and merely re-runs the same CI set.

## 8. GitHub commit and branch

- **Branch:** `fix/m1e-grant-mutation-verification` (created at `10d100a3…`)
- **Code commit:** `8d37c4c0271d1de02684f4104ba2cc645d643380` (parent `10d100a3…`)
  - `tests/test_approved_grant_mutations.py` — blob `6d63a16f…` (modified)
  - `ci/m1e_proof.py` — blob `566bd28c…` (added)
  - `.github/workflows/m1e-verify.yml` — blob `895df007…` (added)
- **Docs commit:** adds `docs/m1e/REPORT.md` and `docs/m1e/evidence/VERIFICATION.json`
  on top of `8d37c4c0` (this file).
- All remote blob SHAs verified against local Git blob hashes.
- PR #1 (M1C) and PR #2 (M1D) remain drafts and untouched; no new PR created.
- Protected branches unchanged: Bridge `main` `fda42f3f…`, `fix/m1c-…` `3277c036…`,
  `investigation/m1d-…` `10d100a3…`; IDE `master` `15691f27…`.

## 9. Remaining limitations

- **Independent human review: NOT DONE.** All results are assistant/CI self-review.
- **Full/slow suite: NOT RUN**; unchanged `ci.yml` skips the full job on push.
- **23-mutation intake proof: NOT RUN**; out of M1E scope.
- **External prerequisites still absent:** MAT checkout/node and local Ollama model
  inventory; the two persistent skips remain; nothing was fabricated.
- Mutation proof ran on **ubuntu only**; baselines/regressions ran on ubuntu, windows
  and macos. Windows/macOS mutation execution is not claimed.
- No merge, deployment, release, training, live-provider call or mobile execution.
- One docs-only commit follows this CI run; its CI triggers a duplicate (unchanged
  code) fast gate.

## 10. Recommendation for the next milestone

**Phase M1F (narrow, optional):** (a) run the bounded 23-mutation intake proof now
that the mutation harness is validated, (b) with explicit authorization and
provisioning, convert the two external prerequisite skips (pinned read-only MAT
checkout + a real local Ollama model inventory), and (c) commission independent human
security review of M1C/M1D/M1E. Only after those should PR #1/#2 integration be
decided. No product or policy change is recommended from M1E.

**STOP:** draft PRs stay drafts; no merge/deploy/release/mobile execution authorized.
