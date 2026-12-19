# Aetherius M1C — Agent-Bridge policy/evidence correction report

## Disposition

M1C implementation is complete on isolated branch `fix/m1c-bridge-policy-and-evidence`. Verified implementation commit:

- commit: `48b67f60d6e6a6171275aeb2d99e9072c75e4bd8`
- tree: `2b7bb93d9922834cb979bd3858134e4e910334bf`
- pinned base/main: `fda42f3f52115df1c8080ecaa84c005ee904af14`

The primary unchanged IDE integration target is met on three complete native rows:

- Linux CPython 3.13.18: **48 PASS / 0 FAIL / 0 SKIP**
- Linux CPython 3.14.11: **48 PASS / 0 FAIL / 0 SKIP**
- Windows CPython 3.13.17: **48 PASS / 0 FAIL / 0 SKIP**

All **40** independent M1C security/effect regressions pass with no skips on Linux 3.13, Linux 3.14, Windows 3.13 and macOS 3.13. The unchanged repository fast gate passes **2246 PASS / 0 FAIL / 109 SKIP**.

The overall M1C workflow intentionally remains red: every selected-existing row retains two declared external-prerequisite skips, and the macOS original integration invocation timed out without complete counters. This is not represented as a full cross-platform green release proof. DRAFT PR only; no merge/deployment/release authorization is implied.

## Corrections

### R1 — exact resource identity

- Canonicalize the `workspace:` namespace consistently between grant issuance and executor query.
- Keep command identities opaque; filesystem path alias collapsing cannot authorize distinct argv text.
- Refuse ambiguous command dot/traversal identities and pattern grants.
- Preserve exact session/capability restrictions and principal context fail-closed behavior.
- Normalize physical backslash handling consistently with policy; reject foreign drive, drive-relative and UNC escape namespaces without weakening resolved-root, symlink or internal-directory confinement.
- Consume externally resolved approval IDs atomically under the session lock before waking the worker; IDs cannot be re-listed or re-resolved while the worker drains.
- Revoke all partial/full one-shot grants in `finally`, including denial, contract refusal, cancellation, early return and exception paths.

### R2 — execution/effect/outcome truth

- Preserve typed refusal facts including `POLICY_DENIED` and explicit `executed:false`.
- Distinguish dispatch requested, dispatch attempted, authorization, method entry, actual command launch, exit, performed operation, replay and verified effect.
- Replace inferred command execution with real `Popen` launch/exit evidence; failed launch is not execution, timeout is launched but incomplete, and nonzero test exit remains real execution/test evidence.
- Count commands only when actually launched; omit failed verification journal entries from effect summaries.
- Require positive operation evidence before mapping a completed loop to `SUCCEEDED`; preserve successful reads with `effect_achieved:false` and conservative unknown/failed outcomes.
- Treat replay as `executed:false`, `replayed:true`, with world-state verification rather than fresh execution.
- Write UTF-8 without host newline conversion, verify exact decoded text with `newline=""`, record UTF-8 byte count and preserve the original mocked-readback mismatch seam.
- Include policy, sandbox and execution-policy refusals in blocked metrics.

## Native evidence

Final M1C run: https://github.com/jayprophit/Agent-Bridge/actions/runs/50463516973

### Linux 3.13.18

- image: `ubuntu26` / `20261214.36.1`; kernel `7.0.0-1024-azure`; x86_64
- pinned original baseline IDE: 42 PASS / 6 FAIL / 0 SKIP
- candidate original IDE: **48 PASS / 0 FAIL / 0 SKIP**
- new M1C regressions: **40 PASS / 0 FAIL / 0 SKIP**
- selected existing candidate: 152 PASS / 0 FAIL / 2 SKIP
- same-runtime selected baseline: 141 PASS / 11 FAIL / 2 SKIP
- old-source sensitivity: 0 PASS / 3 FAIL, exactly the expected R1/R2/approval defects

The baseline selected failures include five portable sandbox disagreements plus six R1 approval/execution cases. The candidate fixes all eleven without editing the original tests.

### Linux 3.14.11

- image: `ubuntu26` / `20261214.36.1`; x86_64
- candidate original IDE: **48 PASS / 0 FAIL / 0 SKIP**
- new M1C regressions: **40 PASS / 0 FAIL / 0 SKIP**
- selected existing: 152 PASS / 0 FAIL / 2 SKIP

### Windows 3.13.17

