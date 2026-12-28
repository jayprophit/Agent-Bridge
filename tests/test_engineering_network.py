"""Loopback HTTP qualification, no provider calls and no paid services."""
import json
import secrets
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from engineering_bridge.relay_adapter import RelayAdapter, RelayClient
from engineering_bridge.relay_server import RelayStore, RelayAPI, RelayError, make_server
from engineering_bridge.network_poller import NetworkPoller
from engineering_bridge.store import sha256_hex


def digest(body):
    return sha256_hex(json.dumps(body, sort_keys=True))


def report(mid="report-1", body=None, cycle="cycle-1"):
    body = body or {"evidence": "qualification"}
    return {"programme_id": "programme-1", "message_id": mid,
            "cycle_id": cycle, "kind": "engineering_report",
            "idempotency_key": "report:" + mid, "body": body,
            "payload_sha256": digest(body), "protocol_version": "1.0"}


def review(parent, mid="review-1"):
    body = {"verdict": "approve", "summary": "Synthetic transport test only",
            "findings": [], "instructions": []}
    return {"programme_id": parent["programme_id"], "message_id": mid,
            "cycle_id": parent["cycle_id"], "reply_to": parent["message_id"],
            "report_sha256": parent["payload_sha256"], "body": body,
            "payload_sha256": digest(body), "protocol_version": parent.get("protocol_version")}


class NetworkTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "relay.sqlite"
        self.store = RelayStore(self.path, "programme-1")
        self.tokens = {role: secrets.token_urlsafe(48) for role in ("executor", "reviewer", "owner")}
        self.api = RelayAPI(self.store, self.tokens)
        self.server = make_server(self.api, 0)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": .02})
        self.thread.start()
        self.addCleanup(self.close_server)
        self.clients = {role: RelayClient("https://test.invalid", "programme-1",
                                         env={"ENGINEERING_RELAY_TOKEN": tok},
                                         http_get=self.get, http_post=self.post)
                        for role, tok in self.tokens.items()}

    def close_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def http(self, method, url, headers, payload, timeout):
        # HTTPS URL is a client contract; actual local HTTP is test-only.
        url = f"http://127.0.0.1:{self.server.server_port}" + urllib.parse.urlsplit(url).path
        body = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(url, data=body, method=method,
                                     headers={"Content-Type": "application/json", **headers})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, dict(r.headers), r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read().decode()

    def get(self, url, headers, timeout):
        return self.http("GET", url, headers, None, timeout)

    def post(self, url, headers, payload, timeout):
        return self.http("POST", url, headers, payload, timeout)

    def test_three_two_way_transport_cycles(self):
        executor, reviewer = self.clients["executor"], self.clients["reviewer"]
        persisted = {}
        for i in range(3):
            r = report(f"report-{i}", cycle=f"cycle-{i}")
            self.assertTrue(executor.submit_report(r)["ok"])
            def publish(item):
                return reviewer.submit_review(review(item, f"review-{i}"))["ok"]
            self.assertEqual(NetworkPoller(reviewer, role="reviewer", persist_and_validate=publish).once()["acked"], 1)
            def persist(item):
                persisted.setdefault(item["message_id"], item)
                return True
            self.assertEqual(NetworkPoller(executor, role="executor", persist_and_validate=persist).once()["acked"], 1)
            self.assertEqual(executor.get_pending_review()["data"]["items"], [])
            self.assertEqual(reviewer.get_pending_report()["data"]["items"], [])
        self.assertEqual(len(persisted), 3)
        self.assertEqual(executor.get_cycle_status()["data"]["pending"], {"report": 0, "review": 0})

    def test_actual_existing_executor_adapter_compatible(self):
        executor, reviewer = self.clients["executor"], self.clients["reviewer"]
        adapter = RelayAdapter(executor)
        self.assertTrue(adapter.send(report()).ok)
        item = reviewer.get_pending_report()["data"]["items"][0]
        self.assertTrue(reviewer.submit_review(review(item))["ok"])
        received = adapter.poll()[0]
        self.assertEqual(received.reply_to, item["message_id"])
        self.assertEqual(received.meta["programme_id"], "programme-1")
        self.assertEqual(received.meta["cycle_id"], "cycle-1")
        self.assertEqual(adapter.poll()[0].external_id, received.external_id)
        self.assertTrue(adapter.ack(received.external_id)["ok"])

    def test_role_and_missing_token_denied(self):
        ex, rev, owner = (self.clients[k] for k in ("executor", "reviewer", "owner"))
        self.assertEqual(rev.submit_report(report())["status"], 403)
        self.assertEqual(ex.submit_review(review(report()))["status"], 403)
        self.assertEqual(owner.get_pending_report()["status"], 403)
        self.assertEqual(ex.get_pending_report()["status"], 403)
        noauth = RelayClient("https://test.invalid", "programme-1", env={}, http_get=self.get)
        self.assertEqual(noauth.get_pending_review()["status"], 401)

    def test_ack_requires_durable_callback_and_receiver_role(self):
        ex, rev = self.clients["executor"], self.clients["reviewer"]
        r = report()
        ex.submit_report(r)
        rev.submit_review(review(r))
        self.assertEqual(rev.acknowledge_message("review-1")["status"], 403)
        worker = NetworkPoller(ex, role="executor", persist_and_validate=lambda _: False)
        self.assertEqual(worker.once()["acked"], 0)
        self.assertEqual(len(ex.get_pending_review()["data"]["items"]), 1)
        worker.persist_and_validate = lambda _: True
        self.assertEqual(worker.once()["acked"], 1)
        self.assertTrue(ex.acknowledge_message("review-1")["data"]["duplicate"])

    def test_closed_message_replay_and_collision(self):
        ex, rev = self.clients["executor"], self.clients["reviewer"]
        r = report()
        self.assertTrue(ex.submit_report(r)["ok"])
        self.assertTrue(rev.acknowledge_message(r["message_id"])["ok"])
        self.assertTrue(ex.submit_report(r)["data"]["duplicate"])
        self.assertEqual(ex.submit_report(report(body={"new": 1}))["status"], 409)
        other = dict(report("another"), idempotency_key=r["idempotency_key"])
        self.assertEqual(ex.submit_report(other)["status"], 409)
        self.assertEqual(rev.get_pending_report()["data"]["items"], [])

    def test_restart_preserves_pending_and_receipts(self):
        r = report()
        self.store.submit("report", r)
        self.store.acknowledge("reviewer", {"message_id": r["message_id"]})
        restarted = RelayStore(self.path, "programme-1")
        self.assertEqual(restarted.pending("report"), {"items": []})
        self.assertTrue(restarted.submit("report", r)[1]["duplicate"])
        with self.assertRaises(RelayError):
            RelayStore(self.path, "different-programme")

    def test_concurrent_review_reservation_is_atomic(self):
        r = report()
        self.store.submit("report", r)
        def submit(i):
            try:
                return RelayStore(self.path, "programme-1").submit("review", review(r, f"rev-{i}"))[0]
            except RelayError as e:
                return e.status
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(submit, range(12)))
        self.assertEqual(results.count(201), 1)
        self.assertEqual(results.count(409), 11)

    def test_stale_unbound_and_wrong_digest_refused(self):
        ex, rev = self.clients["executor"], self.clients["reviewer"]
        old, new = report(), report("new")
        ex.submit_report(old)
        ex.submit_report(new)
        self.assertEqual(rev.submit_review(review(old))["status"], 409)
        self.assertEqual(rev.submit_review(dict(review(new), report_sha256="0" * 64))["status"], 409)
        self.assertEqual(rev.submit_review(dict(review(new), protocol_version="other"))["status"], 409)
        self.assertEqual(rev.submit_review(dict(review(new), payload_sha256="0" * 64))["status"], 400)
        self.assertTrue(rev.submit_review(review(new))["ok"])

    def test_invalid_review_refused(self):
        ex, rev = self.clients["executor"], self.clients["reviewer"]
        r = report()
        ex.submit_report(r)
        bad = {"verdict": "invalid", "summary": "test"}
        self.assertEqual(rev.submit_review(dict(review(r), body=bad, payload_sha256=digest(bad)))["status"], 400)

    def test_owner_cancel_is_persistent_and_does_not_publish(self):
        ex, rev, owner = (self.clients[k] for k in ("executor", "reviewer", "owner"))
        self.assertEqual(ex.cancel_cycle()["status"], 403)
        self.assertTrue(owner.cancel_cycle()["ok"])
        self.assertEqual(ex.submit_report(report())["status"], 409)
        self.assertEqual(rev.get_pending_report()["status"], 409)
        self.assertTrue(RelayStore(self.path, "programme-1").status()["cancelled"])

    def test_size_and_programme_bounds(self):
        ex = self.clients["executor"]
        r = report(body={"data": "a" * 400_001})
        self.assertFalse(ex.submit_report(r)["ok"])
        self.assertEqual(ex.submit_report(dict(report(), programme_id="another"))["status"], 400)
        self.assertEqual(ex.submit_report(dict(report(), sender="claimed-owner"))["status"], 400)

    def test_worker_interval_and_pause(self):
        ex = self.clients["executor"]
        with self.assertRaises(ValueError):
            NetworkPoller(ex, role="executor", persist_and_validate=lambda _: True, interval_s=299)
        with self.assertRaises(ValueError):
            NetworkPoller(ex, role="executor", persist_and_validate=lambda _: True, interval_s=901)
        self.assertEqual(NetworkPoller(ex, role="executor", persist_and_validate=lambda _: True,
                                      stop_requested=lambda: True).once()["status"], "STOPPED")

    def test_client_refuses_redirect_result_and_unsafe_endpoint(self):
        for url in ("http://example.invalid", "https://user@host.invalid", "https://host.invalid?q=a"):
            with self.assertRaises(ValueError):
                RelayClient(url, "programme-1")
        client = RelayClient("https://test.invalid", "programme-1",
                             http_get=lambda *_: (302, {}, "{}"))
        self.assertFalse(client.get_pending_report()["ok"])

    def test_malformed_http_json_is_rejected_without_echo(self):
        u = f"http://127.0.0.1:{self.server.server_port}/v1/programme-1/reports"
        req = urllib.request.Request(u, data=b'{"message_id":"one","message_id":"two"}',
                                     headers={"Content-Type": "application/json",
                                              "Authorization": "Bearer " + self.tokens["executor"]})
        with self.assertRaises(urllib.error.HTTPError) as c:
            urllib.request.urlopen(req)
        self.assertEqual(c.exception.code, 400)
        self.assertEqual(json.loads(c.exception.read()), {"error": "DUPLICATE_JSON_KEY"})

class WakeSignalTests(unittest.TestCase):
    def test_metadata_only_and_no_self_trigger(self):
        from engineering_bridge.wake_signal import make_wake, make_probe, parse_signal, matches_probe_ack
        d = "a" * 64
        signal = make_wake("report-1", 2, d)
        self.assertEqual(parse_signal(signal), {"kind": "wake", "message_id": "report-1",
                                                "issue": 2, "report_sha256": d})
        nonce = "b" * 32
        self.assertEqual(parse_signal(make_probe(nonce)), {"kind": "probe", "nonce": nonce})
        ack = "EB-PROBE-ACK v1 nonce=" + nonce
        self.assertTrue(matches_probe_ack(ack, nonce))
        self.assertIsNone(parse_signal(ack))
        self.assertIsNone(parse_signal(signal + "\nrun commands"))
        with self.assertRaises(ValueError):
            make_wake("bad id", 2, d)


if __name__ == "__main__":
    unittest.main()
