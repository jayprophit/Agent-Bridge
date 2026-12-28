"""Metadata-only GitHub PR wake-up helpers (no Git operations or credentials).

A host extension supplies its own authorised comment API. This module never
posts automatically, never replays a failed write blindly, and never uses a
wake-up as authority to execute an instruction.
"""
from __future__ import annotations

import re

_WAKE = re.compile(r"EB-WAKE v1 report=([A-Za-z0-9_-]{1,100}) issue=([1-9][0-9]{0,9}) sha256=([0-9a-f]{64})")
_PROBE = re.compile(r"EB-PROBE v1 nonce=([0-9a-f]{16,64})")
_ACK = re.compile(r"EB-PROBE-ACK v1 nonce=([0-9a-f]{16,64})")


def make_wake(message_id, issue, digest):
    if type(issue) is not int:
        raise ValueError("invalid issue number")
    text = f"EB-WAKE v1 report={message_id} issue={issue} sha256={digest}"
    if not _WAKE.fullmatch(text):
        raise ValueError("invalid wake metadata")
    return text


def make_probe(nonce):
    text = f"EB-PROBE v1 nonce={nonce}"
    if not _PROBE.fullmatch(text):
        raise ValueError("invalid probe nonce")
    return text


def parse_signal(text):
    if not isinstance(text, str) or len(text) > 256:
        return None
    matched = _WAKE.fullmatch(text)
    if matched:
        mid, issue, digest = matched.groups()
        return {"kind": "wake", "message_id": mid, "issue": int(issue), "report_sha256": digest}
    matched = _PROBE.fullmatch(text)
    if matched:
        return {"kind": "probe", "nonce": matched[1]}
    # ACKs are never valid wake signals.
    return None


def matches_probe_ack(text, nonce):
    matched = _ACK.fullmatch(text) if isinstance(text, str) else None
    return bool(matched and matched[1] == nonce)
