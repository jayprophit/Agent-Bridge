"""Stage 109C-P2 tests: Agent-Bridge bounded capability proxy (no generic forwarder)."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import capability_proxy as cp

UPSTREAM_TOKEN = "upstream-secret-token-value"
CLIENT_TOKEN = "client-token-engineering"
SCOPED_TOKEN = "client-token-discover-only"
EXPIRED_TOKEN = "client-token-expired"


class FakeUpstream:
    def __init__(self, mode="ok", delay=0.0):
        self.mode = mode
        self.delay = delay
        self.calls = []
        self.effect_path = None
        self.lock = threading.Lock()
        node = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, code, payload):
                raw = json.dumps(payload).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0") or 0)
                body = json.loads(self.rfile.read(length).decode() or "{}")
                with node.lock:
                    node.calls.append({"path": self.path, "auth": self.headers.get("Authorization", ""), "body": body})
                if node.delay:
                    time.sleep(node.delay)
                if self.headers.get("Authorization") != "Bearer " + UPSTREAM_TOKEN:
                    return self._send(403, {"ok": False, "error": {"code": "permission_denied"}})
                if node.effect_path:
                    with open(node.effect_path, "a", encoding="utf-8") as f:
                        f.write("effect\n")
                        f.flush()
                        os.fsync(f.fileno())
                if node.mode == "error":
                    return self._send(500, {"ok": False, "error": {"code": "upstream_boom"}})
                cap = self.path.rsplit("/", 1)[-1]
                self._send(200, {"ok": True, "capability": cap,
                                 "result": {"echo": body.get("payload")},
                                 "evidence_digest": "sha256:" + "a" * 64})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:%d" % self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def _tokens(now):
    return {
        CLIENT_TOKEN: {"capabilities": ["engineering.discover", "engineering.source_read"]},
        SCOPED_TOKEN: {"capabilities": ["engineering.discover"]},
        EXPIRED_TOKEN: {"capabilities": ["engineering.discover"], "expires_at": now - 10},
    }


class CapabilityProxyTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.state_path = os.path.join(self.td.name, "proxy-state.json")
        self.upstream = FakeUpstream()
        self.state = cp.ProxyState(self.state_path, _tokens(time.time()), self.upstream.url,
                                   UPSTREAM_TOKEN, timeout=2.0, max_body=400_000, max_concurrency=4)
        self.server = cp.make_server(self.state)
        self.port = self.server.server_address[1]
        self.base = "http://127.0.0.1:%d" % self.port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.upstream.stop()
        self.td.cleanup()

    def post(self, capability, body, token=CLIENT_TOKEN, raw=None, receipt=False):
        data = raw if raw is not None else json.dumps(body).encode()
        path = "/v1/receipt/" if receipt else "/v1/capability/"
        req = urllib.request.Request(self.base + path + capability, data=data, method="POST",
                                     headers={"Content-Type": "application/json",
                                              **({"Authorization": "Bearer " + token} if token else {})})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode())

    def test_loopback_only_bind_and_health(self):
        with self.assertRaises(ValueError):
            cp.make_server(self.state, host="0.0.0.0")
        with urllib.request.urlopen(self.base + "/health", timeout=5) as r:
            health = json.loads(r.read().decode())
        self.assertTrue(health["ok"])
        self.assertTrue(health["loopback_only"])
        self.assertIn("engineering.discover", health["capabilities"])

    def test_authentication_and_scope_validation(self):
        body = {"payload": {}, "idempotency_key": "k-auth-1"}
        status, out = self.post("engineering.discover", body, token=None)
        self.assertEqual(status, 401)
        status, out = self.post("engineering.discover", body, token="wrong-token")
        self.assertEqual(status, 401)
        status, out = self.post("engineering.discover", body, token=EXPIRED_TOKEN)
        self.assertEqual(status, 403)
        self.assertEqual(out["error"]["code"], "token_expired")
        status, out = self.post("engineering.source_read", {"payload": {"path": "a"}, "idempotency_key": "k-scope"}, token=SCOPED_TOKEN)
        self.assertEqual(status, 403)
        self.assertEqual(out["error"]["code"], "capability_not_allowed")
        status, out = self.post("engineering.shell", {"payload": {}, "idempotency_key": "k-badcap"})
        self.assertEqual(status, 403)
        self.assertEqual(self.upstream.calls, [])
        self.assertEqual(self.state.upstream_calls, 0)

    def test_valid_proxy_call_carries_upstream_token_and_correlation(self):
        status, out = self.post("engineering.discover", {"payload": {"max_files": 5}, "task_id": "T1",
                                                          "idempotency_key": "k-ok-1", "correlation_id": "corr-abc"})
        self.assertEqual(status, 200)
        self.assertTrue(out["ok"])
        self.assertEqual(out["proxy"]["correlation_id"], "corr-abc")
        self.assertEqual(out["proxy"]["service"], "agent-bridge.capability-proxy/v1")
        self.assertEqual(len(self.upstream.calls), 1)
        call = self.upstream.calls[0]
        self.assertEqual(call["auth"], "Bearer " + UPSTREAM_TOKEN)
        self.assertEqual(call["path"], "/capability/engineering.discover")
        self.assertEqual(call["body"]["task_id"], "T1")

    def test_idempotent_duplicate_and_payload_conflict(self):
        body = {"payload": {"max_files": 5}, "idempotency_key": "k-dup-1"}
        s1, o1 = self.post("engineering.discover", body)
        s2, o2 = self.post("engineering.discover", body)
        self.assertEqual(s1, 200)
        self.assertEqual(s2, 200)
        self.assertTrue(o2.get("duplicate_suppressed"))
        self.assertEqual(len(self.upstream.calls), 1)
        s3, o3 = self.post("engineering.discover", {"payload": {"max_files": 6}, "idempotency_key": "k-dup-1"})
        self.assertEqual(s3, 409)
        self.assertEqual(o3["error"]["code"], "conflict")
        self.assertEqual(len(self.upstream.calls), 1)

    def test_concurrent_duplicate_invokes_upstream_once(self):
        self.upstream.delay = 0.3
        body = {"payload": {}, "idempotency_key": "k-conc-1"}
        results = []

        def worker():
            results.append(self.post("engineering.discover", body))

        threads = [threading.Thread(target=worker) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(self.upstream.calls), 1)
        codes = sorted(r[0] for r in results)
        self.assertTrue(codes[0] == 200 and codes[1] in (200, 409), codes)

    def test_restart_recovery_and_uncertain_state_not_replayed(self):
        body = {"payload": {}, "idempotency_key": "k-restart-1"}
        s1, _ = self.post("engineering.discover", body)
        self.assertEqual(s1, 200)
        # simulate a crash while dispatched: craft an uncertain record in a fresh state file
        with open(self.state_path, encoding="utf-8") as fh:
            data = json.load(fh)
        data["records"]["engineering.discover|k-uncertain"] = {
            "state": "dispatched", "payload_sha256": cp._sha(cp._canon({})), "correlation_id": "corr-u"}
        with open(self.state_path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        with open(self.state_path, encoding="utf-8") as f:
            self.state.records = json.load(f)["records"]
        # completed duplicate after "restart" is served from durable state without upstream call
        s2, o2 = self.post("engineering.discover", body)
        self.assertEqual(s2, 200)
        self.assertTrue(o2.get("duplicate_suppressed"))
        self.assertEqual(len(self.upstream.calls), 1)
        # uncertain dispatched record is NOT replayed
        s3, o3 = self.post("engineering.discover", {"payload": {}, "idempotency_key": "k-uncertain"})
        self.assertEqual(s3, 409)
        self.assertEqual(o3["error"]["code"], "reconcile_required")
        self.assertEqual(len(self.upstream.calls), 1)

    def test_upstream_errors_and_timeout_classified(self):
        self.upstream.mode = "error"
        status, out = self.post("engineering.discover", {"payload": {}, "idempotency_key": "k-err-1"})
        self.assertEqual(status, 500)
        self.assertFalse(out["ok"])
        self.upstream.mode = "ok"
        self.upstream.delay = 3.0
        self.state.timeout = 0.5
        status, out = self.post("engineering.discover", {"payload": {}, "idempotency_key": "k-slow-1"})
        self.assertEqual(status, 504)
        self.assertEqual(out["error"]["code"], "upstream_timeout")
        self.state.timeout = 2.0
        self.upstream.delay = 0.0
        # unreachable upstream
        dead = cp.ProxyState(self.state_path, _tokens(time.time()), "http://127.0.0.1:9", UPSTREAM_TOKEN, timeout=0.5)
        st, p = dead.handle("engineering.discover", CLIENT_TOKEN, {"payload": {}, "idempotency_key": "k-dead-1"}, {})
        self.assertEqual(st, 502)
        self.assertEqual(p["error"]["code"], "upstream_unreachable")

    def test_payload_bounds_and_state_never_stores_tokens(self):
        big = {"payload": {"blob": "x" * 500_000}, "idempotency_key": "k-big-1"}
        status, out = self.post("engineering.discover", big)
        self.assertEqual(status, 413)
        self.post("engineering.discover", {"payload": {}, "idempotency_key": "k-state-1"})
        with open(self.state_path, encoding="utf-8") as f:
            stored = f.read()
        for secret in (CLIENT_TOKEN, UPSTREAM_TOKEN, SCOPED_TOKEN, EXPIRED_TOKEN):
            self.assertNotIn(secret, stored)
        status, out = self.post("engineering.discover", {"payload": {}, "idempotency_key": "bad key!"})
        self.assertEqual(status, 400)

    def test_non_200_after_effect_never_replays_even_on_restart(self):
        self.upstream.mode = "error"
        self.upstream.effect_path = os.path.join(self.td.name, "effects.txt")
        body = {"payload": {}, "idempotency_key": "effect-unknown"}
        self.assertEqual(self.post("engineering.discover", body)[0], 500)
        restarted = cp.ProxyState(self.state_path, _tokens(time.time()), self.upstream.url,
                                  UPSTREAM_TOKEN, timeout=2.0)
        status, result = restarted.handle("engineering.discover", CLIENT_TOKEN, body, {})
        self.assertEqual(status, 409)
        self.assertEqual(result["error"]["code"], "reconcile_required")
        with open(self.upstream.effect_path, encoding="utf-8") as f:
            self.assertEqual(f.read(), "effect\n")

    def test_idempotency_binds_caller_and_task_and_agent(self):
        body = {"payload": {"path": "a"}, "idempotency_key": "identity", "task_id": "T1", "agent_id": "A1"}
        self.assertEqual(self.post("engineering.discover", body)[0], 200)
        code, response = self.post("engineering.discover", body, token=SCOPED_TOKEN)
        self.assertEqual(code, 409)
        self.assertNotIn("result", response)
        self.assertEqual(self.post("engineering.discover", dict(body, task_id="T2"))[0], 409)
        self.assertEqual(self.post("engineering.discover", dict(body, agent_id="A2"))[0], 409)
        self.assertEqual(len(self.upstream.calls), 1)

    def test_corrupt_state_fails_closed_instead_of_emptying_authority(self):
        body = {"payload": {}, "idempotency_key": "saved"}
        self.assertEqual(self.post("engineering.discover", body)[0], 200)
        with open(self.state_path, "w", encoding="utf-8") as f:
            f.write("{invalid")
        with self.assertRaises((OSError, ValueError)):
            cp.ProxyState(self.state_path, _tokens(time.time()), self.upstream.url, UPSTREAM_TOKEN)
        with open(self.state_path, encoding="utf-8") as f:
            self.assertEqual(f.read(), "{invalid")

    def test_non_object_payload_is_rejected_not_coerced(self):
        code, _ = self.post("engineering.discover", {"payload": "bad", "idempotency_key": "bad-payload"})
        self.assertEqual(code, 400)
        self.assertEqual(self.upstream.calls, [])

    def test_read_only_receipt_never_dispatches_missing_or_uncertain(self):
        body = {"payload": {}, "idempotency_key": "receipt-1"}
        status, response = self.post("engineering.discover", body, receipt=True)
        self.assertEqual(status, 404)
        self.assertEqual(response["error"]["code"], "receipt_not_found")
        self.assertEqual(len(self.upstream.calls), 0)
        self.assertEqual(self.post("engineering.discover", body)[0], 200)
        status, response = self.post("engineering.discover", body, receipt=True)
        self.assertEqual(status, 200)
        self.assertTrue(response["duplicate_suppressed"])
        self.assertEqual(len(self.upstream.calls), 1)
        self.assertEqual(self.post("engineering.discover", body, token=SCOPED_TOKEN, receipt=True)[0], 409)
        self.upstream.mode = "error"
        uncertain = dict(body, idempotency_key="receipt-2")
        self.assertEqual(self.post("engineering.discover", uncertain)[0], 500)
        self.assertEqual(self.post("engineering.discover", uncertain, receipt=True)[0], 409)
        self.assertEqual(len(self.upstream.calls), 2)

    def test_deleted_initialized_ledger_does_not_recreate(self):
        body = {"payload": {}, "idempotency_key": "deleted"}
        self.assertEqual(self.post("engineering.discover", body)[0], 200)
        os.unlink(self.state_path)
        self.assertEqual(self.post("engineering.discover", body)[0], 500)
        with self.assertRaises(ValueError):
            cp.ProxyState(self.state_path, _tokens(time.time()), self.upstream.url, UPSTREAM_TOKEN)
        self.assertEqual(len(self.upstream.calls), 1)
        self.assertFalse(os.path.exists(self.state_path))

    def test_two_independent_processes_share_single_dispatch_claim(self):
        self.upstream.delay = 0.4
        program = """
