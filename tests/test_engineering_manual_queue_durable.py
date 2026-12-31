"""Manual inbox persistence and programme isolation at the local queue boundary."""
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from engineering_bridge.adapters import ManualQueueAdapter
from engineering_bridge.engine import EngineeringBridge
from engineering_bridge.store import BridgeStore,StoreError

APPROVE=json.dumps({"verdict":"approve","summary":"fixture","instructions":[],"findings":[]})
class ManualQueueDurableTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.path=str(Path(t.name)/"bridge.db")
        self.store=BridgeStore(self.path);self.addCleanup(self.store.close)
        self.engine=EngineeringBridge(self.store);self.manual=ManualQueueAdapter(self.store)
        self.engine.adapters.register(self.manual)
        self.pid=self.engine.create_programme("first")["programme_id"]
        self.cid=self.engine.start_cycle(self.pid)["cycle_id"]
        self.report=self.engine.submit_report(self.pid,self.cid)
    def queue(self,ext="fixture",report=None):
        return self.manual.submit_reply(APPROVE,reply_to=(report or self.report)["message_id"],external_id=ext)
    def pending(self,ext="fixture"):
        return self.store.rows("queue","direction='inbound' AND idempotency_key=?",(ext,))[0]["status"]
    def test_wrong_programme_poll_does_not_consume_reply(self):
        other=self.engine.create_programme("second")["programme_id"]
        cid=self.engine.start_cycle(other)["cycle_id"];r=self.engine.submit_report(other,cid)
        self.queue(report=r)
        self.assertEqual(self.engine.poll_replies(self.pid),[])
        self.assertEqual(self.pending(),"pending")
        self.assertEqual(len(self.engine.poll_replies(other)),1)
        self.assertEqual(self.pending(),"delivered")
    def test_failed_inbound_persistence_does_not_consume_manual_queue(self):
        self.queue()
        with patch.object(self.engine,"store_inbound",side_effect=RuntimeError("fixture failure")):
            try:self.engine.poll_replies(self.pid)
            except RuntimeError:pass
        self.assertEqual(self.pending(),"pending")
        self.assertEqual(len(self.engine.poll_replies(self.pid)),1)
    def test_real_process_exit_after_inbound_insert_recovers_exact_reply(self):
        self.queue()
        script="""
import os,sys
from engineering_bridge.store import BridgeStore
from engineering_bridge.adapters import ManualQueueAdapter
from engineering_bridge.engine import EngineeringBridge
s=BridgeStore(sys.argv[1]);e=EngineeringBridge(s);e.adapters.register(ManualQueueAdapter(s))
orig=e.store_inbound
def fail(*a,**k):
    orig(*a,**k)
    os._exit(74)
e.store_inbound=fail
e.poll_replies(sys.argv[2])
"""
        r=subprocess.run([sys.executable,"-c",script,self.path,self.pid],cwd=str(Path(__file__).resolve().parents[1]),timeout=15)
        self.assertEqual(r.returncode,74)
        self.assertEqual(self.pending(),"pending")
        self.assertFalse(self.store.rows("messages","direction='inbound'"))
        rows=self.engine.poll_replies(self.pid);self.assertEqual(len(rows),1)
        self.assertEqual(self.pending(),"delivered")
    def test_same_external_id_with_other_route_is_conflict_not_false_ack(self):
        other=self.engine.create_programme("second")["programme_id"]
        cid=self.engine.start_cycle(other)["cycle_id"];r=self.engine.submit_report(other,cid)
        # First directly persisted same external identity for the first programme.
        self.engine.store_inbound(self.pid,self.cid,"manual",APPROVE,sender="owner-relayed-reviewer",
                                  reply_to=self.report["message_id"],external_id="same")
        self.queue("same",r)
        self.assertEqual(self.engine.poll_replies(other),[])
        self.assertNotEqual(self.pending("same"),"delivered")
    def test_peeking_manual_reply_is_not_a_delivery_receipt(self):
        self.queue();self.assertEqual(len(self.manual.poll()),1)
        self.assertEqual(self.pending(),"pending")
        self.assertEqual(len(self.engine.poll_replies(self.pid)),1)
    def test_conflicting_manual_submission_not_reported_as_duplicate_success(self):
        self.queue()
        with self.assertRaises(StoreError):
            self.manual.submit_reply("different fixture",reply_to=self.report["message_id"],external_id="fixture")
        self.assertEqual(self.pending(),"pending")
    def test_bound_queue_filter_precedes_200_row_page_limit(self):
        other=self.engine.create_programme("second")["programme_id"]
        cid=self.engine.start_cycle(other)["cycle_id"];r=self.engine.submit_report(other,cid)
        for i in range(201):self.queue("first-"+str(i))
        self.queue("second",r)
        rows=self.engine.poll_replies(other)
        self.assertEqual(len(rows),1);self.assertEqual(rows[0]["programme_id"],other)
        self.assertEqual(self.pending("first-0"),"pending");self.assertEqual(self.pending("second"),"delivered")
    def test_two_connections_commit_one_manual_delivery_receipt(self):
        self.queue();other_store=BridgeStore(self.path);self.addCleanup(other_store.close)
        b=EngineeringBridge(other_store);b.adapters.register(ManualQueueAdapter(other_store))
        gate=threading.Barrier(2);out=[];errors=[]
        def poll(engine):
            try:gate.wait(5);out.extend(engine.poll_replies(self.pid))
            except BaseException as e:errors.append(e)
        threads=[threading.Thread(target=poll,args=(engine,)) for engine in (self.engine,b)]
        for th in threads:th.start()
        for th in threads:th.join(5)
        self.assertFalse(errors);self.assertEqual(len(out),1)
        self.assertEqual(len(self.store.rows("messages","direction='inbound'")),1)
        self.assertEqual(self.pending(),"delivered")
        self.assertEqual(len(self.store.rows("events","kind='manual.receipt_committed'")),1)
    def test_queue_audit_fault_rolls_back_inbound_and_delivery(self):
        self.queue();orig=self.store.event
        def event(kind,*a,**kw):
            if kind=="manual.receipt_committed":raise RuntimeError("fixture audit fault")
            return orig(kind,*a,**kw)
        with patch.object(self.store,"event",side_effect=event):
            self.assertEqual(self.engine.poll_replies(self.pid),[])
        self.assertEqual(self.pending(),"pending")
        self.assertFalse(self.store.rows("messages","direction='inbound'"))
        self.assertEqual(len(self.engine.poll_replies(self.pid)),1)
