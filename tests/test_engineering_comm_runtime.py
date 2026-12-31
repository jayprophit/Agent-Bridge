import unittest
from engineering_bridge.comm_runtime_adapter import (CommHttpClient, ExecutionLedger,
                                                     RuntimeAdapter, digest)

class FakeTransport:
    def __init__(self): self.acks = []
    def ack(self, mid, **kw):
        self.acks.append((mid, kw)); return {"ok": True}

def msg(**over):
    base = {"message_id": "m-1", "sender": "kai", "recipient": "pi", "act": "REQUEST",
            "payload": {"task": "inspect"}, "signature": "sig123"}
    base.update(over); return base

class RuntimeAdapterTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.t = FakeTransport()
        self.a = RuntimeAdapter(self.t, recipient="pi", allowed_senders=("kai",),
                                handlers={"REQUEST": self.handler})
    def handler(self, payload):
        self.calls.append(payload); return {"done": payload.get("task")}

    def test_authorised_execution_ack_and_evidence(self):
        r = self.a.process(msg())
        self.assertTrue(r["ok"]); self.assertEqual(len(self.calls), 1)
        self.assertEqual(r["evidence"], digest({"done": "inspect"}))
        self.assertEqual(self.t.acks, [("m-1", {"recipient": "pi", "expected_signature": "sig123"})])

    def test_duplicate_never_reexecutes(self):
        self.a.process(msg())
        r2 = self.a.process(msg())
        self.assertTrue(r2["duplicate"]); self.assertEqual(len(self.calls), 1)
        self.assertEqual(r2["evidence"], digest({"done": "inspect"}))

    def test_unauthorised_sender_and_wrong_recipient_rejected(self):
        self.assertEqual(self.a.process(msg(sender="evil"))["error"], "UNAUTHORISED_SENDER")
        self.assertEqual(self.a.process(msg(recipient="other"))["error"], "WRONG_RECIPIENT")
        self.assertEqual(self.calls, [])

    def test_unsupported_act_rejected(self):
        self.assertEqual(self.a.process(msg(act="TELEPATHY"))["error"], "UNSUPPORTED_ACT")

    def test_handler_exception_marks_uncertain_and_no_retry(self):
        calls = []
        def boom(p):
            calls.append(1); raise RuntimeError("external side effect uncertain")
        a = RuntimeAdapter(self.t, recipient="pi", allowed_senders=("kai",),
                           handlers={"REQUEST": boom})
        r = a.process(msg())
        self.assertEqual(r["error"], "EXECUTION_UNCERTAIN")
        self.assertEqual(a.ledger.get("exec:m-1")["status"], "uncertain")
        r2 = a.process(msg())
        self.assertTrue(r2["duplicate"]); self.assertEqual(r2["status"], "uncertain")
        self.assertEqual(len(calls), 1)

    def test_dynamic_add_remove_any_connected_agent(self):
        # universal participants: add a new agent, it is allowed; remove it, rejected
        self.assertEqual(self.a.process(msg(message_id="m-0", sender="subagent")).get("error"), "UNAUTHORISED_SENDER")
        self.a.add_sender("subagent")
        m = msg(message_id="m-2", sender="subagent")
        self.assertTrue(self.a.process(m)["ok"])
        self.assertTrue(self.a.remove_sender("subagent"))
        self.assertFalse(self.a.remove_sender("subagent"))
        m3 = msg(message_id="m-3", sender="subagent")
        self.assertEqual(self.a.process(m3).get("error"), "UNAUTHORISED_SENDER")

    def test_dynamic_handler_add_remove(self):
        self.a.add_handler("DELEGATE", self.handler)
        r = self.a.process(msg(message_id="m-d", act="DELEGATE"))
        self.assertTrue(r["ok"])
        self.assertTrue(self.a.remove_handler("DELEGATE"))
        r2 = self.a.process(msg(message_id="m-d2", act="DELEGATE"))
        self.assertEqual(r2.get("error"), "UNSUPPORTED_ACT")

    def test_http_client_requires_url_and_token(self):
        with self.assertRaises(ValueError): CommHttpClient("", "tok")
        with self.assertRaises(ValueError): CommHttpClient("https://localhost:1", "")
        c = CommHttpClient("https://localhost:8787/", "abc")
        self.assertEqual(c.base_url, "https://localhost:8787")

if __name__ == "__main__":
    unittest.main()
