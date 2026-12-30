import json, os, re, unittest

REG_PATH = os.path.join(os.path.dirname(__file__), "..", "docs", "uhef", "UHEF_CAPABILITY_REGISTER.json")
FAMILIES = ["Discovery", "Build", "Execution", "Testing", "Security", "AI",
            "Simulation", "Federation", "Recovery", "Evidence", "Qualification", "Optimisation"]
ALLOWED_STATUS = {"registered", "specified", "mapped", "implemented", "integrated",
                  "tested", "operationally_qualified", "independently_accepted"}

class UhefRegistryTests(unittest.TestCase):
    def setUp(self):
        with open(os.path.normpath(REG_PATH)) as f:
            self.doc = json.load(f)

    def test_registry_has_exact_60_unique_ids(self):
        ids = [c["id"] for c in self.doc["capabilities"]]
        self.assertEqual(len(ids), 60)
        self.assertEqual(len(set(ids)), 60)
        self.assertEqual(set(ids), {f"HAR-{i:03d}" for i in range(1, 61)})

    def test_twelve_families_and_each_capability_valid(self):
        self.assertEqual(len(self.doc["families"]), 12)
        self.assertEqual(set(self.doc["families"]), set(FAMILIES))
        for c in self.doc["capabilities"]:
            self.assertRegex(c["id"], r"^HAR-\d{3}$")
            self.assertIn(c["family"], FAMILIES)
            self.assertTrue(c["name"].strip())
            self.assertIn(c["status"], ALLOWED_STATUS)

    def test_specification_only_honesty(self):
        self.assertEqual(self.doc["status"], "registered_specification_only")
        for c in self.doc["capabilities"]:
            self.assertNotIn(c.get("status"), {"implemented", "integrated", "operationally_qualified", "independently_accepted"})

    def test_no_duplicate_ids_or_empty_fields(self):
        seen = set()
        for c in self.doc["capabilities"]:
            self.assertNotIn(c["id"], seen); seen.add(c["id"])
            for k in ("id", "family", "name", "status"):
                self.assertIn(k, c); self.assertTrue(str(c[k]).strip())

if __name__ == "__main__":
    unittest.main()
