import json
import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from integrations.matcalc_client import MatcalcClient, MatcalcBridgeError


class Handler(BaseHTTPRequestHandler):
    token = "unit-token"
    def log_message(self, *a): pass
    def _send(self, status, obj):
        b = json.dumps(obj).encode(); self.send_response(status)
        self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b)))
        self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        if self.headers.get("Authorization") != "Bearer " + self.token:
            return self._send(401, {"ok": False, "error": "unauthorized"})
        self._send(200, {"ok": True, "calculations": ["cubic_density"], "evidence_class": "calculated"})
    def do_POST(self):
        if self.headers.get("Authorization") != "Bearer " + self.token:
            return self._send(401, {"ok": False, "error": "unauthorized"})
        n = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(n))
        if body.get("calculation") == "bad":
            return self._send(400, {"ok": False, "error": "unsupported_calculation"})
        self._send(200, {"ok": True, "result": {"evidenceClass": "calculated", "densityKgM3": 2329.0}})


class TestMatcalcClient(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = "http://127.0.0.1:%d" % cls.server.server_address[1]
    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown(); cls.server.server_close()

    def test_auth_capabilities_and_calculation(self):
        c = MatcalcClient(self.url, "unit-token")
        self.assertIn("cubic_density", c.capabilities()["calculations"])
        out = c.calculate("cubic_density", {})
        self.assertEqual(out["result"]["evidenceClass"], "calculated")
        with self.assertRaises(MatcalcBridgeError):
            c.calculate("bad", {})
        with self.assertRaises(MatcalcBridgeError):
            MatcalcClient(self.url, "wrong").capabilities()
        with self.assertRaises(MatcalcBridgeError):
            MatcalcClient("ftp://bad", "x")


if __name__ == "__main__":
    unittest.main()
