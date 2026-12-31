"""Local file drop must preserve exact bytes until durable inbound acceptance."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from engineering_bridge.adapters import FileDropAdapter
from engineering_bridge.engine import EngineeringBridge
from engineering_bridge.store import BridgeStore

APPROVE={"verdict":"approve","summary":"fixture","instructions":[],"findings":[]}
class FileDropDurableTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.root=Path(t.name);self.store=BridgeStore(str(self.root/"bridge.db"));self.addCleanup(self.store.close)
        self.drop=FileDropAdapter(self.root/"drop")
        self.engine=EngineeringBridge(self.store);self.engine.adapters.register(self.drop)
        self.pid=self.engine.create_programme("fixture")["programme_id"]
        self.engine.configure(self.pid,designated_reviewer="filedrop",reviewer_chain=["filedrop"])
        self.cid=self.engine.start_cycle(self.pid)["cycle_id"];self.report=self.engine.submit_report(self.pid,self.cid)
    def inbound(self,report=None,name="reply",ext="one"):
        p=self.drop.root/"inbox"/(name+".json")
        p.write_text(json.dumps({"message_id":ext,"sender":"synthetic","reply_to":(report or self.report)["message_id"],
                                 "body":APPROVE}),encoding="utf-8")
        return p
    def test_conflicting_outbound_identity_cannot_claim_delivery(self):
        one={"message_id":"m","idempotency_key":"key","body":{"value":1}}
        first=self.drop.send(one);second=self.drop.send(dict(one,body={"value":2}))
        self.assertTrue(first.ok);self.assertFalse(second.ok)
        target=self.drop.root/"outbox"/first.provider_message_id
        self.assertEqual(json.loads(target.read_text())["body"],{"value":1})
    def test_failed_inbound_write_does_not_remove_file(self):
        p=self.inbound()
        with patch.object(self.engine,"store_inbound",side_effect=RuntimeError("synthetic failure")):
            try:self.engine.poll_replies(self.pid)
            except RuntimeError:pass
        self.assertTrue(p.exists())
        self.assertEqual(len(self.engine.poll_replies(self.pid)),1)
        self.assertTrue(p.exists())
    def test_wrong_programme_does_not_consume_file(self):
        other=self.engine.create_programme("other")["programme_id"]
        self.engine.configure(other,designated_reviewer="filedrop",reviewer_chain=["filedrop"])
        cid=self.engine.start_cycle(other)["cycle_id"];r=self.engine.submit_report(other,cid)
        p=self.inbound(r);self.assertEqual(self.engine.poll_replies(self.pid),[])
        self.assertTrue(p.exists())
        rows=self.engine.poll_replies(other)
        self.assertEqual(len(rows),1);self.assertEqual(rows[0]["programme_id"],other)
    def test_exact_receipt_not_replayed_after_durable_marker(self):
        p=self.inbound();first=self.engine.poll_replies(self.pid)
        self.assertEqual(len(first),1);self.assertTrue(p.exists())
        self.assertEqual(self.engine.poll_replies(self.pid),[])
        self.assertEqual(len(self.store.rows("messages","direction='inbound'")),1)
    def test_existing_symlink_outbox_is_not_touched_or_successful(self):
        from engineering_bridge.store import sha256_hex
        sentinel=self.root/"outside.txt";sentinel.write_text("fixture")
        target=self.drop.root/"outbox"/(sha256_hex("sym")[:24]+".json")
        try:target.symlink_to(sentinel)
        except (OSError,NotImplementedError):self.skipTest("symlink unavailable")
        result=self.drop.send({"message_id":"m","idempotency_key":"sym","body":{}})
        self.assertFalse(result.ok);self.assertEqual(sentinel.read_text(),"fixture")
    def test_inbound_symlink_not_decoded(self):
        sentinel=self.root/"outside.json";sentinel.write_text(json.dumps({"message_id":"outside","sender":"synthetic","reply_to":self.report["message_id"],"body":APPROVE}))
        target=self.drop.root/"inbox"/"outside.json"
        try:target.symlink_to(sentinel)
        except (OSError,NotImplementedError):self.skipTest("symlink unavailable")
        self.assertEqual(self.engine.poll_replies(self.pid),[])
        self.assertTrue(target.is_symlink())
    def test_typed_outbound_conflict_does_not_coerce_boolean(self):
        first={"message_id":"m","idempotency_key":"typed","body":{"value":1}}
        self.assertTrue(self.drop.send(first).ok)
        self.assertFalse(self.drop.send(dict(first,body={"value":True})).ok)
    def test_db_commit_before_marker_failure_is_recoverable(self):
        self.inbound()
        with patch.object(self.drop,"acknowledge_persisted",side_effect=RuntimeError("fixture marker failure")):
            self.assertEqual(self.engine.poll_replies(self.pid),[])
        self.assertEqual(len(self.store.rows("messages","direction='inbound'")),1)
        self.assertFalse(list((self.drop.root/"inbox"/".done").glob("*.json")))
        self.assertEqual(self.engine.poll_replies(self.pid),[])
        self.assertEqual(len(list((self.drop.root/"inbox"/".done").glob("*.json"))),1)
        self.assertEqual(len(self.store.rows("messages","direction='inbound'")),1)
    def test_file_replacement_after_commit_does_not_get_old_marker(self):
        p=self.inbound()
        original=self.drop.acknowledge_persisted
        def replace_after_db(store,im,mid):
            changed=json.loads(p.read_text());changed["body"]=dict(APPROVE,summary="other")
            p.write_text(json.dumps(changed))
            return original(store,im,mid)
        with patch.object(self.drop,"acknowledge_persisted",side_effect=replace_after_db):
            self.assertEqual(len(self.engine.poll_replies(self.pid)),1)
        self.assertFalse(list((self.drop.root/"inbox"/".done").glob("*.json")))
        self.assertEqual(self.engine.poll_replies(self.pid),[])
        self.assertTrue(p.exists())
        self.assertEqual(len(self.store.rows("messages","direction='inbound'")),1)
    def test_forged_marker_without_db_receipt_does_not_hide_file(self):
        self.inbound();im=self.drop.poll()[0];marker=self.drop._marker(im)
        marker.write_text(json.dumps(self.drop._marker_value(im,"fake-local-id")))
        rows=self.engine.poll_replies(self.pid)
        self.assertEqual(len(rows),1)
        self.assertEqual(len(self.store.rows("messages","direction='inbound'")),1)
        self.assertEqual(json.loads(marker.read_text())["message_id"],"fake-local-id")
    def test_duplicate_json_keys_do_not_consume_file(self):
        p=self.drop.root/"inbox"/"ambiguous.json"
        p.write_text('{"message_id":"one","message_id":"two","sender":"fixture","body":"fixture"}')
        self.assertEqual(self.engine.poll_replies(self.pid),[])
        self.assertTrue(p.exists());self.assertFalse(self.store.rows("messages","direction='inbound'"))
    def test_actual_process_exit_after_db_commit_recovers_marker_without_replay(self):
        import subprocess,sys
        self.inbound()
        script="""
