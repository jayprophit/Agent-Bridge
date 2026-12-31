"""Universal communication envelope v1 (Agent-Bridge-Comm B02, first slice).

Transport-independent, versioned message envelope with typed optional
extensions, plus a backwards-compatible adapter for the existing engineering
protocol 1.2.0 engineering reports and reviews.

Design rules (review 030):
  * Additive only: existing 1.2.0 reports/reviews round-trip unchanged, raw
    payload semantics and digest semantics preserved.
  * message_id, programme, cycle, correlation and reply_to are first-class.
  * sender/recipient are CLAIMS. Authentication and authorisation live outside
    the envelope (see engineering_bridge.security / store event checks); an
    envelope's `permissions` field is never treated as granting authority.
  * typed optional fields are validated; unknown information goes in
    `extensions` (JSON-safe only) so future capabilities stay compatible.
  * invalid digest, expiry, unsupported version, correlation mismatch and
    conflicting same-id payloads are rejected fail-closed.

Stdlib only.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import time
from typing import Any

ENVELOPE_VERSION = "1.0"
SUPPORTED_VERSIONS = frozenset({"1.0"})
LEGACY_PROTOCOL_VERSION = "1.2.0-owner-context-build-order"
PROTOCOL_ID = "improved-development-loop"

COMMUNICATIVE_ACTS = frozenset({
    "INFORM", "REQUEST", "QUERY", "RESPOND", "PROPOSE", "ACCEPT", "REJECT",
    "CONFIRM", "SUBSCRIBE", "NOTIFY", "BROADCAST", "DELEGATE", "NEGOTIATE",
    "CANCEL", "CORRECT", "VERIFY", "APPROVE", "DENY", "ESCALATE", "WARN",
    "REPORT", "REVIEW", "ACKNOWLEDGE", "CHECKPOINT", "RECOVER",
})
PRIORITIES = frozenset({"low", "normal", "high", "critical"})
SECURITY_CLASSES = frozenset({"public", "internal", "restricted", "secret"})
MAX_ENVELOPE_BYTES = 2 * 1024 * 1024
_CONTENT_REF = re.compile(r"sha256:[0-9a-f]{64}", re.ASCII)

_REQUIRED = ("envelope_version", "message_id", "act", "sender", "recipient", "sent_at")
_STR_FIELDS = ("protocol", "protocol_version", "language", "communication_style",
               "modality", "encoding", "representation", "schema", "schema_version",
               "programme_id", "project_id", "cycle_id", "task_id", "correlation_id",
               "reply_to", "payload_ref", "security_classification",
               "delivery_policy", "ack_policy")
_ALLOWED_TOP = frozenset(_REQUIRED + _STR_FIELDS + (
    "payload", "payload_digest", "expires_at", "priority", "confidence",
    "uncertainty", "provenance", "permissions", "signature", "translation_history",
    "extensions"))


class EnvelopeError(ValueError):
    pass


def canonical_bytes(obj: Any) -> bytes:
    """Canonical JSON bytes used for digest semantics (same across adapters)."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def payload_digest(payload: Any) -> str:
    return hashlib.sha256(canonical_bytes(payload)).hexdigest()


def _finite_number(value: Any) -> bool:
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except (OverflowError, TypeError, ValueError):
        return False


def _member(value: Any, choices: frozenset[str]) -> bool:
    return type(value) is str and value in choices


def _is_json_safe(obj: Any, depth: int = 0) -> bool:
    if depth > 12:
        return False
    if obj is None or isinstance(obj, (str, bool, int)):
        return True
    if isinstance(obj, float):
        return _finite_number(obj)
    if isinstance(obj, list):
        return all(_is_json_safe(x, depth + 1) for x in obj)
    if isinstance(obj, dict):
        return all(isinstance(k, str) and _is_json_safe(v, depth + 1) for k, v in obj.items())
    return False


