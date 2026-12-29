"""Fail-closed tests for the shadow receipt boundary."""
import copy
import unittest
from unittest.mock import patch
from tools.shadow_full_qualification import Ledger, digest, validate_plan, SHARDS, SCHEMA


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

    @patch("tools.shadow_full_qualification.revision",return_value={"revision":"r","tree":"t"})
    def test_manifest_rejects_missing_or_duplicate_partition(self,_revision):
        cases=[{"id":str(i)} for i in range(31)]
        assignments={s:{"nodes":[],"mutations":[]} for s in SHARDS}
        assignments[SHARDS[0]]={"nodes":["node"],"mutations":cases}
        plan={"schema":SCHEMA,"revision":"r","tree":"t","collection":[{"node":"node"}],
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
