# M1K — Deterministic checkpoint mutation proof and review freeze

**Status: implemented and verified on Ubuntu CI for the changed test; SELF-REVIEW ONLY.
Independent human review is NOT DONE. Not release-ready.** No production source
was changed. No merge, deployment, release, training, live-provider call, mobile
execution, PR, branch-protection or ruleset change occurred.

## 1. Baseline and commits

- Verified M1J head: `775151f6f0f7eb94ec6aceb3335a2b05a2dbb58f`
  (tree `6397edb2c4bba01bdc783e220d3f4320a2899012`).
- Isolated branch: `verification/m1k-deterministic-checkpoint-proof`,
  created from that head.
- `ce3b2fc230e1a1ba7ac14349e1622697d74f24e6` (tree
  `261d840f0f5b5cfbd7d9ca28c1fff99bc184fc02`) — deterministic stale-manifest
  test, exact mutation filter, isolated M1K verification workflow.
- `6131f0ee83e0cdc5fb0cae676d5b4647344d5cb1` (tree
  `77603048639c365015f0082540feb1804e97ba3e`) — corrected workflow baseline
  targets after preserving the first M1K harness failures. **Verified code head.**
- Docs commit adds this report and `REVIEW_FREEZE.md` only.
- PR #1 and PR #2 remain open drafts and untouched.

## 2. Mutation #23 determinism repair

Mutation #23 in `tests/test_actions_intake_mutations.py` removes the checkpoint
manifest cross-process lock and re-read/merge in `checkpoints.py::_save`, keeping
the same label and anchor text. Previously only timing-dependent concurrency
tests could expose the lost record, so M1J's first run counted 22/23 and the rerun
23/23 with byte-identical inputs.

Added to `tests/test_cross_process_state.py`:
`TestCrossProcessCheckpoints::test_stale_cross_process_snapshots_merge_deterministically`.

Synchronization method (real processes, no sleeps, no mocked implementation):

1. Two `multiprocessing.get_context("spawn")` child processes each run the real
   `CheckpointManager.snapshot`, which first calls `_load()` and then `_save(man)`.
2. A small test subclass `_SynchronizedCheckpointManager` overrides only `_save`
   to set a spawn `Event("ready")`, wait for a parent `Event("proceed")`, call
   `super()._save(man)` (the unmodified real lock/re-read/merge/atomic commit),
   then set `Event("finished")`.
3. Both children start against the same absent initial manifest. The parent waits
   for both `ready` events, so **both have loaded the stale empty manifest before
   either may save**.
4. Parent releases `proceed[0]`, waits for `finished[0]` (first commit complete),
   then releases `proceed[1]` and waits for `finished[1]`.
5. The correct `_save` takes `WorkspaceLock`, re-reads the first child's manifest
   under the lock, merges both records and commits atomically; the test asserts
   `manifest["files"]` contains both `first.txt` and `second.txt`.
6. Under mutation #23 the second child skips lock, re-read and merge and writes
   its stale one-file manifest over the first, so the same assertion fails
   deterministically. The real `snapshot`, `_load`, `_save` body and
   `WorkspaceLock` execute in real OS processes; only the test subclass inserts
   the explicit barrier before the real save.

Why this is justified: the failure mode is a lost update between two loaded
manifests. Ordering the pre-save barrier followed by serialized commit creates the
exact stale-manifest interleaving without depending on scheduler races. The
barrier necessarily lives outside `checkpoints.py`, which remains byte-identical
to M1J. Timeouts on all waits are 30 s (no unbounded hang).

`tests/test_actions_intake_mutations.py` also adds an exact mutation filter via
`M1F_MUTATION_FILTER` (unknown values fail) so repeated targeted runs execute
only mutation #23 while retaining every strict detection condition: one anchor
match, applied and compiled, inner rc=1, every expected test in `FAILED` node ids,
no missing expected test, no runner/error/skip substitution. Mutation #23's
expected list is now only
`test_stale_cross_process_snapshots_merge_deterministically`; the two original
tests remain in the suite and still fail under the mutation but are no longer the
required detection proof. No assertion was weakened and no production code was
changed.

## 3. Verification (Ubuntu 26.04 hosted, Python 3.13.18)

First M1K run `50630899794` (head `ce3b2fc`) is preserved: two harness failures,
not test failures — the proof runner validates filesystem paths and rejected a
pytest node id, and a grouped baseline named nonexistent
`tests/test_checkpoints.py`. Corrected in `6131f0e`; all other jobs in that run
(the 10 mutation repetitions) success.

Final M1K workflow run `50631257478` (head `6131f0e`, 14/14 jobs success):

- **Deterministic baseline ×20**: `ci/m1j_proof.py --repeat 20
  tests/test_cross_process_state.py` — **20/20 runs clean, 200 PASS / 0 FAIL /
  0 ERROR / 0 SKIP**, 68.26 s total (job `156230338681`). Per-run 10 tests and
  sources unchanged.
- **Mutation #23 ×10 declared repetitions** (10 independent jobs):
  **10/10 success**, each strict `--expect-mutations 1` record has
  `anchor_match_count=1`, `applied=true`, `compiled=true`, `returncode=1`,
  `detected=true`, `missing_expected_tests=[]`,
  `unexpected_errors_or_skips=[]`; target
  `test_stale_cross_process_snapshots_merge_deterministically` failed each time;
  37–39 s per job. Job ids: `156230338891`, `156230338866`, `156230338731`,
  `156230338868`, `156230338818`, `156230338923`, `156230338846`,
  `156230338903`, `156230338965`, `156230338920`.