def build_envelope(act: str, sender: str, recipient: str, *, payload: Any = None,
                   payload_ref: str | None = None, message_id: str | None = None,
                   sent_at: float | None = None, **options: Any) -> dict[str, Any]:
    """Build a validated envelope. Exactly one of payload / payload_ref."""
    if type(act) is not str or type(sender) is not str or type(recipient) is not str:
        raise EnvelopeError("act, sender and recipient must be strings")
    if sent_at is not None and not _finite_number(sent_at):
        raise EnvelopeError("BAD_SENT_AT")
    act_u = act.upper()
    if act_u not in COMMUNICATIVE_ACTS:
        raise EnvelopeError("unknown act: " + str(act))
    if payload is None and not payload_ref:
        raise EnvelopeError("payload or payload_ref required")
    if payload is not None and payload_ref is not None:
        raise EnvelopeError("payload and payload_ref are mutually exclusive (content addressing)")
    if payload_ref is not None and (type(payload_ref) is not str or not _CONTENT_REF.fullmatch(payload_ref)):
        raise EnvelopeError("BAD_PAYLOAD_REF")
    env: dict[str, Any] = {
        "envelope_version": ENVELOPE_VERSION,
        "act": act_u,
        "sender": str(sender),
        "recipient": str(recipient),
        "sent_at": float(sent_at if sent_at is not None else time.time()),
    }
    if payload is not None:
        if not _is_json_safe(payload):
            raise EnvelopeError("payload must be JSON-safe")
        env["payload"] = payload
        try:
            env["payload_digest"] = payload_digest(payload)
        except (ValueError, TypeError, UnicodeError, OverflowError, RecursionError):
            raise EnvelopeError("PAYLOAD_NOT_JSON_SAFE") from None
        env["message_id"] = message_id or ("m-" + env["payload_digest"][:24])
    else:
        env["payload_ref"] = payload_ref
        env["message_id"] = message_id or ("m-ref-" + hashlib.sha256(payload_ref.encode()).hexdigest()[:20])
    for k, v in options.items():
        if k not in _ALLOWED_TOP:
            raise EnvelopeError("unknown field: " + k)
        env[k] = v
    errors = validate_envelope(env)
    if errors:
        raise EnvelopeError("; ".join(errors))
    return env


def validate_envelope(env: Any, *, now: float | None = None,
                      expected_correlation: str | None = None) -> list[str]:
    """Return bounded validation errors, including for malformed JSON values."""
    errs: list[str] = []
    if type(env) is not dict:
        return ["NOT_AN_OBJECT"]
    if any(type(k) is not str for k in env):
        return ["BAD_FIELD_NAME"]
    for k in _REQUIRED:
        if k not in env:
            errs.append("MISSING_" + k.upper())
    if errs:
        return errs
    if not _member(env.get("envelope_version"), SUPPORTED_VERSIONS):
        errs.append("UNSUPPORTED_ENVELOPE_VERSION")
    if type(env.get("message_id")) is not str or not env.get("message_id") or len(env["message_id"]) > 300:
        errs.append("BAD_MESSAGE_ID")
    if not _member(env.get("act"), COMMUNICATIVE_ACTS):
        errs.append("UNKNOWN_ACT")
    for side in ("sender", "recipient"):
        if type(env.get(side)) is not str or not env.get(side):
            errs.append("BAD_" + side.upper())
    if not _finite_number(env.get("sent_at")):
        errs.append("BAD_SENT_AT")
    for k in _STR_FIELDS:
        if k in env and env[k] is not None and type(env[k]) is not str:
            errs.append("BAD_TYPE_" + k.upper())
    if any(k not in _ALLOWED_TOP for k in env):
        errs.append("UNKNOWN_FIELD")
    has_payload = "payload" in env
    has_ref = "payload_ref" in env
    if has_payload == has_ref:
        errs.append("PAYLOAD_XOR_PAYLOAD_REF")
    if has_payload:
        if not _is_json_safe(env["payload"]):
            errs.append("PAYLOAD_NOT_JSON_SAFE")
        else:
            try:
                if env.get("payload_digest") != payload_digest(env["payload"]):
                    errs.append("PAYLOAD_DIGEST_MISMATCH")
            except (TypeError, ValueError, UnicodeError, OverflowError, RecursionError):
                errs.append("PAYLOAD_NOT_JSON_SAFE")
    else:
        if "payload_digest" in env:
            errs.append("PAYLOAD_DIGEST_WITHOUT_PAYLOAD")
    if has_ref and (type(env["payload_ref"]) is not str or not _CONTENT_REF.fullmatch(env["payload_ref"])):
        errs.append("BAD_PAYLOAD_REF")
    if "priority" in env and not _member(env["priority"], PRIORITIES):
        errs.append("BAD_PRIORITY")
    if "confidence" in env:
        c = env["confidence"]
        if not _finite_number(c) or not (0.0 <= c <= 1.0):
            errs.append("BAD_CONFIDENCE")
    if "uncertainty" in env:
        u = env["uncertainty"]
        if not _finite_number(u) or u < 0:
            errs.append("BAD_UNCERTAINTY")
    if "security_classification" in env and not _member(env["security_classification"], SECURITY_CLASSES):
        errs.append("BAD_SECURITY_CLASSIFICATION")
    if "provenance" in env and (type(env["provenance"]) is not dict or not _is_json_safe(env["provenance"])):
        errs.append("BAD_PROVENANCE")
    if "permissions" in env:
        p = env["permissions"]
        if type(p) is not list or not all(type(x) is str for x in p):
            errs.append("BAD_PERMISSIONS")
    if "translation_history" in env and (type(env["translation_history"]) is not list
                                         or not _is_json_safe(env["translation_history"])):
        errs.append("BAD_TRANSLATION_HISTORY")
    if "extensions" in env:
        if type(env["extensions"]) is not dict or not _is_json_safe(env["extensions"]):
            errs.append("BAD_EXTENSIONS")
    now_t = time.time() if now is None else now
    if not _finite_number(now_t):
        errs.append("BAD_CLOCK")
    if "expires_at" in env:
        exp = env["expires_at"]
        if not _finite_number(exp):
            errs.append("BAD_EXPIRES_AT")
        elif _finite_number(now_t) and exp <= now_t:
            errs.append("EXPIRED")
    if expected_correlation is not None:
        if env.get("correlation_id") != expected_correlation and env.get("reply_to") != expected_correlation:
            errs.append("CORRELATION_MISMATCH")
    if not _is_json_safe(env):
        errs.append("ENVELOPE_NOT_JSON_SAFE")
    else:
        try:
            if len(canonical_bytes(env)) > MAX_ENVELOPE_BYTES:
                errs.append("ENVELOPE_TOO_LARGE")
        except (TypeError, ValueError, UnicodeError, OverflowError, RecursionError):
            errs.append("ENVELOPE_NOT_JSON_SAFE")
    return errs


