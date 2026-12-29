# SPDX-License-Identifier: AGPL-3.0-or-later
"""Scoped, read-only Aetherius ONE file-read evidence handoff.

A digest validates data integrity, not sender authenticity or independent
acceptance. Expected identities/digests MUST come from the caller's trusted
local Aetherius ONE export, never from an unsolicited incoming message.
This module has no network, storage, provider, approval or publication action.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re

SCHEMA = "aetherius.federation-review-handoff/v1"
SCOPE = "verified-local-file-read-not-independent-acceptance"
MAX_HANDOFF_BYTES = 4096
_FIELDS = frozenset({
    "schema", "task_id", "federation_task_id", "capability",
    "destination_node", "destination_runtime", "result_runtime",
    "result_protocol_version", "evidence_digest", "result_sha256",
    "result_bytes", "scope", "handoff_digest",
})
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", re.ASCII)
_FED_ID = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\|engineering\.file_read\|[0-9a-f]{16}",
    re.ASCII,
)
_HEX = re.compile(r"[0-9a-f]{64}", re.ASCII)
_TAGGED = re.compile(r"sha256:[0-9a-f]{64}", re.ASCII)


class HandoffError(ValueError):
    """Untrusted or mismatched review evidence, without including input text."""


def _matches(pattern, value):
    return type(value) is str and pattern.fullmatch(value) is not None


def _json_bytes(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def _digest(value):
    return hashlib.sha256(_json_bytes(value)).hexdigest()


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise HandoffError("duplicate field in handoff")
        result[key] = value
    return result


def _reject_constant(_value):
    raise HandoffError("non-finite handoff value")


def _parse(raw):
    if type(raw) is dict:
        obj = dict(raw)
    elif type(raw) in (str, bytes):
        try:
            blob = raw.encode("utf-8") if type(raw) is str else raw
            if not 0 < len(blob) <= MAX_HANDOFF_BYTES:
                raise HandoffError("handoff exceeds bounded format")
            obj = json.loads(blob.decode("utf-8"), object_pairs_hook=_unique,
                             parse_constant=_reject_constant)
        except (UnicodeError, ValueError, TypeError, RecursionError):
            raise HandoffError("invalid bounded handoff JSON") from None
    else:
        raise HandoffError("handoff must be a JSON object")
    if (type(obj) is not dict or any(type(k) is not str for k in obj)
            or set(obj) != _FIELDS):
        raise HandoffError("unexpected or missing handoff fields")
    if any(type(obj[k]) is not str for k in _FIELDS - {"result_bytes"}):
        raise HandoffError("invalid handoff value type")
    return obj


def validate_review_handoff(raw, *, expected_task_id: str,
                            expected_evidence_digest: str,
                            expected_handoff_digest: str) -> dict:
    """Validate exact local reference against separately trusted expectations.

    The expected values must be obtained at the authoritative source export
    boundary. Simply extracting these three values from the received object
    and passing them back to this function is not an authenticity check.
    Returns a detached scalar record and raises before returning any partial
    result if a value, identity or digest is wrong.
    """
    if (not _matches(_ID, expected_task_id) or not expected_task_id.startswith("TASK-")
            or not _matches(_TAGGED, expected_evidence_digest)
            or not _matches(_TAGGED, expected_handoff_digest)):
        raise HandoffError("invalid trusted handoff expectations")
    data = _parse(raw)
    if (data["schema"] != SCHEMA or data["scope"] != SCOPE
            or data["capability"] != "engineering.file_read"
            or data["result_runtime"] != "Agent-Bridge"
            or data["result_protocol_version"] != "agent-bridge.v1"):
        raise HandoffError("unsupported handoff scope")
    if (not _matches(_ID, data["task_id"]) or not data["task_id"].startswith("TASK-")
            or not _matches(_FED_ID, data["federation_task_id"])
            or not _matches(_ID, data["destination_node"])
            or not _matches(_ID, data["destination_runtime"])
            or not _matches(_TAGGED, data["evidence_digest"])
            or not _matches(_HEX, data["result_sha256"])
            or not _matches(_TAGGED, data["handoff_digest"])
            or type(data["result_bytes"]) is not int
            or not 0 <= data["result_bytes"] <= 2**63 - 1):
        raise HandoffError("invalid typed handoff fields")
    body = {k: v for k, v in data.items() if k != "handoff_digest"}
    actual = "sha256:" + _digest(body)
    if (len(_json_bytes(data)) > MAX_HANDOFF_BYTES
            or not hmac.compare_digest(actual, data["handoff_digest"])
            or not hmac.compare_digest(expected_handoff_digest, data["handoff_digest"])
            or not hmac.compare_digest(expected_evidence_digest, data["evidence_digest"])
            or not hmac.compare_digest(expected_task_id, data["task_id"])):
        raise HandoffError("handoff digest or trusted binding mismatch")
    return dict(data)


def attach_review_handoff(report: dict, raw, *, expected_task_id: str,
                          expected_evidence_digest: str,
                          expected_handoff_digest: str) -> dict:
    """Compose a detached, hash-bound attachment to a trusted Bridge report.

    Use the ordinary EngineeringBridge.build_report output for the target
    programme/cycle. No report is sent here, no task/CI/gate is promoted, and
    scope remains local evidence for review. Existing normal route, approval,
    verification, owner and publication controls remain authoritative.
    """
    handoff = validate_review_handoff(
        raw, expected_task_id=expected_task_id,
        expected_evidence_digest=expected_evidence_digest,
        expected_handoff_digest=expected_handoff_digest)
    if (type(report) is not dict or report.get("kind") != "engineering_report"
            or not _matches(_ID, report.get("programme_id"))
            or not _matches(_ID, report.get("cycle_id"))
            or not _matches(_HEX, report.get("evidence_sha256"))
            or "federation_handoff" in report
            or "base_report_evidence_sha256" in report):
        raise HandoffError("expected unmodified Bridge engineering report")
    try:
        detached = json.loads(_json_bytes(report))
    except (TypeError, ValueError, UnicodeError, RecursionError):
        raise HandoffError("report is not finite JSON") from None
    detached["base_report_evidence_sha256"] = detached.pop("evidence_sha256")
    detached["federation_handoff"] = {
        "record": handoff,
        "status": "local_reference_for_review",
        "independently_accepted": False,
        "publication_authorized": False,
    }
    detached["evidence_sha256"] = _digest(detached)
    return detached
