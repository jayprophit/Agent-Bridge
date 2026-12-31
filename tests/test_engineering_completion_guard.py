"""Review transport acceptance must never substitute for task completion."""
import json
import unittest
from tests.test_engineering_bridge import Base, SimHooks, instr, review
from engineering_bridge.engine import CYCLE_AWAITING_REVIEW, TASK_BLOCKED, TASK_VERIFIED, TASK_RECONCILE


class TestCompletionGuard(Base):
    def prepare(self, hooks=None, instruction=None, **config):
        self.bridge.configure(self.pid,max_attempts_per_task=1,**config)
        self.bridge.run_cycle(self.pid,hooks=hooks)
        cycle=self.current_cycle()["cycle_id"]
        self.submit(review("revise",[instruction or instr("Build local fixture")]))
        self.bridge.run_cycle(self.pid,hooks=hooks)
        return cycle,self.store.rows("tasks","cycle_id=?",(cycle,))[0]

    def approve(self,cycle):
        self.submit(review("approve",[],summary="Approved transport reply only"))
        self.bridge.run_cycle(self.pid,hooks=None)
        row=self.store.row("cycles","cycle_id",cycle)
        self.assertEqual(row["status"],CYCLE_AWAITING_REVIEW)
        self.assertEqual(self.store.get_setting(self.pid,"completed_cycles",0),0)
        return self.store.rows("messages","cycle_id=? AND direction='inbound'",(cycle,),
                               "created_at DESC",1)[0]

    def test_blocked_task_cannot_be_approved_complete(self):
        cycle,task=self.prepare()
        self.assertEqual(task["status"],TASK_BLOCKED)
        result=self.approve(cycle)
        self.assertEqual(result["status"],"rejected_review_integrity")

    def test_owner_gate_cannot_be_approved_by_reviewer(self):
        cycle,task=self.prepare(hooks=SimHooks(),instruction=instr("Release gate",owner_gate="PUBLIC_RELEASE"))
        self.assertEqual(task["status"],"awaiting_owner_gate")
        self.assertEqual(self.approve(cycle)["status"],"rejected_review_integrity")

    def test_modified_evidence_hash_or_report_cannot_be_approved(self):
        cycle,task=self.prepare(hooks=SimHooks())
        self.assertEqual(task["status"],TASK_VERIFIED)
        self.store.update("tasks","task_id",task["task_id"],{"evidence_sha256":"0"*64})
        self.assertEqual(self.approve(cycle)["status"],"rejected_review_integrity")

    def test_modified_raw_detail_with_same_reported_digest_is_refused(self):
        cycle,task=self.prepare(hooks=SimHooks())
        detail=json.loads(task["detail"])
        detail["execute"]["output"]="tampered output"
        self.store.update("tasks","task_id",task["task_id"],{"detail":json.dumps(detail)})
        self.assertEqual(self.approve(cycle)["status"],"rejected_review_integrity")

    def test_malformed_hook_failure_detail_does_not_leave_running_task(self):
        hooks=SimHooks()
        hooks.verify=lambda task,outcome:{"ok":False,"failures":42}
        _,task=self.prepare(hooks)
        self.assertEqual(task["status"],TASK_BLOCKED)

    def test_nonboolean_hook_success_is_not_verified(self):
        hooks=SimHooks()
        hooks.execute=lambda task:{"ok":"false","integrated":True}
        _,task=self.prepare(hooks)
        self.assertEqual(task["status"],TASK_BLOCKED)
        self.assertIsNone(task["evidence_sha256"])

    def test_nonfinite_hook_evidence_is_not_verified(self):
        hooks=SimHooks()
        hooks.verify=lambda task,outcome:{"ok":True,"metric":float("nan")}
        _,task=self.prepare(hooks)
        self.assertEqual(task["status"],TASK_BLOCKED)
        self.assertIsNone(task["evidence_sha256"])

    def test_missing_reviewer_identity_not_independent(self):
        hooks=SimHooks()
        hooks.independent_review=lambda task,outcome:{"ok":True}
        _,task=self.prepare(hooks)
        self.assertEqual(task["status"],TASK_BLOCKED)
        self.assertIn("REVIEWER",task["detail"])

    def test_publish_claim_without_commit_not_done(self):
        hooks=SimHooks()
        hooks.publish=lambda task,outcome:{"ok":True,"ci_status":"success"}
        _,task=self.prepare(hooks,auto_publish=True)
        self.assertEqual(task["status"],TASK_RECONCILE)
        self.assertIsNone(task["commit_sha"])

    def test_conflicting_instruction_replay_not_accepted(self):
        cycle,task=self.prepare(SimHooks())
        self.submit(review("revise",[instr("Build local fixture",description="Different instruction intent")]))
        self.bridge.run_cycle(self.pid,hooks=None)
        replies=self.store.rows("messages","cycle_id=? AND direction='inbound'",(cycle,),"created_at DESC",1)
        self.assertEqual(replies[0]["status"],"rejected_review_integrity")
        self.assertEqual(len(self.store.rows("tasks","cycle_id=?",(cycle,))),1)
        self.assertEqual(self.store.row("tasks","task_id",task["task_id"])["description"],task["description"])

if __name__=="__main__":unittest.main()
