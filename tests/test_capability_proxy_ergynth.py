"""Real Agent-Bridge proxy to pinned Ergynth capability service."""
import json
import os
from pathlib import Path
import queue
import secrets
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

import capability_proxy as cp

ERGYNTH = os.environ.get("ERGYNTH_CHECKOUT")


@unittest.skipUnless(ERGYNTH, "explicit pinned Ergynth checkout required")
class RealErgynthProxy(unittest.TestCase):
    def test_live_edit_and_durable_exact_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "workspace"
            root.mkdir()
            src = root / "src"
            src.mkdir()
            target = src / "example.py"
            target.write_text("VALUE = 1\n", encoding="utf-8")
            upstream_token, client_token = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
            service = Path(ERGYNTH).resolve() / "tools" / "ergynth_capability_server.py"
            proc = subprocess.Popen(
                [sys.executable, str(service), "--root", str(root)],
                env={**os.environ, "ERG_CAP_TOKEN": upstream_token},
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                ready = queue.Queue()
                threading.Thread(target=lambda: ready.put(proc.stdout.readline()), daemon=True).start()
                line = ready.get(timeout=15)
                self.assertTrue(line.startswith("READY "), line)
                upstream = "http://127.0.0.1:" + line.split()[1]
                state_path = str(Path(tmp) / "ledger.json")
                tokens = {client_token: {"capabilities": ["engineering.implement"]}}
                state = cp.ProxyState(state_path, tokens, upstream, upstream_token)
                proxy = cp.make_server(state)
                thread = threading.Thread(target=proxy.serve_forever, daemon=True)
                thread.start()
                body = {"payload": {"edits": [{"path": "src/example.py", "find": "VALUE = 1",
                                                "replace": "VALUE = 11"}], "allowed_paths": ["src"]},
                        "task_id": "real-task", "agent_id": "qualification-worker",
                        "idempotency_key": "real-effect-1"}
                def send(server, path, request):
                    url = "http://127.0.0.1:%d/v1/%s/engineering.implement" % (server.server_port, path)
                    req = urllib.request.Request(url, data=json.dumps(request).encode(),
                                                 headers={"Authorization": "Bearer " + client_token,
                                                          "Content-Type": "application/json"})
                    try:
                        with urllib.request.urlopen(req, timeout=10) as res:
                            return res.status, json.load(res)
                    except urllib.error.HTTPError as e:
                        with e:
                            return e.code, json.load(e)
                try:
                    self.assertEqual(send(proxy, "receipt", body)[0], 404)
                    self.assertEqual(target.read_text(), "VALUE = 1\n")
                    code, response = send(proxy, "capability", body)
                    self.assertEqual(code, 200, response)
                    self.assertTrue(response["ok"])
                    self.assertEqual(response["task_id"], "real-task")
                    self.assertEqual(response["result"]["changed"][0]["path"], "src/example.py")
                    self.assertEqual(target.read_text(), "VALUE = 11\n")
                    self.assertEqual(state.upstream_calls, 1)
                finally:
                    proxy.shutdown()
                    proxy.server_close()
                    thread.join(5)
                # A second process-equivalent state actually opens the durable file.
                reopened = cp.ProxyState(state_path, tokens, upstream, upstream_token)
                proxy = cp.make_server(reopened)
                thread = threading.Thread(target=proxy.serve_forever, daemon=True)
                thread.start()
                try:
                    code, receipt = send(proxy, "receipt", body)
                    self.assertEqual(code, 200, receipt)
                    self.assertTrue(receipt["duplicate_suppressed"])
                    self.assertEqual(receipt["evidence_digest"], response["evidence_digest"])
                    self.assertEqual(send(proxy, "capability", body)[0], 200)
                    self.assertEqual(send(proxy, "receipt", dict(body, task_id="another-task"))[0], 409)
                    self.assertEqual(reopened.upstream_calls, 0)
                    self.assertEqual(target.read_text(), "VALUE = 11\n")
                finally:
                    proxy.shutdown()
                    proxy.server_close()
                    thread.join(5)
            finally:
                proc.terminate()
                try:
                    proc.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.communicate()
