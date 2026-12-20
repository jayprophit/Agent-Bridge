# Proposal (READ-ONLY, NOT APPLIED): three-OS required CI gate policy

Status: **PROPOSAL ONLY — no workflow, branch protection, ruleset or required
check was changed.** Prepared by the assistant as SELF-REVIEW input for an
independent human decision. Existing `ci.yml`, all historical workflows,
PR #1/#2 drafts, `main`, and phase branches are untouched.

## 1. Observed current state (read-only checks, 2026-12-20)

- `main` = `fda42f3f52115df1c8080ecaa84c005ee904af14`.
- Classic branch protection for `main`: `GET /branches/main/protection` →
  404 `"Branch not protected"`.
- Repository rules for `main`: `GET /rules/branches/main` → `[]`
  (no required status checks, no PR/review requirement).
- Existing `ci.yml` fast gate runs `windows-latest` only, on push and pull
  request; its `full` job runs only on `workflow_dispatch` or tags and is
  NOT RUN for normal pushes.
- M1I/M1J cross-OS suites are green but live in verification workflows
  (`m1i-verify`, `m1j-verify`) that are push/path-filtered, not required
  checks; failures do not block merges.
- Observed runtimes on hosted GitHub runners (Python 3.13, lockfile):
  ubuntu fast suite ~3.4 min; windows ~6.5–7.5 min; macos-26-arm64
  ~10–13 min; terminal API ×30 ubuntu/win ~2 min, macOS ~19 min;
  23-mutation proof ubuntu ~14.3 min; 65 security baseline ≤1 min;
  108 intake baseline ~0.7–1.2 min; supervised suite ×5 ≤1 min.
- Flake history on this repo is real: M1I Batch A Windows terminal GET-body
  `WinError 10053` (run `50600893550`, preserved); M1J first-run macOS
  supervised double-crash race (job `156196541086`, fixed in `e9ce67f5`);
  M1J first-run strict mutation 22/23 (job `156196541067`, 23/23 on rerun
  `156203785553`).

## 2. Goal and principles

Goal: a merge to protected branches (and a release tag) is blocked unless
the declared Linux, Windows and macOS checks pass on the exact candidate
commit, without relying on intermittent green or selective retries.

Principles:
1. Required checks are deterministic, bounded, and have stable job names.
2. All failures are reported; no selective retry to replace red evidence.
   A rerun is a new recorded attempt, and a flake requires a tracked fix.
3. Skips are declared, reported by identity/reason, never counted as passes;
   required suites must have zero FAIL and zero ERROR and cannot silently
   drop cases.
4. Branch protection/ruleset changes are separate from workflow changes and
   require explicit human approval.
5. No live-provider, model-training, mobile-execution, deployment or
   full/slow release proof is turned into a per-PR gate here; those remain
   separately gated.
6. Existing `ci.yml` is preserved during rollout; it is not edited by this
   proposal.

## 3. Proposed required checks

### Tier A — required on every pull request to `main` (and merge queue if enabled)

| Check (job display name) | OS | Content | Est. wall | Blocking |
|---|---|---|---|---:|
| `ci / the fast gate` (existing) | windows-latest | `pytest tests -m "not slow"` | 6–8 min | yes |
| `gate / fast-suite (ubuntu-latest)` | ubuntu-latest | `pytest tests -m "not slow"` with proof runner (zero FAIL/ERROR, source unchanged) | 3–4 min | yes |
| `gate / fast-suite (windows-latest)` | windows-latest | same selection (may replace the legacy job after human migration) | 6–8 min | yes |
| `gate / fast-suite (macos-latest)` | macos-latest | same selection | 10–13 min | yes |
| `gate / security-baseline (ubuntu|windows|macos)` | 3 OS | 65 tests (`test_external_approvals.py` + `test_m1c_policy_evidence.py`) | ≤1 min/job | yes |
| `gate / intake-baseline (ubuntu|windows|macos)` | 3 OS | 108 intake tests (6 files) | 1–2 min/job | yes |
| `gate / terminal-and-supervisor (ubuntu|windows|macos)` | 3 OS | `tests/test_terminal_api.py` ×30 + `tests/test_supervised_workers.py` ×5 with per-repetition reporting (macOS terminal ×30 is ~19 min; see §5 optimization) | 2–20 min/job | yes |

Tier A is 12–14 jobs; wall time is dominated by macOS (~10–13 min fast suite;
if macOS ×30 is included, total ~25–30 min; §5 proposes shortening macOS
repetitions or splitting a nightly tier to keep PR latency reasonable).

### Tier B — required on release tags (and optional nightly / merge-queue)

