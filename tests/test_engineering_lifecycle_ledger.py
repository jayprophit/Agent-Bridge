import unittest

from engineering_bridge.lifecycle_ledger import (
    STAGES, PREREQUISITES, LedgerError, validate_claims, claim, gaps, summary,
    registered_record,
)


class TestLifecycleLedger(unittest.TestCase):
    def test_stage_ladder_has_required_expansion_stages(self):
        for s in ("discovered", "registered", "mapped", "specified", "implemented",
                  "connected", "integrated", "simulated", "executed", "tested",
                  "fine_tuned", "security_qualified", "deployed",
                  "independently_verified", "functionally_accepted"):
            self.assertIn(s, STAGES)

    def test_registered_record_only_claims_discovery_and_registration(self):
        rec = registered_record("lang.kqml", "registry seed")
        self.assertEqual(set(rec), {"discovered", "registered"})
        self.assertEqual(validate_claims(rec), [])
        self.assertNotIn("implemented", rec)

    def test_cannot_skip_prerequisites(self):
        with self.assertRaises(LedgerError):
            claim({}, "implemented", "some code")
        with self.assertRaises(LedgerError):
            claim({"discovered": "d", "registered": "r"}, "implemented", "code")

    def test_evidence_required_and_placeholder_rejected(self):
        base = {"discovered": "d", "registered": "r"}
        for bad in ("", "   ", "todo", "TBD", "-", "n/a", "claimed", "done"):
            with self.assertRaises(LedgerError):
                claim(base, "mapped", bad)

    def test_valid_advance_adds_stage_without_mutating_input(self):
        base = {"discovered": "d", "registered": "r"}
        out = claim(base, "mapped", "map doc")
        self.assertIn("mapped", out)
        self.assertNotIn("mapped", base)

    def test_gaps_report_next_possible_stages(self):
        base = {"discovered": "d", "registered": "r"}
        g = set(gaps(base))
        self.assertIn("mapped", g)
        self.assertNotIn("implemented", g)

    def test_simulation_and_testing_are_independent_branches(self):
        base = {"discovered": "d", "registered": "r", "mapped": "m", "specified": "s"}
        sim = claim(base, "simulated", "sim run 1")
        impl = claim(base, "implemented", "module x")
        self.assertIn("simulated", sim)
        self.assertIn("implemented", impl)

    def test_deployed_requires_integrated_and_security_qualified(self):
        base = {"discovered": "d", "registered": "r", "mapped": "m", "specified": "s",
                "implemented": "i", "connected": "c", "integrated": "int", "tested": "t"}
        with self.assertRaises(LedgerError):
            claim(base, "deployed", "prod")
        sq = claim(base, "security_qualified", "scan x")
        ok = claim(sq, "deployed", "prod run")
        self.assertIn("deployed", ok)

    def test_functional_acceptance_requires_independent_verification(self):
        base = {"discovered": "d", "registered": "r", "mapped": "m", "specified": "s",
                "implemented": "i", "tested": "t"}
        with self.assertRaises(LedgerError):
            claim(base, "functionally_accepted", "accepted")
        iv = claim(base, "independently_verified", "independent run")
        ok = claim(iv, "functionally_accepted", "accepted")
        self.assertIn("functionally_accepted", ok)

    def test_validate_flags_unknown_stage_and_missing_evidence(self):
        errs = validate_claims({"implemented": "x", "warp_speed": "fast", "mapped": ""})
        self.assertTrue(any(e.startswith("UNKNOWN_STAGE:warp_speed") for e in errs))
        self.assertTrue(any(e.startswith("MISSING_EVIDENCE:mapped") for e in errs))
        self.assertTrue(any(e.startswith("MISSING_PREREQUISITE:implemented") for e in errs))

    def test_summary_invalid_detection_and_counts(self):
        s = summary({"a": registered_record("a", "s"), "b": {"implemented": "code"}})
        self.assertFalse(s["ok"])
        self.assertIn("b", s["invalid"])
        self.assertEqual(s["stage_counts"]["registered"], 1)
        self.assertEqual(s["stage_counts"]["implemented"], 1)

    def test_prerequisites_are_known_stages(self):
        for stage, reqs in PREREQUISITES.items():
            self.assertIn(stage, STAGES)
            for r in reqs:
                self.assertIn(r, STAGES)


if __name__ == "__main__":
    unittest.main()
