"""Tests for the owner-attended clipboard bridge.

These verify the Pi-side behaviour only: staging report files, byte-exact
preservation (including a large Unicode payload), import validation, task
registration and duplicate suppression. The physical clipboard hop
(pbcopy -> device pasteboard -> browser paste) is tested separately in the
live environment report; the JS-level navigator.clipboard read is denied by
WebKit (NotAllowedError), which is why the bridge uses native Paste.
"""
from __future__ import annotations

import json
import os
import shlex
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engineering_bridge.adapters import AdapterRegistry, ManualQueueAdapter  # noqa: E402
from engineering_bridge.clipboard_bridge import ClipboardBridge, render_report_for_paste  # noqa: E402
from engineering_bridge.engine import EngineeringBridge  # noqa: E402
from engineering_bridge.store import BridgeStore, sha256_hex  # noqa: E402


def review(verdict="revise", instructions=None, findings=None, summary="reviewed"):
    return json.dumps({"verdict": verdict, "summary": summary,
                       "findings": findings or [], "instructions": instructions or []})


def instr(title, op="develop", description="do the thing", priority=5):
    return {"op": op, "title": title, "description": description, "priority": priority}


class ClipboardBridgeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="eb-clip-")
        self.store = BridgeStore(os.path.join(self.tmp, "bridge.sqlite3"))
        reg = AdapterRegistry()
        reg.register(ManualQueueAdapter(self.store, "manual"))
        self.bridge = EngineeringBridge(self.store, adapters=reg)
        prog = self.bridge.create_programme("Clipboard Programme", repo_id="jayprophit/Agent-Bridge")
        self.pid = prog["programme_id"]
        self.exchange = os.path.join(self.tmp, "clipboard")
        self.cb = ClipboardBridge(self.bridge, self.pid, exchange_dir=self.exchange)
        self.bridge.run_cycle(self.pid)  # opens cycle 1, submits report to manual adapter

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_stage_report_is_paste_ready_and_idempotent(self):
        res = self.cb.stage_report()
        self.assertTrue(os.path.exists(res["path"]))
        text = Path(res["path"]).read_text(encoding="utf-8")
        self.assertEqual(sha256_hex(text), res["sha256"])
        self.assertIn("## Engineering report from Pi", text)
        self.assertIn('"verdict":"approve|revise|reject|hold"', text)
        self.assertEqual(res["copy_command"], f"pbcopy < {shlex.quote(res['path'])}")
        again = self.cb.stage_report()
        self.assertEqual(again["message_id"], res["message_id"])
        self.assertTrue(again["duplicate"])
        self.assertEqual(len(os.listdir(os.path.join(self.exchange, "outbox"))), 1)

    def test_large_unicode_report_roundtrip_not_truncated(self):
        big = ("Engineer report line ✓ ünïcode — " + "x" * 100 + "\n") * 3000  # ~ 400 KB
        res = self.cb.stage_report(text=big)
        read_back = Path(res["path"]).read_text(encoding="utf-8")
        self.assertEqual(len(read_back), len(big))
        self.assertEqual(sha256_hex(read_back), sha256_hex(big))
        self.assertGreater(res["chars"], 300000)

    def test_import_valid_review_registers_tasks(self):
        self.cb.stage_report()
        out = self.cb.import_response(review("revise", [instr("Clipboard task")]), external_id="clip-1")
        self.assertTrue(out["ok"])
        self.assertEqual(out["review"]["status"], "accepted")
        tasks = self.store.rows("tasks", "programme_id=?", (self.pid,))
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["title"], "Clipboard task")
        self.assertEqual(tasks[0]["status"], "planned")
        inbox_files = os.listdir(os.path.join(self.exchange, "inbox"))
        self.assertEqual(len(inbox_files), 1)

    def test_import_is_idempotent_and_duplicates_suppressed(self):
        self.cb.stage_report()
        r = review("revise", [instr("Only once")])
        first = self.cb.import_response(r, external_id="dup-1")
        second = self.cb.import_response(r, external_id="dup-1")
        third = self.cb.import_response(r, external_id="dup-1")
        self.assertTrue(first["ok"])
        self.assertEqual(second["status"], "DUPLICATE_SUPPRESSED")
        self.assertEqual(third["status"], "DUPLICATE_SUPPRESSED")
        self.assertEqual(len(self.store.rows("tasks", "programme_id=?", (self.pid,))), 1)

    def test_import_rejects_malformed_and_dangerous_instructions(self):
        self.cb.stage_report()
        bad = self.cb.import_response("this is not json", external_id="bad-1")
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["review"]["status"], "rejected_malformed")

        danger = json.dumps({"verdict": "revise", "summary": "s", "findings": [],
                             "instructions": [{"op": "develop", "title": "buy API credits",
                                               "description": "purchase credits now"}]})
        res = self.cb.import_response(danger, external_id="danger-1")
        self.assertFalse(res["ok"])
        self.assertTrue(any("FORBIDDEN" in e for e in res["review"].get("errors", [])))
        self.assertEqual(self.store.rows("tasks", "programme_id=?", (self.pid,)), [])

    def test_message_ids_and_hashes_are_recorded(self):
        res = self.cb.stage_report()
        msg = self.store.row("messages", "message_id", res["message_id"])
        self.assertEqual(msg["transport"], "clipboard")
        self.assertEqual(msg["status"], "prepared_for_clipboard")
        self.cb.mark_owner_sent(res["message_id"])
        self.assertEqual(self.store.row("messages", "message_id", res["message_id"])["status"],
                         "owner_pasted")
        state = self.cb.state()
        self.assertEqual(state["outbox_count"], 1)
        self.assertTrue(any(m["sha256"] == res["sha256"] for m in state["messages"]))

    def test_redaction_before_staging(self):
        gh = "gh" + "p_" + "abcdefgh12345678"  # runtime-assembled: no literal in source
        res = self.cb.stage_report(text="report with token " + gh + " leaked")
        text = Path(res["path"]).read_text(encoding="utf-8")
        self.assertNotIn(gh, text)
        self.assertIn("[REDACTED_SECRET]", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
