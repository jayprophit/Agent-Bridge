"""A local route receipt is necessary, not independent reviewer authentication."""
import json
import tempfile
import unittest
from pathlib import Path
from engineering_bridge.engine import EngineeringBridge
from engineering_bridge.store import BridgeStore
from engineering_bridge.adapters import ManualQueueAdapter
from engineering_bridge.clipboard_bridge import ClipboardBridge

APPROVE=json.dumps({"verdict":"approve","summary":"synthetic local no-work review","findings":[],"instructions":[]})
class ReviewRouteTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.root=Path(t.name)
        self.store=BridgeStore(str(self.root/"bridge.db"));self.addCleanup(self.store.close)
        self.bridge=EngineeringBridge(self.store)
        self.pid=self.bridge.create_programme("synthetic route fixture")["programme_id"]
        self.cycle=self.bridge.start_cycle(self.pid)["cycle_id"]
    def report(self, route=True):
        if route:self.bridge.adapters.register(ManualQueueAdapter(self.store))
        return self.bridge.submit_report(self.pid,self.cycle)
    def ingest(self,report,transport="manual",ext="one",text=APPROVE):
        return self.bridge.store_inbound(self.pid,self.cycle,transport,text,sender="synthetic",
                 reply_to=report["message_id"],external_id=ext)
    def assert_inert(self,row):
        before=self.store.row("cycles","cycle_id",self.cycle)
        result=self.bridge.process_review(row["message_id"])
        self.assertNotEqual(result["status"],"accepted")
        self.assertEqual(self.store.row("cycles","cycle_id",self.cycle),before)
        self.assertFalse(self.store.rows("tasks","cycle_id=?",(self.cycle,)))
        self.assertEqual(self.store.get_setting(self.pid,"review_attempts:"+self.cycle),0)
    def test_no_delivery_receipt_cannot_approve(self):
        r=self.report(False)
        self.assertTrue(r["status"].startswith("blocked:"))
        self.assert_inert(self.ingest(r))
    def test_different_transport_cannot_approve_exact_report(self):
        r=self.report()
        self.assert_inert(self.ingest(r,"unconfigured"))
    def test_modified_inbound_body_with_old_digest_cannot_approve(self):
        r=self.report()
        row=self.ingest(r,text='{"verdict":"hold","summary":"local","findings":[],"instructions":[]}')
        self.store.update("messages","message_id",row["message_id"],{"body_json":APPROVE})
        self.assert_inert(row)
    def test_modified_report_body_with_old_digest_cannot_approve(self):
        r=self.report()
        self.store.update("messages","message_id",r["message_id"],{"body_json":"{}"})
        self.assert_inert(self.ingest(r))
    def test_changed_configured_route_cannot_approve_old_route(self):
        r=self.report()
        self.bridge.configure(self.pid,designated_reviewer="other",reviewer_chain=["other"])
        self.assert_inert(self.ingest(r))
    def test_exact_queued_manual_report_retains_local_workflow(self):
        r=self.report();result=self.bridge.process_review(self.ingest(r)["message_id"])
        self.assertEqual(result["status"],"accepted")
        self.assertEqual(result["cycle_status"],"complete")
    def test_forged_status_without_settled_dispatch_remains_inert(self):
        r=self.report(False)
        self.store.update("messages","message_id",r["message_id"],{
            "transport":"manual","provider":"manual","status":"queued_for_reviewer"})
        self.assert_inert(self.ingest(r))
    def test_clipboard_owner_marked_sent_retains_manual_handoff(self):
        cb=ClipboardBridge(self.bridge,self.pid,str(self.root/"exchange"))
        report=cb.stage_report(self.cycle,text="Synthetic manual no-work report")
        cb.mark_owner_sent(report["message_id"])
        result=cb.import_response(APPROVE,external_id="clipboard-fixture")
        self.assertTrue(result["ok"])
    def test_clipboard_external_identity_cannot_escape_inbox_path(self):
        cb=ClipboardBridge(self.bridge,self.pid,str(self.root/"exchange"))
        cb.stage_report(self.cycle,text="Synthetic manual report")
        escaped=self.root/"escaped.md"
        result=cb.import_response(APPROVE,external_id="../../escaped")
        self.assertTrue(result["ok"])
        self.assertFalse(escaped.exists())
        files=list((self.root/"exchange"/"inbox").iterdir())
        self.assertEqual(len(files),1)
        self.assertEqual(files[0].read_text(),APPROVE)
    def test_clipboard_owner_sent_cannot_relabel_foreign_report(self):
        from engineering_bridge.engine import BridgeError
        cb=ClipboardBridge(self.bridge,self.pid,str(self.root/"exchange"))
        other=self.bridge.create_programme("other")["programme_id"]
        cycle=self.bridge.start_cycle(other)["cycle_id"]
        other_cb=ClipboardBridge(self.bridge,other,str(self.root/"other"))
        report=other_cb.stage_report(cycle,text="Other fixture")
        before=self.store.row("messages","message_id",report["message_id"])
        with self.assertRaises(BridgeError):cb.mark_owner_sent(report["message_id"])
        self.assertEqual(self.store.row("messages","message_id",report["message_id"]),before)
    def test_clipboard_sent_audit_failure_rolls_back_status(self):
        from unittest.mock import patch
        cb=ClipboardBridge(self.bridge,self.pid,str(self.root/"exchange"))
        report=cb.stage_report(self.cycle,text="Synthetic report")
        before=self.store.row("messages","message_id",report["message_id"])
        with patch.object(self.store,"event",side_effect=RuntimeError("synthetic fault")):
            with self.assertRaises(RuntimeError):cb.mark_owner_sent(report["message_id"])
        self.assertEqual(self.store.row("messages","message_id",report["message_id"]),before)
    def test_clipboard_restage_does_not_downgrade_sent_marker(self):
        cb=ClipboardBridge(self.bridge,self.pid,str(self.root/"exchange"))
        report=cb.stage_report(self.cycle,text="Synthetic report")
        cb.mark_owner_sent(report["message_id"])
        again=cb.stage_report(self.cycle,text="Synthetic report")
        self.assertEqual(report["message_id"],again["message_id"])
        self.assertEqual(self.store.row("messages","message_id",report["message_id"])["status"],"owner_pasted")
    def test_tampered_existing_outbox_file_is_not_reused_or_overwritten(self):
        from engineering_bridge.engine import BridgeError
        cb=ClipboardBridge(self.bridge,self.pid,str(self.root/"exchange"))
        report=cb.stage_report(self.cycle,text="Synthetic report")
        path=Path(report["path"]);path.write_text("tampered local fixture")
        with self.assertRaises(BridgeError):cb.stage_report(self.cycle,text="Synthetic report")
        self.assertEqual(path.read_text(),"tampered local fixture")
    def test_copy_command_quotes_path_with_spaces(self):
        import shlex
        cb=ClipboardBridge(self.bridge,self.pid,str(self.root/"exchange with spaces"))
        report=cb.stage_report(self.cycle,text="Synthetic report")
        self.assertEqual(report["copy_command"],"pbcopy < "+shlex.quote(report["path"]))
