"""Fail-closed tests for the shadow receipt boundary."""
import copy
import unittest
from unittest.mock import patch
from tools.shadow_full_qualification import (Ledger, digest, validate_plan, SHARDS, SCHEMA,
                                             validate_receipts, validate_mutation_evidence_scope, MUTATION_NODES)


class ShadowReceiptTests(unittest.TestCase):
    def test_ordinary_rejects_missing_receipt_and_unexplained_skip(self):
        ledger=Ledger()
        ledger.executed=["node"]
        with self.assertRaises(RuntimeError):
            ledger.receipt(["node"],0)
        ledger.reports={"node":[{"phase":"setup","outcome":"skipped","subtest":False},
                                {"phase":"teardown","outcome":"passed","subtest":False}]}
        with self.assertRaises(RuntimeError):
            ledger.receipt(["node"],0)
        ledger.reports["node"][0]["reason"]="native dependency unavailable"
        self.assertEqual(ledger.receipt(["node"],0),ledger.reports)
        with self.assertRaises(RuntimeError):
            ledger.receipt(["node"],1)

    def test_mutation_receipt_rejects_failed_subtest(self):
        ledger=Ledger()
        ledger.executed=["node"]
        ledger.reports={"node":[{"phase":"setup","outcome":"passed","subtest":False},
                                {"phase":"call","outcome":"failed","subtest":True},
                                {"phase":"call","outcome":"passed","subtest":False},
                                {"phase":"teardown","outcome":"passed","subtest":False}]}
        with self.assertRaises(RuntimeError):
            ledger.receipt(["node"],0)
        ledger.reports["node"][1]["outcome"]="passed"
        self.assertEqual(ledger.receipt(["node"],0),ledger.reports)

    def test_aggregate_phase_verifier_rejects_passed_setup_teardown_only(self):
        def phase(name,outcome="passed",subtest=False):
            return {"phase":name,"outcome":outcome,"subtest":subtest}
        valid=[phase("setup"),phase("call"),phase("teardown")]
        self.assertEqual(validate_receipts({"node":valid},["node"],mutation=True),{"node":valid})
        for bad in ([],[phase("setup"),phase("teardown")],
                    [phase("setup"),phase("call"),phase("call"),phase("teardown")],
                    [phase("call"),phase("setup"),phase("teardown")]):
            with self.assertRaises(RuntimeError):
                validate_receipts({"node":bad},["node"])
            with self.assertRaises(RuntimeError):
                validate_receipts({"node":bad},["node"],mutation=True)

    def test_aggregate_rejects_raw_mutation_wrong_kind_or_targets(self):
        case={"group":"M1F","targets":["exact-target"]}
        good={"kind":"M1F-actions-intake-mutations","targets":["exact-target"],"records":[{}]}
        validate_mutation_evidence_scope(good,case)
        for key,value in (("targets",["wrong-target"]),("kind","wrong-kind"),("records",[])):
            bad=dict(good); bad[key]=value
            with self.assertRaises(RuntimeError): validate_mutation_evidence_scope(bad,case)

    @patch("tools.shadow_full_qualification.revision",return_value={"revision":"r","tree":"t"})
    def test_manifest_rejects_missing_or_duplicate_partition(self,_revision):
        reverse={v:k for k,v in MUTATION_NODES.items()}
        cases=[{"id":("M1F" if i<23 else "M1E")+":"+str(i),
                "group":"M1F" if i<23 else "M1E",
                "node":reverse["M1F" if i<23 else "M1E"],
                "label":"case"+str(i),"target":"source","expected":["test"],"targets":["tests"]}
               for i in range(31)]
        assignments={s:{"nodes":[],"mutations":[]} for s in SHARDS}
        assignments[SHARDS[0]]={"nodes":["node"],"mutations":cases}
        plan={"schema":SCHEMA,"revision":"r","tree":"t","collection":[{"node":"node"}]+[{"node":n} for n in MUTATION_NODES],
              "mutation_catalog":cases,"assignments":assignments}
        plan["digest"]=digest(plan)
        validate_plan(plan)
        for action in ("duplicate","missing"):
            bad=copy.deepcopy(plan)
            if action=="duplicate": bad["assignments"][SHARDS[1]]["nodes"].append("node")
            else: bad["assignments"][SHARDS[0]]["mutations"].pop()
            bad.pop("digest")
            bad["digest"]=digest(bad)
            with self.assertRaises(RuntimeError): validate_plan(bad)


if __name__=="__main__":
    unittest.main()
