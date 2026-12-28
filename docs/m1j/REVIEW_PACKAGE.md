# Agent-Bridge — Cumulative independent-review package (M1C–M1J)

**Status: PREPARED FOR INDEPENDENT HUMAN REVIEW — NOT INDEPENDENTLY APPROVED.**
Assembled by the assistant from verified GitHub state, CI logs and
repository evidence. This is review input, not an approval, merge
authorization, release recommendation, or permission to run training,
live providers or mobile execution. All assistant findings are
**SELF-REVIEW ONLY**. No merge/deploy/release occurred; no new PR was
created; PR #1 and PR #2 remain open drafts.

## 1. Protected refs and phase chain (all stacked on `main`)

`main` is unchanged at `fda42f3f52115df1c8080ecaa84c005ee904af14`.
Read-only checks on 2026-12-20: classic branch protection for `main`
returns 404 "Branch not protected"; repository rules for `main` return
`[]` (no required checks currently enforced). This package changes none of
that.

| Phase | Branch | Head | Draft PR |
|---|---|---|---|
| M1C | `fix/m1c-bridge-policy-and-evidence` | `3277c036b5c17ea6b58ab09bd0267bc08dbe98e8` | #1 (draft) |
| M1D | `investigation/m1d-verification-gates` | `10d100a3bc5ebd421e7946a4e21ac176c3170edc` | #2 (draft) |
| M1E | `fix/m1e-grant-mutation-verification` | `807ab222b0308010c93cfcead2b534c3129c7836` | none |
| M1F | `verification/m1f-intake-mutation-proof` | `cb4785693aefd5d94cf0a871722c36b062f0d9e1` | none |
| M1G | `fix/m1g-realtime-and-recovery-reliability` | `8a01c502b02bc22f57a9fb24b5c2a953d3b092d4` | none |
| M1H | `investigation/m1h-cross-platform-assurance` | `60b0cf4e7c4a311311f97c5751c5fa7c4a0c3b7b` | none |
| M1I | `fix/m1i-cross-platform-portability` | `e74d11ece87b44843acd7927729bcb0e7b07c00c` | none |
| M1J | `fix/m1j-terminal-http-reliability` | `e9ce67f54045d9ce767ede29750e1756ab810cd2` + docs commit | none |

M1J commits: `4e810e59` (test helper + 6 terminal tests + harness/workflow),
`e9ce67f5` (test-only supervised double-crash race hardening + repro
capture + supervised ×5 job), docs commit. M1J changed **no production
source**, no existing workflow, and no dependency lock.

## 2. Production source changes across M1C–M1J (all 11 files)

M1C–M1G (from `docs/m1h/REVIEW_HANDOFF.md` §2; exact diff:
`git diff main...8a01c502b02bc22f57a9fb24b5c2a953d3b092d4 -- <path>`):

| File | Phase | Change summary |
|---|---|---|
| `actions.py` | M1C | canonical action validation / payload slot conflict (D5) |
| `aether_policy_bridge.py` | M1C | policy-bridge alignment |
| `bridge.py` | M1C | approval/grant lifecycle, execution-evidence honesty, recovery rejection of uncheckable records, fenced untrusted text, idempotency merge/lock, request cancel |
| `executor.py` | M1C | authority/approval enforcement, effect verification, byte-exact write verification, protected-prefix checks, single-use grants |
| `runtime.py` | M1C | runtime wiring |
| `voice/realtime.py` | M1G | full float-ms latency precision; explicit `None` checks; budget check unchanged |

M1I added 5 production files (all byte-documented in `docs/m1i/REPORT.md`
§2/§9 and `docs/m1i/evidence/VERIFICATION.json`):

