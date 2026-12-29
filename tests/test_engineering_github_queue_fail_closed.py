"""Deterministic REST contract regressions; never contacts GitHub."""
from __future__ import annotations

import json
import unittest
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from engineering_bridge.github_queue import GitHubQueueClient, GitHubQueueAdapter, _default_request
from tests.test_engineering_github_queue import FakeGitHub

REPO = "jayprophit/Agent-Bridge"
TOKEN = "synthetic-token"
MSG = {"message_id": "report-1", "body": {"a": 1}}


class PagedGitHub(FakeGitHub):
    def __init__(self):
        super().__init__(token=TOKEN, repo=REPO)
        self.fail_page = None
        self.malformed_page = None

    def __call__(self, method, url, headers, payload, timeout):
        if self.force_status:
            return super().__call__(method, url, headers, payload, timeout)
        if method == "GET" and "/issues?" in url:
            self.calls.append((method, url))
            page = int(url.split("&page=")[-1]) if "&page=" in url else 1
            if self.fail_page == page:
                return 503, {}, '{"error":"unavailable"}'
            if self.malformed_page == page:
                return 200, {}, '{"not":"an issue list"}'
            labels = url.split("labels=", 1)[1].split("&", 1)[0].split(",")
            state = url.split("state=", 1)[1].split("&", 1)[0]
            issues = [i for i in self.issues.values()
                      if all(l in {x["name"] for x in i["labels"]} for l in labels)
                      and (state == "all" or i["state"] == state)]
            return 200, {}, json.dumps(issues[(page-1)*100:page*100])
        return super().__call__(method, url, headers, payload, timeout)


def client(fake):
    return GitHubQueueClient(REPO, env={"GITHUB_TOKEN": TOKEN}, request=fake)


