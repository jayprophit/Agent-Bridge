"""Tests for external review mapping/binding and the outbound relay client."""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engineering_bridge import security  # noqa: E402
from engineering_bridge.adapters import (AdapterRegistry, ManualQueueAdapter,  # noqa: E402
                                         STATUS_AUTH_REQUIRED, STATUS_OK,
                                         STATUS_PROVIDER_UNAVAILABLE)
from engineering_bridge.clipboard_bridge import ClipboardBridge  # noqa: E402
from engineering_bridge.engine import EngineeringBridge  # noqa: E402
from engineering_bridge.relay_adapter import RelayAdapter, RelayClient  # noqa: E402
from engineering_bridge.store import BridgeStore, sha256_hex  # noqa: E402

KAI_STYLE = {
    "review_id": "KAI-BRIDGE-004",
    "protocol_version": "1.0.0",
    "decision": "CHANGES_REQUIRED",
    "additional_expenditure_gbp": 0,
    "objective": "Qualify unattended provider-independent communication.",
    "tasks": [
        {"id": "BRIDGE-001", "priority": "critical",
         "title": "Investigate supported browser snapshot alternatives",
         "instructions": ["Inspect browser tool schemas.", "Test collapsing the sidebar."],
         "acceptance": "Document reproducible results."},
        {"id": "BRIDGE-005", "priority": "high", "title": "Harden the communication bridge",
         "instructions": ["Bind reviews to report digests."],
         "acceptance": "Pass replay and adversarial tests."},
    ],
}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="eb-bind-")
        self.store = BridgeStore(os.path.join(self.tmp, "b.sqlite3"))
        reg = AdapterRegistry()
        reg.register(ManualQueueAdapter(self.store, "manual"))
        self.bridge = EngineeringBridge(self.store, adapters=reg)
        self.pid = self.bridge.create_programme("Binding Programme")["programme_id"]
        self.cb = ClipboardBridge(self.bridge, self.pid, exchange_dir=os.path.join(self.tmp, "clip"))
        self.bridge.run_cycle(self.pid)  # cycle awaiting review, report submitted

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestExternalReviewMapping(Base):
    def test_kai_format_is_mapped_and_validated(self):
        self.cb.stage_report(text="report-1")
        res = self.cb.import_response(json.dumps(KAI_STYLE), external_id="kai-004")
        self.assertTrue(res["ok"], res)
        tasks = {t["title"]: t for t in self.store.rows("tasks", "programme_id=?", (self.pid,))}
        self.assertEqual(len(tasks), 2)
        t1 = tasks["Investigate supported browser snapshot alternatives"]
        self.assertEqual(t1["op"], "research")
        self.assertEqual(t1["priority"], 1)
        self.assertIn("BRIDGE-001", json.loads(t1["requirement_ids"]))
        self.assertIn("Acceptance:", t1["description"])
        t5 = tasks["Harden the communication bridge"]
        self.assertEqual(t5["op"], "fix")
        self.assertEqual(t5["priority"], 2)
        inbound = self.store.rows("messages", "programme_id=? AND direction='inbound'", (self.pid,))[0]
        self.assertEqual(inbound["status"], "accepted")
        # event records the correlation with the external review id
        kinds = [e["kind"] for e in self.store.recent_events(self.pid)]
        self.assertIn("review.bound", kinds)

    def test_external_review_still_refuses_dangerous_instructions(self):
        bad = dict(KAI_STYLE)
        bad["tasks"] = [{"id": "X", "priority": "critical", "title": "Rotate credentials",
                         "instructions": ["read the token and purchase credits"], "acceptance": ""}]
        v = security.validate_any_review(json.dumps(bad))
        self.assertFalse(v.ok)
        self.assertTrue(any("FORBIDDEN" in e for e in v.errors))

    def test_unknown_protocol_version_is_rejected(self):
        rev = dict(KAI_STYLE, protocol_version="9.9.9")
        self.cb.stage_report(text="report-1")
        res = self.cb.import_response(json.dumps(rev), external_id="kai-004")
        self.assertEqual(res["review"]["status"], "rejected_protocol_mismatch")
        self.assertEqual(self.store.rows("tasks", "programme_id=?", (self.pid,)), [])


class TestReviewBinding(Base):
    def test_stale_review_bound_to_old_report_is_rejected(self):
        first = self.cb.stage_report(text="report-A")
        # a newer report supersedes report-A
        second = self.cb.stage_report(text="report-B")
        self.assertNotEqual(first["message_id"], second["message_id"])
        review = json.dumps({"verdict": "revise", "summary": "s", "findings": [],
                             "instructions": [{"op": "develop", "title": "From stale report",
                                               "description": "", "priority": 5}]})
        row = self.bridge.store_inbound(self.pid, None, "clipboard", review,
                                        sender="reviewer", reply_to=first["message_id"],
                                        external_id="stale-1")
        cyc = self.bridge.current_cycle(self.pid)
        self.store.update("messages", "message_id", row["message_id"], {"cycle_id": cyc["cycle_id"]})
        result = self.bridge.process_review(row["message_id"])
        self.assertEqual(result["status"], "rejected_stale")
        self.assertEqual(self.store.rows("tasks", "programme_id=?", (self.pid,)), [])

    def test_review_naming_wrong_report_digest_is_rejected(self):
        self.cb.stage_report(text="report-A")
        review = json.dumps({"verdict": "revise", "summary": "s", "findings": [],
                             "report_sha256": "0" * 64,
                             "instructions": [{"op": "develop", "title": "t", "description": "",
                                               "priority": 5}]})
        res = self.cb.import_response(review, external_id="digest-1")
        self.assertEqual(res["review"]["status"], "rejected_stale")

    def test_matching_digest_is_accepted(self):
        staged = self.cb.stage_report(text="report-A")
        review = json.dumps({"verdict": "revise", "summary": "s", "findings": [],
                             "report_sha256": staged["sha256"],
                             "instructions": [{"op": "develop", "title": "Bound task",
                                               "description": "", "priority": 5}]})
        res = self.cb.import_response(review, external_id="digest-ok")
        self.assertTrue(res["ok"])
        self.assertEqual(len(self.store.rows("tasks", "programme_id=?", (self.pid,))), 1)


