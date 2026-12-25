"""Repository-wide JSON validation test (Stage 28 TASK-AB-001).

Every tracked .json file in the repository, excluding VCS/venv/vendor folders,
must parse under strict json.loads (UTF-8, no BOM, no comments, no Python
literals). Schema documents that were previously misnamed .json are now valid
JSON projections; Python scripts remain .py files.
"""
import json
import os
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
EXCLUDED_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build"}


class TestJsonRegistryValidation(unittest.TestCase):
    def test_all_json_files_parse_strictly(self):
        failures = []
        checked = 0
        for root, dirs, files in os.walk(ROOT):
            dirs[:] = [d for d in dirs if d not in EXCLUDED_DIRS]
            for name in files:
                if not name.endswith(".json"):
                    continue
                path = os.path.join(root, name)
                checked += 1
                try:
                    with open(path, "rb") as fh:
                        raw = fh.read()
                    if raw.startswith(b"\xef\xbb\xbf"):
                        raise ValueError("UTF-8 BOM not permitted in strict JSON")
                    json.loads(raw.decode("utf-8"))
                except Exception as exc:
                    failures.append((os.path.relpath(path, ROOT), str(exc)[:120]))
        self.assertGreater(checked, 0)
        self.assertEqual(failures, [], "Invalid JSON files: %r" % (failures[:20],))

    def test_repaired_registry_projections_preserve_required_keys(self):
        expectations = {
            "REQUIREMENT_REGISTRY_v3.json": ["REQUIREMENT_REGISTRY_SCHEMA_V3", "REQUIREMENT_STATISTICS"],
            "SHARED_COMPONENT_REGISTRY.json": ["SHARED_COMPONENTS"],
            "DECISION_LEDGER.json": ["KEY_DECISIONS"],
            "SUPERSESSION_REGISTER.json": ["SUPERSESSION_CHAINS"],
            "CONTRADICTION_REGISTER.json": ["CONTRADICTIONS"],
            "CORPUS_MANIFEST.json": ["CORPUS_STATISTICS"],
            "UNKNOWN_REQUIREMENT_RECONCILIATION.json": ["CLASSIFICATION_CATEGORIES", "AUTO_CLASSIFICATION_KEYWORDS"],
            "GLOBAL_CAPABILITY_CLOSURE_MATRIX.json": ["CAPABILITY_AREAS"],
            "competitive_benchmark.json": [],
        }
        for rel, keys in expectations.items():
            path = os.path.join(ROOT, rel)
            if not os.path.exists(path):
                continue
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            self.assertIsInstance(data, dict, rel)
            for key in keys:
                self.assertIn(key, data, "%s missing %s" % (rel, key))
        shared = json.load(open(os.path.join(ROOT, "SHARED_COMPONENT_REGISTRY.json"), encoding="utf-8"))
        self.assertEqual(shared.get("TOTAL_SHARED_COMPONENTS"), 24)
        self.assertEqual(len(shared.get("SHARED_COMPONENTS", [])), 24)


if __name__ == "__main__":
    unittest.main()
