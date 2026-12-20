# Release B M0 — Pi-Agent capability audit (read-only baseline)

**Status: read-only audit performed by the assistant on 2026-12-20; no changes
were made to the Pi-Agent repository. Findings require owner/maintainer
confirmation before editing its README/spec/tracker.** Independent human review
is NOT DONE.

> **Scope correction (Kai review, 2026-12-20):** this audit inspected Pi-Agent's
> default `main` branch only. It must not be used to conclude that newer
> `foundation-hardening` interface/identity work is absent. See
> `RELEASE_B_M0_AUDIT_ADDENDUM_FOUNDATION_HARDENING.md` for the newer-branch
> audit and corrected status.

## 1. Scope and method

- Repository inspected read-only: `jayprophit/Pi-Agent`, default branch `main`
  (tarball fetched 2026-12-20).
- Inspected README, `docs/MASTER_SPEC.md`, `docs/TODO.md`, `docs/HARNESS.md`,
  `docs/COVERAGE_AUDIT.md`, `SECURITY.md`, harness modules, extensions and web
  surface.
- Executed the repository's pure-Python harness test suite locally in this
  Pi/iPadOS runtime (no subprocesses required by these tests):

  `python3 -m unittest discover -s harness/tests -p 'test_*.py' -q`

  Result: **Ran 98 tests in 1.706s — OK** (only ResourceWarnings from unclosed
  temp files in tests). This is local execution evidence, not independent
  review.

## 2. Actual repository contents found

- `harness/`: 21 Python modules — store, policy, tasks, providers, cli, vault,
  decision (JEV/Laya), kbindex, pagination, skills, dashboard, jarvis, rea,
  craft, approvals, live, llm, research, search, web, `__init__`.
- `harness/tests/`: 14 test modules covering the above; full local run 98/98
  OK.
- `extensions/`: 6 TypeScript extensions — subagents, harness_bridge, mission,
  receipts, repo_sync, research_tool.
- `web/app.py`: read-only Mission Control router (dashboard snapshot).
- `registry/`: infrastructure/capabilities/patents/resources registries.
- `second-brain/`, `agents/`, `departments/`, `research/`, `docs/`.
- A separate `jayprophit/Aetherius_One` repository exists but is currently empty
  (size 0); do not treat it as an implementation.

## 3. Conflicts / outdated claims found (must be reconciled)

1. `README.md` "Status" says: "documentation, specifications and one working
   capability (the sub-agent extension). No harness, UI, God's Eye, JARVIS, UCE,
   blockchain, quantum or time-crystal code exists yet." This contradicts actual
   `harness/` code, tests (98 OK), extensions, web router and the detailed test
   records later in `docs/HARNESS.md`.
2. `docs/MASTER_SPEC.md` §15 line ~258 says "No harness code beyond
   `extensions/subagents.ts`" and §23 says "Verified capabilities: 0 harness
   capabilities yet". These were true at an earlier point and are now stale.
3. `docs/TODO.md` says harness v0.1 has "30 tests" and "22 unittest tests" in
   README/harness header while actual current suite is **98 tests** (HARNESS.md
   already records 98/98 at the web-surface section). Test counts are
   inconsistent across README/TODO/MASTER_SPEC/HARNESS.
4. `docs/HARNESS.md` opening status/first "Honest limitations" section is
   historical (v0.1: "not an agent runtime yet", "No UI", "No encrypted backup",
   "No model call") and later sections record those later additions; the
   document needs a clear chronological/historical banner so readers do not
   treat the early limitations as current.

## 4. Capability assessment (evidence-based, not independent review)

| Area | Evidence in repo | Working status label (proposed) |
|---|---|---|
| Durable state/policy/tasks/evidence/verification | `harness/store.py`, `policy.py`, `tasks.py`, tests | L3 tested locally (98-suite); identity is caller-asserted in-process (signed receipts extension partially covers) |
| Provider routing / harness-native HTTP | `providers.py`, `llm.py`, extension bridge; historical live evidence in HARNESS.md | L3 tested locally; historical live claim retained but NOT rerun/independently verified |
| Vault / backup / restore | `vault.py`, tests | L3 tested locally |
| Decision engines JEV/Laya | `decision.py`, tests | L3 tested locally |
| Second-brain index / pagination / skills | `kbindex.py`, `pagination.py`, `skills.py` | L3 tested locally; no full ingestion/index benchmark |
| Dashboard / Mission Control / JARVIS text / REA / Craft / approvals | modules + tests + web router | L3 prototype tested locally; UI is read-only MVP, not full M2 iPad interface |
| Research/search/web access/SSRF guards | `research.py`, `search.py`, `web.py`; historical live notes | L3 tested locally; live Brave not verified/owner action pending |
| Extensions/subagents/receipts/repo_sync | `extensions/*.ts`; receipts claims from historical logs | L2/L3 depending on owner-device live test; runtime test not re-executed here |
| Agent-Bridge integration | No direct code reference found in Pi-Agent harness/extensions/docs except architecture mention (grep found only MASTER_SPEC Universal Skill Format compatibility mention) | **NOT INTEGRATED** — M1 scope |
| Full iPad UI / chat / approvals UX | only read-only Mission Control web surface; no integrated chat/approval UI | **NOT BUILT** — M2 scope |
| Voice/camera/JARVIS advanced, UCE breadth, REA/Craft production, God's Eye watchers | modules/specs/prototypes only; no continuous host/background proof | **PARTIAL / NOT OPERATIONAL** — M3/M4 |
| Blockchain/quantum/ternary/time-crystal/physical lab | specification/research leads only | **SPEC-ONLY / RESEARCH** — M5 |
| Android | deferred by owner | DEFERRED |

## 5. Recommended M0 corrections (owner/maintainer action; not applied)

1. Replace README "Status" paragraph with accurate L0–L7 status snapshot
   referencing `docs/HARNESS.md` and 98-test local evidence.
2. Update `docs/MASTER_SPEC.md` §15/§23 stale "no harness code / 0 verified"
   statements with dated reconciliation; preserve historical statements as
   historical.
3. Make one canonical test count/command in README/TODO/HARNESS, or mark all
   earlier counts explicitly historical.
4. Add an explicit "Agent-Bridge integration: not implemented" line to
   README/roadmap so Release B M1 is unambiguous.
5. Keep `Aetherius_One` empty/placeholder until its role is decided by owner.

## 6. Audit conclusion

Pi-Agent has substantially more working prototype code and tests than its README
status claims, but it is **not** integrated with Agent-Bridge, has no complete
M2 iPad UI, and its live-provider/device claims remain historical rather than
independently verified. Release B M1/M2 should proceed from this actual baseline,
not from the outdated "one working capability" statement.
