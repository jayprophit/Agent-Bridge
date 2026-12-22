"""Public repository secret/privacy hygiene tests (v0.8, convergence).

No passwords, API keys, tokens, cookies, private keys, pairing secrets,
captures or personal absolute paths in tracked source. .gitignore must
prevent accidental commit of runtime/private data. No open-source
license may be added without owner approval.
"""
import os
import re
import unittest

try:
    from helpers import tracked_files
except ImportError:  # the suite may be run as a package, or not
    from tests.helpers import tracked_files

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SECRET_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9]{16,}"),
    re.compile(r"ghp_[A-Za-z0-9]{16,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"-----BEGIN (?:RSA )?PRIVATE KEY-----"),
    re.compile(r"(?i)\bapi[_-]?key\b\s*[:=]\s*['\"][^'\"]{8,}['\"]"),
    re.compile(r"(?i)\bpassword\b\s*[:=]\s*['\"][^'\"]{4,}['\"]"),
    re.compile(r"(?i)\bpasswd\b\s*[:=]\s*['\"][^'\"]{4,}['\"]"),
)

ALLOWLIST_FILES = {"test_secret_hygiene.py"}

RAW_CAPTURE_EXTS = (".wav", ".mp3", ".mp4", ".mov", ".avi", ".pcm")

REQUIRED_GITIGNORE = (
    "__pycache__/", ".venv", "venv/", ".env", ".bridge", "*.log",
)


class HygieneTests(unittest.TestCase):
    def _source_files(self):
        """The files the repository actually holds.

        The subject is what Git is tracking, not the directory. The
        working tree holds things the repository does not: a local
        intake, a virtualenv, a branch variant that was deliberately
        excluded from tracking, and the runtime state the bridge itself
        writes. Those are the machine's business and not the
        repository's, and a hygiene guard that fails on them reports a
        fault that is not there.
        """
        for path in tracked_files(REPO_ROOT):
            if path.name.endswith((".pyc", ".pyo")):
                continue
            yield str(path)

    def test_no_hardcoded_secrets(self):
        hits = []
        for path in self._source_files():
            if not path.endswith((".py", ".json", ".js", ".html", ".txt")):
                continue
            if os.path.basename(path) in ALLOWLIST_FILES:
                continue
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except OSError:
                continue
            for rx in SECRET_PATTERNS:
                m = rx.search(text)
                if m:
                    hits.append(f"{os.path.relpath(path, REPO_ROOT)}: "
                                f"{m.group(0)[:24]}...")
                    break
        self.assertEqual(hits, [], f"secret hits: {hits[:5]}")

    def test_no_committed_raw_captures(self):
        found = []
        for path in self._source_files():
            if path.lower().endswith(RAW_CAPTURE_EXTS):
                found.append(os.path.relpath(path, REPO_ROOT))
        self.assertEqual(found, [], f"raw captures in tree: {found[:5]}")

    def test_no_bridge_runtime_state(self):
        """Runtime state must not be COMMITTED - not must not exist on disk.

        This previously asserted that .bridge/ is absent from the working
        tree, which is not the invariant and could never be true for anyone
        who has actually run the bridge: .bridge/ is deliberately ignored
        (.gitignore) and holds local runtime state including recorded
        delegation certifications. So the test was permanently red for
        correct behaviour while proving nothing about the real risk.

        It now checks the two things that actually matter, using the same
        approach as test_local_tree_is_git_ignored: the path is ignored, and
        nothing under it is tracked. Force-adding runtime state still fails.
        """
        import subprocess
        bridge = os.path.join(REPO_ROOT, ".bridge")
        ignored = subprocess.run(["git", "check-ignore", "-q", bridge],
                                 capture_output=True, cwd=REPO_ROOT)
        self.assertEqual(ignored.returncode, 0, ".bridge must be git-ignored")
        tracked = subprocess.run(["git", "ls-files", "--", ".bridge"],
                                 capture_output=True, text=True, cwd=REPO_ROOT)
        self.assertEqual(tracked.returncode, 0, "git ls-files must succeed")
        self.assertEqual(tracked.stdout.strip(), "",
                         f".bridge runtime state must not be committed: {tracked.stdout[:200]}")

    def test_local_tree_is_git_ignored(self):
        import subprocess
        for area in ("history", "sessions", "captures", "logs", "cache",
                     "workspaces", "acceptance", "harness"):
            p = subprocess.run(
                ["git", "check-ignore", "-q", os.path.join("local", area)],
                capture_output=True, cwd=REPO_ROOT)
            self.assertEqual(p.returncode, 0,
                             f"local/{area} must be git-ignored")

    def test_gitignore_covers_private_data(self):
        with open(os.path.join(REPO_ROOT, ".gitignore"), encoding="utf-8") as f:
            text = f.read()
        missing = [entry for entry in REQUIRED_GITIGNORE if entry not in text]
        self.assertEqual(missing, [], f".gitignore missing: {missing}")

    def test_owner_approved_license_and_ai_disclosure(self):
        # The owner approved AGPL-3.0-or-later for the estate on 2026-12-22.
        lic_path = os.path.join(REPO_ROOT, "LICENSE")
        self.assertTrue(os.path.exists(lic_path), "LICENSE must exist")
        with open(lic_path, encoding="utf-8") as f:
            licence = f.read()
        self.assertIn("GNU AFFERO GENERAL PUBLIC LICENSE", licence)
        self.assertIn("Version 3", licence)
        self.assertTrue(os.path.exists(os.path.join(REPO_ROOT, "AI_ASSISTANCE.md")),
                        "AI_ASSISTANCE.md must exist")
        with open(os.path.join(REPO_ROOT, "README.md"), encoding="utf-8") as f:
            readme = f.read()
        self.assertIn("AI assistance disclosure", readme)
        self.assertIn("AGPL-3.0-or-later", readme)
        with open(os.path.join(REPO_ROOT, "pyproject.toml"), encoding="utf-8") as f:
            pyproject = f.read()
        self.assertIn("AGPL-3.0-or-later", pyproject)

    def test_no_personal_absolute_paths_in_source(self):
        hits = []
        for path in self._source_files():
            if not path.endswith(".py"):
                continue
            if os.path.sep + "tests" + os.path.sep in path:
                continue
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except OSError:
                continue
            # Case-insensitively, because a WINDOWS path is
            # case-insensitive: "c:/users/jpowe" names the same
            # directory as "C:/Users/jpowe", and a check that only
            # looks for one case is a check that can be written past.
            lowered = text.lower()
            if ("c:\\users\\jpowe" in lowered
                    or "c:/users/jpowe" in lowered):
                hits.append(os.path.relpath(path, REPO_ROOT))
        self.assertEqual(hits, [], f"personal paths in source: {hits[:5]}")


if __name__ == "__main__":
    unittest.main()