| File | Change summary |
|---|---|
| `device/hardware_profiler.py` | optional `psutil` / `cpu_freq` guards; honest `frequency_mhz = 0` when unavailable |
| `proc.py` | POSIX `_CHILDREN` Popen registry, `waitid(WNOWAIT)` exited/exited-unreaped distinction, bounded `_REAPED` tombstones, handle-based terminate/reap; untracked PIDs kept PID-only SIGTERM; Windows unchanged |
| `progress.py` | platform-independent basename/drive/UNC stripping for error location; bounds/redaction unchanged |
| `sysinfo.py` | POSIX inventory dedupes `"/"` root anchor rather than empty drives; no fabricated devices/home disclosure |
| `net.py` | raw-float `duration_s` for success and HTTPError; timeout/header/security checks unchanged |

M1H, M1J: no production source change. M1D/M1F: no production source
change. M1E: mutation-anchor repair in `tests/test_approved_grant_mutations.py`.

Cumulative diff command:
`git diff --stat main...fix/m1j-terminal-http-reliability`.

## 3. Trust boundaries and semantics (as verified)

- Authority never comes from payload: owner_mode/principal/approval/profile
  are validated against runtime configuration; owner activation requires
  profile selection plus explicit `owner_authorized`.
- Workspace containment: canonical root resolution; payload paths cannot
  override the validated resource; escapes/globs/absolute refs refused 400;
  `.bridge` internal paths protected.
- Action identity/idempotency: opaque ids; collision 409; task/session
  scoping; idempotency requires fingerprint + world effect verification;
  forged/uncheckable records rejected at recovery; no invented success
  after restart.
- Approvals/grants: single-use approval ids; atomic consumption; standing
  grant revocation across normal/denied/cancelled/exception paths;
  ASK fail-closed non-interactively; 8/8 approved-grant mutations verified
  in M1E with repaired anchor.
- Truthful outcomes: `SUCCEEDED / DENIED / FAILED / CANCELLED /
  WAITING_APPROVAL`; blocked-vs-success distinguished; verification
  recomputed from the world; byte-exact write verification.
- Privacy/journal: sensitive payload values redacted to SHA-256 digests at
  persistence boundaries; live approval events intentionally carry content
  to the human decider; tested with canaries across results/events/exports/
  manifests/scorecards/timelines/status/disk.
- Transport/service: `/v1` loopback unless explicitly approved; node HTTPS
  verifies certificates (dev-CA fixture only in tests; strict verification
  and negative tests retained in M1I); no mTLS requirement by default.
- Platform-bounded capabilities: Windows UAC admin gate, WinRT OCR, WSL
  probing, SAPI/Edge CDP are Windows-only; non-Windows contract tests assert
  honest `ADMIN_UNKNOWN` / `NOT_INSTALLED` / no `wsl` invocation.
- Terminal HTTP: M1J changed only the test helper (no body on ordinary GET)
  and added framing/shutdown tests; production HTTP handling and terminal
  command restrictions are unchanged.

## 4. Verification evidence by phase (preserved)

