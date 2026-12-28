"""Tests for the pre-publication hygiene gate (positive + negative controls)."""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engineering_bridge import prepublish  # noqa: E402


def _synthetic_secrets():
    """Built at runtime so this source file contains no secret-shaped literal."""
    q, sq, eq = '"', "'", "="
    return {
        "sk-token": "s" + "k-" + "A" * 20,
        "ghp-token": "gh" + "p_" + "B" * 20,
        "aws-access-key": "AK" + "IA" + "C" * 16,
        "private-key-block": "-----BEGIN " + "PRIVATE KEY-----",
        "api-key-quoted": "api" + "_key" + eq + dqwrap(sq, "abcdefghij"),
        "password-quoted": "password" + eq + dqwrap(q, "hunter2"),
        "passwd-quoted": "passwd" + eq + dqwrap(sq, "letmein"),
    }


def dqwrap(q, inner):
    return q + inner + q


class TestPrepublishHygiene(unittest.TestCase):
    def test_pattern_list_mirrors_repo_hygiene(self):
        self.assertEqual(len(prepublish.SECRET_PATTERNS), 7)
        self.assertEqual(prepublish.SECRET_PATTERNS[0][0], "sk-token")

    def test_positive_controls_each_pattern_is_detected(self):
        tmp = tempfile.mkdtemp(prefix="prepub-")
        try:
            for label, text in _synthetic_secrets().items():
                path = os.path.join(tmp, label + ".txt")
                with open(path, "w", encoding="utf-8") as f:
                    f.write("prefix " + text + " suffix\n")
                res = prepublish.hygiene_check([path])
                self.assertFalse(res["ok"], label)
                self.assertEqual([h["pattern"] for h in res["hits"]], [label], label)
                # leak-safe: the report carries no raw secret
                report = json.dumps(res)
                self.assertNotIn(text, report)
                self.assertNotIn("hunter2", report)
                self.assertNotIn("letmein", report)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_negative_control_clean_file_passes(self):
        tmp = tempfile.mkdtemp(prefix="prepub-")
        try:
            path = os.path.join(tmp, "clean.py")
            with open(path, "w", encoding="utf-8") as f:
                f.write("token_count = 3\npassword = os.environ.get('PW')\n")
            res = prepublish.hygiene_check([path])
            self.assertTrue(res["ok"], res)
            self.assertEqual(res["hits"], [])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_shipped_package_and_tests_pass_the_gate(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        res = prepublish.hygiene_check(prepublish.default_paths(root))
        self.assertTrue(res["ok"], res["hits"][:5])
        self.assertGreaterEqual(res["files_scanned"], 15)


if __name__ == "__main__":
    unittest.main(verbosity=2)
