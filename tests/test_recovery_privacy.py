"""Recovery and privacy verification on the real chain.

Recovery: interruption at real seams must produce honest states, never
fabricated continuity. A restarted service does not remember in-memory
actions; cancellation wins over execution; deleting an active session is
refused; a gone session reports itself gone.

Privacy: the journal is evidence, not a leak. File contents must never reach
task results, events, exports or errors; paths may appear (they identify the
effect), contents must not. Verified with a canary, not assumed from code
reading.
"""
from __future__ import annotations

import os
import socket
import subprocess
import threading
import time
import unittest

from client import AgentRuntimeClient, ClientError
from runtime import AgentRuntime, RuntimeConfig
from service import serve
from tests.test_actions_intake import IntakeBase


def _shutdown(srv, thread) -> None:
    """Stop a live service: stop the loop, close the socket, join thread."""
    srv.shutdown()
    srv.server_close()
    thread.join(timeout=10)


def _netstat_listeners(output: str, port: int) -> list[str]:
    """LISTENING TCP rows for ``port`` in ``netstat -ano -p tcp`` output."""
    listeners: list[str] = []
    for line in output.splitlines():
        parts = line.split()
        if (len(parts) >= 4 and parts[0].upper() == "TCP"
                and parts[3].upper() == "LISTENING"
                and parts[1].rsplit(":", 1)[-1] == str(port)):
            listeners.append(line.strip())
    return listeners


def _os_listeners(port: int) -> list[str]:
    """Return OS-reported TCP listeners on 127.0.0.1:port (Windows only).

    Windows does not refuse a connect to a closed loopback port: the SYN
    is retried and connect() times out (so connect-refused is not usable
    there). The TCP table is authoritative and independent of TIME_WAIT.
    """
    out = subprocess.run(["netstat", "-ano", "-p", "tcp"],
                         capture_output=True, text=True, timeout=30).stdout
    return _netstat_listeners(out, port)


def _assert_no_listener(test: unittest.TestCase, port: int) -> None:
    """Assert that nothing listens on 127.0.0.1:port.

    A raw bind() is not a valid listener check: after the service closes
    its connections, those 4-tuples sit in TIME_WAIT on the port, and a
    plain bind() (no address reuse) fails with EADDRINUSE on Linux/macOS
    even though no socket is listening.

    On POSIX, a TCP connect to the closed loopback port is refused
    (ConnectionRefusedError) even with TIME_WAIT entries present. On
    Windows a closed loopback port makes connect() time out instead, so
    the OS TCP table is queried for LISTENING sockets on the port.
    """
    if os.name == "nt":
        listeners = _os_listeners(port)
        test.assertEqual(listeners, [],
                         f"a socket is still LISTENING on port {port}")
        return
    deadline = time.monotonic() + 5.0
    last: OSError | None = None
    while time.monotonic() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(1.0)
            try:
                s.connect(("127.0.0.1", port))
            except ConnectionRefusedError:
                return
            except OSError as exc:  # transient: inconclusive, retry
                last = exc
            else:
                test.fail(f"a listener is still accepting on port {port}")
        time.sleep(0.05)
    test.fail(f"port {port} did not refuse connections: {last!r}")


def _assert_released(test: unittest.TestCase, srv, thread, port: int) -> None:
    """The service thread stopped, the socket is closed, nothing listens."""
    test.assertFalse(thread.is_alive(), "service thread did not terminate")
    test.assertEqual(srv.socket.fileno(), -1,
                     "listening socket was not closed")
    _assert_no_listener(test, port)


class TestRestartBoundary(IntakeBase):
    def test_restarted_service_does_not_invent_outcomes(self):
        r = self.act("rc-1", "write", "rc.txt", payload={"content": "v"})
        self.assertEqual(r["outcome"], "SUCCEEDED")
        action_id = "rc-1"
        # kill the service: threads, sessions and the action index die with it
        port = self.svc.port
        _shutdown(self.svc.srv, self.svc.th)
        _assert_released(self, self.svc.srv, self.svc.th, port)
        # a new service over the same workspace knows nothing of the old run
        rt2 = AgentRuntime(RuntimeConfig(
            allowed_workspace_roots=[str(self.svc.tmp)]))
        srv2 = serve(rt2, "127.0.0.1", port)
        th2 = threading.Thread(target=srv2.serve_forever, daemon=True)
        th2.start()
        try:
            c2 = AgentRuntimeClient(f"http://127.0.0.1:{port}")
            with self.assertRaises(ClientError) as ctx:
                c2.action_status(action_id)
            # 404 unknown: honest absence, not a reconstructed success
            self.assertIn("404", str(ctx.exception))
        finally:
            _shutdown(srv2, th2)
        _assert_released(self, srv2, th2, port)
        # world state survived even though the record did not
        self.assertEqual((self.svc.ws / "rc.txt").read_text(), "v")