| Evidence | Result | Source |
|---|---|---|
| 48/48 IDE integration (Linux/Windows/macOS) | preserved; not rerun in M1I/M1J (no touches) | `docs/m1c/`, `docs/m1d/` |
| 40 M1C policy/evidence regressions | 40/40 on 3 OS; in 65 baseline | M1C/M1D evidence |
| 25 approval tests | pass; in 65 baseline | M1F–M1J |
| 65-test security baseline | 65 PASS on 3 OS in M1J final run (`156203785593/310/587`) | M1J report |
| 8/8 approved-grant mutations | M1E verified (anchor repaired); M1J executable source-equivalence unchanged since `807ab222` (job `156203785627`) | `docs/m1e/`, M1J |
| 108-test intake baseline | 108 PASS on 3 OS in M1J final run (`156203785812/878/875`) | M1J report |
| 23 intake mutations | 23/23 on M1J final run (`156203785553`); first M1J run `156196541067` strict 22/23 (concurrency mutation missed), preserved | M1J §6 |
| Realtime precision ×10 | 21 tests ×10 clean on 3 OS in M1I final run `50602328119`; not rerun in M1J (no touches) | `docs/m1g/`, `docs/m1i/` |
| Recovery lifecycle ×5 | 11 tests ×5 clean on 3 OS in M1I final run `50602328119`; not rerun in M1J | `docs/m1g/`, `docs/m1i/` |
| M1I portability tests | 23 collected; ubuntu 23 PASS, macos 23 PASS, windows 19 PASS + 4 SKIP (`ProcPosixLifecycleTests`) on 3 OS in M1J final run | M1J §5 |
| Fast suite (not slow, 55 deselected) | M1J final: ubuntu 2283P/0F/112S, windows 2278P/0F/117S, macos 2283P/0F/112S | M1J §5 |
| Terminal API ×30 | 30/30 runs ×3 OS, 300 PASS each, no failures | M1J §5 |
| Supervised worker suite ×5 | 5/5 runs ×3 OS, 70 PASS + 20 SKIP each | M1J §5 |
| Existing Windows `ci` fast gate | success on M1J final head `50622725781` and first head `50620408058` | M1J §5/§6 |

Preserved failures (not deleted/re-run-to-green): M1E/M1F/M1G/M1H historical
failures; M1I Batch A run `50600893638` and reference `ci` failure
`50600893550` (`test_terminal_api::TerminalRouteTests::test_create_list_get`
`ConnectionAbortedError [WinError 10053]`); M1J first run `50620408185`
(macOS supervised double-crash `DONE != STALLED`; strict mutation 22/23).
Final M1J run: workflow `50622725837` 23/23 jobs success; `ci`
`50622725781` success.

Skip accounting (never counted as passes): Linux/macOS 112 (55 deselect in
addition); Windows 117; new platform contracts declared in M1I (Linux/macOS
+5, Windows +8). Skip identities/reasons emitted by `ci/m1j_proof.py` and
retained in artifacts.

## 5. M1J terminal HTTP finding — review caveat

The reference Windows failure is real and preserved. The old test helper
sent a GET body (`b"{}"` + Content-Length: 2); the production client sends
a body only for POST; the service is HTTP/1.0 `Connection: close` and
`do_GET` never reads a body. M1J fixes only the helper and adds 6 regression
tests plus clean-shutdown raw-socket tests. Controlled read-only probes on
all 3 OS (60 old-style GET-with-body attempts per OS; raw GET-with-body)
did **not** reproduce WinError 10053; the causal mechanism remains the most
plausible inference, not a demonstrated reproduction. No production HTTP
change was made because no product defect was demonstrated. Independent
review should judge whether that evidence is sufficient.

## 6. Cumulative risk register (for reviewer)

1. **POSIX owner-mode privilege contract — OPEN**: no `ADMIN_REQUIRED`
   guard on POSIX; `owner.resolve_owner_path` `cand.drive` check inert on
   POSIX; relies on OS DAC. Decide whether a POSIX guard/warning is required.
2. **Process ownership**: tracked POSIX children now terminated/reaped via
   verified Popen handle; untracked PIDs keep PID-only SIGTERM (not
   identity-verified beyond PID); `_REAPED` bounded 1024.
3. **Progress signature format**: POSIX normalization of Windows-style
   paths to `@ filename` changes historical grouping (reduces disclosure).
4. **Duration precision**: raw-float conventions in `net.http_get` and
   `voice/realtime.py`; examined consumers display/report only.
5. **TLS fixture-only**: strict product verification unchanged; dev fixture
   now RFC 5280-conformant (SKI/AKI, CA:TRUE, EKU, SAN).
6. **M1J causality caveat** (§5) and **probabilistic mutation**: checkpoint
   manifest overwrite mutation missed once (22/23) and caught on rerun
   (23/23); strict counting unchanged. Consider dedicated review of that
   concurrency test/mutation.
