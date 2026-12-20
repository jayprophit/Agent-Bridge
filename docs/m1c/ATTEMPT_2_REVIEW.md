# M1C native attempt 2 review

Candidate `fad55d6551f0f25ef6a98af8209918c2da975701` (tree `cce9069295d32390f53d21d10199229423b2f0f3`) was tested by M1C run `50421635496` and existing CI run `50421635495`. This attempt remains failing evidence and is not relabeled green.

## M1C matrix

- Linux 3.13.18 (`ubuntu26`, image `20261214.36.1`): baseline IDE 42 PASS / 6 FAIL; candidate IDE **48 PASS / 0 FAIL / 0 SKIP**; new regressions **39 PASS / 0 FAIL / 0 SKIP**; selected existing **152 PASS / 0 FAIL / 2 SKIP**; all three old-source sensitivity tests failed as expected. The same-runtime baseline selected suite had 141 PASS / 11 FAIL / 2 SKIP.
- Linux 3.14.11, same image: candidate IDE **48/48**; new regressions **39/39**; selected existing 152 PASS / 0 FAIL / 2 external-prerequisite skips.
- Windows 2025Server AMD64, Python 3.13.17 (`win25-vs2026`, image `20261213.340.1`): candidate IDE **48/48**; new regressions **39/39**; selected existing 152 PASS / 0 FAIL / 2 external-prerequisite skips. The prior Windows newline failure is corrected.
- macOS 26 arm64, Python 3.13.17 (image `20261215.0569.1`): the IDE invocation started and timed out after 180 seconds. Progress evidence proves three tests completed PASS and the fourth completed setup before termination; complete 48-case counts are unavailable. New regressions **39/39** and selected existing 152 PASS / 0 FAIL / 2 external-prerequisite skips. The timeout is reported as attempted/TIMED_OUT, never NOT RUN or zero executed.

The two skips on every selected-existing row are unchanged external proofs:

- `tests.test_policy_deny_gate.MatUnavailableTests::test_unknown_symbol_reports_not_found`
- `tests.test_runtime_v05.TestInventoryHistoryDiag::test_inventory_shape`

They keep the deliberately strict M1C row red/partial. No dependency, checkout, model or assertion was invented to turn them green.

## Existing fast gate

The unchanged Windows/Python 3.13 fast gate reported **2243 PASS / 2 FAIL / 109 SKIP**:

1. `tests/test_deterministic_execution.py::VerificationEvidenceTests::test_content_mismatch_is_verification_failure_not_success` is a real regression from attempt 2. Changing verification from `Path.read_text` to `read_bytes` bypassed the original test's deliberate mocked readback mismatch. The correction uses `Path.read_text(encoding="utf-8", newline="")`: no universal-newline translation, exact CR/LF and Unicode text equality, while retaining the established mockable verification seam. A new independent M1C regression is added (40 total). The original assertion is unchanged and passes in the local iPad standard-library check.
2. `tests/test_realtime.py::PipelineTests::test_streaming_starts_tts_before_full_response` observed rounded `model_ttft_ms == 0.0`. No M1C production/test path modifies `voice/realtime.py` or this assertion. Baseline and attempt 1 passed it; attempt 2's source remains byte-identical to main. It is preserved as an intermittent, out-of-scope timing finding; M1C does not alter realtime behavior or retry this commit to manufacture green.

The full/slow existing job remained skipped by the repository's original event condition. No full proof is claimed.

## macOS timeout diagnosis

The result-only reporter shows each completed live-loopback case took about 35–37 seconds on this hosted macOS image. The first three passed; the fourth had begun. The unchanged IDE service fixture permits up to 15 seconds per child shutdown, and the aggregate 180-second suite bound is too short on this image. M1C does not change IDE fixtures/assertions or claim a 48-case macOS pass. Linux and Windows provide complete Python 3.13 evidence, and Linux also provides complete Python 3.14 evidence. macOS remains a documented M1D/CI-harness follow-up rather than a permission to weaken or shard away assertions in M1C.

All complete sanitized packets are preserved under `docs/m1c/evidence/attempt-2-*.json`; GitHub notice chunks were reconstructed only after chunk-count and SHA-256 verification.