class TestRestartCycles(IntakeBase):
    def test_repeated_restart_cycles_release_each_listener(self):
        """Consecutive service lifetimes on one port: every shutdown must
        stop the thread, close the listening socket and leave no listener;
        each replacement serves the same workspace and inherits none of the
        earlier lifetimes' in-memory action records."""
        port = self.svc.port
        ws = self.svc.ws
        _shutdown(self.svc.srv, self.svc.th)
        _assert_released(self, self.svc.srv, self.svc.th, port)
        for i in range(4):
            rt = AgentRuntime(RuntimeConfig(
                allowed_workspace_roots=[str(self.svc.tmp)]))
            srv = serve(rt, "127.0.0.1", port)
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                c = AgentRuntimeClient(f"http://127.0.0.1:{port}")
                r = c.submit_action(
                    action_id=f"cycle-{i}", action="write",
                    resource=f"cycle-{i}.txt", workspace=str(ws),
                    payload={"content": f"value-{i}"})
                self.assertEqual(r["outcome"], "SUCCEEDED")
                self.assertEqual((ws / f"cycle-{i}.txt").read_text(),
                                 f"value-{i}")
                # this lifetime knows the effect it performed...
                self.assertEqual(c.action_status(f"cycle-{i}")["outcome"],
                                 "SUCCEEDED")
            finally:
                _shutdown(srv, th)
            _assert_released(self, srv, th, port)
        # ...but a further lifetime inherits none of the earlier records
        rt = AgentRuntime(RuntimeConfig(
            allowed_workspace_roots=[str(self.svc.tmp)]))
        srv = serve(rt, "127.0.0.1", port)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            c = AgentRuntimeClient(f"http://127.0.0.1:{port}")
            for i in range(4):
                with self.assertRaises(ClientError) as ctx:
                    c.action_status(f"cycle-{i}")
                self.assertIn("404", str(ctx.exception))
                self.assertEqual((ws / f"cycle-{i}.txt").read_text(),
                                 f"value-{i}")
        finally:
            _shutdown(srv, th)
        _assert_released(self, srv, th, port)


class TestSessionLifecycleRecovery(IntakeBase):
    external_approvals = True

    def test_cancel_while_waiting_maps_cancelled(self):
        r = self.act("rc-2", "filesystem:write", "cw.txt",
                     approval="ASK_ALL_WRITES", interactive=True,
                     payload={"content": "x"}, wait_ms=5000)
        self.assertEqual(r["outcome"], "WAITING_APPROVAL")
        self.c.cancel(r["session_id"], r["task_id"])
        final = self.wait_outcome("rc-2")
        self.assertEqual(final["outcome"], "CANCELLED")
        self.assertFalse((self.svc.ws / "cw.txt").exists())

    def test_delete_active_session_refused_then_allowed(self):
        r = self.act("rc-3", "filesystem:write", "dl.txt",
                     approval="ASK_ALL_WRITES", interactive=True,
                     payload={"content": "x"}, wait_ms=5000)
        self.assertEqual(r["outcome"], "WAITING_APPROVAL")
        rt = self.svc.rt
        with self.assertRaises(ValueError):
            rt.delete_session(r["session_id"])
        self.c.cancel(r["session_id"], r["task_id"])
        self.wait_outcome("rc-3")
        out = rt.delete_session(r["session_id"])
        self.assertTrue(out["ok"])

    def test_gone_session_reports_itself_gone(self):
        r = self.act("rc-4", "write", "g.txt", payload={"content": "g"})
        self.assertEqual(r["outcome"], "SUCCEEDED")
        self.svc.rt.delete_session(r["session_id"])
        st = self.c.action_status("rc-4")
        self.assertEqual(st["outcome"], "FAILED")
        self.assertIn("gone", st.get("error", ""))


