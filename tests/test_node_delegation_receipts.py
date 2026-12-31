"""Actual injected local callbacks and in-memory remote receipts, no external calls."""
import unittest
from nodes.node_descriptor import NodeDescriptor
from nodes.node_registry import NodeRegistry
from nodes.node_router import NodeRouter, TaskRequirements
from nodes.trust_registry import TrustRegistry
from nodes.task_delegator import TaskDelegator, NodeTransport, DelegationResult

class DelegationReceiptTests(unittest.TestCase):
    def setUp(self):
        self.registry=NodeRegistry()
        self.registry.register(NodeDescriptor(node_id="local",online=True,tools=["fixture.read"]))
        self.registry.register(NodeDescriptor(node_id="peer",online=True,tools=["fixture.remote"]))
        self.trust=TrustRegistry("local")
        self.trust.pair_node("peer","TRUSTED_NODE")
        self.router=NodeRouter(self.registry,self.trust,"local")
    def local_req(self):
        return TaskRequirements(required_tools=["fixture.read"],privacy_policy="LOCAL_ONLY")
    def remote_req(self):
        return TaskRequirements(required_tools=["fixture.remote"],data_locality="can_delegate")
    def delegator(self,**kw):
        return TaskDelegator(self.registry,self.trust,self.router,local_node_id="local",**kw)
    def test_no_executor_does_not_claim_local_completion(self):
        d=self.delegator()
        r=d.delegate("task","inspect","fixture",self.local_req())
        self.assertEqual(r.status,"UNAVAILABLE")
        self.assertFalse(r.verified)
        self.assertEqual(d.get_delegation_history()[0].status,"UNAVAILABLE")
    def test_actual_local_callback_receipt_and_detached_history(self):
        invoked=[]
        def callback(request):
            invoked.append(request.task_id)
            return {"ok":True,"result_reference":"fixture:one","result_summary":"read fixture"}
        d=self.delegator(local_executor=callback)
        r=d.delegate("task","inspect","fixture",self.local_req())
        self.assertEqual(invoked,["task"])
        self.assertEqual(r.status,"COMPLETED")
        self.assertFalse(r.verified)
        self.assertEqual(r.result_reference,"fixture:one")
        r.status="FAILED"
        self.assertEqual(d.get_delegation_status(r.delegation_id).status,"COMPLETED")
        d.get_delegation_history()[0].status="CANCELLED"
        self.assertEqual(d.get_delegation_history()[0].status,"COMPLETED")
    def test_callback_exception_is_uncertain_and_not_retried(self):
        invoked=[]
        def callback(request):
            invoked.append(request.task_id)
            raise RuntimeError("fixture failure")
        d=self.delegator(local_executor=callback)
        r=d.delegate("task","inspect","fixture",self.local_req())
        self.assertEqual(r.status,"UNCERTAIN")
        self.assertEqual(invoked,["task"])
        self.assertEqual(d.wait_for_result(r.delegation_id,0.1).status,"UNCERTAIN")
        self.assertEqual(invoked,["task"])
    def test_malformed_callback_cannot_claim_completed(self):
        for value in (True,{"ok":1,"result_reference":"fixture"},{"ok":True}, {"ok":True,"result_reference":"", "result_summary":"done"}):
            r=self.delegator(local_executor=lambda req:value).delegate("task","inspect","fixture",self.local_req())
            self.assertEqual(r.status,"UNCERTAIN")
    def test_remote_submission_is_pending_until_exact_simulated_result(self):
        d=self.delegator()
        r=d.delegate("task","inspect","fixture",self.remote_req())
        self.assertEqual(r.status,"PENDING")
        req=d.transport.get_pending_request(r.delegation_id)
        self.assertEqual(req.task_id,"task")
        req.task_id="spoof"
        self.assertEqual(d.transport.get_pending_request(r.delegation_id).task_id,"task")
        forged=DelegationResult(r.delegation_id,"wrong","local","peer",status="COMPLETED",verified=True)
        self.assertFalse(d.transport.complete_delegation(forged))
        self.assertEqual(d.get_delegation_status(r.delegation_id).status,"PENDING")
        result=DelegationResult(r.delegation_id,"task","local","peer",status="COMPLETED",verified=True)
        self.assertTrue(d.transport.complete_delegation(result))
        final=d.get_delegation_status(r.delegation_id)
        self.assertEqual(final.status,"SIMULATED")
        self.assertFalse(final.verified)
        self.assertFalse(d.transport.complete_delegation(result))
        self.assertEqual(d.wait_for_result(r.delegation_id,0.1).status,"SIMULATED")
    def test_explicit_transport_reject_or_exception_never_completed(self):
        class Rejected(NodeTransport):
            def send_delegation(self,request):return False
        class Uncertain(NodeTransport):
            def send_delegation(self,request):raise RuntimeError("fixture")
        for transport,status in ((Rejected("local"),"REJECTED"),(Uncertain("local"),"UNCERTAIN")):
            self.assertEqual(self.delegator(transport=transport).delegate(
                "task","inspect","fixture",self.remote_req()).status,status)
    def test_timeout_is_observation_not_cancel_or_execution(self):
        d=self.delegator()
        r=d.delegate("task","inspect","fixture",self.remote_req())
        self.assertEqual(d.wait_for_result(r.delegation_id,0).status,"TIMEOUT")
        self.assertEqual(d.get_delegation_status(r.delegation_id).status,"PENDING")
        self.assertIsNotNone(d.transport.get_pending_request(r.delegation_id))
        for invalid in (True,-1,float("nan"),float("inf"),86401):
            with self.assertRaises(ValueError):d.wait_for_result(r.delegation_id,invalid)
    def test_remote_result_and_identity_cannot_be_reopened(self):
        d=self.delegator()
        r=d.delegate("task","inspect","fixture",self.remote_req())
        request=d.transport.get_pending_request(r.delegation_id)
        actual=DelegationResult(r.delegation_id,"task","local","peer",status="COMPLETED")
        self.assertTrue(d.transport.complete_delegation(actual))
        d.transport.get_result(r.delegation_id).status="COMPLETED"
        self.assertEqual(d.transport.get_result(r.delegation_id).status,"SIMULATED")
        self.assertFalse(d.transport.send_delegation(request))
        self.assertFalse(d.transport.complete_delegation(actual))
    def test_cancel_pending_fences_late_fixture_completion(self):
        d=self.delegator()
        r=d.delegate("task","inspect","fixture",self.remote_req())
        self.assertTrue(d.cancel_delegation(r.delegation_id))
        late=DelegationResult(r.delegation_id,"task","local","peer",status="COMPLETED")
        self.assertFalse(d.transport.complete_delegation(late))
        self.assertEqual(d.get_delegation_status(r.delegation_id).status,"CANCELLED")
        self.assertFalse(d.cancel_delegation(r.delegation_id))

if __name__ == "__main__":
    unittest.main()
