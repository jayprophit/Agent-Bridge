"""Local synthetic cycle evidence consistency, not independent acceptance."""
import json
import tempfile
import unittest
from pathlib import Path
from engineering_bridge.engine import EngineeringBridge
from engineering_bridge.store import BridgeStore
from engineering_bridge.adapters import ManualQueueAdapter
from tests.test_engineering_bridge import SimHooks

class CompletionGateTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.store=BridgeStore(str(Path(t.name)/"bridge.db"));self.addCleanup(self.store.close)
        self.engine=EngineeringBridge(self.store)
        self.engine.adapters.register(ManualQueueAdapter(self.store))
        self.pid=self.engine.create_programme("local synthetic")["programme_id"]
        self.cycle=self.engine.start_cycle(self.pid)["cycle_id"]
        self.report=self.engine.submit_report(self.pid,self.cycle)
    def reply(self,verdict,ins=(),ext="first"):
        body=json.dumps({"verdict":verdict,"summary":"synthetic","findings":[],"instructions":list(ins)})
        row=self.engine.store_inbound(self.pid,self.cycle,"manual",body,sender="synthetic reviewer",
                                      reply_to=self.report["message_id"],external_id=ext)
        return self.engine.process_review(row["message_id"])
    def instruction(self,description="Read fixture",gate=""):
        return {"op":"research","title":"Fixture","description":description,"priority":1,"owner_gate":gate}
    def task(self,gate=""):
        result=self.reply("revise",[self.instruction(gate=gate)])
        self.assertEqual(result["status"],"accepted")
        return self.store.rows("tasks","cycle_id=?",(self.cycle,))[0]
    def next_report(self):
        self.report=self.engine.submit_report(self.pid,self.cycle)
    def deny(self,verdict="approve",ins=()):
        cycle=self.store.row("cycles","cycle_id",self.cycle);tasks=self.store.rows("tasks","cycle_id=?",(self.cycle,))
        res=self.reply(verdict,ins,"second")
        self.assertNotEqual(res["status"],"accepted")
        self.assertEqual(self.store.row("cycles","cycle_id",self.cycle),cycle)
        self.assertEqual(self.store.rows("tasks","cycle_id=?",(self.cycle,)),tasks)
    def test_planned_task_cannot_be_approved_away(self):
        self.task();self.next_report();self.deny()
    def test_owner_gated_task_not_approved_away(self):
        self.task(gate="PAYMENT");self.next_report();self.deny()
    def test_changed_instruction_at_same_identity_rejected(self):
        self.task();self.next_report();self.deny("revise",[self.instruction("Different intended action")])
    def test_mutated_task_after_report_cannot_be_approved(self):
        task=self.task();self.engine.run_task(task["task_id"],SimHooks())
        self.next_report();self.store.update("tasks","task_id",task["task_id"],{"attempt":3})
        self.deny()
    def test_fabricated_verified_status_lacks_evidence(self):
        task=self.task();self.store.update("tasks","task_id",task["task_id"],{"status":"verified"})
        self.next_report();self.deny()
    def test_real_synthetic_evidence_still_completes(self):
        task=self.task();self.engine.run_task(task["task_id"],SimHooks())
        self.next_report()
        self.assertEqual(self.reply("approve",ext="second")["cycle_status"],"complete")
    def test_empty_no_work_cycle_still_completes(self):
        self.assertEqual(self.reply("approve")["cycle_status"],"complete")
    def test_nonempty_clipboard_generated_report_supports_exact_completion(self):
        from engineering_bridge.clipboard_bridge import ClipboardBridge
        task=self.task();self.engine.run_task(task["task_id"],SimHooks())
        with tempfile.TemporaryDirectory() as d:
            cb=ClipboardBridge(self.engine,self.pid,d)
            cb.stage_report(self.cycle)
            body=json.dumps({"verdict":"approve","summary":"synthetic","findings":[],"instructions":[]})
            self.assertTrue(cb.import_response(body,external_id="clipboard-final")["ok"])
        self.assertEqual(self.store.row("cycles","cycle_id",self.cycle)["status"],"complete")
    def test_unstructured_clipboard_report_cannot_close_nonempty_cycle(self):
        from engineering_bridge.clipboard_bridge import ClipboardBridge
        task=self.task();self.engine.run_task(task["task_id"],SimHooks())
        with tempfile.TemporaryDirectory() as d:
            cb=ClipboardBridge(self.engine,self.pid,d)
            cb.stage_report(self.cycle,text="Unbound free text")
            body=json.dumps({"verdict":"approve","summary":"synthetic","findings":[],"instructions":[]})
            self.assertFalse(cb.import_response(body,external_id="clipboard-final")["ok"])
    def test_status_success_requires_exact_bool_before_publication(self):
        # Test each phase separately with a real local task; no hook performs
        # external publication, and no real provider is called.
        for phase in ("execute","verify","independent_review","security_scan"):
            with self.subTest(phase=phase),tempfile.TemporaryDirectory() as d:
                store=BridgeStore(str(Path(d)/"bridge.db"))
                try:
                    eng=EngineeringBridge(store);eng.adapters.register(ManualQueueAdapter(store))
                    pid=eng.create_programme("fixture")["programme_id"];eng.configure(pid,auto_publish=True)
                    cid=eng.start_cycle(pid)["cycle_id"];report=eng.submit_report(pid,cid)
                    text=json.dumps({"verdict":"revise","summary":"fixture","findings":[],"instructions":[self.instruction()]})
                    row=eng.store_inbound(pid,cid,"manual",text,sender="fixture",reply_to=report["message_id"],external_id="one")
                    eng.process_review(row["message_id"]);task=store.rows("tasks")[0];hooks=SimHooks()
                    setattr(hooks,phase,lambda *a:{"ok":"false","reviewer":"fixture-reviewer","integrated":True})
                    result=eng.run_task(task["task_id"],hooks)
                    self.assertNotIn(result["status"],("verified","done"))
                    self.assertEqual(hooks.calls["publish"],0)
                finally:store.close()
    def test_missing_or_case_alias_reviewer_never_authorizes_publish(self):
        task=self.task();self.engine.configure(self.pid,auto_publish=True)
        hooks=SimHooks(reviewer=" PI ")
        result=self.engine.run_task(task["task_id"],hooks)
        self.assertNotIn(result["status"],("verified","done"))
        self.assertEqual(hooks.calls["publish"],0)
    def test_nonobject_executor_result_does_not_leave_running_or_publish(self):
        task=self.task();self.engine.configure(self.pid,auto_publish=True)
        hooks=SimHooks();hooks.execute=lambda *_:[1]
        result=self.engine.run_task(task["task_id"],hooks)
        self.assertNotIn(result["status"],("running","done","verified"))
        self.assertEqual(hooks.calls["publish"],0)
    def test_revoked_publish_control_after_verification_never_dispatches(self):
        task=self.task();self.engine.configure(self.pid,auto_publish=True)
        hooks=SimHooks()
        def scan(*args):
            self.engine.configure(self.pid,auto_publish=False)
            return {"ok":True}
        hooks.security_scan=scan
        result=self.engine.run_task(task["task_id"],hooks)
        self.assertEqual(hooks.calls["publish"],0)
        self.assertNotEqual(result["status"],"done")
    def test_ambiguous_publish_exception_never_replays(self):
        task=self.task();self.engine.configure(self.pid,auto_publish=True)
        hooks=SimHooks();calls=[]
        def publish(*args):
            calls.append("synthetic callback")
            raise RuntimeError("synthetic unknown result")
        hooks.publish=publish
        result=self.engine.run_task(task["task_id"],hooks)
        self.assertEqual(result["status"],"reconciliation_required")
        self.engine.run_task(task["task_id"],hooks)
        self.assertEqual(len(calls),1)
    def test_known_publish_with_red_ci_never_republishes(self):
        task=self.task();self.engine.configure(self.pid,auto_publish=True)
        hooks=SimHooks(ci_status="failure")
        result=self.engine.run_task(task["task_id"],hooks)
        self.assertEqual(result["status"],"reconciliation_required")
        self.assertTrue(self.store.row("tasks","task_id",task["task_id"])["commit_sha"])
        self.engine.run_task(task["task_id"],hooks)
        self.assertEqual(hooks.calls["publish"],1)
    def test_malformed_publish_success_never_claims_done(self):
        task=self.task();self.engine.configure(self.pid,auto_publish=True)
        hooks=SimHooks();hooks.publish=lambda *_:{"ok":True,"commit_sha":"not-a-commit","ci_status":"success"}
        result=self.engine.run_task(task["task_id"],hooks)
        self.assertEqual(result["status"],"reconciliation_required")
