# Aetherius / Agent-Bridge — Program decision roadmap

**Prepared by the assistant acting as senior developer. These are recommended
options for human approval, not self-approval, independent review, merge
authorization or release authorization.** No production code, protection
setting, merge, deployment or external service was changed by this document.

## 1. Recommended Release A selections (Agent-Bridge 1.0 candidate)

| Gate | Recommended option | Rationale / remaining action |
|---|---|---|
| G1 Independent review | Use `release/agent-bridge-1.0-candidate` / PR #3 (head `5333b83f`) and frozen patch `docs/m1k/cumulative-source.patch`; assign one independent security/code reviewer; require written decision with blocking findings listed | Assistant cannot self-approve; review remains NOT DONE |
| G2 Verification scope | Accept completed cross-OS M1K evidence: baseline ×20 clean on Ubuntu/Windows/macOS; mutation #23 10/10 each OS; full 23-mutation proof Ubuntu-3.13 only (declared limitation). Accept terminal helper-only correction with unresolved `WinError 10053` causal note; do not change production HTTP without new demonstration. Require full/slow release proof before release | Cross-OS run `50636887543` 23/23 success; full/slow NOT RUN |
| G3 CI governance | Adopt a repository ruleset (not classic protection) for `main`: require PR, at least 1 independent approval (2 for security paths if CODEOWNERS added), dismiss stale approvals, conversation resolution, up-to-date branch, no force-push/delete, include admins with documented break-glass. Required PR checks: three-OS fast suite, 65 security baseline, 109 intake/checkpoint/recovery baseline, terminal API ×5 per OS, supervised ×5 per OS. Nightly/release tag checks: mutation proofs (23 and 8/8), terminal ×30, realtime ×10, recovery ×5, source-equivalence, full/slow proof | Read-only state: `main` protection 404, rules `[]`, no required checks. `ci.yml` remains Windows-only and untouched; add a separate authorized release-proof workflow rather than editing it |
| G4 Release prerequisites | Provision MAT checkout and real Ollama inventory on the release runner; run full suite including slow proof on the release candidate; retention of artifacts and evidence JSON | Currently NOT PROVISIONED / NOT RUN; do not label release-ready until resolved or explicitly risk-accepted |
| G5a POSIX owner-mode contract | Accept OS DAC as documented v1 boundary; do not claim `ADMIN_REQUIRED` on POSIX; add documentation/backlog item for future explicit privilege guard | Security reviewer must explicitly accept or require change |
| G5b Untracked-PID termination | Accept handle-verified termination for tracked children and documented PID-only SIGTERM for untracked PIDs; keep bounded `_REAPED` | No claim of identity verification beyond tracked Popen handles |
| G5c Progress signature format | Accept platform-independent path-basename normalization (reduces disclosure) | Existing bounds/redaction unchanged |
| G5d Duration precision | Accept raw-float durations for `net.http_get` and `voice/realtime.py` | Consumers display/report only; no budget/check weakening |
| G5e TLS fixture-only change | Accept; product strict certificate verification remains unchanged | Fixture only RFC 5280 conformance |
| G6 Integration authorization | After G1–G5 sign-off, merge PR #3 through normal reviewed PR; keep PR #1/#2 drafts untouched or close after disposition; tag only after G4 and release acceptance | No merge/release yet |
| G7 Operational acceptance | Run installed-candidate acceptance on a clean supported host: real approved edit/test/commit task, restart/recovery check, artifact/evidence reproduction, truthful status | NOT VERIFIED; define as release exit criterion |

**Recommended minimum before calling Release A “1.0 released”:**
G1 signed independent review, G3 protection/rules applied with required checks
passing on exact commit, G4 MAT/Ollama + full/slow proof, G5 decisions recorded,
G6 merge approved, G7 operational acceptance signed, reproducible artifact/tag.

## 2. Recommended Release B plan (Aetherius ONE first working copy)

Execute in this order; do not treat registry entries as implemented capabilities.

| Milestone | Recommended scope and exit criterion | Dependencies / status |
|---|---|---|
| M0 Foundation audit | Read-only inventory of Pi-Agent repo(s): reconcile README, master specification and progress tracker against actual code/tests; publish capability matrix (`implemented+tested`, `partial`, `spec-only`, `unsupported`); flag contradictory claims | Read-only repo listing confirms `Pi-Agent` exists; `Aetherius_One` is currently empty; audit NOT RUN |
| M1 Harness + Agent-Bridge integration | Implement and execute `docs/reviews/RELEASE_B_V1_ACCEPTANCE.md`: iPad task → plan → approval → connected execution → verification → interruption/recovery → commit → truthful report; use remote/connected executor because iPadOS cannot spawn ordinary processes | Release A candidate and review first; live provider/mobile execution authorization needed; NOT RUN |
| M2 iPad UI | Minimum v1 UI: chat, plan/status, approvals (ASK/approve/deny with risk details), project/workspace picker, file/diff view, evidence/timeline, recovery status; light/dark; real device test with redacted evidence | M1; no claim of unrestricted external-app control |
| M3 Capability Engine | Prioritized proven adapters only: file/code/test execution via connected executor, git/GitHub, browser automation, then REA/Craft Anything/Second Brain/Genesis contracts. Each adapter: permission boundary, approval policy, evidence, failure/recovery tests | M1/M2; prove each integration individually; expand breadth only after first v1 workflow passes |
| M4 JARVIS / autonomous organization | Start with text commands and monitoring; add voice/screen/camera only after privacy/security review; communications and business workflows with explicit permissions, budgets, audit and kill switch; financial integrations last, separate approval | M3; separate security/privacy review; no autonomous financial action in v1 |
| M5 Advanced research/expansion | Separate feasibility gates for advanced Genesis, simulations, scientific/engineering discovery, multimodal generation, experimental ternary/quantum work; no integration into release v1 by default | Independent research track; separate validation and resource decisions |

## 3. Recommended sequencing and stop points

1. **Release A review + governance:** human review PR #3; record G1/G5
   decisions; approve ruleset and checks; apply governance only on explicit
   authorization.
2. **Release A release proof:** add authorized release-proof workflow; provision
   MAT/Ollama; run full/slow; retain evidence; perform G7 acceptance; merge and
   release only with G6 authorization.
3. **Release B M0 audit:** read-only capability reconciliation in Pi-Agent and
   related repos; publish matrix and delete/flag inaccurate claims.
4. **Release B M1/M2:** build the smallest integrated iPad workflow passing the
   acceptance scenario; defer M3 breadth until M1/M2 pass.
5. **M3 breadth, then M4, then M5:** each with its own entry/exit criteria,
   permissions, evidence and authorized provisioning; no automatic new broad
   phase without evidence.

## 4. Decisions that cannot be delegated to the assistant

- Independent security/code review sign-off (G1).
- Repository settings/protection authorization (G3) and merge/release
  authorization (G6).
- Provisioning external services/models, live-provider calls, training,
  deployment and mobile execution.
- Financial, privacy-sensitive or physical-device capabilities in M4/M5.
- Product acceptance of documented limitations in G5.

All other engineering work can proceed in narrow branches with preserved
failure evidence and explicit verification.
