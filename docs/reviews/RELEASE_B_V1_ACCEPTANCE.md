# Release B — Aetherius ONE v1 end-to-end acceptance definition

**Status: PROPOSED — NOT EXECUTED. No deployment, live-provider call, training,
mobile execution or model provisioning is authorized by this document.**
This is the smallest concrete end-to-end workflow that would justify calling a
first working Aetherius ONE copy on iPad. It is an integration acceptance test,
not another unit-test expansion.

## 1. Acceptance target

Demonstrate one real project task from the iPad interface through planning,
authorization, Agent-Bridge execution on a supported remote/connected executor,
independent verification, interruption recovery, and a truthful committed
result. The iPad app itself cannot spawn ordinary OS processes; execution must
use authorized connected services/remote runners (for example a Crabbox/SSH
host or an approved local service), never pretend local subprocess capability.

Required components in the demonstrated path:
1. Pi/Aetherius harness with a usable iPad UI (chat/plan/approval/status).
2. Model provider routing (approved provider; no hidden live calls).
3. Agent-Bridge runtime with workspace confinement, approvals, effect checks
   and recovery.
4. Connected execution environment with real compilers/test tooling.
5. Project/workspace source and repository integration (git).
6. Evidence store and user-visible result summary.

If any component is only a stub or registry entry, the acceptance is **BLOCKED**
for that component, not passed by unit tests.

## 2. Canonical scenario: “add a tested endpoint and commit it”

Input task (natural language, from iPad UI): add a small, clearly specified
HTTP endpoint or equivalent feature to a disposable test project, add/adjust a
test, run the tests, commit on an isolated branch, and report truthful evidence.

### Preconditions
- Disposable project checkout on connected executor under an allowed workspace.
- Approved model/provider configured; budgets/permissions visible.
- Agent-Bridge session created with workspace-scoped grants.
- Human approval path available on iPad (ASK/APPROVE/DENY).
- Network/live-provider use explicitly authorized for the test; otherwise use
  the approved offline/local provider and label it.
- No access to unrelated repositories or credentials.

### Steps and required evidence
1. **Plan** — system produces a bounded plan with files/tests and no fabricated
   steps; plan visible on iPad.
2. **Authorize** — request shows workspace, resources, commands/tools and
   risk; human approves the required ASK action; sessions/grants do not come
   from payload.
3. **Execute** — Agent-Bridge performs an authorized edit on the connected
   executor, runs the declared test command, captures real stdout/stderr/exit
   code and timing. No local-iPad process-spawn claim.
4. **Verify** — independent effect verification checks file bytes/diff and test
   result; model text alone is not accepted as proof.
5. **Interrupt and recover** — terminate the connected worker mid-task (or
   simulate a recorded crash during a safe step), restart/recover the session,
   and demonstrate either correct resumption or truthful refusal/idempotent
   retry without duplicate side effects. Record recovery evidence.
6. **Commit** — create an isolated git branch/commit containing only expected
   changes; `git status` clean except declared artifacts; commit SHA and diff
   recorded.
7. **Report** — iPad UI shows final status, exact files changed, test command
   and result, commit SHA, approvals consumed, recovery events and unresolved
   limitations. Outcome must match actual git/test state.

### Pass criteria (all required)
- [ ] Real task completed end to end from iPad input to committed diff.
- [ ] Every executed command/action was within granted workspace and policy;
      payload could not elevate authority.
- [ ] Tests actually ran on connected executor and output/exit match recorded
      evidence; no mocked proof for this acceptance row.
- [ ] Effect verification succeeded; any failure is reported truthfully.
- [ ] Recovery after interruption produced no duplicate mutation and preserved
      or honestly rejected the state.
- [ ] Commit SHA, branch, diff and evidence artifacts are reproducible.
- [ ] UI status and report match reality; skips/unsupported capabilities listed.
- [ ] Secrets/credentials are absent from UI output, evidence and logs.
- [ ] Independent observer (human) can rerun the acceptance from recorded steps.

### Negative/fail-closed checks (at least one each)
- [ ] Deny an ASK action: task stops/records DENIED, no side effect.
- [ ] Attempt an out-of-workspace or internal `.bridge` path: refused 400/policy.
- [ ] Inject an unavailable model/provider or test failure: outcome is FAILED/
      BLOCKED with truthful message; no invented success.

## 3. Evidence bundle to retain

- Task prompt, plan, approval request and human decision (redacted secrets).
- Session/task IDs; workspace path (sanitized); grant/tool/command inventory.
- Raw command/test outputs, exit codes, timings and model/provider identity.
- Diff and commit metadata; post-commit `git status`.
- Recovery timeline, restart evidence and idempotency record.
- UI screenshots (redacted) and final report link.
- Explicit list of environment prerequisites and any skipped capability.

## 4. Non-goals for Release B v1 acceptance

Not required to claim first working copy: Android client, M3 universal plugin
catalog completion, M4 voice/camera/finance automation, M5 simulations/
multimodal/quantum research, autonomous organization workflows. Those remain
separate milestones and must not be implied operational by this scenario.

## 5. Current blockers to executing this acceptance

- Release A not reviewed/integrated/released; Agent-Bridge candidate still
  unmerged.
- iPad UI/integration wiring and connected-executor configuration are not
  demonstrated in current evidence.
- Live provider/budget authorization and provisioning are absent/withheld.
- MAT/Ollama release prerequisites absent; full/slow proof NOT RUN.
- No mobile-execution authorization has been granted.

**Execution status: NOT RUN. This is the next product-integration milestone
after Release A review/integration; it should not be represented as completed
until every pass criterion has recorded evidence.**
