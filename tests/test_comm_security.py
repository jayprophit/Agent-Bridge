"""Adversarial tests for engineering_bridge.comm_security (ABC-REMEDIATE Batch 1)."""
import os
import tempfile
import unittest

from engineering_bridge import comm_security as cs

NOW = 1_800_000_000.0
K1 = b"k" * 32
K2 = b"m" * 32
K3 = b"n" * 32


def env(**over):
    base = {"message_id": "m-1", "act": "REPORT", "sender": "pi", "recipient": "kai",
            "security_classification": "internal", "expires_at": NOW + 300,
            "created_at": NOW - 1, "payload_digest": "sha256:" + "a" * 64, "payload": {"x": 1}}
    base.update(over)
    return base


class SecurityTests(unittest.TestCase):
    def setUp(self):
        self.reg = cs.KeyRegistry()
        self.reg.add("pi-1", "pi", K1, not_before=NOW - 1000)
        self.policy = cs.AuthorisationPolicy(
            grants={"pi": {"REPORT": {"kai", "github"}, "REVIEW": {"kai"}}},
            transport_ceilings={"internal": "secret", "public": "public"})

    def verify(self, envelope, *, now=NOW, transport="internal", policy=True):
        return cs.verify_envelope(envelope, self.reg, now=now, transport=transport,
                                  authorisation=self.policy if policy else None)

    def test_signed_envelope_authenticates_sender(self):
        signed = cs.sign_envelope(env(), kid="pi-1", registry=self.reg, now=NOW)
        self.assertEqual(self.verify(signed), "pi")
        self.assertEqual(signed["auth"]["alg"], "hmac-sha256")

    def test_forged_identity_and_bad_signature_rejected(self):
        signed = cs.sign_envelope(env(sender="pi"), kid="pi-1", registry=self.reg, now=NOW)
        # sender claim changed after signing
        t = dict(signed, sender="kai")
        with self.assertRaises(cs.SecurityError):
            self.verify(t)
        # arbitrary/forged mac
        t = dict(signed); t["auth"] = dict(signed["auth"], mac="0" * 64)
        with self.assertRaises(cs.SecurityError):
            self.verify(t)
        # algorithm confusion
        t = dict(signed); t["auth"] = dict(signed["auth"], alg="none")
        with self.assertRaises(cs.SecurityError):
            self.verify(t)
        # unknown key id
        t = dict(signed); t["auth"] = dict(signed["auth"], kid="unknown")
        with self.assertRaises(cs.SecurityError):
            self.verify(t)
        # missing auth entirely
        with self.assertRaises(cs.SecurityError):
            self.verify(env())

    def test_payload_tampering_rejected(self):
        signed = cs.sign_envelope(env(), kid="pi-1", registry=self.reg, now=NOW)
        signed["payload"] = {"x": 2}
        with self.assertRaises(cs.SecurityError):
            self.verify(signed)

    def test_key_rotation_and_revocation(self):
        signed_old = cs.sign_envelope(env(), kid="pi-1", registry=self.reg, now=NOW - 10)
        self.reg.rotate("pi-1", "pi-2", K2, now=NOW)
        # old key no longer valid after rotation instant
        with self.assertRaises(cs.SecurityError):
            self.verify(signed_old, now=NOW + 5)
        # still valid for envelopes verified before the rotation boundary
        self.assertEqual(self.verify(signed_old, now=NOW - 5), "pi")
        signed_new = cs.sign_envelope(env(message_id="m-2"), kid="pi-2", registry=self.reg, now=NOW + 1)
        self.assertEqual(self.verify(signed_new, now=NOW + 5), "pi")
        self.reg.revoke("pi-2")
        with self.assertRaises(cs.SecurityError):
            self.verify(signed_new, now=NOW + 5)
        with self.assertRaises(cs.SecurityError):
            cs.KeyRegistry().add("short", "pi", b"tiny")
        with self.assertRaises(cs.SecurityError):
            self.reg.add("pi-1", "pi", K3)

    def test_expiry_and_clock_tolerance(self):
        signed = cs.sign_envelope(env(expires_at=NOW + 1), kid="pi-1", registry=self.reg, now=NOW)
        self.assertEqual(self.verify(signed, now=NOW + 31), "pi")       # within skew
        with self.assertRaises(cs.SecurityError):
            self.verify(signed, now=NOW + 40)                            # beyond skew
        no_expiry = env(); no_expiry.pop("expires_at")
        signed2 = cs.sign_envelope(no_expiry, kid="pi-1", registry=self.reg, now=NOW)
        with self.assertRaises(cs.SecurityError):
            self.verify(signed2)

    def test_authorisation_and_classification_enforcement(self):
        # recipient not granted for act
        signed = cs.sign_envelope(env(recipient="hive"), kid="pi-1", registry=self.reg, now=NOW)
        with self.assertRaises(cs.SecurityError):
            self.verify(signed)
        # unauthorised act
        signed = cs.sign_envelope(env(act="EXECUTE"), kid="pi-1", registry=self.reg, now=NOW)
        with self.assertRaises(cs.SecurityError):
            self.verify(signed)
        # restricted on public transport rejected
        signed = cs.sign_envelope(env(security_classification="restricted"), kid="pi-1", registry=self.reg, now=NOW)
        self.assertEqual(self.verify(signed), "pi")                       # allowed on internal
        with self.assertRaises(cs.SecurityError):
            self.verify(signed, transport="public")
        # unknown classification/transport rejected
        signed = cs.sign_envelope(env(security_classification="top"), kid="pi-1", registry=self.reg, now=NOW)
        with self.assertRaises(cs.SecurityError):
            self.verify(signed)
        signed = cs.sign_envelope(env(), kid="pi-1", registry=self.reg, now=NOW)
        with self.assertRaises(cs.SecurityError):
            self.verify(signed, transport="carrier-pigeon")


class DurableStoreTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.store = cs.DurableMessageStore(os.path.join(self.td.name, "comm.db"))
        self.reg = cs.KeyRegistry()
        self.reg.add("pi-1", "pi", K1)
        self.policy = cs.AuthorisationPolicy(grants={"pi": {"REPORT": {"kai"}}},
                                             transport_ceilings={"internal": "secret", "public": "public"})
        self.calls = []

    def tearDown(self):
        self.store.close()
        self.td.cleanup()

    def signed(self, **over):
        return cs.sign_envelope(env(**over), kid="pi-1", registry=self.reg, now=NOW)

    def verify(self, e, now=None):
        return cs.verify_envelope(e, self.reg, now=NOW if now is None else now, authorisation=self.policy)

    def handler(self, e):
        self.calls.append(e["message_id"])
        return "ok"

    def test_atomic_processing_and_duplicate_suppression(self):
        e = self.signed()
        self.assertEqual(self.store.process(e, self.verify, self.handler, now=NOW), "processed:acked")
        self.assertEqual(self.calls, ["m-1"])
        # replay of identical envelope: duplicate, handler not re-run
        self.assertEqual(self.store.process(e, self.verify, self.handler, now=NOW), "duplicate:acked")
        self.assertEqual(self.calls, ["m-1"])
        self.assertEqual(self.store.status("m-1")["status"], "acked")

    def test_conflicting_duplicate_rejected(self):
        self.store.accept(self.signed(), now=NOW)
        conflicting = self.signed(payload={"x": 999})
        with self.assertRaises(cs.SecurityError):
            self.store.accept(conflicting, now=NOW)

    def test_unauthenticated_message_never_enters_inbox(self):
        bad = env()  # unsigned
        with self.assertRaises(cs.SecurityError):
            self.store.process(bad, self.verify, self.handler, now=NOW)
        self.assertEqual(self.store.status("m-1"), None)
        self.assertEqual(self.calls, [])

    def test_crash_during_processing_recovers_and_retries_bounded(self):
        e = self.signed()
        self.store.accept(e, now=NOW)
        receipt = self.store.claim_with_receipt("m-1", now=NOW)
        self.assertIsNotNone(receipt)
        self.assertEqual(self.store.status("m-1")["status"], "processing")
        # Simulate a crash before any handler ran. Restart alone is not proof.
        self.assertEqual(self.store.recover(now=NOW + 1), 1)
        self.assertEqual(self.store.status("m-1")["status"], "uncertain")
        self.assertEqual(self.store.process(e, self.verify, self.handler, now=NOW + 1), "duplicate:uncertain")
        self.assertEqual(self.calls, [])
        # The fixture directly knows that no handler was called. Reconcile the exact attempt.
        self.assertEqual(self.store.retry_uncertain("m-1", expected_attempt=receipt.attempt,
                         expected_digest=receipt.digest, no_effect_verified=True, prior_attempt_quiescent=True, now=NOW + 1), "pending")
        self.assertEqual(self.store.process(e, self.verify, self.handler, now=NOW + 2), "processed:acked")
        # attempts exhausted -> dead, handler never called for dead letter
        e2 = self.signed(message_id="m-2")
        self.store.accept(e2, now=NOW)
        for index in range(3):
            receipt2 = self.store.claim_with_receipt("m-2", now=NOW)
            self.assertIsNotNone(receipt2)
            self.store.recover(now=NOW + 1)
            self.assertEqual(self.store.retry_uncertain("m-2", expected_attempt=receipt2.attempt,
                             expected_digest=receipt2.digest, no_effect_verified=True, prior_attempt_quiescent=True, now=NOW + 1),
                             "dead" if index == 2 else "pending")
        self.assertEqual(self.store.status("m-2")["status"], "dead")
        self.assertEqual(self.store.process(e2, self.verify, self.handler, now=NOW + 3), "duplicate:dead")
        self.assertNotIn("m-2", self.calls)

    def test_revocation_between_acceptance_and_execution_blocks_handler(self):
        e = self.signed()
        self.store.accept(e, now=NOW)
        # signer key revoked after durable acceptance but before execution
        self.reg.revoke("pi-1")
        with self.assertRaises(cs.SecurityError):
            self.store.process(e, self.verify, self.handler, now=NOW + 1)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.store.status("m-1")["status"], "rejected")

    def test_expired_message_retried_after_recovery_is_not_executed(self):
        e = self.signed(expires_at=NOW + 5)
        self.store.accept(e, now=NOW)
        receipt = self.store.claim_with_receipt("m-1", now=NOW)
        self.assertIsNotNone(receipt)
        self.store.recover(now=NOW + 1)
        self.assertEqual(self.store.retry_uncertain("m-1", expected_attempt=receipt.attempt,
                         expected_digest=receipt.digest, no_effect_verified=True, prior_attempt_quiescent=True, now=NOW + 1), "pending")
        # retry long after expiry (beyond bounded clock tolerance)
        with self.assertRaises(cs.SecurityError):
            self.store.process(e, self.verify, self.handler, now=NOW + 500)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.store.status("m-1")["status"], "rejected")

    def test_forged_message_with_legitimate_id_cannot_reject_or_overwrite(self):
        legit = self.signed()
        self.store.accept(legit, now=NOW)
        forged = dict(legit, payload={"evil": True})  # same message_id, broken signature
        with self.assertRaises(cs.SecurityError):
            self.store.process(forged, self.verify, self.handler, now=NOW)
        # legitimate pending message is untouched and still executable
        self.assertEqual(self.store.status("m-1")["status"], "pending")
        self.assertEqual(self.store.process(legit, self.verify, self.handler, now=NOW + 1), "processed:acked")
        self.assertEqual(self.calls, ["m-1"])
        # a forged message reusing an acked id cannot overwrite its state
        with self.assertRaises(cs.SecurityError):
            self.store.process(dict(legit, payload={"evil": 2}), self.verify, self.handler, now=NOW + 2)
        self.assertEqual(self.store.status("m-1")["status"], "acked")
        self.assertEqual(self.calls, ["m-1"])

    def test_invalid_authentication_cannot_change_pending_message(self):
        legit = self.signed()
        self.store.accept(legit, now=NOW)
        for auth in (None, dict(legit["auth"], mac="0" * 64),
                     dict(legit["auth"], kid="unknown")):
            candidate = dict(legit)
            if auth is None:
                candidate.pop("auth")
            else:
                candidate["auth"] = auth
            with self.subTest(auth=auth):
                with self.assertRaises(cs.SecurityError):
                    self.store.process(candidate, self.verify, self.handler, now=NOW)
                self.assertEqual(self.store.status("m-1")["status"], "pending")
        self.assertEqual(self.store.process(legit, self.verify, self.handler, now=NOW + 1),
                         "processed:acked")
        self.assertEqual(self.calls, ["m-1"])

    def test_failed_ingress_cannot_interrupt_a_claimed_message(self):
        legit = self.signed()
        self.store.accept(legit, now=NOW)
        self.assertIsNotNone(self.store.claim("m-1", now=NOW))
        self.reg.revoke("pi-1")
        with self.assertRaises(cs.SecurityError):
            self.store.process(legit, self.verify, self.handler, now=NOW + 1)
        self.assertEqual(self.store.status("m-1")["status"], "processing")
        self.assertEqual(self.calls, [])

    def test_forged_envelope_cannot_reserve_new_message_identity(self):
        forged = dict(self.signed(message_id="m-new"), sender="kai")
        with self.assertRaises(cs.SecurityError):
            self.store.process(forged, self.verify, self.handler, now=NOW)
        self.assertIsNone(self.store.status("m-new"))

    def test_revalidation_rejection_binds_to_claimed_digest_only(self):
        legit = self.signed()
        self.store.accept(legit, now=NOW)
        # a different pending message is not affected when another is rejected
        other = self.signed(message_id="m-2")
        self.store.accept(other, now=NOW)
        self.reg.revoke("pi-1")
        with self.assertRaises(cs.SecurityError):
            self.store.process(legit, self.verify, self.handler, now=NOW + 1)
        self.assertEqual(self.store.status("m-2")["status"], "pending")
        self.assertEqual(self.calls, [])

    def test_acknowledgement_requires_claimed_state_and_restart_persistence(self):
        self.assertEqual(self.store.acknowledge("m-1", now=NOW, result="x"), "conflict")
        e = self.signed()
        self.store.process(e, self.verify, self.handler, now=NOW)
        self.store.close()
        reopened = cs.DurableMessageStore(os.path.join(self.td.name, "comm.db"))
        try:
            self.assertEqual(reopened.status("m-1")["status"], "acked")
            self.assertEqual(reopened.process(e, self.verify, self.handler, now=NOW + 5), "duplicate:acked")
        finally:
            reopened.close()
        self.store = cs.DurableMessageStore(os.path.join(self.td.name, "comm.db"))


if __name__ == "__main__":
    unittest.main()
