"""Local cycle finality and budget-of-cycles regression cases."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from engineering_bridge.engine import EngineeringBridge, BridgeError
from engineering_bridge.store import BridgeStore
from engineering_bridge.adapters import ManualQueueAdapter

APPROVE=json.dumps({"verdict":"approve","summary":"synthetic fixture","findings":[],"instructions":[]})
class CycleFinalityTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.path=str(Path(t.name)/"bridge.db")
        self.store=BridgeStore(self.path);self.addCleanup(self.store.close)
        self.bridge=EngineeringBridge(self.store)
        self.bridge.adapters.register(ManualQueueAdapter(self.store))
        self.pid=self.bridge.create_programme("fixture")["programme_id"]
        self.cycle=self.bridge.start_cycle(self.pid)["cycle_id"]
        self.report=self.bridge.submit_report(self.pid,self.cycle)
    def ingest(self,text=APPROVE,ext="one",cycle=None,parent=None):
        return self.bridge.store_inbound(self.pid,cycle or self.cycle,"manual",text,sender="synthetic",
            reply_to=self.report["message_id"] if parent is None else parent,external_id=ext)
    def complete(self):
        return self.bridge.process_review(self.ingest()["message_id"])
    def test_late_malformed_reply_cannot_reopen_completed_cycle(self):
        self.complete();before=self.store.row("cycles","cycle_id",self.cycle)
        row=self.ingest("not json","late")
        result=self.bridge.process_review(row["message_id"])
        self.assertNotEqual(result["status"],"accepted")
        self.assertEqual(self.store.row("cycles","cycle_id",self.cycle),before)
    def test_late_unrelated_malformed_reply_cannot_consume_attempt(self):
        row=self.ingest("not json","stale",parent="unknown")
        self.bridge.process_review(row["message_id"])
        self.assertEqual(self.store.get_setting(self.pid,"review_attempts:"+self.cycle),0)
        self.assertEqual(self.store.row("cycles","cycle_id",self.cycle)["status"],"awaiting_review")
    def test_foreign_inbound_scope_rejected_before_persistence(self):
        other=self.bridge.create_programme("other")["programme_id"]
        foreign=self.bridge.start_cycle(other)["cycle_id"]
        with self.assertRaises(BridgeError):
            self.ingest("not json","foreign",cycle=foreign)
        self.assertFalse(self.store.rows("messages","cycle_id=?",(foreign,)))
    def test_preexisting_foreign_inbound_never_changes_foreign_cycle(self):
        other=self.bridge.create_programme("other")["programme_id"]
        foreign=self.bridge.start_cycle(other)["cycle_id"]
        before=self.store.row("cycles","cycle_id",foreign)
        row=self.ingest("not json","legacy")
        self.store.update("messages","message_id",row["message_id"],{"cycle_id":foreign})
        with self.assertRaises(BridgeError):
            self.bridge.process_review(row["message_id"])
        self.assertEqual(self.store.row("cycles","cycle_id",foreign),before)
        self.assertIsNone(self.store.get_setting(self.pid,"review_attempts:"+foreign))
    def test_direct_completion_durable_limit_and_exact_counter(self):
        self.bridge.configure(self.pid,max_cycles=1)
        self.complete()
        self.assertEqual(self.store.get_setting(self.pid,"completed_cycles"),1)
        self.store.set_setting(self.pid,"completed_cycles",0) # legacy stale cache
        reopened=BridgeStore(self.path);self.addCleanup(reopened.close)
        engine=EngineeringBridge(reopened)
        self.assertEqual(engine.run_cycle(self.pid)["stopped"],"MAX_CYCLES")
        with self.assertRaises(BridgeError):engine.start_cycle(self.pid)
        self.assertEqual(len(reopened.rows("cycles","programme_id=?",(self.pid,))),1)
    def test_unbound_active_cycle_cannot_accept_unsolicited_approval(self):
        other=self.bridge.create_programme("new")["programme_id"]
        cycle=self.bridge.start_cycle(other)["cycle_id"]
        row=self.bridge.store_inbound(other,cycle,"manual",APPROVE,sender="synthetic",reply_to="",external_id="unsolicited")
        result=self.bridge.process_review(row["message_id"])
        self.assertNotEqual(result["status"],"accepted")
        self.assertEqual(self.store.row("cycles","cycle_id",cycle)["status"],"active")
    def test_stage_audit_failure_is_atomic(self):
        other=self.bridge.create_programme("new")["programme_id"]
        cycle=self.bridge.start_cycle(other)["cycle_id"]
        with patch.object(self.store,"event",side_effect=RuntimeError("fixture")):
            with self.assertRaises(RuntimeError):self.bridge.advance_stage(cycle,"PLAN")
        self.assertEqual(self.store.row("cycles","cycle_id",cycle)["stage"],"DISCOVER")

    def test_explicit_old_cycle_metadata_never_rebinds_to_new_cycle(self):
        from engineering_bridge.adapters import InboundMessage, ManualQueueAdapter
        self.complete()
        new=self.bridge.start_cycle(self.pid)["cycle_id"]
        self.bridge.submit_report(self.pid,new)
        adapter=ManualQueueAdapter(self.store,"manual")
        self.bridge.adapters.register(adapter)
        late=InboundMessage("late-meta","manual","synthetic",APPROVE,self.store.now(),
                            meta={"programme_id":self.pid,"cycle_id":self.cycle})
        with patch.object(adapter,"poll",return_value=[late]):
            self.assertEqual(self.bridge.poll_replies(self.pid),[])
        self.assertEqual(self.store.row("cycles","cycle_id",new)["status"],"awaiting_review")
    def test_active_cycle_cannot_be_advanced_after_terminal_completion(self):
        self.complete()
        before=self.store.row("cycles","cycle_id",self.cycle)
        with self.assertRaises(BridgeError):
            self.bridge.advance_stage(self.cycle,"ADVANCE",require_evidence=False)
        self.assertEqual(self.store.row("cycles","cycle_id",self.cycle),before)
    def test_stage_progress_and_audit_are_committed_together(self):
        other=self.bridge.create_programme("progress")["programme_id"]
        cycle=self.bridge.start_cycle(other)["cycle_id"]
        result=self.bridge.advance_stage(cycle,"PLAN")
        self.assertEqual(result["stage"],"PLAN")
        self.assertTrue(any(e["kind"]=="stage.entered" for e in self.store.recent_events(other)))
    def test_untagged_reply_is_not_assigned_when_two_programmes_await(self):
        from engineering_bridge.adapters import InboundMessage, ManualQueueAdapter
        other=self.bridge.create_programme("other")["programme_id"]
        cycle=self.bridge.start_cycle(other)["cycle_id"]
        self.bridge.submit_report(other,cycle)
        adapter=ManualQueueAdapter(self.store,"manual")
        self.bridge.adapters.register(adapter)
        ambiguous=InboundMessage("ambiguous","manual","synthetic",APPROVE,self.store.now())
        with patch.object(adapter,"poll",return_value=[ambiguous]):
            self.assertEqual(self.bridge.poll_replies(self.pid),[])
        explicit=InboundMessage("bound","manual","synthetic",APPROVE,self.store.now(),
                                reply_to=self.report["message_id"])
        with patch.object(adapter,"poll",return_value=[explicit]):
            rows=self.bridge.poll_replies(self.pid)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["cycle_id"],self.cycle)
        self.assertEqual(self.bridge.process_review(rows[0]["message_id"])["status"],"accepted")
        self.assertEqual(self.store.row("cycles","cycle_id",cycle)["status"],"awaiting_review")
