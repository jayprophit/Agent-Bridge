"""Mutation proof for the approved-action grant + approval channel.

A green test proves nothing unless breaking the mechanism turns it red.
Each mutation below is applied to a scratch copy of the repo, the target
test is run, and the copy is discarded. Repo files are never modified.

M1E: mutation #4 ("approval grant is never revoked (standing capability)")
follows the M1C correction that moved the revocation loop into a ``finally:``
block (indentation change only); the mutation still disables grant revocation.
Each mutation requires exactly one source-anchor match, the mutated source
must compile, and it counts as caught only when the targeted security test(s)
fail with a test-failure exit status (not a runner/collection error).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import pytest

# Each mutation copies the repository to a scratch tree (skipping the large
# archives) and then runs a pytest process inside the copy. One mutation is
# tens of seconds of disk and process work, and there are many of them, so the
# whole module is minutes rather than seconds. It is a real proof that the
# mechanism fails when broken, not a broken test, so it is marked slow and
# excluded from the fast gate (`-m "not slow"`).
pytestmark = pytest.mark.slow

REPO = Path(__file__).resolve().parent.parent
TARGETS = ["tests/test_external_approvals.py"]

# Directories that carry no importable source or fixtures for these tests.
# .opencode (52 MB) and local/ (35 MB) are archives; copying them would make
# each mutation copy take minutes for no gain.
SKIP_DIRS = shutil.ignore_patterns(
    ".git", "__pycache__", ".pytest_cache", "node_modules", ".opencode",
    "local", "reports", "ui", "*.pyc", "*.obj")

# (label, relative file, old snippet, new snippet, tests expected to fail)
MUTATIONS = [
    ("grant ignores glob characters",
     "aether_policy_bridge.py",
     'if not raw or any(ch in raw for ch in GLOB_RESOURCE_CHARS):',
     'if not raw:',
     ["test_glob_resources_are_never_granted",
      "test_a_glob_filename_would_not_become_a_workspace_grant"]),
    ("grant accepts absolute/namespaced references",
     "aether_policy_bridge.py",
     'if (raw.startswith("workspace:") or raw.startswith("/")\n'
     '            or (len(raw) > 1 and raw[1] == ":")):',
     'if False:',
     ["test_absolute_and_namespaced_references_are_refused"]),
    ("grant accepts workspace escapes",
     "aether_policy_bridge.py",
     'if not candidate.startswith(f"{ws}/"):\n        return ""',
     'if False:\n        return candidate',
     ["test_workspace_escape_is_never_granted"]),
    ("approval grant is never revoked (standing capability)",
     "bridge.py",
     "            for res_ref in _issued:\n"
     "                revoke_approved_action_grant(session.session_id, ws_str, act_name,\n"
     "                                             res_ref)",
     "            for res_ref in []:\n"
     "                revoke_approved_action_grant(session.session_id, ws_str, act_name,\n"
     "                                             res_ref)",
     ["test_approval_does_not_leave_a_standing_grant"]),
    ("executor stops gating the second resource of move/copy",
     "executor.py",
     'if act in ("move", "copy"):\n'
     '            out = []\n'
     '            for key in ("src", "dest"):\n'
     '                val = action.get(key)\n'
     '                if isinstance(val, str) and val:\n'
     '                    out.append(val)\n'
     '            return out or [""]',
     'if act in ("move", "copy"):\n'
     '            val = action.get("src")\n'
     '            return [val if isinstance(val, str) else ""]',
     ["test_executor_gates_every_touched_resource",
      "test_approved_move_cannot_carry_an_unchecked_destination"]),
    ("served sessions are always non-interactive (D1 returns)",
     "runtime.py",
     "            non_interactive=not interactive)",
     "            non_interactive=True)",
     ["test_ask_pauses_and_surfaces_pending_approval",
      "test_approve_executes_the_bounded_action",
      "test_deny_is_enforced_and_reported_as_no_effect"]),
    ("interactive sessions allowed without the owner switch",
     "runtime.py",
     'if interactive and not self.cfg.external_approvals:\n'
     '            raise PermissionError(',
     'if False:\n'
     '            raise PermissionError(',
     ["test_interactive_session_refused_when_channel_disabled"]),
    ("effect truth always claims success",
     "bridge.py",
     '        "effect_achieved": effect_achieved,',
     '        "effect_achieved": True,',
     ["test_deny_is_enforced_and_reported_as_no_effect"]),
]

FAILED_NODE_RE = re.compile(r"^FAILED\s+(\S+::\S+)", re.MULTILINE)


def _failed_node_ids(output: str) -> list[str]:
    return sorted(set(FAILED_NODE_RE.findall(output)))


def _unexpected_errors_or_skips(output: str) -> list[str]:
    """Runner/collection errors and skipped tests, for the per-mutation record."""
    found: list[str] = []
    for raw in output.splitlines():
        line = raw.strip()
        if "ERROR collecting" in line or re.match(r"^ERROR\s+\S+::", line):
            found.append(line[:200])
        elif re.match(r"^SKIPPED\s+", line):
            found.append(line[:200])
    lines = [ln.strip() for ln in output.splitlines() if ln.strip()]
    if lines:
        tail = lines[-1]
        if re.search(r"\b\d+ errors?\b", tail) or re.search(r"\b\d+ skipped\b", tail):
            found.append(tail[:200])
    return found


def _write_evidence(path_str: str, records: list[dict]) -> None:
    path = Path(path_str)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"kind": "M1E-approved-grant-mutations",
                   "python": sys.version.split()[0],
                   "repo": str(REPO), "targets": TARGETS,
                   "records": records}
        path.write_text(json.dumps(payload, indent=1) + "\n", encoding="utf-8")
    except OSError:
        pass


class MutationSensitivity(unittest.TestCase):
    maxDiff = None

    def _run(self, cwd: Path) -> subprocess.CompletedProcess:
        # No -x: every failing test name must be visible, otherwise a mutation
        # that fails the wrong test would look like a caught mutation.
        return subprocess.run(
            [sys.executable, "-m", "pytest", *TARGETS, "-q", "--no-header",
             "-p", "no:cacheprovider"],
            cwd=str(cwd), capture_output=True, text=True, timeout=1800)

    def test_every_mutation_is_caught(self):
        failures: list[str] = []
        records: list[dict] = []
        evidence_path = os.environ.get("M1E_MUTATION_EVIDENCE", "")
        for label, rel, old, new, expect in MUTATIONS:
            with self.subTest(mutation=label):
                started = time.monotonic()
                record = {"mutation": label, "target": rel,
                          "anchor_match_count": 0, "applied": False,
                          "compiled": False, "targeted_tests": list(expect),
                          "failed_tests": [], "detected": False,
                          "missing_expected_tests": list(expect),
                          "returncode": None, "summary": "",
                          "unexpected_errors_or_skips": [],
                          "duration_s": None, "workdir": ""}
                records.append(record)
                scratch = Path(tempfile.mkdtemp(prefix="mut_"))
                record["workdir"] = str(scratch)
                try:
                    repo = scratch / "repo"
                    shutil.copytree(REPO, repo, ignore=SKIP_DIRS)
                    target = repo / rel
                    text = target.read_text(encoding="utf-8")
                    count = text.count(old)
                    record["anchor_match_count"] = count
                    if count != 1:
                        msg = (f"{label}: mutation anchor must match exactly once "
                               f"(got {count}) in {rel}")
                        failures.append(msg)
                        self.fail(msg)
                    mutated = text.replace(old, new, 1)
                    record["applied"] = mutated != text
                    if not record["applied"]:
                        msg = f"{label}: mutation did not change {rel}"
                        failures.append(msg)
                        self.fail(msg)
                    try:
                        compile(mutated, str(target), "exec")
                        record["compiled"] = True
                    except SyntaxError as exc:
                        msg = f"{label}: mutated source is not valid Python: {exc}"
                        failures.append(msg)
                        self.fail(msg)
                    target.write_text(mutated, encoding="utf-8")
                    proc = self._run(repo)
                    out = proc.stdout + proc.stderr
                    record["returncode"] = proc.returncode
                    lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
                    record["summary"] = lines[-1] if lines else ""
                    failed_nodes = _failed_node_ids(out)
                    record["failed_tests"] = failed_nodes
                    record["missing_expected_tests"] = [
                        name for name in expect
                        if not any(node.rsplit("::", 1)[-1] == name
                                   for node in failed_nodes)]
                    record["detected"] = not record["missing_expected_tests"]
                    record["unexpected_errors_or_skips"] = (
                        _unexpected_errors_or_skips(out))
                    if proc.returncode == 0:
                        msg = f"{label}: SUITE STILL GREEN"
                        failures.append(msg)
                        self.fail(msg)
                    if proc.returncode != 1:
                        msg = (f"{label}: unexpected pytest exit status "
                               f"{proc.returncode} (runner/collection error, not a "
                               f"targeted security-test failure)")
                        failures.append(msg)
                        self.fail(msg)
                    if any("error" in item for item in
                           record["unexpected_errors_or_skips"]):
                        msg = (f"{label}: runner reported errors: "
                               f"{record['unexpected_errors_or_skips']}")
                        failures.append(msg)
                        self.fail(msg)
                    if record["missing_expected_tests"]:
                        msg = (f"{label}: failed, but expected test(s) did not "
                               f"fail: {record['missing_expected_tests']}")
                        failures.append(msg)
                        self.fail(msg)
                finally:
                    record["duration_s"] = round(time.monotonic() - started, 3)
                    if evidence_path:
                        _write_evidence(evidence_path, records)
                    shutil.rmtree(scratch, ignore_errors=True)
        self.assertEqual(failures, [], "mutation proof incomplete:\n" +
                         "\n".join(failures))


if __name__ == "__main__":
    unittest.main()