import os,sys
from engineering_bridge.store import BridgeStore
from engineering_bridge.engine import EngineeringBridge
from engineering_bridge.adapters import FileDropAdapter
store=BridgeStore(sys.argv[1]);engine=EngineeringBridge(store);adapter=FileDropAdapter(sys.argv[2]);engine.adapters.register(adapter)
def crash(*args,**kwargs): os._exit(76)
adapter.acknowledge_persisted=crash
engine.poll_replies(sys.argv[3])
"""
        r=subprocess.run([sys.executable,"-c",script,str(self.root/"bridge.db"),str(self.drop.root),self.pid],
                         cwd=str(Path(__file__).resolve().parents[1]),timeout=15)
        self.assertEqual(r.returncode,76)
        self.assertEqual(len(self.store.rows("messages","direction='inbound'")),1)
        self.assertFalse(list((self.drop.root/"inbox"/".done").glob("*.json")))
        self.assertEqual(self.engine.poll_replies(self.pid),[])
        self.assertEqual(len(list((self.drop.root/"inbox"/".done").glob("*.json"))),1)
        self.assertEqual(len(self.store.rows("messages","direction='inbound'")),1)
    def test_malformed_large_timestamp_does_not_block_later_valid_file(self):
        p=self.inbound(name="a-invalid",ext="invalid")
        body=json.loads(p.read_text());body["received_at"]=10**500;p.write_text(json.dumps(body))
        good=self.inbound(name="z-valid",ext="valid")
        try:rows=self.engine.poll_replies(self.pid)
        except OverflowError:rows=[]
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["body_json"],json.dumps(APPROVE))
        self.assertTrue(p.exists() and good.exists())
