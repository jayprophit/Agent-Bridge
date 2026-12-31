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

    def test_dispositions_match_register_and_mapping(self):
        from collections import Counter
        from pathlib import Path

        def unique(pairs):
            self.assertEqual(len(dict(pairs)), len(pairs), "duplicate JSON key")
            return dict(pairs)

        root = Path(REG_PATH).parent
        audit = json.loads((root / "UHEF_AUDIT_DISPOSITIONS.json").read_text(encoding="utf8"),
                           object_pairs_hook=unique)
        statuses = audit["dispositions"]
        self.assertEqual(set(statuses), {c["id"] for c in self.doc["capabilities"]})
        self.assertLessEqual(set(statuses.values()), {"mapped", "partial", "missing", "unaudited"})
        counts = Counter(statuses.values())
        expected = {key: counts[key] for key in ("mapped", "partial", "missing", "unaudited")}
        self.assertEqual(audit["counts"], dict(expected, total=len(statuses)))
        mapped = {}
        for line in (root / "UHEF_MAPPING.md").read_text(encoding="utf8").splitlines():
            if line.startswith("| HAR-"):
                fields = [v.strip() for v in line.strip("|").split("|")]
                self.assertEqual(len(fields), 7)
                self.assertNotIn(fields[0], mapped)
                mapped[fields[0]] = fields[-1].split()[0]
        self.assertEqual(mapped, {k: v for k, v in statuses.items() if v != "unaudited"})


    def test_local_source_and_test_references_resolve(self):
        import ast
        from pathlib import Path

        root = Path(REG_PATH).resolve().parents[2]

        def check(path, symbol):
            file = root / path
            self.assertTrue(file.is_file(), path)
            node = ast.parse(file.read_bytes(), filename=str(file))
            for name in symbol.split("."):
                matches = [child for child in node.body
                           if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                           and child.name == name]
                self.assertEqual(len(matches), 1, (path, symbol))
                node = matches[0]

        rows = (root / "docs/uhef/UHEF_MAPPING.md").read_text(encoding="utf8").splitlines()
        checked = 0
        for row in rows:
            if not row.startswith("| HAR-"):
                continue
            key, _, repo, source, _, test, status = map(str.strip, row.strip("|").split("|"))
            if repo != "Agent-Bridge" or key == "HAR-001":
                continue
            with self.subTest(key=key):
                if key == "HAR-052":
                    self.assertTrue((root / test).is_file())
                    workflow = (root / source.split(";")[0]).read_text(encoding="utf8")
                    for runner in ("ubuntu-latest", "macos-latest", "windows-latest"):
                        self.assertIn(runner, workflow)
                    self.assertIn(test, workflow)
                    continue
                path, symbol = source.split()[:2]
                check(path, symbol.rstrip(";"))
                if status != "missing":
                    self.assertTrue(test.startswith("tests.test_"))
                    _, module, method = test.split(".", 2)
                    check("tests/" + module + ".py", method)
                    checked += 1
        self.assertGreaterEqual(checked, 30)


if __name__ == "__main__":
    unittest.main()