class TestQueueFailClosed(unittest.TestCase):
    def setUp(self):
        self.fake = PagedGitHub()
        self.client = client(self.fake)

    def assert_no_writes(self):
        self.assertFalse(any(method != "GET" for method, _ in self.fake.calls))

    def seed(self, kind, message):
        label = "eb-" + kind
        return self.fake("POST", f"https://api.github.com/repos/{REPO}/issues",
                         {"Authorization": "Bearer " + TOKEN},
                         {"title": "test", "body": f"<!-- eb-{kind}:{message['message_id']} -->\n```json\n{json.dumps(message)}\n```",
                          "labels": ["engineering-bridge", label]}, 1)

    def test_failed_lookup_never_creates_report_or_state(self):
        self.fake.fail_page = 1
        self.assertEqual(self.client.submit_report(MSG).get("error"), "RELAY_UNAVAILABLE")
        self.assertFalse(self.client.cancel_cycle()["ok"])
        self.assertFalse(self.client.acknowledge_message("report-1")["ok"])
        self.assertFalse(self.client.get_pending_review()["ok"])
        self.assertFalse(self.client.get_cycle_status()["ok"])
        self.assert_no_writes()

    def test_malformed_successful_list_is_not_empty(self):
        self.fake.malformed_page = 1
        self.assertFalse(self.client.submit_report(MSG)["ok"])
        self.assertFalse(self.client.get_pending_report()["ok"])
        self.assert_no_writes()

    def test_second_page_retry_and_conflict(self):
        for i in range(100):
            self.seed("report", {"message_id": f"older-{i}"})
        self.seed("report", MSG)
        self.fake.calls.clear()
        r = self.client.submit_report(MSG)
        self.assertTrue(r["ok"] and r["duplicate"])
        self.assertEqual(r["data"]["issue"], 101)
        self.assertEqual(self.client.submit_report({**MSG, "body": {"a": 2}}).get("error"), "MESSAGE_ID_CONFLICT")
        self.assert_no_writes()

    def test_failed_second_page_not_partial_success(self):
        for i in range(101):
            self.seed("report", {"message_id": f"older-{i}"})
        self.fake.calls.clear()
        self.fake.fail_page = 2
        self.assertFalse(self.client.get_pending_report()["ok"])
        self.assertFalse(self.client.submit_report(MSG)["ok"])
        self.assert_no_writes()

    def test_closed_report_cannot_be_recreated(self):
        self.seed("report", MSG)
        self.fake.issues[1]["state"] = "closed"
        self.fake.calls.clear()
        r = self.client.submit_report(MSG)
        self.assertTrue(r["ok"] and r["duplicate"])
        self.assert_no_writes()

    def test_marker_in_nested_text_not_identity(self):
        self.seed("report", {"message_id": "unrelated", "body": "<!-- eb-report:report-1 -->"})
        r = self.client.submit_report(MSG)
        self.assertTrue(r["ok"])
        self.assertFalse(r["duplicate"])
        self.assertEqual(len(self.fake.issues), 2)

    def test_ambiguous_marker_never_acks_either_issue(self):
        self.seed("review", {"message_id": "same"})
        self.seed("report", {"message_id": "same"})
        self.fake.calls.clear()
        self.assertEqual(self.client.acknowledge_message("same").get("error"), "AMBIGUOUS_MESSAGE_ID")
        self.assert_no_writes()

    def test_inconsistent_envelope_is_not_delivered_or_acknowledged(self):
        self.seed("review", {"message_id": "receipt-1", "body": "{}"})
        self.fake.issues[1]["body"] = self.fake.issues[1]["body"].replace('"receipt-1"', '"forged"')
        self.fake.calls.clear()
        r = self.client.get_pending_review()
        self.assertFalse(r["ok"])
        self.assertFalse(self.client.acknowledge_message("receipt-1")["ok"])
        self.assert_no_writes()

    def test_invalid_id_refused_without_request(self):
        self.assertFalse(self.client.submit_report({"message_id": "bad\nmarker"})["ok"])
        self.assertFalse(self.client.acknowledge_message("")["ok"])
        self.assert_no_writes()

    def test_redirect_and_transport_details_fail_closed(self):
        self.fake.force_status = (302, {"Location": "https://other.invalid/"})
        self.assertFalse(self.client.get_pending_report()["ok"])
        def error(*args):
            raise OSError("synthetic-token secret")
        c = GitHubQueueClient(REPO, env={"GITHUB_TOKEN": TOKEN}, request=error)
        result = c.get_pending_report()
        self.assertFalse(result["ok"])
        self.assertNotIn(TOKEN, json.dumps(result))

    def test_partial_label_failure_does_not_close_issue(self):
        self.seed("report", MSG)
        orig = self.fake
        def failure(method, url, headers, payload, timeout):
            if method == "POST" and url.endswith("/labels"):
                return 503, {}, "{}"
            return orig(method, url, headers, payload, timeout)
        c = GitHubQueueClient(REPO, env={"GITHUB_TOKEN": TOKEN}, request=failure)
        self.assertFalse(c.acknowledge_message(MSG["message_id"])["ok"])
        self.assertEqual(self.fake.issues[1]["state"], "open")
        self.assertFalse(any(method == "PATCH" for method, _ in self.fake.calls))

    def test_adapter_distinguishes_unavailable_empty_poll(self):
        adapter = GitHubQueueAdapter(self.client)
        self.fake.fail_page = 1
        self.assertEqual(adapter.poll(), [])
        self.assertEqual(adapter.last_poll_status, "UNAVAILABLE")
        self.fake.fail_page = None
        self.assertEqual(adapter.poll(), [])
        self.assertEqual(adapter.last_poll_status, "OK")

    def test_actual_default_request_refuses_redirect(self):
        observed = []
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                observed.append(self.path)
                if self.path == "/redirect":
                    self.send_response(302)
                    self.send_header("Location", "/trap")
                    self.end_headers()
                else:
                    self.send_response(200)
                    self.end_headers()
            def log_message(self, *args):
                pass
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            status, _, _ = _default_request("GET",
                f"http://127.0.0.1:{server.server_port}/redirect",
                {"Authorization": "Bearer " + TOKEN}, None, 2)
            self.assertEqual(status, 302)
            self.assertEqual(observed, ["/redirect"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_unstable_or_bounded_pagination_blocks_writes(self):
        for i in range(101):
            self.seed("report", {"message_id": f"older-{i}"})
        self.fake.calls.clear()
        with patch("engineering_bridge.github_queue.MAX_PAGES", 1):
            self.assertEqual(self.client.submit_report(MSG).get("error"), "ISSUE_PAGE_LIMIT")
        self.assert_no_writes()
        def repeats(method, url, headers, payload, timeout):
            return self.fake(method, url.replace("&page=2", "&page=1"), headers, payload, timeout)
        c = GitHubQueueClient(REPO, env={"GITHUB_TOKEN": TOKEN}, request=repeats)
        self.assertEqual(c.submit_report(MSG).get("error"), "UNSTABLE_ISSUE_PAGINATION")
        self.assert_no_writes()

    def test_wrong_label_receipt_never_closes_issue(self):
        self.seed("report", MSG)
        def wrong_label(method, url, headers, payload, timeout):
            if method == "POST" and url.endswith("/labels"):
                return 200, {}, '[{"name":"unrelated"}]'
            return self.fake(method, url, headers, payload, timeout)
        c = GitHubQueueClient(REPO, env={"GITHUB_TOKEN": TOKEN}, request=wrong_label)
        self.assertEqual(c.acknowledge_message(MSG["message_id"]).get("error"), "ACK_LABEL_RECEIPT_UNCERTAIN")
        self.assertEqual(self.fake.issues[1]["state"], "open")

    def test_wrong_creation_receipt_is_uncertain(self):
        def bad_receipt(method, url, headers, payload, timeout):
            if method == "POST":
                return 201, {}, '{"number":999,"body":"wrong"}'
            return self.fake(method, url, headers, payload, timeout)
        c = GitHubQueueClient(REPO, env={"GITHUB_TOKEN": TOKEN}, request=bad_receipt)
        self.assertEqual(c.submit_report(MSG).get("error"), "CREATE_RECEIPT_UNCERTAIN")
        self.assertEqual(c.cancel_cycle().get("error"), "CONTROL_RECEIPT_UNCERTAIN")


if __name__ == "__main__":
    unittest.main()
