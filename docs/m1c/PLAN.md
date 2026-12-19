# M1C correction and verification plan

Authorization: correct R1/R2 and independently regress security/effect truth in `jayprophit/Agent-Bridge`; draft PR only after actual verification. No merge, deployment, release, training, other-repository writes or mobile execution enablement.

## Verified baseline / prior work

- Main remains `fda42f3f52115df1c8080ecaa84c005ee904af14`, tree `85f23c38ab794df630de281e3e308f630b06ed87`; open PRs: zero at inspection. Main is not protected according to GitHub's branch metadata; this phase never relies on that as permission to write main.
- All 13 pre-existing branch heads were inventoried with the four relevant source identities. The differing external-telemetry policy helper retains the same bare-path canonicalization defect; the differing runtime-safety Bridge still records unconditional executed:true. No existing correction was imported or unrelated branch changed.
- Full M1B report, six complete sanitized causal spines, three proposals, regression specification and 27 source hash records were read/verified against immutable investigation commit `668a5a71299cbfa53301a2c95075ccfce56fd7be` in IDE-Workspace. Prior evidence remains immutable.
- Historical unmodified integration baseline: 42 PASS / 6 FAIL / 0 SKIP, Python 3.12.16. M1C uses supported Python >=3.13 and reruns the baseline once on Linux for a same-runtime control.

## Design

1. Canonicalize the namespaced workspace before forming an exact grant. Do not widen capabilities/subjects, weaken default-deny, relax Sandbox.resolve or issue workspace wildcard approvals.
2. Commands are opaque identities, not paths: preserve their literal argument bytes under a canonical workspace namespace; do not collapse slash/backslash/dot aliases into another approved command. Command query and approved issuance/revocation share construction. Existing standing-profile scopes and file-path canonicalization remain; ambiguous command traversal is refused.
3. Preserve the executor's typed refusal. Separate dispatch requested, authorization, method entry, actual Popen launch/exit, performed operation, verified filesystem effect and final operation result. Failed operations without complete evidence remain failed/unknown, never assumed executed. Legitimate reads and real nonzero test exits retain their distinct semantics.
4. Revoke every partially/fully issued grant in finally, including early return/continue, cancellation, contract refusal and exception paths. Replay is world-readback proof, not a fresh execution.
5. New tests use the existing real engine/executor/HTTP runtime; only model output is scripted. Clearly identified unit fault injection tests cleanup and cannot stand in for a successful filesystem or process effect. Original tests/assertions are retained byte-for-byte.

## Bounded verification and isolation

New read-only CI: Linux 3.13/3.14, Windows 3.13, macOS 3.13, fail-fast disabled, 20-minute job cap; each invocation owns bounded subprocess cleanup. Original 48-case IDE integration checkout is fixed to `14c3315bb04c3f62eaf1f54208a22a1910a3e2cd`, integration tree `65454c006de82e92b9977ceb536c8800d956ebf3`. It is neither instrumented nor edited. Each row also runs new regressions and explicitly selected existing Bridge tests. Linux 3.13 additionally exercises new R1/R2 tests against old Bridge source: they must fail for the original defects, not infrastructure errors.

Use the repository's unchanged requirements lock; record actual OS/image/CPU/Python/dependencies and source hashes. Keep fixture services ephemeral and loopback-only. Preserve sanitized JUnit identities/counts/error classes/locations and source hashes; discard raw pytest/service output and JUnit bodies. Any unavailable native capability is reported SKIP/NOT RUN and not claimed PASS. Original 48/48 with no skips is an explicit acceptance check; a new-suite skip keeps the new verification row partial/red.

The iPad has no native subprocess test environment and Crabbox is unconfigured. Local checks are policy-only and syntax, explicitly separate from hosted native execution. GitHub CI requires a pushed candidate, so an isolated validation-pending commit precedes native tests; it is not a readiness/merge assertion. Final evidence and draft PR follow actual results. Existing CI remains unchanged and may report unrelated/pre-existing findings separately.

Review complete diff, actual failures and baseline sensitivity; fix only justified in-scope defects without changing original assertions. Verify remote bytes and every protected/M1/Genesis ref, then publish final report/draft PR. Independent external review remains required; an assistant review is not a human approval. STOP after backup/reporting.

## Revision after first native run

See CORRECTIVE_REVIEW.md and preserved attempt-1 evidence. Original assertions remain unchanged. A non-mutating pytest result/progress reporter is now added solely to retain partial timeout evidence; this is reporting, not Bridge profiling or executor substitution. Full sanitized JSON is checksum-transported in bounded notices. Original 48-case identities remain exact. Attempt 2 ran 39 new regressions; the follow-up adds one actual readback-mismatch regression (40 total) without changing any original assertion. Old-source sensitivity includes the atomic approval-consumption race; baseline selected existing tests also run once on Linux. Existing external MAT/model proof skips remain visible and keep the strict new matrix partial/red. No optional provider/model installation or test weakening is used to force green.
