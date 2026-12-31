"""Real TLS and SQLite cross-repository qualification (explicit checkout)."""
import ast
import hashlib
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


class BoundedLocalFixtureHooks:
    """Actual disposable implementation/test artifacts; synthetic reviewer only."""

    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir()
        self.written = []

    def execute(self, task):
        if task["op"] != "develop" or not task["task_id"].replace("-","").isalnum():
            return {"ok":False,"error":"fixture only accepts the bounded develop task"}
        name = task["task_id"] + ".py"
        path = self.root / name
        source = ("# fixture task " + task["task_id"] + "\n"
                  "def normalize(value):\n    return '+'.join(value.strip().split())\n")
        with path.open("x",encoding="utf-8") as handle:
            handle.write(source)
        self.written.append(name)
        return {"ok":True,"integrated":True,"artifact":name,
                "digest":hashlib.sha256(path.read_bytes()).hexdigest(),"fixture_only":True}

    def verify(self, task, outcome):
        path=self.root/outcome["artifact"]
        command=("import hashlib,runpy,sys; p=sys.argv[1]; "
                 "assert hashlib.sha256(open(p,'rb').read()).hexdigest()==sys.argv[2]; "
                 "f=runpy.run_path(p)['normalize']; "
                 "assert f(' a  b ')=='a+b'; assert f('   ')==''")
        checked=subprocess.run([sys.executable,"-I","-B","-c",command,str(path),outcome["digest"]],
                               cwd=self.root,capture_output=True,timeout=5,check=False)
        return {"ok":checked.returncode==0,"executed":3,"fixture_only":True,
                "artifact_digest":outcome["digest"],"failures":[] if checked.returncode==0 else ["local fixture failed"]}

    def independent_review(self, task, outcome):
        raw=(self.root/outcome["artifact"]).read_bytes()
        tree=ast.parse(raw)
        valid=hashlib.sha256(raw).hexdigest()==outcome["digest"] and len(tree.body)==1
        # This is deliberately a local test role, not an independent human or AI.
        return {"ok":valid,"reviewer":"synthetic-fixture-reviewer","simulated":True,
                "findings":[] if valid else ["fixture bytes differ"]}

    def security_scan(self, task, outcome):
        tree=ast.parse((self.root/outcome["artifact"]).read_bytes())
        safe=not any(isinstance(node,(ast.Import,ast.ImportFrom)) for node in ast.walk(tree))
        return {"ok":safe,"fixture_static_only":True,"findings":[] if safe else ["unexpected import"]}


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

    def client(self, name, *, cert=True, version=2, paged=False):
        return CommClient(self.url, identity=name, token_env="TEST_COMM_" + name.upper(),
                          key_refs={"k0": "TEST_COMM_SIGN"}, ca_file=self.cert if cert else None,
                          signature_version=version, paged_inbox=paged)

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

    def test_three_actual_fixture_build_test_report_cycles_over_tls(self):
        """Real local source files and subprocess checks through real signed wire.

        Reviewer role is synthetic; no publication, real user task, or independent
        functional acceptance is implied.
        """
        self.pi=self.client("pi",paged=True)
        self.adapter=CommReviewTransport(self.store,self.pid,self.pi,reviewer="kai")
        self.registry.register(self.adapter)
        self.bridge.configure(self.pid,max_cycles=3)
        hooks=BoundedLocalFixtureHooks(Path(self.tmp.name)/"actual-fixture-builds")

        def read_exact_report():
            outgoing=self.kai.inbox()["messages"]
            self.assertEqual(len(outgoing),1)
            row=outgoing[0]
            self.assertTrue(self.kai.verify(row,sender="pi",act="REPORT"))
            self.assertEqual(row["message_id"],self.report["message_id"])
            self.assertTrue(self.kai.ack(row["message_id"],expected_signature=row["signature"]))
            return row["payload"]["body"]

        for index in range(3):
            read_exact_report()
            command=self.review("build-cycle-"+str(index))
            command["body"]["instructions"]=[{"op":"develop","title":"Build local fixture "+str(index),
                                               "description":"Build a fixed disposable normalization fixture","priority":5}]
            self.assertTrue(self.kai.send(recipient="pi",act="RESPOND",payload=command))
            first=self.bridge.run_cycle(self.pid,hooks=hooks)
            self.assertEqual(first["stopped"],"AWAITING_REVIEW",first)
            current=self.bridge.current_cycle(self.pid)
            self.report=self.store.row("messages","message_id",current["report_message_id"])
            report_body=read_exact_report()
            self.assertEqual(report_body["tests"]["passed"],1)
            self.assertEqual(report_body["tasks"][0]["status"],"verified")
            self.assertTrue(report_body["tasks"][0]["evidence_sha256"])
            self.assertIsNone(report_body["tasks"][0]["commit_sha"])
            final=self.review("approve-cycle-"+str(index))
            final["body"].update(verdict="approve",instructions=[],summary="Synthetic approval after actual fixture checks")
            self.assertTrue(self.kai.send(recipient="pi",act="RESPOND",payload=final))
            out=self.bridge.run_cycle(self.pid,hooks=hooks)
            self.assertEqual(self.store.get_setting(self.pid,"completed_cycles",0),index+1,out)
            if index<2:
                self.assertEqual(out["stopped"],"AWAITING_REVIEW")
                current=self.bridge.current_cycle(self.pid)
                self.cycle=current["cycle_id"]
                self.report=self.store.row("messages","message_id",current["report_message_id"])
            else:
                self.assertEqual(out["stopped"],"MAX_CYCLES",out)
        self.assertEqual(len(hooks.written),3)
        self.assertEqual(len(set(hooks.written)),3)
        self.assertEqual(len(self.store.rows("cycles","status='complete'")),3)
        self.assertEqual(len(self.store.rows("tasks","status='verified'")),3)
        self.assertEqual(len(self.store.rows("inbound_dedupe")),6)
        self.assertTrue(self.bridge.verify_checkpoints(self.pid)["ok"])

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

    def test_paged_inbox_held_prefix_cannot_starve_valid_after_restart(self):
        # 25 legitimate signed but wrong-sender messages appear before a valid review.
        other = self.client("other")
        for index in range(25):
            self.assertTrue(other.send(recipient="pi", act="RESPOND",
                                       payload=self.review("held-" + str(index))))
        self.assertTrue(self.kai.send(recipient="pi", act="RESPOND", payload=self.review("after-held")))
        paged = self.client("pi", paged=True)
        adapter = CommReviewTransport(self.store,self.pid,paged,reviewer="kai")
        first = adapter.poll_once()
        self.assertEqual(first, {"status":"HELD","acked":0,"held":20,"more_pending":True})
        self.store.close()
        self.store = BridgeStore(self.db)
        adapter = CommReviewTransport(self.store,self.pid,paged,reviewer="kai")
        second = adapter.poll_once()
        self.assertEqual(second, {"status":"HELD","acked":1,"held":5,"more_pending":False})
        self.assertEqual(self.svc.get("after-held")["status"],"acked")
        self.assertEqual(len(self.store.rows("inbound_dedupe")),1)
        self.assertTrue(all(self.svc.get("held-"+str(i))["status"]=="queued" for i in range(25)))
        # End of sweep resets cursor: old held messages are revisited, not lost.
        self.assertEqual(adapter.poll_once()["held"],20)

    def test_paged_inbox_fixed_highwater_does_not_follow_new_arrivals_forever(self):
        other=self.client("other")
        for i in range(21):
            self.assertTrue(other.send(recipient="pi",act="RESPOND",payload=self.review("prior-"+str(i))))
        paged=self.client("pi",paged=True)
        adapter=CommReviewTransport(self.store,self.pid,paged,reviewer="kai")
        self.assertTrue(adapter.poll_once()["more_pending"])
        self.assertTrue(self.kai.send(recipient="pi",act="RESPOND",payload=self.review("new-arrival")))
        second=adapter.poll_once()
        self.assertEqual(second,{"status":"HELD","acked":0,"held":1,"more_pending":False})
        self.assertEqual(self.svc.get("new-arrival")["status"],"queued")
        self.assertTrue(adapter.poll_once()["more_pending"])
        self.assertEqual(adapter.poll_once()["acked"],1)
        self.assertEqual(self.svc.get("new-arrival")["status"],"acked")

    def test_paged_inbox_large_rows_and_corrupt_marker_do_not_block_valid(self):
        for i in range(2):
            result = self.svc.send("other","pi","REPORT",{"text":"😀"*90_000},
                                   message_id="large-"+str(i),signature_version=2)
            self.assertTrue(result["ok"])
        self.assertTrue(self.kai.send(recipient="pi",act="RESPOND",payload=self.review("corrupt")))
        self.svc._conn.execute("UPDATE messages SET payload='broken-json' WHERE message_id='corrupt'")
        self.assertTrue(self.kai.send(recipient="pi",act="RESPOND",payload=self.review("after-large")))
        paged=self.client("pi",paged=True)
        adapter=CommReviewTransport(self.store,self.pid,paged,reviewer="kai")
        first=adapter.poll_once()
        self.assertTrue(first["more_pending"])
        self.assertEqual(first["held"],1)
        self.assertEqual(adapter.poll_once()["acked"],1)
        self.assertEqual(self.svc.get("after-large")["status"],"acked")
        self.assertEqual(self.svc._conn.execute("SELECT status FROM messages WHERE message_id='corrupt'").fetchone()[0],"queued")

    def test_paged_cursor_compare_and_swap_fences_slow_poll(self):
        paged=self.client("pi",paged=True)
        adapter=CommReviewTransport(self.store,self.pid,paged,reviewer="kai")
        with self.store.tx() as conn:
            raw,start=adapter._cursor_snapshot(conn)
        self.assertTrue(adapter._advance_cursor(raw,start,{"has_more":True,"next_sequence":20,"through_sequence":30}))
        with self.store.tx() as conn:
            raw1,first=adapter._cursor_snapshot(conn)
        self.assertEqual(first,{"after_sequence":20,"through_sequence":30,"generation":1})
        self.assertTrue(adapter._advance_cursor(raw1,first,{"has_more":False,"next_sequence":30,"through_sequence":30}))
        # Slow first poll tries to write its obsolete page after a sweep reset.
        self.assertTrue(adapter._advance_cursor(raw,start,{"has_more":True,"next_sequence":20,"through_sequence":30}))
        with self.store.tx() as conn:
            _,end=adapter._cursor_snapshot(conn)
        self.assertEqual(end,{"after_sequence":0,"through_sequence":None,"generation":2})

    def test_paged_cursor_corruption_holds_without_remote_access(self):
        paged=self.client("pi",paged=True)
        adapter=CommReviewTransport(self.store,self.pid,paged,reviewer="kai")
        self.store.set_setting(self.pid,adapter._cursor_key(),{"after_sequence":7,"through_sequence":None,"generation":2})
        with patch.object(paged,"inbox_page") as fetch:
            self.assertEqual(adapter.poll_once()["status"],"UNAVAILABLE")
            fetch.assert_not_called()

    def test_paged_inbox_rejects_invalid_cursor_and_fails_closed_without_fallback(self):
        paged=self.client("pi",paged=True)
        adapter=CommReviewTransport(self.store,self.pid,paged,reviewer="kai")
        self.assertTrue(self.kai.send(recipient="pi",act="RESPOND",payload=self.review("valid")))
        bad={"ok":True,"page_version":1,"after_sequence":0,"through_sequence":100,
             "next_sequence":99,"has_more":True,"messages":[]}
        with patch.object(paged,"_request",return_value=bad), patch.object(paged,"inbox") as fallback:
            self.assertEqual(adapter.poll_once()["status"],"UNAVAILABLE")
            fallback.assert_not_called()
        self.assertEqual(self.svc.get("valid")["status"],"queued")
        self.assertEqual(adapter.poll_once()["acked"],1)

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
