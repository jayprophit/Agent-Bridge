"""Valid review syntax cannot substitute for the actual delivered report route."""
import json
import unittest
from tests.test_engineering_bridge import Base, FailingAdapter, instr, review
from engineering_bridge.engine import EngineeringBridge

class TestReviewTransportAuthority(Base):
    def stage(self,bridge=None):
        bridge=bridge or self.bridge
        cycle=bridge.start_cycle(self.pid)["cycle_id"]
        return cycle,bridge.submit_report(self.pid,cycle)

    def inbound(self,cycle,report,transport,bridge=None):
        bridge=bridge or self.bridge
        return bridge.store_inbound(self.pid,cycle,transport,
            review("revise",[instr("Synthetic review task")]),sender="test-reviewer",
            reply_to=report["message_id"],external_id="probe")["message_id"]

    def test_wrong_adapter_cannot_authorize_same_report(self):
        cycle,report=self.stage()
        self.assertEqual(report["transport"],"manual")
        mid=self.inbound(cycle,report,"webhook")
        self.assertEqual(self.bridge.process_review(mid)["status"],"rejected_transport_authority")
        self.assertEqual(self.store.rows("tasks"),[])

    def test_undelivered_report_cannot_authorize_execution(self):
        empty=EngineeringBridge(self.store)
        cycle,report=self.stage(empty)
        self.assertTrue(report["status"].startswith("blocked:"))
        mid=self.inbound(cycle,report,"manual",empty)
        self.assertEqual(empty.process_review(mid)["status"],"rejected_transport_authority")
        self.assertEqual(self.store.rows("tasks"),[])

    def test_failed_delivery_queued_marker_is_not_a_receipt(self):
        self.registry.register(FailingAdapter(name="failed"))
        self.bridge.configure(self.pid,designated_reviewer="failed",reviewer_chain=["failed"])
        cycle,report=self.stage()
        self.assertEqual(report["status"],"queued_for_reviewer")  # legacy pending marker
        self.assertIsNone(report["provider"])
        mid=self.inbound(cycle,report,"failed")
        self.assertEqual(self.bridge.process_review(mid)["status"],"rejected_transport_authority")
        self.assertEqual(self.store.rows("tasks"),[])

    def test_designation_change_requires_new_delivered_report(self):
        cycle,report=self.stage()
        self.bridge.configure(self.pid,designated_reviewer="new-reviewer",reviewer_chain=["new-reviewer"])
        mid=self.inbound(cycle,report,"manual")
        self.assertEqual(self.bridge.process_review(mid)["status"],"rejected_transport_authority")
        self.assertEqual(self.store.rows("tasks"),[])

    def test_changed_inbound_bytes_rejected(self):
        cycle,report=self.stage()
        mid=self.inbound(cycle,report,"manual")
        self.store.update("messages","message_id",mid,{"body_json":review("revise",[instr("Replacement")])})
        self.assertEqual(self.bridge.process_review(mid)["status"],"rejected_review_integrity")
        self.assertEqual(self.store.rows("tasks"),[])

    def test_matching_actual_route_remains_accepted(self):
        cycle,report=self.stage()
        mid=self.inbound(cycle,report,"manual")
        self.assertEqual(self.bridge.process_review(mid)["status"],"accepted")
        self.assertEqual(len(self.store.rows("tasks")),1)

if __name__=="__main__":unittest.main()
