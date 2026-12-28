"""Pre-publication hygiene gate.

Runs BEFORE pushing, so the repository's secret-hygiene failure is caught in
the development loop rather than after publication. The pattern list mirrors
Agent-Bridge's tests/test_secret_hygiene.py SECRET_PATTERNS; CI still runs the
real repository test as the authoritative gate (this gate never suppresses
or weakens it).

Hit reports never echo the secret: only the pattern label, the match length
and a sha256 prefix of the match are recorded.

Stdlib only, no subprocess.
"""
from __future__ import annotations

import glob
import hashlib
import json
import os
import re
from typing import Any

# Mirrors tests/test_secret_hygiene.py SECRET_PATTERNS (7 patterns).
SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("sk-token", re.compile(r"sk-[A-Za-z0-9]{16,}")),
    ("ghp-token", re.compile(r"ghp_[A-Za-z0-9]{16,}")),
    ("aws-access-key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("private-key-block", re.compile(r"-----BEGIN (?:RSA )?PRIVATE KEY-----")),
    ("api-key-quoted", re.compile(r"(?i)\bapi[_-]?key\b\s*[:=]\s*['\"][^'\"]{8,}['\"]")),
    ("password-quoted", re.compile(r"(?i)\bpassword\b\s*[:=]\s*['\"][^'\"]{4,}['\"]")),
    ("passwd-quoted", re.compile(r"(?i)\bpasswd\b\s*[:=]\s*['\"][^'\"]{4,}['\"]")),
)
SCANNED_SUFFIXES = (".py", ".json", ".js", ".html", ".txt")


def scan_text(text: str) -> list[dict[str, Any]]:
    """Return leak-safe hit descriptors for one text blob."""
    hits: list[dict[str, Any]] = []
    for label, rx in SECRET_PATTERNS:
        for m in rx.finditer(text or ""):
            raw = m.group(0)
            hits.append({
                "pattern": label,
                "match_len": len(raw),
                "match_sha256_12": hashlib.sha256(raw.encode("utf-8", "replace")).hexdigest()[:12],
            })
    return hits


def hygiene_check(paths: list[str]) -> dict[str, Any]:
    scanned = 0
    hits: list[dict[str, Any]] = []
    for p in paths:
        if not p.endswith(SCANNED_SUFFIXES):
            continue
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            continue
        scanned += 1
        for h in scan_text(text):
            hits.append({"path": p, **h})
    return {"ok": not hits, "files_scanned": scanned, "patterns": len(SECRET_PATTERNS),
            "hits": hits}


def default_paths(root: str = ".") -> list[str]:
    files = sorted(glob.glob(os.path.join(root, "engineering_bridge", "*.py")))
    files += sorted(glob.glob(os.path.join(root, "tests", "test_engineering*.py")))
    return files


def main(argv: list[str] | None = None) -> int:
    import sys
    root = (argv or sys.argv[1:] or ["."])[0]
    result = hygiene_check(default_paths(root))
    print(json.dumps(result, indent=1))
    return 0 if result["ok"] else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
