"""Real TLS and SQLite cross-repository qualification (explicit checkout)."""
import json
import os
from pathlib import Path
import secrets
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from engineering_bridge.adapters import AdapterRegistry
from engineering_bridge.comm_transport import CommClient, CommReviewTransport
from engineering_bridge.engine import EngineeringBridge
from engineering_bridge.store import BridgeStore

COMM = os.environ.get("AGENT_BRIDGE_COMM_CHECKOUT")


@unittest.skipUnless(COMM, "explicit pinned Agent-Bridge-Comm checkout required")
class TestCommTransport(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        directory = Path(self.tmp.name)
        cert, key = directory / "cert.pem", directory / "key.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                        "-days", "1", "-subj", "/CN=localhost", "-addext",
                        "subjectAltName=DNS:localhost", "-keyout", str(key), "-out", str(cert)],
                       check=True, capture_output=True)
        sys.path.insert(0, str(Path(COMM).resolve()))
        self.addCleanup(sys.path.remove, sys.path[0])
        from comm_service import CommService
        from comm_http import make_server
        self.secret = secrets.token_hex(32)
        self.tokens = {k: secrets.token_urlsafe(32) for k in ("pi", "kai", "other")}
        env = patch.dict(os.environ, {"TEST_COMM_SIGN": self.secret,
                                    **{"TEST_COMM_" + k.upper(): v for k, v in self.tokens.items()}})
        env.start()
        self.addCleanup(env.stop)
        self.svc = CommService(str(directory / "comm.db"), secret=self.secret)
        self.addCleanup(self.svc.close)
        for identity, token in self.tokens.items():
            self.assertTrue(self.svc.register_agent(identity, token, ["send", "read", "ack"])["ok"])
        server = make_server("127.0.0.1", 0, self.svc, None, None)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert, key)
        server.socket = ctx.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.shutdown)
        self.url = f"https://localhost:{server.server_port}"
        self.cert = str(cert)
        self.pi = self.client("pi")
        self.kai = self.client("kai")
        self.db = str(directory / "bridge.db")
        self.store = BridgeStore(self.db)
        self.addCleanup(lambda: self.store.close())
        self.registry = AdapterRegistry()
        self.bridge = EngineeringBridge(self.store, adapters=self.registry)
        self.pid = self.bridge.create_programme("TLS integration", config={
            "designated_reviewer": "agent-bridge-comm",
            "reviewer_chain": ["agent-bridge-comm"], "executor": "pi"})["programme_id"]
        self.adapter = CommReviewTransport(self.store, self.pid, self.pi, reviewer="kai")
        self.registry.register(self.adapter)
        cycle = self.bridge.start_cycle(self.pid)
        self.cycle = cycle["cycle_id"]
        self.report = self.bridge.submit_report(self.pid, self.cycle)
        self.assertEqual(self.report["status"], "queued_for_reviewer")

    def client(self, name, *, cert=True, version=2):
        return CommClient(self.url, identity=name, token_env="TEST_COMM_" + name.upper(),
                          key_refs={"k0": "TEST_COMM_SIGN"}, ca_file=self.cert if cert else None,
                          signature_version=version)

    def review(self, message_id="review-1", **changes):
        payload = {"schema": "agent-bridge.engineering/v1", "message_id": message_id,
                   "programme_id": self.pid, "cycle_id": self.cycle,
                   "reply_to": self.report["message_id"],
                   "report_sha256": self.report["body_sha256"],
                   "body": {"verdict": "revise", "summary": "Test only", "findings": [],
                            "instructions": [{"op": "research", "title": "Review test evidence",
                                              "description": "Read test results", "priority": 5}],
                            "report_sha256": self.report["body_sha256"]}}
        payload.update(changes)
        return payload

    def test_real_exchange_persist_before_ack_restart_and_duplicate(self):
        report = self.kai.inbox()["messages"][0]
        self.assertTrue(self.kai.verify(report, sender="pi", act="REPORT"))
        self.assertEqual(report["payload"]["report_sha256"], self.report["body_sha256"])
        self.assertTrue(self.kai.ack(report["message_id"], expected_signature=report["signature"]))
        review = self.review()
        self.assertTrue(self.kai.send(recipient="pi", act="RESPOND", payload=review))
        # Actual DB commit succeeds, but the ACK is lost before reaching Comm.
        with patch.object(self.pi, "ack", return_value=False):
            self.assertEqual(self.adapter.poll_once()["held"], 1)
        self.assertEqual(self.svc.get("review-1")["status"], "queued")
        rows = self.store.rows("messages", "direction='inbound'")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "received")
        self.assertEqual(self.store.rows("tasks"), [])
        self.store.close()
        self.store = BridgeStore(self.db)
        self.adapter = CommReviewTransport(self.store, self.pid, self.pi, reviewer="kai")
        original_ack = self.pi.ack
        def assert_durable(mid, **kw):
            another = BridgeStore(self.db)
            try:
                self.assertEqual(len(another.rows("inbound_dedupe")), 1)
                self.assertEqual(len(another.rows("messages", "direction='inbound'")), 1)
            finally:
                another.close()
            return original_ack(mid, **kw)
        with patch.object(self.pi, "ack", side_effect=assert_durable):
            self.assertEqual(self.adapter.poll_once(), {"status": "OK", "acked": 1, "held": 0})
        self.assertEqual(self.svc.get("review-1")["status"], "acked")
        self.assertEqual(len(self.store.rows("messages", "direction='inbound'")), 1)
        bridge = EngineeringBridge(self.store)
        bridge.process_review(rows[0]["message_id"])
        self.assertEqual(len(self.store.rows("tasks")), 1)
        bridge.process_review(rows[0]["message_id"])
        self.assertEqual(len(self.store.rows("tasks")), 1)

    def test_signed_revision_runs_read_only_task_once_and_stops_for_review(self):
        """A synthetic reviewer requests a real, fixed inspection. No self-approval."""
        import ast
        import hashlib

        source = Path(__file__).resolve().parents[1] / "engineering_bridge" / "comm_transport.py"
        calls = []

        class InspectTransport:
            def execute(self, task):
                if task["op"] != "research" or task["title"] != "Inspect CommReviewTransport":
                    return {"ok": False, "error": "unsupported inspection"}
                calls.append(task["task_id"])
                data = source.read_bytes()
                methods = sorted(node.name for cls in ast.parse(data).body
                                 if isinstance(cls, ast.ClassDef) and cls.name == "CommReviewTransport"
                                 for node in cls.body if isinstance(node, ast.FunctionDef))
                return {"ok": True, "methods": methods, "source_sha256": hashlib.sha256(data).hexdigest()}

            def verify(self, task, outcome):
                required = {"send", "poll_once", "poll"}
                return {"ok": required.issubset(outcome["methods"]) and
                        outcome["source_sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()}

        report, = self.kai.inbox()["messages"]
        self.assertTrue(self.kai.verify(report, sender="pi", act="REPORT"))
        self.assertTrue(self.kai.ack(report["message_id"], expected_signature=report["signature"]))
        review = self.review("inspect-transport")
        review["body"]["instructions"][0].update(
            title="Inspect CommReviewTransport", description="Check send and polling methods")
        self.assertTrue(self.kai.send(recipient="pi", act="RESPOND", payload=review))
        self.assertEqual(self.adapter.poll_once(), {"status": "OK", "acked": 1, "held": 0})
        inbound, = self.store.rows("messages", "direction='inbound'")
        self.bridge.process_review(inbound["message_id"])
        task, = self.store.rows("tasks")
        hooks = InspectTransport()
        result = self.bridge.run_task(task["task_id"], hooks)
        self.assertEqual(result.get("blocker"), "NO_INDEPENDENT_REVIEWER", result)
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(calls, [task["task_id"]])

        # Re-process the durable message after reopening the database.
        self.store.close()
        self.store = BridgeStore(self.db)
        restarted = EngineeringBridge(self.store, adapters=self.registry)
        restarted.process_review(inbound["message_id"])
        existing, = self.store.rows("tasks")
        self.assertEqual(existing["task_id"], task["task_id"])
        retry = restarted.run_task(existing["task_id"], hooks)
        self.assertTrue(retry["not_dispatched"])
        self.assertEqual(retry["status"], "blocked")
        self.assertEqual(calls, [task["task_id"]])

    def test_bad_sender_stale_digest_and_tampered_id_held(self):
        self.assertTrue(self.client("other").send(recipient="pi", act="RESPOND", payload=self.review("wrong-sender")))
        self.assertTrue(self.kai.send(recipient="pi", act="RESPOND", payload=self.review("wrong-digest", report_sha256="0"*64)))
        self.assertTrue(self.kai.send(recipient="pi", act="RESPOND", payload=self.review("tampered")))
        self.svc._conn.execute("UPDATE messages SET message_id='transplant' WHERE message_id='tampered'")
        self.assertEqual(self.adapter.poll_once(), {"status": "HELD", "acked": 0, "held": 3})
        self.assertEqual(self.store.rows("messages", "direction='inbound'"), [])

    def test_missing_persistence_never_acks_and_revocation_held(self):
        self.assertTrue(self.kai.send(recipient="pi", act="RESPOND", payload=self.review()))
        with patch.object(self.adapter, "_persist", side_effect=OSError("disk unavailable")):
            self.assertEqual(self.adapter.poll_once()["acked"], 0)
        self.assertEqual(self.svc.get("review-1")["status"], "queued")
        self.svc.revoke_key("k0")
        self.assertEqual(self.adapter.poll_once()["acked"], 0)
        self.assertEqual(self.store.rows("messages", "direction='inbound'"), [])

    def test_conflicting_replay_never_acknowledged(self):
        self.assertTrue(self.kai.send(recipient="pi", act="RESPOND", payload=self.review()))
        with patch.object(self.pi, "ack", return_value=False):
            self.assertEqual(self.adapter.poll_once()["held"], 1)
        # Simulate transport restoration of a differently signed message with the
        # same identity. The authority store retains its original exact record.
        self.svc._conn.execute("DELETE FROM messages WHERE message_id='review-1'")
        changed = self.review()
        changed["body"]["summary"] = "Different review"
        self.assertTrue(self.kai.send(recipient="pi", act="RESPOND", payload=changed))
        self.assertEqual(self.adapter.poll_once()["acked"], 0)
        self.assertEqual(self.svc.get("review-1")["status"], "queued")
        self.assertEqual(len(self.store.rows("messages", "direction='inbound'")), 1)
        self.assertEqual(json.loads(self.store.rows("messages", "direction='inbound'")[0]["body_json"])["summary"], "Test only")

    def test_dead_and_elapsed_duplicate_receipts_are_not_delivery_success(self):
        response = self.review("deadline-review")
        expiry = time.time() + 60
        self.assertTrue(self.kai.send(recipient="pi", act="RESPOND", payload=response, expires_at=expiry))
        with patch("engineering_bridge.comm_transport.time.time", return_value=expiry + 1):
            self.assertFalse(self.kai.send(recipient="pi", act="RESPOND", payload=response, expires_at=expiry))
        dead = self.review("dead-review")
        self.assertTrue(self.kai.send(recipient="pi", act="RESPOND", payload=dead))
        self.svc.max_attempts = 1
        self.svc.deliver_pending(lambda row: False)
        self.assertEqual(self.svc.get("dead-review")["status"], "dead")
        self.assertFalse(self.kai.send(recipient="pi", act="RESPOND", payload=dead))

    def test_pause_holds_even_valid_signed_review(self):
        self.assertTrue(self.kai.send(recipient="pi", act="RESPOND", payload=self.review()))
        self.store.set_setting(self.pid, "paused", True)
        self.assertEqual(self.adapter.poll_once()["status"], "STOPPED")
        self.assertEqual(self.svc.get("review-1")["status"], "queued")
        self.assertEqual(self.store.rows("messages", "direction='inbound'"), [])

    def test_three_completed_synthetic_report_review_cycles(self):
        """Real wire/store transitions; reviewer is a local test fixture, not an independent AI."""
        for index in range(3):
            remote_report = self.kai.inbox()["messages"][0]
            self.assertTrue(self.kai.verify(remote_report, sender="pi", act="REPORT"))
            self.assertEqual(remote_report["signature_version"], 2)
            self.assertTrue(self.kai.ack(remote_report["message_id"],
                                         expected_signature=remote_report["signature"]))
            response = self.review("cycle-review-" + str(index))
            response["body"].update(verdict="approve", instructions=[], summary="Synthetic transport qualification")
            self.assertTrue(self.kai.send(recipient="pi", act="RESPOND", payload=response,
                                          expires_at=time.time() + 60))
            self.assertEqual(self.adapter.poll_once(), {"status":"OK","acked":1,"held":0})
            inbound = self.store.rows("messages", "cycle_id=? AND direction='inbound'", (self.cycle,))
            self.assertEqual(len(inbound), 1)
            result = self.bridge.process_review(inbound[0]["message_id"])
            self.assertEqual(result["cycle_status"],"complete")
            self.assertTrue(self.bridge.process_review(inbound[0]["message_id"])["idempotent_replay"])
            self.assertEqual(self.svc.get(response["message_id"])["status"],"acked")
            if index < 2:
                self.cycle = self.bridge.start_cycle(self.pid)["cycle_id"]
                self.report = self.bridge.submit_report(self.pid,self.cycle)
        self.assertEqual(len(self.store.rows("cycles", "status='complete'")),3)
        self.assertEqual(len(self.store.rows("inbound_dedupe")),3)
        self.assertFalse(self.store.rows("tasks"))

    def test_exact_ack_rejects_row_replacement_after_durable_persist(self):
        original = self.review("race-review")
        self.assertTrue(self.kai.send(recipient="pi", act="RESPOND", payload=original))
        real_ack = self.pi.ack
        def replace_before_ack(mid, **kwargs):
            self.svc._conn.execute("DELETE FROM messages WHERE message_id=?", (mid,))
            changed = self.review(mid)
            changed["body"]["summary"] = "Different signed review"
            self.assertTrue(self.kai.send(recipient="pi", act="RESPOND", payload=changed))
            return real_ack(mid, **kwargs)
        with patch.object(self.pi,"ack",side_effect=replace_before_ack):
            self.assertEqual(self.adapter.poll_once()["acked"],0)
        self.assertEqual(self.svc.get("race-review")["status"],"queued")
        self.assertEqual(self.adapter.poll_once()["acked"],0)
        self.assertEqual(len(self.store.rows("inbound_dedupe")),1)

    def test_legacy_nonexpiring_client_compatibility(self):
        old_kai = self.client("kai", version=1)
        old_pi = self.client("pi", version=1)
        payload = self.review("legacy-compatible")
        self.assertTrue(old_kai.send(recipient="pi",act="RESPOND",payload=payload))
        row = self.svc.get("legacy-compatible")
        self.assertTrue(old_pi.verify(row,sender="kai",act="RESPOND"))
        self.assertTrue(old_pi.ack("legacy-compatible"))
        self.assertFalse(old_kai.send(recipient="pi",act="RESPOND",payload=self.review("cannot-expire"),
                                       expires_at=time.time()+60))

    def test_v2_rejects_legacy_and_tampered_expiry(self):
        legacy = self.client("kai", version=1)
        self.assertTrue(legacy.send(recipient="pi",act="RESPOND",payload=self.review("legacy")))
        self.assertFalse(self.pi.verify(self.svc.get("legacy"),sender="kai",act="RESPOND"))
        self.assertTrue(self.kai.send(recipient="pi",act="RESPOND",payload=self.review("expiry"),
                                      expires_at=time.time()+60))
        row = self.svc.get("expiry")
        self.assertTrue(self.pi.verify(row,sender="kai",act="RESPOND"))
        self.assertFalse(self.pi.verify(dict(row,expires_at=row["expires_at"]+1),sender="kai",act="RESPOND"))
        self.assertFalse(self.pi.verify(dict(row,signature_version=1),sender="kai",act="RESPOND"))

    def test_wrong_ca_wrong_token_and_unconfigured_authority(self):
        self.assertIsNone(self.client("pi", cert=False).inbox())
        with patch.dict(os.environ, {"TEST_COMM_PI": "wrong"}):
            self.assertIsNone(self.pi.inbox())
        self.assertTrue(self.kai.send(recipient="pi", act="RESPOND", payload=self.review()))
        self.bridge.configure(self.pid, designated_reviewer="manual")
        self.assertEqual(self.adapter.poll_once()["acked"], 0)
        self.assertEqual(self.store.rows("messages", "direction='inbound'"), [])


class TestCommTransportConfiguration(unittest.TestCase):
    def test_reject_non_https_and_in_memory_store(self):
        with self.assertRaises(ValueError):
            CommClient("http://localhost", identity="pi", token_env="TOKEN", key_refs={"k0": "SIGN"})
        client = CommClient("https://localhost", identity="pi", token_env="TOKEN", key_refs={"k0": "SIGN"})
        store = BridgeStore(":memory:")
        try:
            with self.assertRaises(ValueError):
                CommReviewTransport(store, "programme", client, reviewer="kai")
        finally:
            store.close()


class SendReceiptTests(unittest.TestCase):
    """No network: strict receipt shape remains above the authenticated wire."""
    def setUp(self):
        self.client = CommClient("https://localhost", identity="pi", token_env="TOKEN",
                                 key_refs={"k0": "SIGN"}, signature_version=2)
        self.payload = {"schema": "agent-bridge.engineering/v1", "message_id": "receipt-1",
                        "programme_id": "programme-1"}
        self.fixture = {"ok": True, "message_id": "receipt-1", "duplicate": True,
                        "signature_version": 2, "expires_at": None, "status": "queued"}

    def result(self, **changes):
        with patch.object(self.client, "_request", return_value=dict(self.fixture, **changes)):
            return self.client.send(recipient="kai", act="REPORT", payload=self.payload)

    def test_terminal_failure_and_unknown_receipts_fail_closed(self):
        for status in ("dead", "expired", "rejected", "unknown", None, [], {}):
            with self.subTest(status=status):
                self.assertFalse(self.result(status=status))
        self.assertFalse(self.result(duplicate="true"))
        self.assertFalse(self.result(duplicate=False, status="acked"))
        self.assertFalse(self.result(retained_identity=True,status="queued"))
        self.assertFalse(self.result(retained_identity="yes"))
        self.assertFalse(self.result(signature_version=True))
        self.assertFalse(self.result(signature_version=1))

    def test_valid_queue_duplicate_ack_and_retained_ack(self):
        self.assertTrue(self.result(duplicate=False))
        for status in ("queued", "delivering", "delivered", "acked"):
            self.assertTrue(self.result(status=status))
        self.assertTrue(self.result(status="acked",retained_identity=True))
        with patch.object(self.client,"_request") as req:
            self.assertFalse(self.client.send(recipient="kai",act="REPORT",payload=[]))
            req.assert_not_called()

    def test_signed_expiry_receipt_shape_and_clock(self):
        expiry = 10.0
        with patch("engineering_bridge.comm_transport.time.time", return_value=11.0):
            for status, want in (("queued",False),("acked",True),("expired",False)):
                body = dict(self.fixture, status=status, expires_at=expiry)
                with patch.object(self.client,"_request",return_value=body):
                    self.assertEqual(self.client.send(recipient="kai",act="REPORT",
                        payload=self.payload,expires_at=expiry),want)
        with patch.object(self.client,"_request",return_value=dict(self.fixture,expires_at=True)):
            self.assertFalse(self.client.send(recipient="kai",act="REPORT",payload=self.payload,expires_at=1.0))
