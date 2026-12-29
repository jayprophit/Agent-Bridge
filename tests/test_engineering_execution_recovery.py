"""Real interrupted side effect and concurrent invocation regressions."""
from __future__ import annotations
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest

from engineering_bridge.engine import EngineeringBridge
from engineering_bridge.adapters import AdapterRegistry, ManualQueueAdapter
from engineering_bridge.store import BridgeStore


class ExecutionRecovery(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = str(Path(self.tmp.name) / "bridge.sqlite")
        self.store = BridgeStore(self.db)
        self.addCleanup(self.store.close)
        adapters=AdapterRegistry()
        adapters.register(ManualQueueAdapter(self.store,"manual"))
        self.bridge = EngineeringBridge(self.store,adapters=adapters)
        self.pid = self.bridge.create_programme("Execution recovery")["programme_id"]
        cycle = self.bridge.start_cycle(self.pid)
        self.cid = cycle["cycle_id"]
        report = self.bridge.submit_report(self.pid, self.cid)
        body = {"verdict":"revise","summary":"s","findings":[],
                "instructions":[{"op":"research","title":"Test effect","description":"Test only","priority":1}]}
        row = self.bridge.store_inbound(self.pid,self.cid,"manual",json.dumps(body),
                                        sender="reviewer",reply_to=report["message_id"],external_id="one")
        self.bridge.process_review(row["message_id"])
        self.tid = self.store.rows("tasks")[0]["task_id"]

    def test_unexpired_lock_not_stolen(self):
        key = "programme:" + self.pid
        self.store.acquire_lock(key, "still-active", 300)
        result = self.bridge.recover(self.pid)
        self.assertFalse(result["recovered"])
        self.assertEqual(result["reason"], "LOCK_HELD")
        self.assertEqual(self.store.row("locks","name",key)["owner"], "still-active")

    def test_process_death_after_external_effect_never_replays(self):
        effect = str(Path(self.tmp.name) / "effect.txt")
        code = """
import os,sys
from engineering_bridge.store import BridgeStore
from engineering_bridge.engine import EngineeringBridge
class Hook:
 def execute(self, task):
  with open(sys.argv[3], 'a') as f:
   f.write('once\\n')
   f.flush()
   os.fsync(f.fileno())
  os._exit(91)
EngineeringBridge(BridgeStore(sys.argv[1])).run_task(sys.argv[2], Hook())
"""
        run = subprocess.run([sys.executable,"-c",code,self.db,self.tid,effect],
                             cwd=str(Path(__file__).resolve().parents[1]),capture_output=True,timeout=15)
        self.assertEqual(run.returncode,91,run.stderr)
        self.assertEqual(Path(effect).read_text(),"once\n")
        fresh = BridgeStore(self.db, clock=lambda: self.store.now()+121)
        try:
            engine = EngineeringBridge(fresh)
            recovered = engine.recover(self.pid)
            self.assertIn(self.tid,recovered["reconciliation_required"])
            self.assertEqual(fresh.row("tasks","task_id",self.tid)["status"],"reconciliation_required")
            class Hook:
                def execute(self,task):
                    with open(effect,"a") as f: f.write("duplicate\n")
                    return {"ok":True}
            self.assertEqual(engine.run_task(self.tid,Hook())["status"],"reconciliation_required")
            self.assertEqual(engine.run_cycle(self.pid,Hook())["stopped"],"RECONCILIATION_REQUIRED")
            self.assertEqual(Path(effect).read_text(),"once\n")
        finally:
            fresh.close()

    def test_expired_worker_late_result_cannot_overwrite_reconciliation(self):
        entered, release = threading.Event(), threading.Event()
        results = []
        class Hook:
            def execute(self, task):
                entered.set()
                release.wait(5)
                return {"ok": True}
        def worker():
            store = BridgeStore(self.db)
            try: results.append(EngineeringBridge(store).run_task(self.tid, Hook()))
            finally: store.close()
        t = threading.Thread(target=worker)
        t.start()
        try:
            self.assertTrue(entered.wait(5))
            fresh = BridgeStore(self.db, clock=lambda: self.store.now()+121)
            try:
                rec = EngineeringBridge(fresh).recover(self.pid)
                self.assertIn(self.tid, rec["reconciliation_required"])
            finally:
                fresh.close()
        finally:
            release.set()
            t.join(10)
        self.assertEqual(results[0]["stopped"], "ATTEMPT_FENCED")
        self.assertEqual(self.store.row("tasks", "task_id", self.tid)["status"], "reconciliation_required")

    def test_concurrent_task_invocation_claims_once(self):
        entered = threading.Event()
        release = threading.Event()
        calls=[]
        results=[]
        class Hook:
            def execute(self,task):
                calls.append(task["task_id"])
                entered.set()
                release.wait(5)
                return {"ok":False,"error":"test"}
        def worker():
            store=BridgeStore(self.db)
            try: results.append(EngineeringBridge(store).run_task(self.tid,Hook()))
            finally: store.close()
        t=threading.Thread(target=worker)
        t.start()
        try:
            self.assertTrue(entered.wait(5))
            duplicate=self.bridge.run_task(self.tid,Hook())
            self.assertEqual(duplicate["status"],"running")
            self.assertEqual(calls,[self.tid])
        finally:
            release.set()
            t.join(10)
        self.assertEqual(len(results),1)
