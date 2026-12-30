"""Local checkpoint identity, coherent snapshots, and finite lease regressions."""
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from engineering_bridge.engine import EngineeringBridge, BridgeError
from engineering_bridge.store import BridgeStore,StoreError,canonical_json,sha256_hex

class CheckpointAuthorityTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=str(Path(self.tmp.name)/"bridge.db")
        self.store=BridgeStore(self.path);self.addCleanup(self.store.close)
        self.bridge=EngineeringBridge(self.store);self.pid=self.bridge.create_programme("fixture")["programme_id"]
        self.cycle=self.bridge.start_cycle(self.pid)["cycle_id"]
    def test_foreign_cycle_never_checkpointed_or_rebound(self):
        other=self.bridge.create_programme("other")["programme_id"]
        foreign=self.bridge.start_cycle(other)["cycle_id"]
        with self.assertRaises(BridgeError):self.bridge.checkpoint(self.pid,foreign)
        self.assertIsNone(self.store.row("cycles","cycle_id",foreign)["checkpoint_id"])
        self.assertIsNone(self.bridge.latest_checkpoint(self.pid))
    def test_checkpoint_row_binding_and_rehash_do_not_pass(self):
        first=self.bridge.checkpoint(self.pid,self.cycle)
        state=__import__("json").loads(first["state_json"]);state["programme_id"]="different"
        text=canonical_json(state)
        self.store.update("checkpoints","checkpoint_id",first["checkpoint_id"],{"state_json":text,"sha256":sha256_hex(text)})
        self.assertFalse(self.bridge.verify_checkpoints(self.pid)["ok"])
        with self.assertRaises(BridgeError):self.bridge.recover(self.pid)
    def test_checkpoint_row_id_and_timestamp_are_bound(self):
        first=self.bridge.checkpoint(self.pid,self.cycle)
        self.store.update("checkpoints","checkpoint_id",first["checkpoint_id"],{"created_at":first["created_at"]+99})
        self.assertFalse(self.bridge.verify_checkpoints(self.pid)["ok"])
    def test_two_connections_checkpoint_chain_no_duplicate_sequence(self):
        other=BridgeStore(self.path);self.addCleanup(other.close);b=EngineeringBridge(other)
        gate=threading.Barrier(2);errors=[];results=[]
        def work(engine):
            try:
                gate.wait(4)
                for _ in range(15):results.append(engine.checkpoint(self.pid,self.cycle))
            except BaseException as e:errors.append(e)
        t1=threading.Thread(target=work,args=(self.bridge,));t2=threading.Thread(target=work,args=(b,))
        t1.start();t2.start();t1.join(8);t2.join(8)
        self.assertFalse(errors)
        self.assertEqual(len(results),30)
        self.assertTrue(self.bridge.verify_checkpoints(self.pid)["ok"])
        self.assertEqual(sorted(r["seq"] for r in results),list(range(1,31)))
    def test_checkpoint_audit_failure_rolls_back_row_and_cycle_pointer(self):
        first=self.bridge.checkpoint(self.pid,self.cycle)
        with patch.object(self.store,"event",side_effect=RuntimeError("fault")):
            with self.assertRaises(RuntimeError):self.bridge.checkpoint(self.pid,self.cycle)
        self.assertEqual(self.bridge.latest_checkpoint(self.pid)["checkpoint_id"],first["checkpoint_id"])
        self.assertEqual(self.store.row("cycles","cycle_id",self.cycle)["checkpoint_id"],first["checkpoint_id"])
    def test_invalid_lease_time_cannot_replace_current_owner(self):
        now=[1000.0]
        a=BridgeStore(self.path,clock=lambda:now[0]);self.addCleanup(a.close)
        a.acquire_lock("x","first",10)
        for bad in (float("nan"),float("inf"),True):
            now[0]=bad
            with self.assertRaises(StoreError):a.acquire_lock("x","second",10)
        now[0]=1000
        for bad in (0,-1,float("nan"),float("inf"),True):
            with self.assertRaises(StoreError):a.acquire_lock("x","second",bad)
        self.assertEqual(a.row("locks","name","x")["owner"],"first")
    def test_invalid_config_cannot_turn_false_string_into_publication_authority(self):
        cfg=self.bridge.get_config(self.pid);cfg["controls"]["auto_publish"]="false"
        self.store.set_setting(self.pid,"config",cfg)
        with self.assertRaises(BridgeError):self.bridge.get_config(self.pid)
    def test_missing_designated_independent_reviewer_never_calls_other_adapter(self):
        from engineering_bridge.adapters import ManualQueueAdapter
        other=ManualQueueAdapter(self.store,"other")
        self.bridge.adapters.register(other)
        self.bridge.configure(self.pid,designated_reviewer="missing",reviewer_chain=["other"])
        r=self.bridge.submit_report(self.pid,self.cycle)
        self.assertEqual(r["status"],"blocked:NOT_PERMITTED_BY_POLICY")
        self.assertEqual(other.pending_outbound(),[])
    def test_invalid_create_config_does_not_leave_partial_programme(self):
        count=len(self.store.rows("programmes"))
        with self.assertRaises(BridgeError):self.bridge.create_programme("invalid",config={"auto_publish":"false"})
        self.assertEqual(len(self.store.rows("programmes")),count)
    def test_corrupt_or_truthy_nonboolean_owner_controls_do_not_authorize(self):
        self.store.set_setting(self.pid,"owner_manual_approval","false")
        self.assertEqual(self.bridge.run_cycle(self.pid)["stopped"],"AWAITING_OWNER_APPROVAL")
        self.store.set_setting(self.pid,"owner_manual_approval",None)
        self.store.conn.execute("UPDATE settings SET value_json='broken-json' WHERE programme_id=? AND key='owner_manual_approval'",(self.pid,))
        self.assertEqual(self.bridge.run_cycle(self.pid)["stopped"],"CONTROL_STATE_INVALID")
    def test_failed_resume_audit_preserves_pause(self):
        self.bridge.pause(self.pid,"fixture")
        with patch.object(self.store,"event",side_effect=RuntimeError("fault")):
            with self.assertRaises(RuntimeError):self.bridge.resume(self.pid)
        self.assertEqual(self.bridge.run_cycle(self.pid)["stopped"],"PAUSED")
    def test_config_audit_failure_is_atomic(self):
        before=self.bridge.get_config(self.pid)
        with patch.object(self.store,"event",side_effect=RuntimeError("fault")):
            with self.assertRaises(RuntimeError):self.bridge.configure(self.pid,auto_publish=True)
        self.assertEqual(self.bridge.get_config(self.pid),before)
if __name__=="__main__":unittest.main()
