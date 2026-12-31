"""Local coverage receipt and denominator controls."""
import copy
import unittest

from tools.report_local_coverage import _merge


class LocalCoverageTests(unittest.TestCase):
    def setUp(self):
        self.ids={"AI-001","DEV-001","PHY-001"}
        self.rows=[{"problem_id":i,"title":i,"historical_implementation_status":"SOLVED_V08",
                    "evidence_category":"registry_only","has_source_symbol_candidate":True}
                   for i in sorted(self.ids)]
        self.static={"schema":"agent-bridge.canonical-static-evidence-audit/v1",
                     "git_revision":"rev","tracked_worktree_modified":False,
                     "registry_sha256":"r","requirements":self.rows}
        self.criteria=[{"id":"AI-001-Q1","requirement_id":"AI-001","statement":"local",
                        "boundary":"fixture","tests":["tests.foo.Test.test_one"]}]
        self.results=[{"criterion_id":"AI-001-Q1","requirement_id":"AI-001","statement":"local",
                       "boundary":"fixture","independent_acceptance":"NOT_CLAIMED","scoped_passed":True,
                       "test_results":[{"selector":"tests.foo.Test.test_one","passed":True,
                                        "tests_run":1,"errors":0,"failures":0,"skips":0}]}]
        self.scoped={"schema":"agent-bridge.main-local-scoped-qualification/v1","revision":"rev","tree":"tree",
                     "tracked_modified":False,"registry_sha256":"r","criteria_sha256":"c",
                     "complete_requirement_acceptance":None,"results":self.results,"criteria_total":1,
                     "criteria_passed":1,"requirements_with_partial_scoped_evidence":1}

    def report(self):
        return _merge(self.static,self.scoped,self.criteria,revision="rev",tree="tree",
                      criteria_hash="c",expected_ids=self.ids)

    def test_only_exact_scoped_evidence_counts_not_historical_status_or_symbols(self):
        out=self.report();summary=out["summary"]
        self.assertEqual(summary["registered_ids"],3)
        self.assertEqual(summary["ids_with_passing_local_criteria"],1)
        self.assertEqual(summary["ids_without_passing_local_criteria"],2)
        self.assertEqual(summary["local_scoped_evidence_coverage_percent"],33.33)
        self.assertIsNone(summary["complete_requirement_acceptance_count"])
        self.assertEqual(out["domains"]["PHY"]["ids_with_passing_local_criteria"],0)
        self.assertEqual({r["local_evidence_status"] for r in out["requirements"]},
                         {"PARTIAL_LOCAL_SCOPED_EVIDENCE","NO_CURRENT_LOCAL_SCOPED_EVIDENCE"})

    def test_inconsistent_revision_tree_registry_scope_or_dirty_result_fails(self):
        for k,v in (("revision","other"),("tree","other"),("registry_sha256","other"),
                    ("criteria_sha256","other"),("tracked_modified",True),("complete_requirement_acceptance",0)):
            with self.subTest(k=k):
                old=self.scoped[k];self.scoped[k]=v
                with self.assertRaises(ValueError):self.report()
                self.scoped[k]=old

    def test_duplicate_or_missing_original_rows_rejected(self):
        self.rows.pop()
        with self.assertRaises(ValueError):self.report()
        self.rows.append(copy.deepcopy(self.rows[0]))
        with self.assertRaises(ValueError):self.report()

    def test_duplicate_criterion_or_wrong_selector_rejected(self):
        self.results.append(copy.deepcopy(self.results[0]))
        with self.assertRaises(ValueError):self.report()
        self.results.pop()
        self.results[0]["test_results"][0]["selector"]="tests.foo.Test.test_other"
        with self.assertRaises(ValueError):self.report()

    def test_skip_cannot_be_counted_as_pass(self):
        self.results[0]["test_results"][0]["skips"]=1
        with self.assertRaises(ValueError):self.report()

    def test_real_failed_criterion_is_visible_without_inventing_acceptance(self):
        self.results[0]["test_results"][0].update(passed=False,failures=1)
        self.results[0]["scoped_passed"]=False
        self.scoped.update(criteria_passed=0,requirements_with_partial_scoped_evidence=0)
        out=self.report()
        self.assertEqual(out["summary"]["criteria_failed"],1)
        self.assertEqual(out["summary"]["ids_with_failed_local_criteria"],1)
        self.assertEqual(out["requirements"][0]["local_evidence_status"],"LOCAL_CRITERIA_FAILED")
        self.assertIsNone(out["summary"]["complete_requirement_acceptance_count"])

    def test_distinct_ids_not_number_of_criteria(self):
        criterion=copy.deepcopy(self.criteria[0]);criterion["id"]="AI-001-Q2"
        self.criteria.append(criterion)
        result=copy.deepcopy(self.results[0]);result["criterion_id"]="AI-001-Q2"
        self.results.append(result)
        self.scoped.update(criteria_total=2,criteria_passed=2)
        out=self.report()
        self.assertEqual(out["summary"]["criteria_passed"],2)
        self.assertEqual(out["summary"]["ids_with_passing_local_criteria"],1)

    def test_result_cannot_promote_independent_acceptance_or_inflate_count(self):
        self.results[0]["independent_acceptance"]="ACCEPTED"
        with self.assertRaises(ValueError):self.report()
        self.results[0]["independent_acceptance"]="NOT_CLAIMED"
        self.scoped["criteria_passed"]=2
        with self.assertRaises(ValueError):self.report()


if __name__=="__main__":
    unittest.main()