| Check | OS | Content | Est. | Required for tag |
|---|---|---|---:|---|
| `release / intake-mutations` | ubuntu 3.13 | `ci/m1f_proof.py --expect-mutations 23` (`tests/test_actions_intake_mutations.py`) | ~14 min | yes |
| `release / approved-grant-mutations` | ubuntu 3.13 | M1E proof harness | M1E evidence timing | yes |
| `release / realtime ×10` | 3 OS | realtime precision suite ×10 | per M1I jobs | yes |
| `release / recovery ×5` | 3 OS | recovery lifecycle suite ×5 | per M1I jobs | yes |
| `release / source-equivalence` | ubuntu | verify retained 8/8 and 23/23 proof inputs, or rerun both proofs | <1 min | yes (unless proofs rerun on tag) |
| `release / full-slow-proof` | runner with required tooling | `pytest tests` including `slow` mutation proof (or dedicated full suite job) | ~40+ min | yes, plus MAT/Ollama provisioning decision |

### Not part of the required gate

- Live Ollama/model inference and other live-provider tests (opt-in).
- MAT checkout, Genesis/OpenCode/KeePass/real CAD installs (environment
  dependent skips, declared).
- Deployment/release publish steps; training; mobile execution.

## 4. Enforcement settings (proposed, not applied)

For `main` (preferably via a repository ruleset, or classic protection if
that is the chosen mechanism):
- Require a pull request before merging; require at least 1 independent
  human approval (2 for security-sensitive changes); dismiss stale approvals
  on new commits.
- Require review from Code Owners if/when a `CODEOWNERS` for security paths
  exists (optional follow-up).
- Require status checks to pass and require branches to be up to date
  before merging; list the exact job names from §3 (names must be stable and
  unique across workflows; avoid duplicate display names).
- Require conversation resolution; block force pushes and deletions; include
  administrators (or document an explicit break-glass procedure).
- Required checks must be tied to the exact commit SHA; no skipping via
  `[skip ci]` patterns in required workflows.
- Tag protection / ruleset for release tags requiring Tier B evidence.

## 5. Rollout plan (human-approved steps, smallest risk first)

1. **Observe (no blocking):** add a single consolidated `gate.yml` workflow
   (not edited in this proposal) running Tier A on `pull_request` and
   `push` to `main`, with stable job names, artifact retention 21 days, and
   the proof-runner zero-FAIL/ERROR + `git diff --exit-code` contract.
   Keep `ci.yml` unchanged; compare results for a trial period (e.g. 10 PRs).
2. **Stabilize:** fix or explicitly quarantine any observed flakes with
   tracked issues and deterministic tests (no retry-to-green). In
   particular, consider reducing macOS terminal repetitions per-PR (e.g.
   ×5 on PR, ×30 nightly) while keeping full ×30 as a Tier B/nightly proof,
   to keep PR wall time bounded; all repetitions/nightly failures remain
   reported.
3. **Enable protection:** apply the ruleset/branch protection in §4 naming
   the Tier A checks; keep `ci.yml` as an additional required check until the
   new Windows job has a clean trial, then retire or alias it only via
   human-approved change. Migrate PR #1/#2 drafts deliberately (rebases are
   separate human work; drafts remain untouched by this proposal).
4. **Add Tier B:** tag ruleset requiring mutation proofs, realtime/recovery,
   source-equivalence (or reruns) and the full/slow proof, after MAT/Ollama
   provisioning and release prerequisites are decided.
5. **Review:** after two clean release candidates, review gate timing,
   flake rate and skip inventory; adjust only by human-approved changes.

## 6. Failure handling and evidence policy

- A required check is green only with exit 0, zero FAIL/ERROR, declared
  skips by identity/reason, and unchanged source hashes (for proof runners).
- Any red check blocks; a rerun creates a new run/attempt with its own
  evidence. First-run failures are retained in docs/evidence (as M1J did for
  run `50620408185`).
- Flakes are defects in tests/harness or product; triage them, do not mask
  with retries or deletion. Known environment-dependent skips remain
  declared and reviewed.
- Artifacts: 21 days minimum for runner evidence; docs/evidence JSON is
  committed for phase and release decisions.

## 7. What this proposal does NOT do

- It does not edit `.github/workflows/ci.yml` or any workflow.
- It does not create/modify branch protection, rulesets, required checks,
  tags, releases, PRs or branch contents.
- It does not claim the current repository enforces cross-OS gates: as
  observed, `main` has no protection/rules and `ci.yml` is Windows-only.
- It does not authorize merge, deployment, release, training, live-provider
  calls, mobile execution or the full/slow proof.

Human decision requested: approve/decline §3–§5, choose ruleset vs classic
protection, choose whether macOS ×30 is per-PR or nightly/Tier B, and set
the approval/CODEOWNERS policy. Until then the state remains unchanged.
