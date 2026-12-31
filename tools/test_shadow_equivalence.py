"""Negative controls for the paired-run comparison, not native equivalence proof."""
import copy
import unittest
from unittest.mock import patch

from tools import shadow_equivalence as eq
from tools import shadow_full_qualification as shadow


def phase(name,outcome="passed",subtest=False,reason=None):
    result={"phase":name,"outcome":outcome,"subtest":subtest}
    if reason is not None:
        result["reason"]=reason
    return result


def passed(subs=0):
    return [phase("setup")]+[phase("call",subtest=True) for _ in range(subs)]+[phase("call"),phase("teardown")]


class EquivalenceTests(unittest.TestCase):
    def fixture(self):
        intake,approval=shadow.MUTATION_NODES
        catalog=[{"id":"a","node":intake},{"id":"b","node":intake},{"id":"c","node":approval}]
        plan={"collection":[{"node":"ordinary"},{"node":intake},{"node":approval}],
              "mutation_catalog":catalog}
        ordinary=[phase("setup","skipped",reason="missing fixture"),phase("teardown")]
        full={"ordinary":ordinary,intake:passed(2),approval:passed(1)}
        split={"ordinary":copy.deepcopy(ordinary)}
        mutations={"a":passed(1),"b":passed(1),"c":passed(1)}
        return full,split,mutations,plan

    def test_same_ordinary_lifecycle_skip_and_mutation_subreports(self):
        eq.compare_phase_receipts(*self.fixture())

    def test_reject_differing_skip_reason_and_skipped_call(self):
        full,split,outer,plan=self.fixture()
        split["ordinary"][0]["reason"]="different dependency"
        with self.assertRaises(RuntimeError):
            eq.compare_phase_receipts(full,split,outer,plan)
        split["ordinary"]=passed()
        with self.assertRaises(RuntimeError):
            eq.compare_phase_receipts(full,split,outer,plan)

    def test_reject_missing_or_extra_node_and_incomplete_mutation(self):
        full,split,outer,plan=self.fixture()
        with self.assertRaises(RuntimeError):
            eq.compare_phase_receipts(full,{},outer,plan)
        extra=dict(split,unknown=passed())
        with self.assertRaises(RuntimeError):
            eq.compare_phase_receipts(full,extra,outer,plan)
        outer["a"]=passed(0)
        with self.assertRaises(RuntimeError):
            eq.compare_phase_receipts(full,split,outer,plan)
        outer.pop("a")
        with self.assertRaises(RuntimeError):
            eq.compare_phase_receipts(full,split,outer,plan)

    def test_mutation_proof_fields_reject_falsified_counts_and_skips(self):
        case={"label":"flip","target":"x.py","expected":["test_expected"],"targets":["test_x.py"]}
        record={"mutation":"flip","target":"x.py","targeted_tests":["test_expected"],
                "anchor_match_count":1,"applied":True,"compiled":True,"returncode":1,
                "detected":True,"missing_expected_tests":[],"unexpected_errors_or_skips":[],
                "failed_tests":["test_x.py::test_expected"],"duration_s":20,"workdir":"temp"}
        self.assertNotIn("duration_s",eq.validate_mutation_record(record,case))
        for key,value in (("anchor_match_count",True),("detected",False),("returncode",0),
                          ("unexpected_errors_or_skips",["skip"]),("failed_tests",[])):
            bad=dict(record,**{key:value})
            with self.assertRaises(RuntimeError):
                eq.validate_mutation_record(bad,case)

    def test_catalog_does_not_allow_reorder_or_wrong_target(self):
        case={"id":"a","group":"M1F","label":"flip","target":"x.py","expected":["test_expected"],"targets":["test_x.py"]}
        other=dict(case,id="b",group="M1E")
        record={"mutation":"flip","target":"x.py","targeted_tests":["test_expected"],
                "anchor_match_count":1,"applied":True,"compiled":True,"returncode":1,
                "detected":True,"missing_expected_tests":[],"unexpected_errors_or_skips":[],
                "failed_tests":["test_x.py::test_expected"]}
        raw={g:{"kind":kind,"targets":["test_x.py"],"records":[record]} for g,kind in eq.KINDS.items()}
        self.assertEqual(set(eq.catalog_records(raw,[case,other])),{"a","b"})
        raw["M1E"]["targets"]=["wrong.py"]
        with self.assertRaises(RuntimeError):
            eq.catalog_records(raw,[case,other])

    @patch("tools.shadow_equivalence.environment_identity",return_value={"runtime":"exact"})
    def test_environment_mismatch_fails_closed(self,_identity):
        eq.assert_environment({"equivalence_environment":{"runtime":"exact"}})
        with self.assertRaises(RuntimeError):
            eq.assert_environment({"equivalence_environment":{"runtime":"different"}})
        with self.assertRaises(RuntimeError):
            eq.assert_environment({})


if __name__=="__main__":
    unittest.main()