class TestJournalPrivacy(IntakeBase):
    external_approvals = True

    def test_file_contents_never_reach_results_events_or_errors(self):
        canary = "CANARY-PRIVATE-CONTENT-9f8e7d6c5b4a"
        r = self.act("pv-1", "write", "secret.txt",
                     payload={"content": canary})
        self.assertEqual(r["outcome"], "SUCCEEDED")
        sid, tid = r["session_id"], r["task_id"]
        blobs: list[str] = [str(r)]
        blobs.append(str(self.c.export(sid, tid)))
        blobs.append(str(self.c.events(sid)))
        blobs.append(str(self.c.manifest(sid)))
        blobs.append(str(self.c.scorecard(sid)))
        blobs.append(str(self.c.timeline(sid)))
        blobs.append(str(self.c.session_status(sid)))
        for blob in blobs:
            self.assertNotIn(canary, blob,
                             "file content leaked into readable state")
        # paths identify effects and are expected to appear
        self.assertIn("secret.txt", blobs[1])

    def test_denied_content_boundary(self):
        # Decided boundary, measured not assumed:
        # - the live approval.requested event MUST carry the content (the
        #   human decider cannot judge an action they cannot see);
        # - nothing persisted to disk may carry it (denial must not become
        #   storage): memory/session.json redacts payloads to digests;
        # - results, exports, manifests, scorecards, timelines and errors
        #   never carry it (verified in the companion passing test).
        canary = "CANARY-DENIED-CONTENT-1a2b3c4d5e6f"
        r = self.act("pv-2", "filesystem:write", "denied-secret.txt",
                     approval="ASK_ALL_WRITES", interactive=True,
                     payload={"content": canary}, wait_ms=5000)
        self.assertEqual(r["outcome"], "WAITING_APPROVAL")
        requested = [e for e in self.c.events(r["session_id"])["events"]
                     if e.get("event") == "approval.requested"]
        self.assertTrue(requested, "no approval was ever requested")
        self.assertIn(canary, str(requested),
                      "the approver must see what they are deciding")
        self.c.deny(r["session_id"], r["approval_id"])
        final = self.wait_outcome("pv-2")
        self.assertEqual(final["outcome"], "DENIED")
        mem = self.svc.ws / ".bridge" / "memory" / "session.json"
        self.assertTrue(mem.exists(), "session memory was not persisted")
        persisted = mem.read_text(encoding="utf-8")
        self.assertNotIn(canary, persisted,
                         "denied content persisted to disk")
        # continuity survives redaction: the denial is still recorded, with
        # the decision, the target and a content digest, not the bytes
        self.assertIn("denied-secret.txt", persisted)
        self.assertIn("APPROVAL_DENIED", persisted)


class TestPersistedRedaction(unittest.TestCase):
    def test_payload_values_become_digests(self):
        from memory import redact_persisted
        out = redact_persisted(
            {"action": "write", "path": "a.txt", "content": "secret-bytes"})
        self.assertEqual(out["action"], "write")
        self.assertEqual(out["path"], "a.txt")
        self.assertNotIn("secret-bytes", str(out))
        digest = out["content"]["sha256"]
        self.assertRegex(digest, r"^[0-9a-f]{64}$")

    def test_digests_preserve_equality(self):
        from memory import redact_persisted
        a = redact_persisted({"content": "same"})
        b = redact_persisted({"content": "same"})
        c = redact_persisted({"content": "different"})
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)

    def test_nested_and_list_values_redacted(self):
        from memory import redact_persisted
        out = redact_persisted(
            {"edits": [{"old": "x", "new": "y"}], "action": "patch"})
        self.assertNotIn("x", str(out["edits"]))
        self.assertEqual(out["action"], "patch")

    def test_non_payload_keys_untouched(self):
        from memory import redact_persisted
        out = redact_persisted(
            {"action": "write", "path": "a.txt", "decision": "deny",
             "reason": "human said no", "command": "pytest -q"})
        self.assertEqual(out["decision"], "deny")
        self.assertEqual(out["reason"], "human said no")
        self.assertEqual(out["command"], "pytest -q")


if __name__ == "__main__":
    unittest.main()
