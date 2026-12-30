"""Local synthetic adapter accounting and delivery state, no external requests."""
import tempfile
import threading
import unittest
from pathlib import Path
from engineering_bridge.engine import EngineeringBridge, BridgeError
from engineering_bridge.adapters import Adapter, AdapterReceipt, AdapterRegistry, COST_PAID, COST_FREE, STATUS_OK, STATUS_PROVIDER_UNAVAILABLE
from engineering_bridge.store import BridgeStore, StoreError

class FixtureAdapter(Adapter):
    def __init__(self,name="fixture",caps=None,callback=None):
        self.name=name
        self.caps=caps if caps is not None else {"cost_class":COST_FREE,"max_call_cost_gbp":0}
        self.callback=callback; self.calls=[]
    def capabilities(self):
        return self.caps
    def send(self,msg):
        self.calls.append(msg["message_id"])
        if self.callback: return self.callback(msg)
        return AdapterReceipt(True,STATUS_OK,self.name,cost_class=self.caps["cost_class"],cost_gbp=self.caps["max_call_cost_gbp"])

class DeliveryReservationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path=str(Path(self.tmp.name)/"bridge.db")
        self.store=BridgeStore(self.path); self.addCleanup(self.store.close)
        self.reg=AdapterRegistry(); self.bridge=EngineeringBridge(self.store,adapters=self.reg)
        self.pid=self.bridge.create_programme("Fixture")["programme_id"]
    def setup_adapter(self,a,limit=0,chain=None,independent=False):
        self.reg.register(a)
        self.bridge.configure(self.pid,designated_reviewer=a.name,reviewer_chain=chain or [a.name],
                              independence_required=independent,additional_expenditure_limit_gbp=limit)
    def msg(self,key="same",body=None,bridge=None):
        return (bridge or self.bridge).send_message(self.pid,None,kind="note",body=body or {"fixture":1},
                    sender_id="pi",recipient_id="reviewer",idempotency_key=key)
    def deliver(self,msg,bridge=None):
        return (bridge or self.bridge)._deliver(self.pid,msg,require_independent=False)
    def test_nonfinite_invalid_budget_and_ledger_values_fail_closed(self):
        for v in (float("nan"),float("inf"),True,-1,"NaN"):
            with self.assertRaises((BridgeError,StoreError,ValueError)): self.bridge.configure(self.pid,additional_expenditure_limit_gbp=v)
        for v in (float("inf"),float("nan"),True,-1):
            with self.assertRaises((BridgeError,StoreError,ValueError)): self.store.add_expenditure(self.pid,"fixture","m","test",v)
        self.assertEqual(self.store.expenditure_total(self.pid),0)
    def test_unknown_cost_declaration_or_paid_zero_bound_never_dispatches(self):
        for i,caps in enumerate(({},{"cost_class":"UNKNOWN","max_call_cost_gbp":0},
                                  {"cost_class":COST_PAID,"max_call_cost_gbp":0},
                                  {"cost_class":COST_FREE,"max_call_cost_gbp":-1},
                                  {"cost_class":COST_PAID,"max_call_cost_gbp":float("nan")})):
            a=FixtureAdapter(caps=caps)
            self.setup_adapter(a,limit=1)
            r=self.deliver(self.msg(str(i)))
            self.assertTrue(r["status"].startswith("blocked:"))
            self.assertEqual(a.calls,[])
    def test_changed_body_or_identity_under_same_key_not_duplicate(self):
        m=self.msg()
        self.assertTrue(self.msg()["duplicate_send_suppressed"])
        with self.assertRaises(BridgeError):self.msg(body={"fixture":2})
        with self.assertRaises(BridgeError):
            self.bridge.send_message(self.pid,None,kind="note",body={"fixture":1},sender_id="other",
                    recipient_id="reviewer",idempotency_key="same")
        self.assertEqual(self.store.row("messages","message_id",m["message_id"])["body_sha256"],m["body_sha256"])
    def test_concurrent_same_message_only_one_callback(self):
        entered=threading.Event(); release=threading.Event(); result=[]; errors=[]
        def callback(msg):
            entered.set(); release.wait(5)
            return AdapterReceipt(True,STATUS_OK,"fixture")
        a=FixtureAdapter(callback=callback);self.setup_adapter(a)
        other=BridgeStore(self.path);self.addCleanup(other.close)
        b=EngineeringBridge(other,adapters=self.reg)
        m=self.msg()
        def one():
            try:result.append(self.deliver(m))
            except BaseException as e:errors.append(e)
        t=threading.Thread(target=one);t.start()
        try:
            self.assertTrue(entered.wait(3)); self.deliver(m,b)
            self.assertEqual(len(a.calls),1)
        finally:
            release.set();t.join(5)
        self.assertEqual(errors,[])
        self.assertEqual(self.store.row("messages","message_id",m["message_id"])["status"],"delivered")
    def test_competing_messages_reserve_budget_before_callback(self):
        entered=threading.Event();release=threading.Event(); errors=[]
        def cb(msg):
            entered.set();release.wait(5)
            return AdapterReceipt(True,STATUS_OK,"fixture",cost_class=COST_PAID,cost_gbp=0.006)
        a=FixtureAdapter(caps={"cost_class":COST_PAID,"max_call_cost_gbp":0.006},callback=cb)
        self.setup_adapter(a,limit=0.01)
        other=BridgeStore(self.path);self.addCleanup(other.close)
        b=EngineeringBridge(other,adapters=self.reg)
        m1,m2=self.msg("one"),self.msg("two")
        def one():
            try:self.deliver(m1)
            except BaseException as e:errors.append(e)
        t=threading.Thread(target=one);t.start()
        try:
            self.assertTrue(entered.wait(3))
            r=self.deliver(m2,b)
            self.assertEqual(r["status"],"blocked:BUDGET_EXHAUSTED")
            self.assertEqual(len(a.calls),1)
        finally:
            release.set();t.join(5)
        self.assertFalse(errors)
        self.assertAlmostEqual(self.store.expenditure_total(self.pid),0.006)
    def test_exception_or_unknown_receipt_does_not_fallback_or_replay(self):
        def fail(msg):raise RuntimeError("synthetic after effect")
        a=FixtureAdapter(callback=fail); b=FixtureAdapter(name="fallback")
        self.reg.register(b);self.setup_adapter(a,chain=["fixture","fallback"])
        m=self.msg()
        r=self.deliver(m)
        self.assertEqual(r["status"],"blocked:DELIVERY_RECONCILIATION_REQUIRED")
        self.assertEqual(b.calls,[])
        self.deliver(m);self.assertEqual(len(a.calls),1)
    def test_unknown_failure_receipt_never_reroutes(self):
        a=FixtureAdapter(callback=lambda msg:AdapterReceipt(False,STATUS_PROVIDER_UNAVAILABLE,"fixture",retryable=True))
        b=FixtureAdapter(name="fallback")
        self.reg.register(b);self.setup_adapter(a,chain=["fixture","fallback"])
        self.assertEqual(self.deliver(self.msg())["status"],"blocked:DELIVERY_RECONCILIATION_REQUIRED")
        self.assertEqual(b.calls,[])
    def test_paid_provider_missing_or_malformed_usage_is_ambiguous(self):
        import json
        from engineering_bridge.adapters import OpenAICompatibleAdapter
        for usage in (None,{},{"total_tokens":True},{"total_tokens":-1},{"total_tokens":"100"}):
            payload={"id":"id","choices":[{"message":{"content":"fixture"}}]}
            if usage is not None:payload["usage"]=usage
            adapter=OpenAICompatibleAdapter("fixture","https://fixture.invalid/v1","m",
                cost_class=COST_PAID,cost_per_1k_tokens_gbp=0.01,max_call_cost_gbp=0.01,
                http_post=lambda *args:(200,{},json.dumps(payload)))
            result=adapter.send({"message_id":"x","body":"fixture"})
            self.assertFalse(result.ok)
            self.assertEqual(result.effect_state,"unknown")
            self.assertEqual(adapter.poll(),[])
    def test_cross_programme_report_and_cycle_binding_refused_before_dispatch(self):
        a=FixtureAdapter();self.setup_adapter(a)
        other=self.bridge.create_programme("Different")["programme_id"]
        foreign=self.bridge.start_cycle(other)["cycle_id"]
        with self.assertRaises(BridgeError):self.bridge.build_report(self.pid,foreign)
        with self.assertRaises(BridgeError):self.bridge.submit_report(self.pid,foreign)
        with self.assertRaises(BridgeError):self.bridge.send_message(self.pid,foreign,kind="note",
            body={"fixture":1},sender_id="pi",recipient_id="reviewer",idempotency_key="foreign")
        self.assertFalse(a.calls)
        self.assertEqual(self.store.row("cycles","cycle_id",foreign)["status"],"active")
    def test_report_is_registered_to_cycle_before_adapter_callback_and_not_replaced(self):
        observed=[]
        def cb(msg):
            cyc=self.store.row("cycles","cycle_id",msg["cycle_id"])
            observed.append((cyc["report_message_id"],cyc["status"]))
            return AdapterReceipt(True,STATUS_OK,"fixture")
        a=FixtureAdapter(callback=cb);self.setup_adapter(a)
        cid=self.bridge.start_cycle(self.pid)["cycle_id"]
        report=self.bridge.build_report(self.pid,cid)
        result=self.bridge.submit_report(self.pid,cid,report)
        self.assertEqual(observed,[(result["message_id"],"awaiting_review")])
        self.assertEqual(self.bridge.submit_report(self.pid,cid)["message_id"],result["message_id"])
        self.assertEqual(len(a.calls),1)
        changed=dict(report,evidence_sha256="a"*64)
        with self.assertRaises(BridgeError):self.bridge.submit_report(self.pid,cid,changed)
        self.store.update("cycles","cycle_id",cid,{"status":"complete"})
        with self.assertRaises(BridgeError):self.bridge.submit_report(self.pid,cid,report)
        self.assertEqual(self.store.row("cycles","cycle_id",cid)["status"],"complete")
    def test_actual_process_exit_after_reservation_never_replays(self):
        import subprocess,sys,os
        a=FixtureAdapter(caps={"cost_class":COST_PAID,"max_call_cost_gbp":0.005})
        self.setup_adapter(a,limit=0.01)
        m=self.msg()
        code="""
import os,sys
from engineering_bridge.store import BridgeStore
from engineering_bridge.engine import EngineeringBridge
from engineering_bridge.adapters import Adapter,AdapterRegistry,COST_PAID
class Crash(Adapter):
 name="fixture"
 def capabilities(self): return {"cost_class":COST_PAID,"max_call_cost_gbp":0.005}
 def send(self,msg): os._exit(0)
store=BridgeStore(sys.argv[1]);reg=AdapterRegistry();reg.register(Crash())
bridge=EngineeringBridge(store,adapters=reg)
bridge._deliver(sys.argv[2],store.row("messages","message_id",sys.argv[3]),require_independent=False)
raise SystemExit(19)
"""
        done=subprocess.run([sys.executable,"-c",code,self.path,self.pid,m["message_id"]],timeout=15,
                            capture_output=True,text=True)
        self.assertEqual(done.returncode,0,done.stderr)
        row=self.store.row("outbound_dispatch","message_id",m["message_id"])
        self.assertEqual(row["state"],"reserved")
        self.assertEqual(self.deliver(m)["status"],"dispatching")
        self.assertEqual(a.calls,[])
        self.assertEqual(self.bridge.run_cycle(self.pid)["stopped"],"DELIVERY_RECONCILIATION_REQUIRED")
        self.assertAlmostEqual(self.bridge.budget_status(self.pid)["reserved_gbp"],0.005)
    def test_settlement_failure_persists_uncertain_reported_cost_once(self):
        from unittest.mock import patch
        a=FixtureAdapter(caps={"cost_class":COST_PAID,"max_call_cost_gbp":0.005})
        self.setup_adapter(a,limit=0.01)
        real=self.store.event
        def fault(kind,*args,**kw):
            if kind=="delivery.ok":raise RuntimeError("injected settlement fault")
            return real(kind,*args,**kw)
        m=self.msg()
        with patch.object(self.store,"event",side_effect=fault):
            result=self.deliver(m)
        self.assertEqual(result["status"],"blocked:DELIVERY_RECONCILIATION_REQUIRED")
        self.assertAlmostEqual(self.store.expenditure_total(self.pid),0.005)
        self.deliver(m);self.assertEqual(len(a.calls),1)
        self.assertEqual(self.store.conn.execute("SELECT COUNT(*) FROM ledger").fetchone()[0],1)
    def test_schema_v1_additive_migration_preserves_legacy_and_refuses_unbound_replay(self):
        a=FixtureAdapter();self.setup_adapter(a)
        m=self.msg()
        self.store.update("messages","message_id",m["message_id"],{"status":"delivered"})
        with self.store.tx() as c:
            c.execute("DROP TABLE outbound_dispatch")
            c.execute("UPDATE meta SET value='1' WHERE key='schema_version'")
        other=BridgeStore(self.path);self.addCleanup(other.close)
        b=EngineeringBridge(other,adapters=self.reg)
        self.assertEqual(other.conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0],"2")
        self.assertEqual(other.row("messages","message_id",m["message_id"])["status"],"delivered")
        with self.assertRaises(BridgeError):self.msg(bridge=b)
        self.assertEqual(a.calls,[])
    def test_reported_overrun_or_failure_cost_is_recorded_not_hidden(self):
        a=FixtureAdapter(caps={"cost_class":COST_PAID,"max_call_cost_gbp":0.005},
                         callback=lambda msg:AdapterReceipt(False,STATUS_PROVIDER_UNAVAILABLE,"fixture",
                                   cost_class=COST_PAID,cost_gbp=0.008))
        self.setup_adapter(a,limit=0.01)
        r=self.deliver(self.msg())
        self.assertEqual(r["status"],"blocked:DELIVERY_RECONCILIATION_REQUIRED")
        self.assertAlmostEqual(self.store.expenditure_total(self.pid),0.008)
        self.assertFalse(self.bridge.budget_permits(self.pid,COST_PAID,0.001)[0])
if __name__=="__main__": unittest.main()
