# Separate review pass after first actual native execution

First candidate `a5069827718dc7e625401e0143efb52af036d359`, run `50418838161`, remains failing evidence. It is not relabeled PASS. See `evidence/attempt-1-*.json`.

## Actual first results

- Linux 3.13.18: original 42/6 baseline reproduced; candidate 47/1, no skips. New regressions 34/34. Existing selected tests 146 PASS / 6 FAIL / 2 SKIP. New R1/R2 tests against old source both FAIL as required.
- Linux 3.14.11: original integration 48/48; new 34/34; existing 147/5/2.
- Windows 3.13.17: original integration 48/48; new 33 PASS / 1 FAIL; existing 152/0/2.
- macOS 26 arm64, Python 3.13.17: original integration invocation started but timed out after 180s without final JUnit; the original harness labeled it NOT RUN. That means no complete case counts are available, **not that nothing executed**. New regressions 34/34; existing 147/5/2.
- Unchanged existing Windows fast gate on baseline: 2206 PASS / 109 SKIP. First candidate: 2239 PASS / 1 FAIL / 109 SKIP, the new byte-readback assertion. This corroborates that the Windows original tests were retained, not weakened.

## Findings and justified refinements

1. **Actual byte truth, not universal-newline equivalence.** Windows's observed fixture hash `5a199aa7c8c7a67316d20e97402456c0c061003264c5a5215dcb55f1827cd55d` exactly matches CRLF bytes; requested LF bytes hash to `56d077e79e3ef6b10937fceed702b8c46fa498c14cdcbe1b4852d9e1c03a383b`. Text-mode writing translated LF, while text-mode readback normalized it and called it verified. The correction disables writer newline translation, verifies actual read_bytes against requested UTF-8, and records the UTF-8 byte count. The failed assertion stays unchanged. Add explicit LF/CRLF/carriage-return/Unicode checks.
2. **Resolved approval remains pending until worker scheduling.** `Session.resolve_approval` originally used get, set decision/event, and relied on the awakened worker to pop the ID. A listed ID could be resolved repeatedly, or still be reported WAITING_APPROVAL after deny. The Linux 3.13 failures hit the approval-drain bound and the post-deny truth assertion. Consume the pending ID under the real session lock before waking the worker. A deterministic regression holds that RLock so the worker cannot hide the defect by draining for us; a second resolution must fail. The real worker still receives its event/decision normally. No approval is invented or bypassed.
3. **Portable path/resource agreement.** Five old POSIX sandbox assertions fail because `Sandbox.resolve` checks decoded/backslash-normalized text but actually uses Path(original_text). On POSIX, Windows drives/backslash traversals become literal in-workspace names, not necessarily actual OS escapes. Normalize physical separators consistently with policy, reject ambiguous drive-relative/foreign drive/UNC references, retain native absolute in-workspace resolution and symlink/internal-directory checks. Do not claim the old cases demonstrated outside-workspace writes. Old assertions remain unchanged. Native baseline selected tests are added to distinguish pre-existing failures from regressions.
4. **Evidence terminology/availability.** A process that starts and times out is TIMED_OUT, not NOT RUN; missing final JUnit means unavailable counts, not zero executed. Add a result-only pytest progress reporter (no assertion/result/policy substitution or Bridge profiling) and bounded complete sanitized JSON transport. Distinguish requested/attempted dispatch facts conservatively. Preserve all first-attempt records.

The second candidate adds five regressions (39 total), including actual byte readback, portable escape rejection, authorized equivalent file aliases, atomic approval consumption and resolved-deny truth. The old-source sensitivity gate now also checks the deterministic single-use race. No original test/assertion is changed, removed, xfailed or skipped by this phase.

## Limits retained, not hidden

The two existing selected-suite skips are declared external proofs: the MAT checkout is absent and the local model runtime has no models to inventory. No other repository or model installation/training is introduced merely to turn these green. The new matrix intentionally remains partial/red if these proof obligations are not executed. Full/slow existing CI is separately NOT RUN. Native macOS full-suite timeout needs progress evidence before attribution; it is not blamed on R1 or declared passing from the new regressions.

This is an assistant's separate review pass, not independent human approval. Final native results are still required for the refined candidate. DRAFT PR only; no merge/deployment or mobile command enablement.
