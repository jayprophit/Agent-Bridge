# Engineering cycle completion and hook evidence guard

A report/review exchange is not, by itself, proof that work was completed.
An empty approval can complete a cycle only when the latest durable bound
report matches the current task IDs, statuses, attempts, evidence hashes and
publication fields. Every task must be terminal under the applicable
programme controls, have no pending owner gate, and have its evidence digest
recomputed from the recorded task identity and bounded execution/test/review/
scan outcomes. Required checkpoints, task verification and CI gates cannot be
waived by an approving transport message. A rejected completion leaves the
cycle available for a corrected review of the same report.

A replay of a deterministic task ID must match its original normalized
instruction (operation, title, description, priority, requirement IDs and owner
gate). A same-ID changed intent is rejected; the prior task remains intact.

Injected runtime hooks must return a JSON-safe, finite, bounded object with an
actual boolean success value. Missing independent reviewer identity or matching
executor identity is a block when that review is required; the name alone is
not cryptographic or independent acceptance proof. A publication result cannot
be marked done without a correctly formed commit identity and the configured
CI gate. Malformed failure details are bounded and cannot leave a task
spuriously running. All changes preserve explicit owner publication gates.

## Cross-repository qualification

The qualification tests run the actual local Bridge SQLite programme and Comm
HTTPS server, with signed-v2 bounded paging, a synthetic reviewer role, and
injected fixed disposable build/test hooks. Three full local fixture cycles
send reports, receive reviews, create a task, write a bounded Python source
artifact, run an actual subprocess test, record evidence and send another
report before completion. All three tasks are verified (not published), six
reviews are durably deduplicated, and checkpoints are verified. No real
external work, real independent reviewer, remote Pi execution, provider or
production deployment is qualified by this test. The fixture's scan/reviewer
hooks are explicitly limited to synthetic test roles, not production audit.

Ten direct regressions cover blocked/owner-gated tasks, changed snapshot/raw
evidence, conflicting task replay, nonboolean/nonfinite hook outcomes, missing
reviewer identity, malformed failure details and missing commit evidence.
The existing full local engineering suite and hosted TLS gate are retained.

This candidate is stacked on Bridge #22 and pins Comm #64
`7820af1564b1dd08edb4c23c03e676f838561739` for cross-repository qualification.
Reconcile, retarget and rerun required checks after earlier dependencies.
No independent requirement-acceptance claim is made.

## Bound reviewer delivery route

A syntactically valid review cannot authorize tasks merely by naming a report.
The inbound bytes must match their stored digest; the exact bound outbound
report must have an actual queued/delivered adapter receipt and remain within
the current designated-reviewer/fallback policy. A reply from a different
adapter, a failed-delivery queued marker without a receipt, or an obsolete
designation is held before tasks or completion are registered. Explicit
owner-staged clipboard imports remain a separate matching clipboard path;
text-only clipboard material cannot by itself satisfy the structured completion
evidence guard. The local trusted fixture callers in the crash/atomic tests
now register and use a real manual adapter instead of an invented route.
No new reviewer credential claim is made by an adapter name alone.
