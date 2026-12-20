# Release A — full/slow suite release-proof evidence

**Status: full suite completed green on hosted Windows; self-tested only.
Independent human review NOT DONE. External MAT/Ollama/tooling prerequisites
remain unprovisioned and are declared skips.** No production or test source
changed by this evidence commit.

## Run identity

- Workflow: `Release proof (full suite including slow proof)`
- Workflow file: `.github/workflows/release-proof.yml` (separate from unchanged
  `ci.yml`; trigger `workflow_dispatch` and push path on release branch)
- Run: **`50639154267`** — https://github.com/jayprophit/Agent-Bridge/actions/runs/50639154267
- Job: `156255172325` — full suite including slow proof — windows-latest
- Head verified: `f8ca5badc6ecc0ef17c58b8843e52d08f473daf6`
- Runner: Windows Server 2025 / Python 3.13.17; lockfile install
- Command: `python ci/m1j_proof.py --label release-full-suite --bound-s 6900 tests`
- `git diff --exit-code`: success; sources unchanged
- Artifact: `release-full-suite-50639154267` retained 30 days

## Result

- **Exit code 0; 2451 cases; 2296 PASS, 0 FAIL, 0 ERROR, 155 SKIP**
- `1 passed` outer runner; raw tail: `2296 passed, 155 skipped, 47 warnings,
  67 subtests passed in 1682.92s (0:28:02)`
- Includes the complete 23-mutation slow proof (67 subtests passed).
- First run attempt (only run); no retry-to-green; no failure hidden.

## Declared skips (155; never counted as passes)

Notable categories from per-skip evidence:
- **MAT**: `MAT checkout absent` (reconciliation/e2e/policy-deny gate)
- **Ollama/local model runtime**: `Ollama runtime not reachable`, live Ollama
  opt-in (`AETHERIUS_LIVE_OLLAMA=1`), missing local model `qwen3:1.7b` /
  `granite3.3:2b`
- CAD/3D/engineering tools: Blender, CuraEngine, FreeCAD, OpenModelica not
  installed
- Optional/owner environments: KeePass/pykeepass, Genesis checkout/host,
  IDE production bundle, ubridge binary, opencode tool, Brave/gh auth
- Windows-specific: 4 POSIX lifecycle tests; UAC denial path skipped when
  runner is elevated
- Platform/owner-local data: owner audit/progress/backlog paths absent;
  workspace short-name tests inapplicable on Windows

## Honest release interpretation

The software suite **including the slow 23-mutation proof is green** on this
environment (0 failures/errors). This does **not** satisfy the release
prerequisites for MAT/Ollama/real-provider acceptance or independent review.
Gate G4 external provisioning remains NOT DONE; G1 independent review remains
NOT DONE; G5/G6/G7 still require recorded human/owner decisions and operational
acceptance. No merge, release, tag or deployment was performed by this evidence
commit.
