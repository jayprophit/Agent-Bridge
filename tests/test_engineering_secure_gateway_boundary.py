"""Regression tests for the local authenticated Gateway authority boundary."""
import hashlib
import hmac
import json
import os
import tempfile
import unittest

from engineering_bridge import comm_envelope as ce
from engineering_bridge import comm_security as cs
from engineering_bridge.comm_gateway import GatewayError, SecureGateway

NOW = 1_800_000_000.0
KEY = b"a" * 32
NEW_KEY = b"b" * 32


class GatewayBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "inbox.sqlite")
        self.store = cs.DurableMessageStore(self.path)
        self.keys = cs.KeyRegistry()
        self.keys.add("key-1", "pi", KEY, not_before=NOW - 10)
        self.policy = cs.AuthorisationPolicy(grants={"pi": {"REPORT": {"kai"}}})
        self.gateway = SecureGateway(self.store, self.keys, self.policy)
        self.calls = []

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def raw(self, **fields):
        options = dict(act="REPORT", sender="pi", recipient="kai", payload={"test": "local"},
                       message_id="msg", sent_at=NOW - 1, expires_at=NOW + 50,
                       security_classification="internal")
        options.update(fields)
        return ce.build_envelope(**options)

    def legacy_signed(self, body):
        # Reproduce a peer using the previous canonicalization, not the hardened sign helper.
        auth = {"alg": "hmac-sha256", "kid": "key-1", "sender": "pi"}
        encoded = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
        auth["mac"] = hmac.new(KEY, encoded, hashlib.sha256).hexdigest()
        return dict(body, auth=auth)

    def handler(self, env):
        self.calls.append(env["message_id"])
        return "done"

    def test_nonfinite_signed_times_cannot_enter_inbox(self):
        for field in ("expires_at", "sent_at", "uncertainty"):
            for value in (float("nan"), float("inf"), -float("inf")):
                with self.subTest(field=field, value=value):
                    raw = dict(self.raw(), **{field: value})
                    with self.assertRaises(GatewayError):
                        self.gateway.receive(self.legacy_signed(raw), now=NOW, handler=self.handler)
                    self.assertIsNone(self.store.status("msg"))
        self.assertEqual(self.calls, [])

    def test_unhashable_schema_values_rejected_as_gateway_error(self):
        for field in ("act", "envelope_version", "priority", "security_classification"):
            with self.subTest(field=field):
                with self.assertRaises(GatewayError):
                    self.gateway.receive(self.legacy_signed(dict(self.raw(), **{field: []})),
                                         now=NOW, handler=self.handler)
                self.assertIsNone(self.store.status("msg"))
        self.assertEqual(self.calls, [])

    def test_nested_non_json_metadata_and_empty_reference_rejected(self):
        raw = self.raw()
        for field, value in (("provenance", {"x": float("nan")}),
                             ("translation_history", [float("inf")])):
            with self.subTest(field=field):
                bad = dict(raw, **{field: value})
                with self.assertRaises(GatewayError):
                    self.gateway.receive(self.legacy_signed(bad), now=NOW, handler=self.handler)
                self.assertIsNone(self.store.status("msg"))
        missing = dict(raw)
        missing.pop("payload"); missing.pop("payload_digest")
        missing["payload_ref"] = None
        with self.assertRaises(GatewayError):
            self.gateway.receive(self.legacy_signed(missing), now=NOW, handler=self.handler)

    def test_auth_sender_is_not_mutable_claim(self):
        signed = self.gateway.sign(self.raw(), kid="key-1", now=NOW)
        tampered = dict(signed, auth=dict(signed["auth"], sender="other"))
        with self.assertRaises(GatewayError):
            self.gateway.receive(tampered, now=NOW, handler=self.handler)
        self.assertIsNone(self.store.status("msg"))
        self.assertEqual(self.gateway.receive(signed, now=NOW, handler=self.handler)["outcome"],
                         "processed:acked")

    def test_invalid_rotation_leaves_active_key_unchanged(self):
        before = self.gateway.sign(self.raw(), kid="key-1", now=NOW)
        with self.assertRaises(cs.SecurityError):
            self.keys.rotate("key-1", "key-1", NEW_KEY, now=NOW)
        with self.assertRaises(cs.SecurityError):
            self.keys.rotate("key-1", "key-2", b"weak", now=NOW)
        self.assertEqual(self.gateway.receive(before, now=NOW + 1, handler=self.handler)["outcome"],
                         "processed:acked")

    def test_nonfinite_trusted_clock_cannot_bypass_expiry(self):
        signed = self.gateway.sign(self.raw(), kid="key-1", now=NOW)
        for clock in (float("nan"), float("inf"), -float("inf"), True):
            with self.subTest(clock=clock):
                with self.assertRaises(GatewayError):
                    self.gateway.receive(signed, now=clock, handler=self.handler)
                self.assertIsNone(self.store.status("msg"))

    def test_recovery_of_active_handler_does_not_reclaim_or_false_ack(self):
        signed = self.gateway.sign(self.raw(), kid="key-1", now=NOW)
        competitor = cs.DurableMessageStore(self.path)
        try:
            def interrupted_handler(env):
                self.calls.append(env["message_id"])
                competitor.recover(now=NOW + 1)
                self.assertIsNone(competitor.claim(env["message_id"], now=NOW + 2))
                return "old-handoff-result"
            out = self.gateway.receive(signed, now=NOW, handler=interrupted_handler)
            self.assertEqual(out["outcome"], "processed:conflict")
            self.assertEqual(competitor.status("msg")["status"], "uncertain")
            self.assertEqual(self.gateway.receive(signed, now=NOW + 3, handler=self.handler)["outcome"],
                             "duplicate:uncertain")
            self.assertEqual(self.calls, ["msg"])
        finally:
            competitor.close()

    def test_handler_exception_is_not_automatically_retried(self):
        signed = self.gateway.sign(self.raw(), kid="key-1", now=NOW)
        def uncertain_effect(env):
            self.calls.append(env["message_id"])
            raise RuntimeError("unknown effect")
        with self.assertRaises(RuntimeError):
            self.gateway.receive(signed, now=NOW, handler=uncertain_effect)
        self.assertEqual(self.store.status("msg")["status"], "uncertain")
        self.assertEqual(self.gateway.receive(signed, now=NOW + 1, handler=self.handler)["outcome"],
                         "duplicate:uncertain")
        self.assertEqual(self.calls, ["msg"])

    def test_stale_attempt_cannot_settle_newer_verified_recovery(self):
        signed = self.gateway.sign(self.raw(), kid="key-1", now=NOW)
        self.store.accept(signed, now=NOW)
        first = self.store.claim_with_receipt("msg", now=NOW)
        other = cs.DurableMessageStore(self.path)
        try:
            self.assertEqual(other.recover(now=NOW + 1), 1)
            self.assertEqual(other.retry_uncertain("msg", expected_attempt=first.attempt,
                             expected_digest=first.digest, no_effect_verified=False, now=NOW + 2), "conflict")
            self.assertEqual(other.retry_uncertain("msg", expected_attempt=first.attempt + 1,
                             expected_digest=first.digest, no_effect_verified=True, prior_attempt_quiescent=True, now=NOW + 2), "conflict")
            self.assertEqual(other.retry_uncertain("msg", expected_attempt=first.attempt,
                             expected_digest=first.digest, no_effect_verified=True, prior_attempt_quiescent=True, now=NOW + 2), "pending")
            second = other.claim_with_receipt("msg", now=NOW + 3)
            self.assertEqual(second.attempt, first.attempt + 1)
            self.assertEqual(self.store.acknowledge("msg", now=NOW + 4, result="old",
                             expected_attempt=first.attempt, expected_digest=first.digest), "conflict")
            self.assertEqual(self.store.acknowledge("msg", now=NOW + 4, result="missing fence"), "conflict")
            self.assertEqual(other.status("msg")["status"], "processing")
            self.assertEqual(other.acknowledge("msg", now=NOW + 5, result="new",
                             expected_attempt=second.attempt, expected_digest=second.digest), "acked")
            self.assertEqual(self.store.status("msg")["result"], "new")
        finally:
            other.close()

    def test_stale_handler_failure_does_not_reopen_new_claim(self):
        signed = self.gateway.sign(self.raw(), kid="key-1", now=NOW)
        competitor = cs.DurableMessageStore(self.path)
        try:
            def stale_handler(env):
                first_attempt = competitor.status("msg")["attempts"]
                digest = hashlib.sha256(cs.canonical_bytes(env)).hexdigest()
                competitor.recover(now=NOW + 1)
                # Deliberately incorrect local reconciliation assertion: the old
                # worker is active. The settlement fence must still protect the new claim.
                self.assertEqual(competitor.retry_uncertain("msg", expected_attempt=first_attempt,
                                 expected_digest=digest, no_effect_verified=True, prior_attempt_quiescent=True, now=NOW + 2), "pending")
                self.assertEqual(competitor.claim_with_receipt("msg", now=NOW + 3).attempt, first_attempt + 1)
                # The fixture has no external effect; late failure must not affect the second attempt.
                raise RuntimeError("old handler stopped")
            with self.assertRaises(RuntimeError):
                self.gateway.receive(signed, now=NOW, handler=stale_handler)
            self.assertEqual(competitor.status("msg")["status"], "processing")
            self.assertEqual(competitor.status("msg")["attempts"], 2)
        finally:
            competitor.close()

    def test_stored_envelope_corruption_cannot_run_or_break_transaction(self):
        signed = self.gateway.sign(self.raw(), kid="key-1", now=NOW)
        self.store.accept(signed, now=NOW)
        # Simulate a corrupt durable row, not a legitimate trusted receipt.
        self.store._db.execute("UPDATE inbox SET envelope=? WHERE message_id=?", ("{", "msg"))
        self.assertEqual(self.gateway.receive(signed, now=NOW + 1, handler=self.handler)["outcome"],
                         "not_claimed:rejected")
        self.assertEqual(self.calls, [])
        other = self.gateway.sign(self.raw(message_id="other"), kid="key-1", now=NOW)
        self.assertEqual(self.gateway.receive(other, now=NOW + 2, handler=self.handler)["outcome"],
                         "processed:acked")

    def test_expiry_while_claiming_is_revalidated_before_handler(self):
        from unittest.mock import patch
        signed = self.gateway.sign(self.raw(), kid="key-1", now=NOW)
        # Advance the deterministic clock after the real durable claim.
        # This is not a wall-clock wait.
        elapsed = [10.0]
        original_claim = self.store.claim_with_receipt
        def delayed_claim(*args, **kwargs):
            receipt = original_claim(*args, **kwargs)
            elapsed[0] = 120.0
            return receipt
        with patch("engineering_bridge.comm_security.time.monotonic", lambda: elapsed[0]), \
             patch.object(self.store, "claim_with_receipt", delayed_claim):
            with self.assertRaises(cs.SecurityError):
                self.gateway.receive(signed, now=NOW, handler=self.handler)
        self.assertEqual(self.store.status("msg")["status"], "rejected")
        self.assertEqual(self.calls, [])

    def test_malformed_authentication_and_unknown_transport_fail_closed(self):
        signed = self.gateway.sign(self.raw(), kid="key-1", now=NOW)
        for auth in (dict(signed["auth"], alg=[]), dict(signed["auth"], mac="é" * 64),
                     dict(signed["auth"], unexpected=True)):
            with self.subTest(auth=auth):
                with self.assertRaises(GatewayError):
                    self.gateway.receive(dict(signed, auth=auth), now=NOW, handler=self.handler)
                self.assertIsNone(self.store.status("msg"))
        with self.assertRaises(GatewayError):
            self.gateway.receive(signed, now=NOW, transport="", handler=self.handler)
        self.assertIsNone(self.store.status("msg"))

    def test_reused_secret_cannot_relabel_revoked_key(self):
        signed = self.gateway.sign(self.raw(), kid="key-1", now=NOW)
        # Before the fix, either alias accepted the same MAC even after key-1 revocation.
        for identity in ("pi", "other"):
            with self.subTest(identity=identity):
                with self.assertRaises(cs.SecurityError):
                    self.keys.add("alias", identity, KEY, not_before=NOW)
        with self.assertRaises(cs.SecurityError):
            self.keys.rotate("key-1", "key-2", KEY, now=NOW)
        self.assertEqual(self.keys.resolve("key-1", NOW + 1)["status"], "active")
        self.keys.revoke("key-1")
        with self.assertRaises(cs.SecurityError):
            self.keys.add("after-revoke", "pi", KEY, not_before=NOW)
        with self.assertRaises(GatewayError):
            self.gateway.receive(dict(signed, auth=dict(signed["auth"], kid="after-revoke")),
                                 now=NOW + 1, handler=self.handler)
        self.assertIsNone(self.store.status("msg"))

    def test_resolved_key_snapshot_cannot_rewrite_registry(self):
        entry = self.keys.resolve("key-1", NOW)
        entry["identity"] = "other"
        entry["secret"] = NEW_KEY
        self.assertEqual(self.keys.resolve("key-1", NOW)["identity"], "pi")
        self.assertEqual(self.keys.resolve("key-1", NOW)["secret"], KEY)
        self.assertEqual(self.gateway.receive(self.gateway.sign(self.raw(), kid="key-1", now=NOW),
                                              now=NOW, handler=self.handler)["outcome"], "processed:acked")


    def test_no_effect_assertion_without_prior_quiescence_cannot_retry(self):
        signed = self.gateway.sign(self.raw(), kid="key-1", now=NOW)
        competitor = cs.DurableMessageStore(self.path)
        try:
            def interrupted_handler(env):
                attempt = competitor.status("msg")["attempts"]
                digest = hashlib.sha256(cs.canonical_bytes(env)).hexdigest()
                competitor.recover(now=NOW + 1)
                self.assertEqual(competitor.retry_uncertain("msg", expected_attempt=attempt,
                                 expected_digest=digest, no_effect_verified=True, now=NOW + 2), "conflict")
                self.assertEqual(competitor.status("msg")["status"], "uncertain")
                return "old-result"
            self.assertEqual(self.gateway.receive(signed, now=NOW, handler=interrupted_handler)["outcome"],
                             "processed:conflict")
        finally:
            competitor.close()

    def test_gateway_requires_policy_and_empty_ceiling_denies_even_public(self):
        with self.assertRaises(GatewayError):
            SecureGateway(self.store, self.keys, None, transport="public")
        with self.assertRaises(GatewayError):
            SecureGateway(self.store, None, self.policy)
        with self.assertRaises(cs.SecurityError):
            cs.AuthorisationPolicy(grants={"pi": {"REPORT": "kai"}})
        empty = cs.AuthorisationPolicy(grants={"pi": {"REPORT": ["kai"]}}, transport_ceilings={})
        gate = SecureGateway(self.store, self.keys, empty, transport="public")
        signed = gate.sign(self.raw(security_classification="public"), kid="key-1", now=NOW)
        with self.assertRaises(GatewayError):
            gate.receive(signed, now=NOW, handler=self.handler)
        self.assertIsNone(self.store.status("msg"))
        self.assertEqual(self.calls, [])


    def test_delay_during_initial_gateway_verification_counts_toward_expiry(self):
        from unittest.mock import patch
        signed = self.gateway.sign(self.raw(expires_at=NOW + 1), kid="key-1", now=NOW)
        elapsed = [10.0]
        original_verify = self.gateway._verify
        def initial_delay(*args, **kwargs):
            result = original_verify(*args, **kwargs)
            elapsed[0] = 110.0
            return result
        with patch("engineering_bridge.comm_gateway.time.monotonic", lambda: elapsed[0]), \
             patch.object(self.gateway, "_verify", initial_delay):
            with self.assertRaises(cs.SecurityError):
                self.gateway.receive(signed, now=NOW, handler=self.handler)
        self.assertIsNone(self.store.status("msg"))
        self.assertEqual(self.calls, [])

    def test_rotation_retires_old_key_at_exact_instant(self):
        signed = self.gateway.sign(self.raw(), kid="key-1", now=NOW)
        self.keys.rotate("key-1", "key-2", NEW_KEY, now=NOW + 1)
        with self.assertRaises(GatewayError):
            self.gateway.receive(signed, now=NOW + 1, handler=self.handler)
        self.assertIsNone(self.store.status("msg"))
        replacement = self.gateway.sign(self.raw(), kid="key-2", now=NOW + 1)
        self.assertEqual(self.gateway.receive(replacement, now=NOW + 1, handler=self.handler)["outcome"],
                         "processed:acked")

    def test_no_retry_in_gap_between_state_read_and_dispatch(self):
        signed = self.gateway.sign(self.raw(), kid="key-1", now=NOW)
        competitor = cs.DurableMessageStore(self.path)
        test = self
        class CursorProxy:
            def __init__(self, cursor):
                self.cursor = cursor
            def fetchone(self):
                row = self.cursor.fetchone()
                test.assertEqual(test.calls, [])
                competitor.recover(now=NOW + 1)
                # No effect yet, but the old worker has not been quiesced.
                test.assertEqual(competitor.retry_uncertain("msg", expected_attempt=row["attempts"],
                                 expected_digest=row["digest"], no_effect_verified=True, now=NOW+2), "conflict")
                test.assertIsNone(competitor.claim_with_receipt("msg", now=NOW+3))
                return row
        class ConnectionProxy:
            def __init__(self, connection):
                self.connection = connection
            def execute(self, sql, *args):
                cursor = self.connection.execute(sql, *args)
                return CursorProxy(cursor) if sql.startswith("SELECT status,attempts,digest FROM inbox") else cursor
            def __getattr__(self, name):
                return getattr(self.connection, name)
        original = self.store._db
        self.store._db = ConnectionProxy(original)
        try:
            result = self.gateway.receive(signed, now=NOW, handler=self.handler)
            # The old-dispatched handler may still run; its effect is explicitly
            # uncertain. No new handler is eligible and late ack cannot settle.
            self.assertEqual(result["outcome"], "processed:conflict")
            self.assertEqual(self.calls, ["msg"])
            self.assertEqual(competitor.status("msg")["status"], "uncertain")
        finally:
            self.store._db = original
            competitor.close()
