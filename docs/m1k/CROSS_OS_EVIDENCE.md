# M1K cross-OS deterministic checkpoint evidence

**Status: completed on hosted Ubuntu/Windows/macOS; SELF-REVIEW ONLY. No production
or test source changed by this evidence branch.** Independent review remains
NOT DONE; merge/release remains unauthorized.

## 1. Purpose and branch

Closes the M1K open verification gap that the new deterministic stale-manifest
test and mutation #23 had been executed on Ubuntu only.

Branch `verification/m1k-cross-os-evidence`, based on M1K docs head
`0ddd0665769001dca6764e63bf37a75a59a7e7e3`:

- `2405de315ed7480fba60ab78d2711feb4cdb1adf` — adds
  `.github/workflows/m1k-crossos.yml` (targeted cross-OS matrix).
- `196c835945043b21a5be6000cdd9359ad06ecf91` — harness-only fix in
  `ci/m1j_proof.py` and `ci/m1f_proof.py` after the first run; adds proof
  scripts to workflow path trigger. **Verified evidence head.**
- Docs commit adds this report.

No production source and no test file changed. Test source hashes remain M1K's:
`tests/test_cross_process_state.py` sha256
`d99f2c09004b054e5390214f824dfab8ef3af1c805afdebfaa3f062ea93878df`;
`tests/test_actions_intake_mutations.py` sha256
`301ab71ea8b0e7f018ba44de317b568a25a620aeeae3a10f8c2b0265aa476248`.

## 2. Preserved first cross-OS run failure

Run **`50636196589`** (head `2405de31`) failed its macOS deterministic-baseline
job `156245877650` with a **harness cleanup bug**, not a test failure:

`ci/m1j_proof.py::_stop` called `os.killpg(proc.pid, SIGTERM)` after the child
had already completed, and macOS raised `PermissionError: [Errno 1] Operation
not permitted`, masking the real test result. The job log shows the proof runner
traceback before any summary notice.

Fix in `196c8359` (verification harness only):
- `_stop` now returns immediately when `proc.poll() is not None` (already exited);
- POSIX killpg handles `ProcessLookupError` and `PermissionError`, falling back
  to `proc.terminate()` / `proc.kill()` with the same guards;
- applied to both `ci/m1j_proof.py` and `ci/m1f_proof.py` because both shared
  the latent cleanup pattern.
Strict proof rules, timeouts, source-hash checks and test/harness semantics
outside cleanup are unchanged. The red run is retained; the rerun was a new
recorded attempt after a demonstrated harness fix, not a selective retry to hide
a test failure.

## 3. Final cross-OS run `50636887543` — 23/23 jobs success

Head `196c835945043b21a5be6000cdd9359ad06ecf91`; all jobs also ran
`git diff --exit-code` successfully and uploaded evidence artifacts.

### Deterministic stale-manifest baseline ×20 (full `test_cross_process_state.py`)

| OS | Job | Result |
|---|---|---|
| ubuntu-latest (Python 3.13.18) | `156248017587` | **20/20 runs clean**; 10 tests/run = 200 PASS, 0 FAIL/ERROR/SKIP |
| windows-latest (Python 3.13.17) | `156248017548` | **20/20 runs clean**; 200 PASS, 0 FAIL/ERROR/SKIP |
| macos-26-arm64 (Python 3.13.17) | `156248017214` | **20/20 runs clean**; 200 PASS, 0 FAIL/ERROR/SKIP |

### Mutation #23 targeted (`M1F_MUTATION_FILTER`, strict `--expect-mutations 1`)

- **Windows ×10 repetitions: 10/10 jobs success**, each strict detection record
  with required `test_stale_cross_process_snapshots_merge_deterministically`
  failing.
- **macOS ×10 repetitions: 10/10 jobs success**, same strict detection record.
- **Ubuntu ×10 repetitions** already verified in M1K run `50631257478`
  (head `6131f0ee`, jobs 10/10 success).
- Combined mutation #23 evidence: **30/30 repeated jobs across the three OS**,
  plus the Ubuntu complete 23/23 mutation proof.

No unexpected errors/skips/missing expected tests occurred. Artifacts retained
21 days under `.ci/m1j/` and `.ci/m1f/`.

## 4. Remaining scope and status

- This closes the Ubuntu-only gap for the new deterministic test and targeted
  mutation #23 across Ubuntu, Windows and macOS.
- The complete 23-mutation proof remains Ubuntu-3.13 only; no M1K production or
  test changes require re-running it on Windows/macOS for this evidence, but
  independent review may request that separately.
- M1K/M1J full fast suites and all other retained evidence remain as reported.
- Independent human security/code review: **NOT DONE**.
- Full/slow release proof: **NOT RUN**; MAT/Ollama not provisioned.
- Terminal `WinError 10053` causality remains unresolved (helper-only fix).
- **Not release-ready; no merge/deploy/release authorized.**
