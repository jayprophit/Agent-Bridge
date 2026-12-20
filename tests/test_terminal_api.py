"""Terminal service-route tests (live loopback HTTP, safe commands)."""
import json
import tempfile
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def _api(port, method, path, body=None):
    # Ordinary GET/DELETE requests carry no request body. The previous helper
    # always sent b"{}" with Content-Length: 2 even on GET; GET routes never
    # consume a request body, so the HTTP/1.0 Connection: close server could
    # close with unread bytes queued in the receive buffer (TCP reset), which
    # on Windows surfaced as ConnectionAbortedError [WinError 10053]
    # (CI run 50600893550). POST/PUT/PATCH keep their JSON bodies, and an
    # explicitly supplied body is still honoured for any method.
    if body is not None:
        data = json.dumps(body).encode("utf-8")
    elif method.upper() in ("POST", "PUT", "PATCH"):
        data = b"{}"
    else:
        data = None
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", data=data, method=method,
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


import urllib.error  # noqa: E402  (kept after helper for readability)


class TerminalRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from runtime import AgentRuntime, RuntimeConfig
        from service import serve
        cls.tmp = Path(tempfile.mkdtemp(prefix="v10_termapi_"))
        cls.rt = AgentRuntime(RuntimeConfig(
            allowed_workspace_roots=[str(cls.tmp)]))
        cls.srv = serve(cls.rt, "127.0.0.1", 0)
        cls.port = cls.srv.server_address[1]
        cls.th = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.th.start()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.srv.shutdown()
            cls.srv.server_close()
        except Exception:
            pass
        import shutil
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_create_list_get(self):
        code, created = _api(self.port, "POST", "/v1/terminal/sessions", {})
        self.assertEqual(code, 201)
        sid = created["session_id"]
        code, listed = _api(self.port, "GET", "/v1/terminal/sessions")
        self.assertEqual(code, 200)
        self.assertTrue(any(s["session_id"] == sid
                            for s in listed["sessions"]))
        code, got = _api(self.port, "GET", f"/v1/terminal/sessions/{sid}")
        self.assertEqual(code, 200)
        self.assertEqual(got["session_id"], sid)
        code, _ = _api(self.port, "GET", "/v1/terminal/sessions/term-missing")
        self.assertEqual(code, 404)

    def test_exec_and_policy_deny(self):
        code, created = _api(self.port, "POST", "/v1/terminal/sessions", {})
        sid = created["session_id"]
        code, res = _api(self.port, "POST",
                         f"/v1/terminal/sessions/{sid}/exec",
                         {"command": "python --version", "origin": "agent"})
        self.assertEqual(code, 200)
        self.assertTrue(res["ok"])
        self.assertIn("Python", res["stdout"])
        self.assertEqual(res["origin"], "agent")
        code, denied = _api(self.port, "POST",
                            f"/v1/terminal/sessions/{sid}/exec",
                            {"command": "format F:"})
        self.assertEqual(code, 200)
        self.assertFalse(denied["ok"])
        self.assertIn("POLICY_DENIED", denied["error"])
        code, missing = _api(self.port, "POST",
                             "/v1/terminal/sessions/term-missing/exec",
                             {"command": "echo hi"})
        self.assertEqual(code, 404)
        code, bad = _api(self.port, "POST",
                         f"/v1/terminal/sessions/{sid}/exec", {})
        self.assertEqual(code, 400)

    def test_cancel_idle(self):
        code, created = _api(self.port, "POST", "/v1/terminal/sessions", {})
        sid = created["session_id"]
        code, res = _api(self.port, "POST",
                         f"/v1/terminal/sessions/{sid}/cancel")
        self.assertEqual(code, 200)
        self.assertEqual(res["state"], "NOT_RUNNING")

    def test_schema_lists_terminal(self):
        code, schema = _api(self.port, "GET", "/v1/schema")
        self.assertEqual(code, 200)
        paths = [r["path"] for r in schema["routes"]]
        self.assertIn("/v1/terminal/sessions", paths)
        self.assertIn("/v1/terminal/sessions/{id}/exec", paths)