- **Complete 23-mutation proof**: **23/23 detected**, outer exit 0,
  `1 passed, 23 subtests passed`, 849.5 s (job `156230338521`). Mutation #23
  failed all three checkpoint concurrency/restore tests including the required
  new deterministic test; every other mutation retained its strict expected
  test(s).
- **Intake/checkpoint/recovery/idempotency baseline** (six files):
  **109 PASS / 0 FAIL / 0 ERROR / 0 SKIP** (job `156230338738`); this is M1J's
  108-test intake baseline plus the new test.
- **65-test security baseline** (`test_external_approvals.py` +
  `test_m1c_policy_evidence.py`): success (job `156230338739`), unchanged.
- Existing `ci` run `50631257473` on `6131f0e` is the unchanged Windows fast
  gate; see the final report for its result.

All jobs also ran `git diff --exit-code`; evidence artifacts retained 21 days
under `.ci/m1j/` and `.ci/m1f/`.

## 4. What was and was not rerun

M1K changed only `tests/test_cross_process_state.py`,
`tests/test_actions_intake_mutations.py` and the new
`.github/workflows/m1k-verify.yml`. No production source, no dependency lock and
no existing workflow changed. Therefore M1J's three-OS fast-suite, terminal ×30,
supervised ×5, security and intake evidence remains valid for unchanged files
and is retained; the new test and mutation #23 repetition proof ran on Ubuntu
only. Cross-OS execution of the new barrier test has **not** been run; spawn
Events are standard-library and expected to be portable, but that is an
assumption, not measured evidence. If the reviewer requires Windows/macOS
execution of the new test, it is a focused follow-up.

Original outcomes preserved: M1J first run `50620408185` had strict 22/23
(probabilistic checkpoint mutation missed) and the final M1J run `50622725837`
had 23/23. M1K's corrected target removes that nondeterminism on Ubuntu: 10/10
targeted and 10/10 in the full proof family.

## 5. Repository governance — read-only recheck (2026-12-20)

- `main` remains `fda42f3f52115df1c8080ecaa84c005ee904af14`
  (tree `85f23c38ab794df630de281e3e308f630b06ed87`).
- Classic branch protection `GET /branches/main/protection` → 404
  `Branch not protected`.
- Repository rules `GET /rules/branches/main` → `[]`.
- Therefore **no checks are currently required** on `main`; all existing
  workflows, including `ci.yml` (Windows fast gate) and the phase verification
  workflows, are informational only and do not block merges.
- `ci.yml` is unchanged and still runs the fast gate on `windows-latest` only;
  its full/slow job is skipped on normal pushes. M1K workflow is push/path
  filtered and not a required check.
- Recommended minimum protection settings (human approval required before any
  change): require a pull request and at least one independent approval; require
  status checks and up-to-date branches; block force pushes/deletions; include
  administrators or document break-glass; require the three-OS Tier A checks in
  `docs/m1j/CI_GATE_PROPOSAL.md`; add a release-tag ruleset for Tier B. **Nothing
  was modified.**

## 6. Changed files and hashes

Final M1K content hashes (verified candidate `6131f0e`):

| File | bytes | sha256 |
|---|---:|---|
| `tests/test_cross_process_state.py` | 11610 | `d99f2c09004b054e5390214f824dfab8ef3af1c805afdebfaa3f062ea93878df` |
| `tests/test_actions_intake_mutations.py` | 20328 | `301ab71ea8b0e7f018ba44de317b568a25a620aeeae3a10f8c2b0265aa476248` |
| `.github/workflows/m1k-verify.yml` | 5428 | `7fd95429646994956db1e4fd91e2aa8f30615022a2034a3a76866cf9879ff602` |
| `docs/m1k/REPORT.md` | docs only | recorded in final report |
| `docs/m1k/REVIEW_FREEZE.md` | docs only | recorded in final report |

No production file (`actions.py`, `aether_policy_bridge.py`, `bridge.py`,
`checkpoints.py`, `executor.py`, `runtime.py`, `voice/realtime.py`,
`device/hardware_profiler.py`, `proc.py`, `progress.py`, `sysinfo.py`, `net.py`)
changed in M1K.

## 7. Open review/release blockers

- Independent human security/code review: **NOT DONE**.
- Full/slow release proof: **NOT RUN**.
- MAT checkout and real Ollama inventory absent (persistent skips).
- Terminal `WinError 10053` causal mechanism still not reproduced; helper-only
  test correction + inference, no production HTTP change.
- New deterministic test verified on Ubuntu only; cross-OS run not done.
- POSIX owner-mode/admin contract, untracked-PID termination, progress signature
  format, raw-float durations, TLS fixture-only change, mutation proof
  Ubuntu-only scope, and CI gate/protection decisions remain open as recorded in
  `docs/m1k/REVIEW_FREEZE.md` and `docs/m1j/REVIEW_PACKAGE.md`.
- No integration/release authorization; **stop after evidence preservation and
  reporting**.
