# Release A — Agent-Bridge 1.0 candidate decision packet

**Decision status: OPEN — awaiting independent human review, governance
authorization, release-prerequisite provisioning and explicit integration
authorization.** Prepared by the assistant as senior-developer input. This is
not an independent review, approval, merge authorization or release record.

## 1. Candidate identity and verified evidence

| Item | Value |
|---|---|
| Repository | `jayprophit/Agent-Bridge` |
| Base `main` | `fda42f3f52115df1c8080ecaa84c005ee904af14` (tree `85f23c38ab794df630de281e3e308f630b06ed87`) |
| Frozen M1K code head | `6131f0ee83e0cdc5fb0cae676d5b4647344d5cb1` (tree `77603048639c365015f0082540feb1804e97ba3e`) |
| Frozen M1K docs head | `0ddd0665769001dca6764e63bf37a75a59a7e7e3` (tree `b1056bfac8c0a313d154cd2b17b9a4ab76a2dc3a`) |
| M1K branch | `verification/m1k-deterministic-checkpoint-proof` |
| M1C–M1K review freeze | `docs/m1k/REVIEW_FREEZE.md` |
| Complete source/test patch vs main | `docs/m1k/cumulative-source.patch` (25 files, sha256 `5d5917a53afffc5220503199bfc0cabf46f46f6e6de2f2aec60ecf00a72a4b0d`) |
| Historical detailed review narrative | `docs/m1j/REVIEW_PACKAGE.md` |

Final M1K evidence:
- M1K code-head run `50631257478`: **14/14 jobs success** — deterministic
  baseline ×20 (200 PASS), mutation #23 ×10 (10/10 strict), complete
  23-mutation proof (23/23), 109-test intake/recovery baseline, 65-test
  security baseline.
- M1K docs-head run `50633027913` (head `0ddd0665`): **14/14 jobs success**;
  unchanged `ci` run `50633027906` success (full/slow skipped).
- M1J three-OS evidence retained for unchanged production: run `50622725837`
  (23/23 jobs success); fast suite Ubuntu 2283 PASS, Windows 2278 PASS, macOS
  2283 PASS; terminal API ×30 clean; supervised ×5 clean.
- No production source changed in M1K; all 11 cumulative production files are
  enumerated in `REVIEW_FREEZE.md` and the frozen patch.

## 2. Senior-developer disposition recommendation

**Recommendation: PROCEED TO INDEPENDENT REVIEW. HOLD MERGE AND RELEASE.**

The engineering candidate is suitable for formal review now. Self-review found
no unmitigated production defect requiring another broad development phase, and
the known intermittent checkpoint mutation detection is fixed and repeated on
Ubuntu. The following gates are not satisfied and cannot be satisfied by the
assistant alone:

1. Independent human security/code review (NOT DONE).
2. Governance approval and application of required checks/protection (NOT DONE;
   currently no protection or rules on `main`).
3. Release prerequisite provisioning (MAT checkout, real Ollama inventory) and
   full/slow release proof (NOT RUN).
4. Explicit integration/release authorization (NOT GIVEN).

No merge, deployment, release, PR, training, live-provider call or mobile
execution is authorized by this packet.

## 3. Gate-by-gate decision table

| Gate | Current evidence | Status | Required human decision |
|---|---|---|---|
| G1 Independent security/code review | Frozen M1C–M1K package + patch; self-review only | **NOT DONE** | Assign independent reviewer; record approve / approve-with-conditions / reject and conditions |
| G2 Remaining verification gaps | New checkpoint test + mutation proof Ubuntu-only; terminal WinError 10053 causality not reproduced; full/slow NOT RUN | **PARTIAL** | Accept Ubuntu-only evidence or request targeted Windows/macOS run; accept helper-only terminal correction or request further stress investigation; require full/slow before release |
| G3 CI governance | `main` protection 404; rules `[]`; no required checks; `ci.yml` Windows-only; proposal read-only in `docs/m1j/CI_GATE_PROPOSAL.md` | **NOT APPLIED** | Approve/decline ruleset, required check names, Tier A/B scope, approval policy, break-glass; authorize any settings change |
| G4 External release prerequisites | MAT absent; real Ollama inventory absent; persistent skips declared | **NOT PROVISIONED** | Decide/authorize provisioning and ownership; schedule full/slow proof |
| G5 Product/security policy decisions | POSIX owner-mode contract; untracked-PID termination; progress signature; raw-float durations; TLS fixture-only | **OPEN** | Accept each as documented v1 behavior or authorize separate reviewed changes |
| G6 Integration/release authorization | No merge/deploy/release | **WITHHELD** | After G1–G5, record merge authorization (normal reviewed PR), release approval and rollback owner |
| G7 First working release acceptance | No installed release acceptance run against real approved tasks | **NOT VERIFIED** | Execute and sign operational acceptance with restored/restart proof and reproducible artifact |

## 4. Recommended sequencing (no new broad phase)

1. **Start independent review now** using the frozen patch and
   `REVIEW_FREEZE.md`; record findings in a signed review decision.
2. **Close only evidence gaps required by the reviewer** — preferably a
   targeted Windows/macOS run of the new barrier test if G2 requires it; no new
   broad test-expansion phase.
3. **Approve and apply minimum repository protection** (only after explicit
   owner authorization), based on `docs/m1j/CI_GATE_PROPOSAL.md`; require the
   three-OS checks on the exact commit.
4. **Provision MAT and real Ollama inventory**, then run the applicable
   full/slow release proof and retain red/green evidence.
5. **Record product-policy decisions** in G5 and any conditions from review.
6. **Authorize integration via normal reviewed PR**, then perform Release A
   operational acceptance and produce a reproducible release artifact.
7. Only then start Release B execution against
   `docs/reviews/RELEASE_B_V1_ACCEPTANCE.md`; Release A is reusable foundation,
   not the complete Aetherius ONE product.

## 5. Conditions before integration

- [ ] Independent reviewer has signed a decision on the frozen candidate
      (`0ddd0665` or later docs-only; code `6131f0ee` unchanged).
- [ ] All reviewer blocking conditions resolved or explicitly accepted by owner.
- [ ] G2 evidence gaps decided/closed as required.
- [ ] G3 protection/rules approved and applied (or documented decision to defer
      with explicit risk acceptance).
- [ ] G4 prerequisites provisioned and required release proof completed.
- [ ] G5 product-policy decisions recorded.
- [ ] G6 merge/release authorization explicitly recorded.
- [ ] PR #1/#2 disposition decided; they remain drafts until then.

## 6. Decision record (to be completed by authorized humans)

- Independent reviewer: __________________  Date: __________
- Review decision: [ ] APPROVE  [ ] APPROVE WITH CONDITIONS  [ ] REJECT
- Conditions / required changes: ________________________________________
- Owner governance decision (protection/rules): __________________________
- Release prerequisites accepted/provisioned: ____________________________
- Merge authorization: [ ] GRANTED  [ ] DENIED  [ ] DEFERRED
- Release authorization: [ ] GRANTED  [ ] DENIED  [ ] DEFERRED
- Signature: __________________  Date: __________

Prepared as input only; no approval is implied by this document.