- Windows `2025Server`, AMD64; image `win25-vs2026` / `20261213.340.1`
- candidate original IDE: **48 PASS / 0 FAIL / 0 SKIP**
- new M1C regressions: **40 PASS / 0 FAIL / 0 SKIP**
- selected existing: 152 PASS / 0 FAIL / 2 SKIP
- byte-exact LF/CRLF/carriage-return/Unicode regressions pass

### macOS 3.13.17

- Darwin `25.6.0`, arm64; image `macos26` / `20261215.0569.1`
- new M1C regressions: **40 PASS / 0 FAIL / 0 SKIP**
- selected existing: 152 PASS / 0 FAIL / 2 SKIP
- original IDE invocation: **TIMED_OUT** after 180 seconds; complete counters unavailable
- progress evidence proves the first four cases completed PASS and the fifth completed setup before termination

The unchanged live-loopback fixture took about 36 seconds per case on this image, so the aggregate 180-second harness bound is insufficient. The attempt is not called NOT RUN and no 48/48 macOS result is claimed.

### Existing repository CI

Final run: https://github.com/jayprophit/Agent-Bridge/actions/runs/50463517012

- fast gate: **2246 PASS / 0 FAIL / 109 SKIP**, success
- full/slow proof: skipped by the unchanged workflow event condition; NOT RUN

Attempt 2's unrelated realtime timing failure (`model_ttft_ms` rounded to `0.0`) is retained in `ATTEMPT_2_REVIEW.md`. M1C changed no realtime source/test and did not retry that same commit to manufacture green. The justified readback correction produced a new commit and the full gate then passed.

## Skips and limitations

The two selected-existing skips on every native row are unchanged external proof obligations:

- `tests.test_policy_deny_gate.MatUnavailableTests::test_unknown_symbol_reports_not_found` — required MAT checkout unavailable
- `tests.test_runtime_v05.TestInventoryHistoryDiag::test_inventory_shape` — local model inventory unavailable

Additional limitations:

- no full/slow release proof or live-provider suite
- no model installation, training or provider calls
- no native iPad subprocess execution; local checks were standard-library policy/filesystem checks in the app sandbox only
- no physical-device/mobile terminal/remote worker execution
- macOS full 48-case completion unavailable under the current bound
- the three implementation commits are unsigned; the GitHub-generated documentation commits are platform-signed
- review here is assistant self-review, not independent human security approval
- executor output is truncated after capture and timeout kills the direct child; streaming output bounds and full process-tree termination remain suitable M1D hardening items

## Integrity and preservation

- All 30 implementation/evidence paths at commit `48b67f60…` were downloaded from the remote commit and matched local bytes exactly: 792,807 bytes, with per-file SHA-256 and Git blob IDs in `SOURCE_VERIFICATION.json` and `evidence/implementation-remote-verification.json`.
- Production diff SHA-256: `7dc02afbf3588a3ad231159b8463163430e2bbc5358f5dfc6498ca8ba3461ffa` (42,523 bytes).
- Complete annotation packets were reconstructed only after chunk-count and packet SHA-256 verification; they are retained under `docs/m1c/evidence/attempt-3-*.json`.
- Four GitHub artifacts, IDs/digests/expiry in `ARTIFACTS.json`, retain the same sanitized evidence through 2027-01-09.
- Original IDE commit `14c3315bb04c3f62eaf1f54208a22a1910a3e2cd`, integration tree `65454c006de82e92b9977ceb536c8800d956ebf3`, expected-case manifest and working Python source hashes were checked unchanged on every native row. Complete collected 48-identity equality was established on the three completed rows and is unavailable on the timed-out macOS row.
- No original Agent-Bridge test/assertion, dependency lock or existing CI workflow was changed. Added test/harness/workflow files are phase-specific.
- All failed attempts remain committed; no result was overwritten or relabeled.

## M1D recommendation

Proceed only to an independently authorized M1D review, not merge/deployment:

1. independent human security/code review of the complete diff and authority/evidence semantics;
2. provision the MAT checkout and model inventory to execute the two external proof obligations;
3. run the original full/slow release proof and any authorized live-provider tests;
4. diagnose/fix the macOS service shutdown/runtime cost, then obtain a complete unchanged 48-case macOS result without assertion weakening;
5. classify the intermittent realtime sub-centisecond rounding assertion separately;
6. consider bounded streaming capture and process-tree termination hardening;
7. require explicit integration/merge approval after all blockers are dispositioned.

STOP after DRAFT PR and reporting. No merge, deployment, release, training or mobile command enablement.