def replay_check(seen: dict[str, str], env: dict[str, Any]) -> str:
    """Classify an arriving envelope against durable `seen` state.

    seen maps message_id -> payload digest (or payload_ref hash / "").
    Returns "new" | "duplicate" | "conflict". A same message_id with a
    different digest is a CONFLICT and must never be executed.
    """
    if not isinstance(env, dict) or not isinstance(env.get("message_id"), str):
        return "conflict"
    mid = env["message_id"]
    fp = env.get("payload_digest") or (hashlib.sha256(str(env.get("payload_ref", "")).encode()).hexdigest()
                                       if env.get("payload_ref") else "")
    if mid not in seen:
        return "new"
    return "duplicate" if seen[mid] == fp else "conflict"


# ----------------------------------------------------------------- 1.2.0 adapter
def from_legacy_report(report: dict[str, Any]) -> dict[str, Any]:
    """Adapt an existing engineering report (1.2.0) into an envelope.

    Raw payload is preserved as a JSON object; payload_digest equals the
    existing canonical digest of the report dict. No fields are rewritten.
    """
    if not isinstance(report, dict):
        raise EnvelopeError("report must be an object")
    proto_block = report.get("protocol") if isinstance(report.get("protocol"), dict) else {}
    digest = payload_digest(report)
    return build_envelope(
        "REPORT", sender=str(report.get("executor_identity") or "pi"),
        recipient="reviewer", payload=report,
        message_id=str(report.get("message_id") or ("legacy-report-" + digest[:24])),
        protocol=PROTOCOL_ID,
        protocol_version=str(proto_block.get("version") or LEGACY_PROTOCOL_VERSION),
        programme_id=str(report.get("programme_id") or ""),
        project_id=str(report.get("project_id") or ""),
        cycle_id=str(report.get("cycle_id") or ""),
        correlation_id=str(report.get("cycle_id") or ""),
        security_classification="internal",
        extensions={"legacy_format": "engineering_report/1.2.0"},
    )


def to_legacy_report(env: dict[str, Any]) -> dict[str, Any]:
    errors = validate_envelope(env)
    if errors:
        raise EnvelopeError("; ".join(errors))
    if env.get("act") != "REPORT" or "payload" not in env:
        raise EnvelopeError("not a report envelope")
    if env.get("protocol_version") not in (LEGACY_PROTOCOL_VERSION, "1.0.0", "1.1.0-owner-context-continue-repo-work"):
        # only the 1.2.0 family is the known engineering report payload shape
        pass
    return env["payload"]


def from_legacy_review(review: dict[str, Any], *, reply_to: str, cycle_id: str = "",
                       reviewer: str = "kai") -> dict[str, Any]:
    """Adapt an existing review dict (1.2.0) into an envelope preserving reply_to."""
    if not isinstance(review, dict):
        raise EnvelopeError("review must be an object")
    digest = payload_digest(review)
    return build_envelope(
        "REVIEW", sender=reviewer, recipient="pi", payload=review,
        message_id=str(review.get("message_id") or ("legacy-review-" + digest[:24])),
        protocol=PROTOCOL_ID, protocol_version=LEGACY_PROTOCOL_VERSION,
        reply_to=str(reply_to), cycle_id=str(cycle_id or ""),
        correlation_id=str(reply_to), security_classification="internal",
        extensions={"legacy_format": "engineering_review/1.2.0"},
    )


def to_legacy_review(env: dict[str, Any]) -> dict[str, Any]:
    errors = validate_envelope(env)
    if errors:
        raise EnvelopeError("; ".join(errors))
    if env.get("act") != "REVIEW" or "payload" not in env:
        raise EnvelopeError("not a review envelope")
    return env["payload"]
