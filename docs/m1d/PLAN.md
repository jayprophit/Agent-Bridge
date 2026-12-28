# M1D verification-gap plan

Base: M1C final head `3277c036b5c17ea6b58ab09bd0267bc08dbe98e8`.
Branch: `investigation/m1d-verification-gates`.
PR #1 remains unchanged and is not a merge target for this phase.

## Method

1. Measure the unchanged 48-case IDE suite on Linux and macOS with bounded,
   result-only lifecycle instrumentation. Preserve all IDE source/assertions.
2. Distinguish service startup, HTTP request, test body, process termination,
   descendant cleanup and socket-release time. Obtain complete macOS counters
   under a justified upper bound before changing product code.
3. Inspect and provision external prerequisites only from pinned, legitimate
   sources. Never fabricate MAT/model results; retain explicit skips where a
   real prerequisite cannot be safely supplied.
4. Inspect the original full/slow workflow and execute only bounded offline
   proof. Live Ollama/provider, training, paid compute and external application
   effects remain disabled unless separately authorized.
5. Perform self-review of M1C authorization/evidence/process/resource changes,
   with file/line references, reproductions and residual risk.
6. If measurements prove a defect, apply the smallest correction with new
   regressions, then rerun unchanged IDE, 40 M1C regressions and fast CI.
7. Preserve sanitized evidence and hashes; open only a separate draft stacked
   PR after reviewed/tested changes.

Status labels remain distinct: IMPLEMENTED, TESTED, INDEPENDENTLY VERIFIED and
RELEASE-READY. Assistant analysis is SELF-REVIEW, never independent approval.
