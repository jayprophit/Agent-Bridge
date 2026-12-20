# Release B M0 addendum — Pi-Agent foundation-hardening audit

**Status: read-only correction audit; no Pi-Agent repository changes. Assistant
self-tested only; independent human review NOT DONE.** This addendum corrects
the earlier M0 audit, which inspected only default `main` and therefore
understated Pi-Agent foundation work.

## 1. Branch and revision checked

- Earlier M0 audit inspected Pi-Agent default `main` at `3ecaef2f…` (size/
  content older baseline).
- Kai identified newer branch `foundation-hardening` and commit
  `5d61b735e35f94fa13bb9d9764e197b0ce667dba` (Round 14: Secure Enclave
  challenge-response identity and signed owner receipts).
- Read-only audit tarball fetched from branch head
  `4276ab6e9ab2ec36019471bb4e24678d6b0a1031` (Round 16: atomic identity
  challenge/recovery locking and owner-role enforcement). The cited
  `5d61b735` is an ancestor in this branch; later commits include Rounds 15–16.
- GitHub branch listing shows `foundation-hardening` and `main` are both
  currently **unprotected**; main remains `3ecaef2f…`.
- `docs/ROUND14_REPORT.md`, `ROUND15_REPORT.md`, `FOUNDATION_HARDENING_REPORT.md`,
  `PROVIDER_RUNTIME_DECISION.md`, `MILESTONE_STATUS.md` and the branch's
  `docs/TODO.md` were inspected.

## 2. Local test evidence at branch head `4276ab6e`

Command run in this Pi/iPadOS runtime:

`python3 -m unittest discover -s harness/tests -p 'test_*.py' -q`

Result: **Ran 221 tests in 6.443s — OK** (ResourceWarnings only). This is local
self-test evidence, not independent review and not a live-provider test.

## 3. Confirmed newer work (correction to earlier audit)

| Capability | Evidence on foundation-hardening | Honest status |
|---|---|---|
| Secure Enclave-compatible challenge-response owner identity | `harness/identity.py`, `docs/ROUND14_REPORT.md`, `harness/tests/test_round14.py`; real public device signature vector accepted; replay/expiry/wrong-binding/tampered/revoked refused | Implemented + self-tested; app signing UI not built |
| One-use signed owner receipts for budget limits / emergency-stop recovery | `owner_receipt` in `harness/iface.py` / `budgets.py`, bound to action digest, consumed once; Rounds 14–16 | Implemented + self-tested; legacy `owner_key` path still exists when configured |
| Owner key-loss recovery codes | `ROUND15_REPORT.md`: salted hashed one-time codes, rotation revokes old challenges, replay/wrong code refused; Round 16 locking/role enforcement | Implemented + self-tested; codes must be pre-issued offline; rotation does not re-encrypt existing data |
| Reviewer independence/enrollment | Enrolled reviewer keys supported by identity store; reviewer/owner roles enforced in tests | **PARTIAL**: authenticated review UI and reviewer key recovery still missing; reviewer identity for task verification remains partly caller/label-level |
| Provider/runtime boundary | `docs/PROVIDER_RUNTIME_DECISION.md`: interim **single-runtime** restriction; Python harness `provider_gate` + budgets authorized path; TypeScript model transport and `harness_llm` bridge disabled for real requests; TS→Python reservation not implemented | Policy documented; mocked/self-tested; live provider path refused; cross-runtime reservation still NOT integrated |
| Isolated execution worker | PCE explicitly trusted-synthetic only; non-synthetic refuses with "isolated worker required"; environment strategy recommends GitHub Actions first, then local container/VM, Android/Termux later | **NOT IMPLEMENTED** |
| Agent-Bridge integration | No Agent-Bridge runtime connection found in Pi-Agent harness/extensions/docs beyond architectural compatibility references | **NOT INTEGRATED** |
| iPad `/aetherius` interface | Project select + task management presentation over Python interface; docs/IFACE includes identity/receipt ops | Early prototype; no full chat/approval/signing UI and no M1 end-to-end acceptance |

## 4. GitHub validation workflow

Kai reports a successful GitHub validation workflow on `5d61b735`; the earlier
M0 report did not confirm it. This addendum records that report as reviewer
evidence and does not downgrade it. Our local branch-head run also passed 221
tests. Neither substitutes for independent security review.

## 5. Provider boundary recommendation

Follow the documented interim **single-runtime** policy for now:
- Keep Python harness `provider_gate` + budget ledger as the only authorized
  Aetherius-managed model-request path.
- Keep TypeScript model transport and `harness_llm` real calls disabled.
- Do not enable live providers until a tested one-use TS→Python reservation
  channel exists (or TypeScript model calls are formally removed), plus
  authenticated owner/reviewer controls and independent review.
- Decide explicitly: build/test reservation channel on a Node-capable remote
  worker, **or** delete TS model calls and expose only the Python budgeted path.
  Current recommendation: **delete/disable TS model calls for Release B v1**
  and use the Python single-runtime path; this reduces bypass surface and lets
  the first acceptance run focus on integration and isolation.

## 6. Corrected critical path to first working Release B copy

1. **Release A:** independent review of PR #3, owner policy decisions,
   governance/rules, MAT/Ollama/full-release prerequisites disposition and
   operational acceptance. Do not waive review/merge/release yet.
2. **Pi-Agent identity/approval UX:** build app-side challenge signing and
   signed owner/reviewer approval flow, enforce reviewer identity for
   verification/approval, and test key-loss recovery UX. Keep self-tests and
   independent review visibly separate.
3. **Provider boundary:** keep single-runtime Python path; either formally
   remove TS model calls or implement tested reservation channel. Keep budgets
   and cost controls enforced before execution.
4. **Isolated worker:** implement worker contract for GitHub Actions/remote
   Linux first (no code execution in iPad process); artifact digests and
   independent review; connect to Agent-Bridge execution.
5. **End-to-end integration:** connect Pi-Agent + Agent-Bridge + IDE +
   iPad UI and execute `RELEASE_B_V1_ACCEPTANCE.md` on one real project task,
   including interruption/recovery and verified git commit. Only then claim
   integrated working release.

## 7. Audit correction conclusion

The foundation-hardening branch has real identity, signed-receipt, recovery,
budget-gate, validation and 221 self-tested checks beyond the older main
baseline audited earlier. It is still not integrated with Agent-Bridge, lacks
signed UI/reviewer enforcement and isolated execution, and does not run live
providers under the interim refusal policy. Release B proceeds from this newer
branch, not the outdated main-only M0 audit.
