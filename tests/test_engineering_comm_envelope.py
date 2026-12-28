"""B02 first slice: universal communication envelope + 1.2.0 legacy adapter tests."""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engineering_bridge import comm_envelope as E  # noqa: E402
from engineering_bridge.store import BridgeStore  # noqa: E402


def legacy_report():
    return {
        "kind": "engineering_report", "programme_id": "prg-xyz", "project_id": "prj-1",
        "cycle_id": "cyc-9", "protocol": {"id": "improved-development-loop", "version": "1.2.0-owner-context-build-order"},
        "executor_identity": "pi", "evidence_sha256": "a" * 64,
        "tasks": [{"task_id": "t1", "status": "done"}], "generated_at": 1798459224.0,
    }


def legacy_review():
    return {"review_id": "KAI-REV-1", "decision": "approve", "summary": "ok",
            "findings": [], "tasks": []}


class LegacyAdapterTests(unittest.TestCase):
    def test_report_round_trip_preserves_payload_and_digest(self):
        report = legacy_report()
        env = E.from_legacy_report(report)
        self.assertEqual(env["envelope_version"], "1.0")
        self.assertEqual(env["act"], "REPORT")
        self.assertEqual(env["payload"], report)
        self.assertEqual(env["payload_digest"], E.payload_digest(report))
        self.assertEqual(E.validate_envelope(env), [])
        back = E.to_legacy_report(env)
        self.assertEqual(back, report)
        self.assertEqual(E.payload_digest(back), E.payload_digest(report))

    def test_review_round_trip_preserves_reply_to_and_correlation(self):
        review = legacy_review()
        env = E.from_legacy_review(review, reply_to="m-parent-1", cycle_id="cyc-9")
        self.assertEqual(env["reply_to"], "m-parent-1")
        self.assertEqual(env["correlation_id"], "m-parent-1")
        self.assertEqual(env["cycle_id"], "cyc-9")
        self.assertEqual(E.to_legacy_review(env), review)
        self.assertEqual(E.validate_envelope(env, expected_correlation="m-parent-1"), [])


class NewEnvelopeTests(unittest.TestCase):
    def test_build_validates_typed_fields(self):
        env = E.build_envelope(
            "NOTIFY", "agent-a", "agent-b", payload={"x": 1}, priority="high",
            confidence=0.8, uncertainty=0.1, expires_at=time.time() + 60,
            programme_id="prg-xyz", cycle_id="cyc-9", correlation_id="c-1",
            security_classification="internal", permissions=["read"],
            extensions={"modality": "structured", "custom": {"k": [1, 2]}},
            translation_history=[], provenance={"source": "unit-test"})
        self.assertEqual(E.validate_envelope(env), [])
        self.assertEqual(env["act"], "NOTIFY")

    def test_payload_ref_content_addressed(self):
        env = E.build_envelope("INFORM", "a", "b", payload_ref="sha256:" + "b" * 64)
        self.assertNotIn("payload", env)
        self.assertEqual(E.validate_envelope(env), [])

    def test_reject_unknown_act_and_both_payload_forms(self):
        with self.assertRaises(E.EnvelopeError):
            E.build_envelope("TELEPATHY", "a", "b", payload={})
        with self.assertRaises(E.EnvelopeError):
            E.build_envelope("INFORM", "a", "b", payload={}, payload_ref="x")
        with self.assertRaises(E.EnvelopeError):
            E.build_envelope("INFORM", "a", "b", payload={}, bogus_field=1)


class ValidationRejectionTests(unittest.TestCase):
    def setUp(self):
        self.env = E.build_envelope("PROPOSE", "a", "b", payload={"n": 1}, correlation_id="corr-7")

    def test_invalid_digest_rejected(self):
        bad = json.loads(json.dumps(self.env))
        bad["payload"]["n"] = 2  # tampered, digest unchanged
        self.assertIn("PAYLOAD_DIGEST_MISMATCH", E.validate_envelope(bad))

    def test_unsupported_version_rejected(self):
        bad = json.loads(json.dumps(self.env))
        bad["envelope_version"] = "9.9"
        self.assertTrue(any(e.startswith("UNSUPPORTED_ENVELOPE_VERSION") for e in E.validate_envelope(bad)))

    def test_expired_envelope_rejected(self):
        # construction itself refuses an already-expired expiry (fail closed)
        with self.assertRaises(E.EnvelopeError):
            E.build_envelope("NOTIFY", "a", "b", payload={}, expires_at=time.time() - 1)
        env = E.build_envelope("NOTIFY", "a", "b", payload={})
        env = json.loads(json.dumps(env)); env["expires_at"] = time.time() - 1
        self.assertIn("EXPIRED", E.validate_envelope(env))
        self.assertEqual(E.validate_envelope(env, now=env["expires_at"] - 10), [])

    def test_correlation_mismatch_rejected(self):
        self.assertIn("CORRELATION_MISMATCH",
                      E.validate_envelope(self.env, expected_correlation="other"))
        self.assertEqual(E.validate_envelope(self.env, expected_correlation="corr-7"), [])

    def test_bad_priority_confidence_security(self):
        bad = json.loads(json.dumps(self.env))
        bad["priority"] = "urgent"; bad["confidence"] = 1.5; bad["security_classification"] = "top"
        errs = E.validate_envelope(bad)
        self.assertIn("BAD_PRIORITY", errs); self.assertIn("BAD_CONFIDENCE", errs)
        self.assertIn("BAD_SECURITY_CLASSIFICATION", errs)

    def test_claims_never_grant_authority(self):
        # permissions in envelope are claims only: validation does not return any authority object
        env = E.build_envelope("REQUEST", "untrusted-agent", "pi", payload={"do": "x"},
                               permissions=["execute", "admin"])
        self.assertEqual(E.validate_envelope(env), [])
        self.assertIsInstance(env["permissions"], list)  # preserved as claim, not interpreted


class ReplayAndRestartTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="eb-env-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_duplicate_after_restart_and_conflicting_same_id(self):
        env = E.build_envelope("NOTIFY", "a", "b", payload={"v": 1}, message_id="m-fixed-1")
        seen = {env["message_id"]: env["payload_digest"]}
        # persist seen-state durably, close, reopen (simulated restart)
        path = os.path.join(self.tmp, "s.sqlite3")
        store = BridgeStore(path); store.set_setting("p", "seen", seen); store.close()
        store2 = BridgeStore(path)
        seen2 = store2.get_setting("p", "seen")
        self.assertEqual(E.replay_check(seen2, env), "duplicate")
        # conflicting payload reusing the same message id
        conflict = E.build_envelope("NOTIFY", "a", "b", payload={"v": 2}, message_id="m-fixed-1")
        self.assertEqual(E.replay_check(seen2, conflict), "conflict")
        # brand-new message is new
        fresh = E.build_envelope("NOTIFY", "a", "b", payload={"v": 3})
        self.assertEqual(E.replay_check(seen2, fresh), "new")
        store2.close()

    def test_envelope_survives_durable_store_roundtrip(self):
        env = E.from_legacy_report(legacy_report())
        path = os.path.join(self.tmp, "s2.sqlite3")
        store = BridgeStore(path); store.set_setting("p", "env", env); store.close()
        store2 = BridgeStore(path)
        loaded = store2.get_setting("p", "env")
        self.assertEqual(E.validate_envelope(loaded), [])
        self.assertEqual(E.to_legacy_report(loaded), legacy_report())
        store2.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
