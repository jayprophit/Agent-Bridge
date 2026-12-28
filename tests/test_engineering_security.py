"""Unit tests for engineering_bridge.security.redact (provider-requested task)."""
from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engineering_bridge.security import redact  # noqa: E402


class TestRedact(unittest.TestCase):
    def test_github_tokens_masked(self):
        for prefix in ("ghp", "gho", "ghs", "ghu", "ghr"):
            tok = prefix + "_" + "A1b2C3d4E5f6G7h8I9j0K1L2"
            self.assertEqual(redact("x " + tok + " y"), "x *** y")

    def test_short_github_like_text_unchanged(self):
        text = "ghp_short is not a token"
        self.assertEqual(redact(text), text)

    def test_bearer_tokens_masked(self):
        self.assertEqual(redact("Authorization header: Bearer abc.DEF-123_x"),
                         "Authorization header: Bearer ***")

    def test_key_value_pairs_masked_case_insensitive(self):
        for key in ("api_key", "API-KEY", "token", "SECRET", "password", "Authorization"):
            out = redact(key + "=hunter2, next")
            self.assertEqual(out, key + "=***, next", out)
        out = redact("db password: s3cr3t; ok")
        self.assertEqual(out, "db password: ***; ok")

    def test_mixed_string(self):
        gh = "ghp_" + "Z" * 24
        text = "gh=" + gh + " password=hello auth=Bearer xyz.123456 end"
        out = redact(text)
        self.assertNotIn(gh, out)
        self.assertNotIn("xyz.123", out)
        self.assertNotIn("hello", out)
        self.assertIn("***", out)
        self.assertTrue(out.endswith("end"))

    def test_no_secret_text_unchanged(self):
        for text in ("plain log line", "token count is 5", "the password policy was updated",
                     "bearer of good news", ""):
            self.assertEqual(redact(text), text, text)

    def test_idempotent(self):
        samples = [
            "ghp_" + "B" * 22,
            "Bearer abc12345",
            "api_key=xyz",
            "token=abc, password=def",
            "plain",
            "Authorization: Bearer tok.en-1",
        ]
        for text in samples:
            once = redact(text)
            self.assertEqual(redact(once), once, text)

    def test_non_string_returns_empty(self):
        self.assertEqual(redact(None), "")
        self.assertEqual(redact(123), "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
