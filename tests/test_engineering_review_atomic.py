"""Crash and race regression for authoritative review acceptance."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from engineering_bridge.engine import EngineeringBridge
from engineering_bridge.adapters import AdapterRegistry, ManualQueueAdapter
from engineering_bridge.store import BridgeStore


class TestReviewAtomic(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = str(Path(self.tmp.name) / "bridge.db")
        self.store = BridgeStore(self.path)
        self.addCleanup(self.store.close)
        adapters=AdapterRegistry()
        adapters.register(ManualQueueAdapter(self.store,"manual"))
        self.bridge = EngineeringBridge(self.store,adapters=adapters)
        self.pid = self.bridge.create_programme("Atomic review")["programme_id"]
        self.cycle = self.bridge.start_cycle(self.pid)["cycle_id"]
        self.report = self.bridge.submit_report(self.pid, self.cycle)

    def review(self, external_id="one", invalid_gate=False):
        body = {"verdict": "revise", "summary": "Findings", "findings": [],
                "instructions": [
                    {"op": "research", "title": "Review A", "description": "Inspect tests", "priority": 3},
                    {"op": "fix", "title": "Review B", "description": "Improve tests", "priority": 4,
                     "owner_gate": "UNKNOWN_GATE" if invalid_gate else ""}]}
        return self.bridge.store_inbound(self.pid, self.cycle, "manual", json.dumps(body),
                                         sender="reviewer", reply_to=self.report["message_id"],
                                         external_id=external_id)["message_id"]

    def test_process_dies_mid_review_then_reopens(self):
        mid = self.review()
        code = """
import os, sys
from engineering_bridge.engine import EngineeringBridge
from engineering_bridge.store import BridgeStore
store = BridgeStore(sys.argv[1])
bridge = EngineeringBridge(store)
original = store.insert
def crash(table, values):
    original(table, values)
    if table == 'tasks':
        os._exit(91)
store.insert = crash
bridge.process_review(sys.argv[2])
"""
        result = subprocess.run([sys.executable, "-c", code, self.path, mid],
                                cwd=str(Path(__file__).resolve().parents[1]),
                                capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 91, result.stderr)
        reopened = BridgeStore(self.path)
        try:
            self.assertEqual(reopened.row("messages", "message_id", mid)["status"], "received")
            self.assertEqual(reopened.rows("tasks"), [])
            self.assertEqual(reopened.row("cycles", "cycle_id", self.cycle)["status"], "awaiting_review")
            engine = EngineeringBridge(reopened)
            result = engine.process_review(mid)
            self.assertEqual(result["status"], "accepted")
            self.assertEqual(len(result["tasks_created"]), 2)
            self.assertEqual(len(reopened.rows("tasks")), 2)
            self.assertTrue(engine.verify_checkpoints(self.pid)["ok"])
            self.assertTrue(engine.process_review(mid)["idempotent_replay"])
        finally:
            reopened.close()

    def test_checkpoint_failure_rolls_back_review_and_tasks(self):
        mid = self.review()
        count = len(self.store.rows("checkpoints"))
        with patch.object(self.bridge, "checkpoint", side_effect=OSError("disk failure")):
            with self.assertRaises(OSError):
                self.bridge.process_review(mid)
        self.assertEqual(self.store.row("messages", "message_id", mid)["status"], "received")
        self.assertEqual(self.store.rows("tasks"), [])
        self.assertEqual(len(self.store.rows("checkpoints")), count)

    def test_unknown_gate_cannot_leave_prior_task(self):
        mid = self.review(invalid_gate=True)
        result = self.bridge.process_review(mid)
        self.assertEqual(result["status"], "rejected")
        self.assertEqual(self.store.rows("tasks"), [])

    def test_distinct_reviews_cannot_replace_accepted_report_decision(self):
        first = self.review()
        second = self.review("two")
        self.assertEqual(self.bridge.process_review(first)["status"], "accepted")
        before = self.store.row("cycles", "cycle_id", self.cycle)
        self.assertEqual(self.bridge.process_review(second)["status"], "rejected_duplicate_review")
        self.assertEqual(self.store.row("cycles", "cycle_id", self.cycle), before)
        self.assertEqual(len(self.store.rows("tasks")), 2)

    def test_nested_savepoint_rollback_preserves_outer_scope(self):
        with self.store.tx():
            self.store.set_setting(self.pid, "outer", "kept")
            try:
                with self.store.tx():
                    self.store.set_setting(self.pid, "inner", "discarded")
                    raise ValueError("inner failure")
            except ValueError:
                pass
            self.assertEqual(self.store.get_setting(self.pid, "outer"), "kept")
            self.assertIsNone(self.store.get_setting(self.pid, "inner"))
        self.assertEqual(self.store.get_setting(self.pid, "outer"), "kept")
        self.assertIsNone(self.store.get_setting(self.pid, "inner"))

    def test_concurrent_same_review_only_one_authoritative_result(self):
        mid = self.review()
        barrier = threading.Barrier(2)
        results, errors = [], []
        def worker():
            store = BridgeStore(self.path)
            try:
                bridge = EngineeringBridge(store)
                barrier.wait(timeout=5)
                results.append(bridge.process_review(mid))
            except Exception as e:
                errors.append(e)
            finally:
                store.close()
        threads = [threading.Thread(target=worker) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        self.assertFalse(errors, errors)
        self.assertEqual(len(results), 2)
        self.assertEqual(sum(bool(r.get("idempotent_replay")) for r in results), 1)
        self.assertEqual(len(self.store.rows("tasks")), 2)
        self.assertTrue(self.bridge.verify_checkpoints(self.pid)["ok"])