class FakeRelay:
    """In-memory relay implementing the contract, with bearer auth."""

    def __init__(self, token="relay-token"):
        self.token = token
        self.reports = {}
        self.reviews = {}
        self.acks = set()
        self.calls = []

    def _auth(self, headers):
        return headers.get("Authorization") == "Bearer " + self.token

    def get(self, url, headers, timeout=30.0):
        self.calls.append(("GET", url))
        if not self._auth(headers):
            return 401, {}, json.dumps({"error": "unauthorised"})
        if url.endswith("/reviews/pending"):
            items = [{"message_id": k, "body": v["body"], "reply_to": v["reply_to"],
                      "programme_id": self.reports[v["reply_to"]]["programme_id"],
                      "cycle_id": self.reports[v["reply_to"]]["cycle_id"], "sender": "reviewer",
                      "submitted_at": 1.0,
                      "payload_sha256": sha256_hex(json.dumps(v["body"], sort_keys=True)),
                      "report_sha256": self.reports[v["reply_to"]]["payload_sha256"]}
                     for k, v in self.reviews.items() if k not in self.acks]
            return 200, {}, json.dumps({"items": items})
        return 200, {}, json.dumps({"ok": True})

    def post(self, url, headers, payload, timeout=30.0):
        self.calls.append(("POST", url))
        if not self._auth(headers):
            return 401, {}, json.dumps({"error": "unauthorised"})
        if url.endswith("/reports"):
            self.reports.setdefault(payload["message_id"], payload)
            return 200, {}, json.dumps({"message_id": payload["message_id"], "duplicate": len(self.reports) < 1})
        if url.endswith("/ack"):
            self.acks.add(payload["message_id"])
            return 200, {}, json.dumps({"message_id":payload["message_id"],"acknowledged":True,"duplicate":False})
        return 400, {}, json.dumps({"error": "bad"})

    def review_reply(self, message_id, reply_to, body):
        self.reviews[message_id] = {"body": body, "reply_to": reply_to}


class TestRelayAdapter(Base):
    def test_outbound_submit_poll_ack_roundtrip(self):
        fake = FakeRelay()
        client = RelayClient("https://relay.example", "prg-1", token_env="RELAY_TOK",
                             env={"RELAY_TOK": "relay-token"}, http_get=fake.get, http_post=fake.post)
        adapter = RelayAdapter(client)
        body = json.dumps({"verdict": "revise", "summary": "s", "findings": [], "instructions": []})
        fake.review_reply("relay-msg-1", "m-1", body)

        r = adapter.send({"message_id": "m-1", "cycle_id": "c-1", "idempotency_key": "k-1",
                          "kind": "engineering_report", "body": {"report": 1}})
        self.assertTrue(r.ok)
        self.assertEqual(r.status, STATUS_OK)
        r2 = adapter.send({"message_id": "m-1", "cycle_id": "c-1", "idempotency_key": "k-1",
                           "kind": "engineering_report", "body": {"report": 1}})
        self.assertTrue(r2.ok)
        self.assertEqual(len(fake.reports), 1)  # idempotent by message_id
        # token never appears in receipts or capability descriptions
        self.assertNotIn("relay-token", json.dumps(r.as_dict()))
        self.assertNotIn("relay-token", json.dumps(adapter.capabilities()))

        inbox = adapter.poll()
        self.assertEqual(len(inbox), 1)
        self.assertEqual(inbox[0].external_id, "relay-msg-1")
        self.assertEqual(inbox[0].reply_to, "m-1")
        # until acknowledged the relay keeps returning the item; the bridge's
        # inbound dedupe (transport+external_id) is what prevents double work
        again = adapter.poll()
        self.assertEqual([m.external_id for m in again], ["relay-msg-1"])
        ack = adapter.ack("relay-msg-1")
        self.assertTrue(ack["ok"])
        self.assertEqual(adapter.poll(), [])

    def test_missing_token_maps_to_auth_required(self):
        fake = FakeRelay()
        client = RelayClient("https://relay.example", "prg-1", env={},
                             http_get=fake.get, http_post=fake.post)
        adapter = RelayAdapter(client)
        r = adapter.send({"message_id": "m", "cycle_id": "c", "idempotency_key": "k",
                          "kind": "engineering_report", "body": {"report":1}})
        self.assertFalse(r.ok)
        self.assertEqual(r.status, STATUS_AUTH_REQUIRED)

    def test_transport_failure_is_retryable(self):
        def boom(*a, **k):
            raise OSError("network down")
        client = RelayClient("https://relay.example", "p", env={"X": "y"},
                             http_get=boom, http_post=boom)
        res = client.get_pending_review()
        self.assertFalse(res["ok"])
        self.assertTrue(res["retryable"])
        self.assertEqual(res["error"], "TRANSPORT_ERROR")

    def test_plain_http_base_url_refused(self):
        with self.assertRaises(ValueError):
            RelayClient("http://insecure.example", "p")


if __name__ == "__main__":
    unittest.main(verbosity=2)
