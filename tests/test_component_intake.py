import hashlib
import json
import sqlite3
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from knowledge_fabric.component_intake import ComponentIntakeAdapter
from knowledge_fabric.context_broker import ContextBroker, ContextRequest

MANIFEST = Path(__file__).resolve().parents[1] / "knowledge_fabric/evidence/polsia-component-intake.v1.json"


class ComponentIntakeTests(unittest.TestCase):
    def setUp(self):
        self.adapter = ComponentIntakeAdapter(MANIFEST, owner_authorised=True)

    def test_real_pinned_manifest(self):
        sources = self.adapter.list_sources()
        self.assertEqual(len(sources), 15)
        self.assertEqual(len({s.source_id for s in sources}), 15)
        self.assertEqual(len({p for s in sources for p in s.projects}), 5)
        self.assertTrue(all(not s.metadata["runtime_verified"] for s in sources))
        self.assertTrue(all(not s.metadata["independent_verified"] for s in sources))
        self.assertTrue(all(s.metadata["source"]["revision"].startswith("8a650412") for s in sources))

    def test_read_hash_is_curated_record_not_source_blob(self):
        meta = self.adapter.list_sources()[0]
        canonical = self.adapter.read_content(meta.source_id)
        self.assertEqual(hashlib.sha256(canonical.encode()).hexdigest(), meta.content_hash)
        self.assertEqual(self.adapter.get_metadata(meta.source_id).metadata, json.loads(canonical))
        self.assertIsNone(self.adapter.get_metadata("nonexistent"))
        with self.assertRaises(KeyError):
            self.adapter.read_content("nonexistent")

    def test_scope_and_ranked_search(self):
        matches = self.adapter.search("SQLite FTS5 document search", "Agent-Bridge")
        self.assertEqual(matches[0].metadata["component"]["key"], "local-search")
        self.assertTrue(all(m.projects == ["Agent-Bridge"] for m in matches))
        self.assertEqual(self.adapter.search("quantumquux", "Genesis"), [])
        self.assertEqual(self.adapter.list_sources("unknown"), [])

    def test_fts_special_characters_and_bounds(self):
        self.assertEqual(self.adapter.search('"*()'), [])
        self.adapter.search('search" OR *', "Agent-Bridge")
        with self.assertRaises(ValueError):
            self.adapter.search("a" * 501)
        with self.assertRaises(ValueError):
            self.adapter.list_sources(limit=True)

    def test_fallback_if_fts_not_available(self):
        class NoFTS:
            def close(self): pass
            def execute(self, *_): raise sqlite3.OperationalError("no such module: fts5")
        with patch("knowledge_fabric.component_intake.sqlite3.connect", return_value=NoFTS()):
            hits = self.adapter.search("SQLite FTS5 document search", "Agent-Bridge")
        self.assertEqual(hits[0].metadata["component"]["key"], "local-search")

    def test_existing_broker_scoped_provenance(self):
        broker = ContextBroker()
        broker.register_adapter(self.adapter)
        package = broker.request_context(ContextRequest(
            project="Agent-Bridge", worker_role="coding_worker", local_only=True,
            required_topics=["SQLite", "FTS5"], include_sources=["component_intake"],
        ))
        self.assertGreaterEqual(len(package.source_refs), 1)
        self.assertEqual(len(package.source_refs), len(package.evidence))
        self.assertFalse(package.remote_disclosure)
        self.assertTrue(all(self.adapter.get_metadata(s.source_id).projects == ["Agent-Bridge"] for s in package.source_refs))
        denied = broker.request_context(ContextRequest(
            project="Agent-Bridge", worker_role="default", privacy_ceiling="PUBLIC",
            include_sources=["component_intake"], local_only=True,
        ))
        self.assertEqual(denied.source_refs, [])

    def test_requires_explicit_authorisation(self):
        with self.assertRaises(PermissionError):
            ComponentIntakeAdapter(MANIFEST)
        with self.assertRaises(PermissionError):
            ComponentIntakeAdapter(MANIFEST, owner_authorised=1)

    def test_rejects_bad_manifest(self):
        for change in (
            lambda x: x["components"][0]["source_files"][0].update(path="../credentials"),
            lambda x: x["components"][0].update(project="NewAuthority"),
            lambda x: x["components"].append(x["components"][0]),
            lambda x: x["components"][0]["source_files"][0].update(git_blob="not-a-hash"),
            lambda x: x["components"][0].update(executable="never execute"),
            lambda x: x["inventory"].update(files=0),
        ):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as td:
                data = json.loads(MANIFEST.read_text())
                change(data)
                path = Path(td) / "intake.json"
                path.write_text(json.dumps(data))
                with self.assertRaises(ValueError):
                    ComponentIntakeAdapter(path, owner_authorised=True)

if __name__ == "__main__":
    unittest.main()