class TerminalHttpFramingTests(unittest.TestCase):
    """Request framing: GET carries no body, POST bodies stay intact."""

    def setUp(self):
        self.recorded = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def _handle(self):
                n = int(self.headers.get("Content-Length", "0") or 0)
                raw = self.rfile.read(n) if n else b""
                outer.recorded.append({
                    "method": self.command,
                    "path": self.path,
                    "content_length": self.headers.get("Content-Length"),
                    "body": raw,
                })
                payload = json.dumps({"ok": True,
                                      "method": self.command}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            do_GET = do_POST = do_PUT = do_PATCH = _handle

            def log_message(self, *a):
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.srv.daemon_threads = True
        self.port = self.srv.server_address[1]
        self.th = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.th.start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.th.join(timeout=10)

    def test_get_requests_send_no_body_or_content_length(self):
        code, payload = _api(self.port, "GET", "/v1/terminal/sessions")
        self.assertEqual(code, 200)
        self.assertTrue(payload["ok"])
        rec = self.recorded[-1]
        self.assertEqual(rec["method"], "GET")
        self.assertEqual(rec["body"], b"")
        self.assertIsNone(rec["content_length"])

    def test_post_requests_preserve_their_bodies(self):
        code, _ = _api(self.port, "POST",
                       "/v1/terminal/sessions/term-x/exec",
                       {"command": "echo hi", "origin": "agent"})
        self.assertEqual(code, 200)
        rec = self.recorded[-1]
        self.assertEqual(rec["method"], "POST")
        self.assertEqual(json.loads(rec["body"].decode("utf-8")),
                         {"command": "echo hi", "origin": "agent"})
        code, _ = _api(self.port, "POST", "/v1/terminal/sessions", {})
        self.assertEqual(json.loads(self.recorded[-1]["body"].decode("utf-8")), {})

    def test_explicit_body_is_honoured_for_other_methods(self):
        code, _ = _api(self.port, "GET", "/probe", {"explicit": True})
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(self.recorded[-1]["body"].decode("utf-8")),
                         {"explicit": True})

    def test_production_client_get_sends_no_body(self):
        from client import AgentRuntimeClient
        c = AgentRuntimeClient(f"http://127.0.0.1:{self.port}")
        res = c.schema()
        self.assertTrue(res["ok"])
        rec = self.recorded[-1]
        self.assertEqual(rec["method"], "GET")
        self.assertEqual(rec["body"], b"")
        self.assertIsNone(rec["content_length"])


class TerminalConnectionShutdownTests(unittest.TestCase):
    """Real terminal service: clean close when no unread body remains."""

    @classmethod
    def setUpClass(cls):
        from runtime import AgentRuntime, RuntimeConfig
        from service import serve
        cls.tmp = Path(tempfile.mkdtemp(prefix="v10_termframe_"))
        cls.rt = AgentRuntime(RuntimeConfig(
            allowed_workspace_roots=[str(cls.tmp)]))
        cls.srv = serve(cls.rt, "127.0.0.1", 0)
        cls.port = cls.srv.server_address[1]
        cls.th = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.th.start()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.srv.shutdown()
            cls.srv.server_close()
            cls.th.join(timeout=10)
        except Exception:
            pass
        import shutil
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _raw(self, method, path, body=b""):
        import socket
        s = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        head = (f"{method} {path} HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{self.port}\r\n"
                "Content-Type: application/json\r\n")
        if body:
            head += f"Content-Length: {len(body)}\r\n"
        s.sendall((head + "Connection: close\r\n\r\n").encode() + body)
        chunks = []
        err = None
        try:
            while True:
                chunk = s.recv(4096)
                if not chunk:
                    break
                chunks.append(chunk)
        except OSError as exc:
            err = exc
        finally:
            s.close()
        return b"".join(chunks), err

    def test_get_without_body_closes_cleanly(self):
        raw, err = self._raw("GET", "/v1/terminal/sessions")
        self.assertIsNone(err)
        self.assertTrue(raw.startswith(b"HTTP/1.0 200"), raw[:40])
        head, _, body = raw.partition(b"\r\n\r\n")
        lower = head.lower()
        self.assertIn(b"content-length:", lower)
        length = int(lower.split(b"content-length:", 1)[1]
                     .split(b"\r\n", 1)[0].strip())
        self.assertEqual(len(body), length)

    def test_post_with_body_is_consumed_and_closes_cleanly(self):
        raw, err = self._raw("POST", "/v1/terminal/sessions", b"{}")
        self.assertIsNone(err)
        self.assertTrue(raw.startswith(b"HTTP/1.0 201"), raw[:40])


if __name__ == "__main__":
    unittest.main()
