"""Integration tests: comm_envelope -> SecureGateway -> comm_security (Batch 2c)."""
import os
import tempfile
import time
import unittest

from engineering_bridge import comm_envelope as ce
from engineering_bridge import comm_security as cs
from engineering_bridge.comm_gateway import GatewayError, SecureGateway

NOW = 1_800_000_000.0
K1 = b"p" * 32


def envelope(**over):
    base = dict(act="REPORT", sender="pi", recipient="kai", payload={"summary": "checkpoint"},
                message_id="msg-gw-1", sent_at=NOW - 1, expires_at=NOW + 300,
                security_classification="internal")
    base.update(over)
    return ce.build_envelope(**base)


class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.store = cs.DurableMessageStore(os.path.join(self.td.name, "comm.db"))
        self.registry = cs.KeyRegistry()
        self.registry.add("pi-1", "pi", K1, not_before=NOW - 100)
        self.policy = cs.AuthorisationPolicy(grants={"pi": {"REPORT": {"kai"}}},
                                             transport_ceilings={"internal": "secret", "public": "public"})
        self.gw = SecureGateway(self.store, self.registry, self.policy)
        self.calls = []

    def tearDown(self):
        self.store.close()
        self.td.cleanup()

    def handler(self, env):
        self.calls.append(env["message_id"])
        return "done"

    def test_real_envelope_signed_via_gateway_executes_once(self):
        signed = self.gw.sign(envelope(), kid="pi-1", now=NOW)
        out = self.gw.receive(signed, now=NOW, handler=self.handler)
        self.assertEqual(out["outcome"], "processed:acked")
        self.assertEqual(self.calls, ["msg-gw-1"])
        # replay is suppressed
        out2 = self.gw.receive(signed, now=NOW + 1, handler=self.handler)
        self.assertEqual(out2["outcome"], "duplicate:acked")
        self.assertEqual(self.calls, ["msg-gw-1"])

    def test_unsigned_legacy_envelope_rejected_without_touching_store(self):
        raw = envelope()  # no auth block: legacy/direct ingress
        with self.assertRaises(GatewayError):
            self.gw.receive(raw, now=NOW, handler=self.handler)
        self.assertIsNone(self.store.status("msg-gw-1"))
        self.assertEqual(self.calls, [])
        # a legacy envelope carrying a permissions field gains nothing
        legacy = envelope(permissions=["execute"], message_id="msg-gw-2")
        with self.assertRaises(GatewayError):
            self.gw.receive(legacy, now=NOW, handler=self.handler)
        self.assertIsNone(self.store.status("msg-gw-2"))

    def test_schema_violation_and_tampering_rejected_at_gateway(self):
        with self.assertRaises(GatewayError):
            self.gw.receive({"act": "REPORT"}, now=NOW, handler=self.handler)
        signed = self.gw.sign(envelope(), kid="pi-1", now=NOW)
        signed["payload"] = {"summary": "tampered"}
        with self.assertRaises(GatewayError):
            self.gw.receive(signed, now=NOW, handler=self.handler)
        self.assertEqual(self.calls, [])
        signed = self.gw.sign(envelope(), kid="pi-1", now=NOW)
        signed["security_classification"] = "public"
        with self.assertRaises(GatewayError):
            self.gw.receive(signed, now=NOW, handler=self.handler)

    def test_authorisation_and_classification_enforced_in_path(self):
        unauth_recipient = self.gw.sign(envelope(recipient="hive", message_id="m-2"), kid="pi-1", now=NOW)
        with self.assertRaises(GatewayError):
            self.gw.receive(unauth_recipient, now=NOW, handler=self.handler)
        restricted = self.gw.sign(envelope(message_id="m-3", security_classification="restricted"), kid="pi-1", now=NOW)
        self.assertEqual(self.gw.receive(restricted, now=NOW, handler=self.handler)["outcome"], "processed:acked")
        restricted2 = self.gw.sign(envelope(message_id="m-4", security_classification="restricted"), kid="pi-1", now=NOW)
        with self.assertRaises(GatewayError):
            self.gw.receive(restricted2, now=NOW, handler=self.handler, transport="public")
        self.assertEqual(self.calls, ["m-3"])

    def test_forged_gateway_message_cannot_poison_legit_pending_message(self):
        legit = self.gw.sign(envelope(message_id="m-5"), kid="pi-1", now=NOW)
        self.store.accept(legit, now=NOW)
        forged = dict(legit, payload={"summary": "evil"})
        with self.assertRaises(GatewayError):
            self.gw.receive(forged, now=NOW, handler=self.handler)
        self.assertEqual(self.store.status("m-5")["status"], "pending")
        self.assertEqual(self.gw.receive(legit, now=NOW + 1, handler=self.handler)["outcome"], "processed:acked")
        self.assertEqual(self.calls, ["m-5"])

    def test_expired_and_revoked_rejected(self):
        expired = self.gw.sign(envelope(message_id="m-6", expires_at=NOW + 5), kid="pi-1", now=NOW)
        with self.assertRaises(GatewayError):
            self.gw.receive(expired, now=NOW + 500, handler=self.handler)
        signed = self.gw.sign(envelope(message_id="m-7"), kid="pi-1", now=NOW)
        self.registry.revoke("pi-1")
        with self.assertRaises(GatewayError):
            self.gw.receive(signed, now=NOW + 1, handler=self.handler)
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