import json, sys, time
import capability_proxy as cp
state = cp.ProxyState(sys.argv[1], {"test-token":{"capabilities":["engineering.discover"]}},
                      sys.argv[2], "upstream-secret-token-value", timeout=3.0)
print(json.dumps(state.handle("engineering.discover", "test-token",
                              {"payload":{}, "idempotency_key":"two-processes"}, {})))
"""
        args = [sys.executable, "-c", program, self.state_path, self.upstream.url]
        p1 = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        p2 = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            results = []
            for p in (p1, p2):
                output, errors = p.communicate(timeout=10)
                self.assertEqual(p.returncode, 0, errors)
                results.append(json.loads(output))
            self.assertEqual(len(self.upstream.calls), 1)
            self.assertIn(200, [r[0] for r in results])
            self.assertTrue(all(r[0] in (200, 409) for r in results))
        finally:
            for p in (p1, p2):
                if p.poll() is None:
                    p.kill()
                    p.communicate()

    def test_invalid_json_and_wrong_path(self):
        status, out = self.post("engineering.discover", None, raw=b"{not json")
        self.assertEqual(status, 400)
        req = urllib.request.Request(self.base + "/v1/other", data=b"{}", method="POST",
                                     headers={"Content-Type": "application/json", "Authorization": "Bearer " + CLIENT_TOKEN})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=5)
        self.assertEqual(ctx.exception.code, 404)


if __name__ == "__main__":
    unittest.main()