7. **CI enforcement gap**: `main` has no branch protection/rules; `ci.yml`
   gates Windows only; M1I/M1J cross-OS workflows are verification, not
   required checks. Proposal in `docs/m1j/CI_GATE_PROPOSAL.md` only.
8. **Not provisioned**: full/slow release proof NOT RUN; MAT checkout and
   real Ollama inventory absent (persistent skips); mutation proof runs on
   ubuntu-3.13 only; IDE 48/48 and 8/8 grant-mutation retained by
   source-equivalence; realtime/recovery retained from M1I rather than rerun
   on M1J.
9. **Historical failure preservation**: all failed runs above remain in
   GitHub and docs; no failed repetition was hidden.

## 7. Questions requiring independent human judgment

(a) Accept the POSIX owner-mode contract (OS DAC, no ADMIN_REQUIRED) or
authorize separate reviewed work? (b) Accept handle-based termination for
tracked children and unchanged PID-only termination for untracked PIDs?
(c) Accept the POSIX error-signature format change? (d) Accept raw-float
duration precision as the product convention? (e) Accept M1J's
helper-only fix and inference for the Windows WinError 10053 without
controlled reproduction, or request more investigation (e.g. stress harness
on Windows)? (f) Accept the probabilistic concurrency mutation result
(22/23 first run, 23/23 rerun) or require strengthening that mutation/
concurrency test in separate reviewed work? (g) Approve promoting the
three-OS required CI gates in `docs/m1j/CI_GATE_PROPOSAL.md` (currently
read-only proposal)? (h) Should full/slow proof and MAT/Ollama provisioning
be scheduled before any release decision? (i) Release and integration
authorization remains withheld.

## 8. Reviewer checklist and reproducible commands

Checklist:
- [ ] Diff every production file from `main` to M1J final docs commit.
- [ ] Confirm M1J changed no production file, no existing workflow, no lock.
- [ ] Confirm protected refs and draft PRs unchanged.
- [ ] Review `docs/m1j/REPORT.md` §2/§2.1/§6 for the reproduction caveat and
      preserved first-run failures.
- [ ] Review `tests/test_terminal_api.py` helper + 6 new tests and
      `tests/test_supervised_workers.py` double-crash test.
- [ ] Review M1I erratum (23 not 21) and M1I evidence.
- [ ] Review risk register/open decisions above.
- [ ] Decide CI gate proposal; make branch-protection changes only if
      authorized.

Commands (from a checkout; on a machine with Python + subprocess):
```
git fetch origin
git diff --stat main...origin/fix/m1j-terminal-http-reliability
git diff main...origin/fix/m1j-terminal-http-reliability -- \
  actions.py aether_policy_bridge.py bridge.py executor.py runtime.py \
  voice/realtime.py device/hardware_profiler.py proc.py progress.py \
  sysinfo.py net.py tests/test_terminal_api.py \
  tests/test_supervised_workers.py
python -m pip install -r requirements-lock.txt
python -m pytest tests -m "not slow" -q --no-header -p no:cacheprovider
python -m pytest tests/test_terminal_api.py -q --no-header -p no:cacheprovider
python -m pytest tests/test_supervised_workers.py -q --no-header -p no:cacheprovider
python -m pytest tests/test_m1i_portability.py --collect-only -q
python ci/m1j_repro.py
python ci/m1j_proof.py --label review-terminal --bound-s 180 --repeat 5 tests/test_terminal_api.py
python ci/m1f_proof.py --label review-mutations --bound-s 3300 --expect-mutations 23 tests/test_actions_intake_mutations.py
```
Evidence artifacts from M1J runs `50622725837` and `50620408185` are kept
21 days (~2027-01-10) under `.ci/m1j/`; M1I artifacts remain under
`.ci/m1i/`. Full records: `docs/m1j/evidence/VERIFICATION.json`,
`docs/m1i/evidence/VERIFICATION.json`, `docs/m1h/REVIEW_HANDOFF.md` §1–§11.
