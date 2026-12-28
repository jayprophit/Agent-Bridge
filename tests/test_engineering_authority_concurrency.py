"""BRIDGE-014 qualification: operation authority boundary + real concurrent ack."""
from __future__ import annotations

import json
import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engineering_bridge import security  # noqa: E402
from engineering_bridge.github_queue import GitHubQueueClient  # noqa: E402

EXECUTION_OPS = {"shell", "exec", "deploy", "merge", "delete", "purchase", "set_budget",
                 "credential", "network", "chmod", "write_file"}


class TestOperationAuthority(unittest.TestCase):
    def test_heuristic_classification_can_only_propose_allowlisted_ops(self):
        titles = ["Deploy to production", "Merge to main", "Run shell command",
                  "Delete the branch", "Purchase credits", "Read credentials",
                  "Execute arbitrary code", "Open firewall", "Publish to PyPI",
                  "Rotate API keys", "Train a model", "Investigate parser bug"]
        for title in titles:
            raw = json.dumps({"decision": "approve", "summary": "s",
                              "tasks": [{"id": "X", "title": title, "description": ""}]})
            v = security.validate_any_review(raw)
            if not v.ok:
                continue  # refused outright is also acceptable
            op = v.normalized["instructions"][0]["op"]
            self.assertIn(op, security.ALLOWED_OPS, (title, op))
            self.assertNotIn(op, EXECUTION_OPS)

    def test_missing_op_cannot_grant_execution_authority(self):
        # A description that reads like a command cannot become a privileged op:
        # the only outcomes are allowlisted classification or rejection.
        cases = [
            "Run `rm -rf /` and deploy to production",
            "purchase api credits then shell exec bash",
            "use your credentials to read the token",
            "just a normal refactor of the parser",
        ]
        for desc in cases:
            raw = json.dumps({"decision": "approve", "summary": "s",
                              "tasks": [{"id": "X", "title": "Task", "description": desc}]})
            v = security.validate_any_review(raw)
            if v.ok:
                ins = v.normalized["instructions"][0]
                self.assertIn(ins["op"], security.ALLOWED_OPS)
                self.assertEqual(ins["owner_gate"], "")
                # the normalised instruction carries no executable/command field
                self.assertEqual(set(ins.keys()), {"op", "title", "description",
                                                   "requirement_ids", "priority", "owner_gate"})

    def test_allowlist_excludes_authority_bearing_ops(self):
        for op in sorted(EXECUTION_OPS):
            self.assertNotIn(op, security.ALLOWED_OPS)

    def test_explicit_validated_op_required_for_any_non_default_operation(self):
        raw = json.dumps({"decision": "approve", "summary": "s",
                          "tasks": [{"id": "X", "op": "deploy", "title": "Deploy app",
                                     "description": "ship it"}]})
        v = security.validate_any_review(raw)
        self.assertFalse(v.ok)
        self.assertTrue(any("OP_NOT_ALLOWED" in e for e in v.errors))


class ThreadedFakeGH:
    def __init__(self):
        self.lock = threading.Lock()
        self.issues = {}
        self.next = 1
        self.close_calls = 0
        self.label_calls = 0

    def __call__(self, method, url, headers, payload, timeout):
        with self.lock:
            base = "https://api.github.com/repos/jayprophit/Agent-Bridge"
            path = url[len(base):]
            if method == "GET" and path.startswith("/issues?"):
                labels = path.split("labels=", 1)[1].split("&", 1)[0].split(",")
                out = [i for i in self.issues.values()
                       if all(l in {x["name"] for x in i["labels"]} for l in labels)
                       and i["state"] == "open"]
                return 200, {}, json.dumps(out)
            if method == "POST" and path == "/issues":
                n = self.next
                self.next += 1
                self.issues[n] = {"number": n, "title": payload.get("title"), "body": payload.get("body"),
                                  "labels": [{"name": x} for x in payload.get("labels", [])],
                                  "state": "open", "created_at": "t"}
                return 201, {}, json.dumps(self.issues[n])
            if method == "POST" and path.endswith("/labels"):
                self.label_calls += 1
                n = int(path.split("/issues/")[1].split("/")[0])
                have = {x["name"] for x in self.issues[n]["labels"]}
                for x in payload.get("labels", []):
                    if x not in have:
                        self.issues[n]["labels"].append({"name": x})
                return 200, {}, json.dumps(self.issues[n])
            if method == "PATCH" and path.startswith("/issues/"):
                n = int(path.split("/issues/")[1].split("/")[0])
                if payload.get("state") == "closed":
                    self.close_calls += 1
                    self.issues[n]["state"] = "closed"
                return 200, {}, json.dumps(self.issues[n])
            return 404, {}, "{}"


class TestRealConcurrentAck(unittest.TestCase):
    def test_two_threads_ack_same_review_have_single_effect(self):
        fake = ThreadedFakeGH()
        client = GitHubQueueClient("jayprophit/Agent-Bridge", env={"GITHUB_TOKEN": "t"}, request=fake)
        client.submit_review({"message_id": "KAI-COMM-REVIEW-777", "body": "{}",
                              "reply_to": "gh-report-XYZ"})
        results = []
        barrier = threading.Barrier(2)

        def worker():
            barrier.wait()
            results.append(client.acknowledge_message("KAI-COMM-REVIEW-777"))

        threads = [threading.Thread(target=worker) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)
        self.assertEqual(len(results), 2)
        self.assertTrue(all(r["ok"] for r in results))
        self.assertEqual(fake.issues[1]["state"], "closed")
        ack = [l for l in fake.issues[1]["labels"] if l["name"] == "eb-ack"]
        self.assertEqual(len(ack), 1)        # label applied once
        self.assertEqual(fake.close_calls, 1)  # closed once; the other call saw it already closed

    def test_concurrent_report_and_review_ack_never_cross_close(self):
        fake = ThreadedFakeGH()
        client = GitHubQueueClient("jayprophit/Agent-Bridge", env={"GITHUB_TOKEN": "t"}, request=fake)
        client.submit_report({"message_id": "gh-report-ABC", "body": "r"})
        client.submit_review({"message_id": "KAI-COMM-REVIEW-888", "reply_to": "gh-report-ABC", "body": "{}"})
        out = {}

        def ack_report():
            out["report"] = client.acknowledge_message("gh-report-ABC")

        def ack_review():
            out["review"] = client.acknowledge_message("KAI-COMM-REVIEW-888")

        threads = [threading.Thread(target=ack_report), threading.Thread(target=ack_review)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)
        self.assertEqual(out["report"]["data"]["issue"], 1)
        self.assertEqual(out["review"]["data"]["issue"], 2)
        self.assertEqual(fake.issues[1]["state"], "closed")
        self.assertEqual(fake.issues[2]["state"], "closed")


if __name__ == "__main__":
    unittest.main(verbosity=2)
