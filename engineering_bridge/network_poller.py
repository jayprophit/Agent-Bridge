"""Bounded foreground polling for the authenticated relay transport.

The caller must validate, durably persist and deduplicate the exact envelope
before returning True. A lost or malformed ACK response is uncertain, not
permission to retry a write immediately. Stable message IDs permit later
reconciliation by the caller's durable authority.
"""
from __future__ import annotations

import json
import math
import re
import threading
from .store import sha256_hex
from .security import redact_secrets

_ID = re.compile(r"[A-Za-z0-9_-]{1,100}", re.ASCII)
_SHA = re.compile(r"[a-f0-9]{64}", re.ASCII)
MAX_ENVELOPE_BYTES = 500_000
MAX_BODY_BYTES = 400_000
MAX_BATCH_SIZE = 20
_ALLOWED = frozenset({"message_id","programme_id","cycle_id","kind","idempotency_key",
                      "body","payload_sha256","reply_to","report_sha256","protocol_version",
                      "sender","submitted_at"})


def _match(regex, value):
    return type(value) is str and regex.fullmatch(value) is not None


def strict_json_native(value, depth=0):
    """Reject Python aliases before serialization, with bounded nesting."""
    if depth > 64:
        return False
    if type(value) is dict:
        return all(type(k) is str and strict_json_native(v, depth + 1)
                   for k,v in value.items())
    if type(value) is list:
        return all(strict_json_native(v, depth + 1) for v in value)
    if type(value) is float:
        return math.isfinite(value)
    return value is None or type(value) in (str, int, bool)


def _json_snapshot(value):
    if not strict_json_native(value):
        raise ValueError("not strict JSON data")
    return json.dumps(value, sort_keys=True, allow_nan=False)


def verified_envelope(item, programme, kind):
    """Return detached exact protocol data or None; no inferred identities."""
    if kind not in ("report", "review") or not _match(_ID, programme) or type(item) is not dict:
        return None
    try:
        raw = _json_snapshot(item)
        if len(raw.encode("utf-8")) > MAX_ENVELOPE_BYTES or redact_secrets(raw)[1] != 0:
            return None
        data = json.loads(raw)
        if set(data) - _ALLOWED or data.get("programme_id") != programme:
            return None
        if not (_match(_ID, data.get("message_id")) and _match(_ID, data.get("cycle_id"))):
            return None
        if data.get("sender") != ("executor" if kind == "report" else "reviewer"):
            return None
        body = data.get("body")
        when = data.get("submitted_at")
        if (type(body) not in (str, dict) or not body
                or type(when) not in (int, float) or not math.isfinite(when) or when < 0):
            return None
        encoded = _json_snapshot(body)
        if len(encoded.encode("utf-8")) > MAX_BODY_BYTES:
            return None
        digest = sha256_hex(encoded)
        if not _match(_SHA, data.get("payload_sha256")) or data["payload_sha256"] != digest:
            return None
        if kind == "review":
            if not (_match(_ID, data.get("reply_to")) and _match(_SHA, data.get("report_sha256"))):
                return None
            if data.get("kind") not in (None, "review", "review_reply"):
                return None
        elif (data.get("reply_to") is not None or data.get("report_sha256") is not None
              or data.get("kind") not in (None, "report", "engineering_report", "relay_report")):
            return None
        return data
    except (ValueError, TypeError, RecursionError, UnicodeError, OverflowError, RuntimeError):
        return None


def verify_envelope(item, programme, kind):
    return verified_envelope(item, programme, kind) is not None


def exact_ack_receipt(receipt, message_id):
    """Require positive confirmation of the exact message identity."""
    if type(receipt) is not dict or receipt.get("ok") is not True:
        return False
    data = receipt.get("data")
    return (type(data) is dict and data.get("acknowledged") is True
            and _match(_ID, data.get("message_id")) and data["message_id"] == message_id)


class NetworkPoller:
    def __init__(self, client, *, role, persist_and_validate, interval_s=300,
                 stop_requested=lambda: False):
        if role not in ("executor", "reviewer"):
            raise ValueError("unsupported role")
        if type(interval_s) is not int or not 300 <= interval_s <= 900:
            raise ValueError("poll interval must be 300–900 seconds")
        self.client, self.role = client, role
        self.persist_and_validate = persist_and_validate
        self.interval_s = interval_s
        self.stop_requested = stop_requested

    def _stopped(self, stop_event):
        try:
            return ((stop_event is not None and stop_event.is_set())
                    or self.stop_requested() is not False)
        except Exception:
            # A broken control reader cannot safely authorize further polling.
            return True

    def once(self, *, stop_event=None):
        if self._stopped(stop_event):
            return {"status": "STOPPED", "acked": 0}
        kind = "review" if self.role == "executor" else "report"
        try:
            result = (self.client.get_pending_review() if kind == "review"
                      else self.client.get_pending_report())
        except Exception:
            return {"status": "UNAVAILABLE", "acked": 0}
        if type(result) is not dict or result.get("ok") is not True:
            return {"status": "UNAVAILABLE", "acked": 0}
        data = result.get("data")
        items = data.get("items") if type(data) is dict else None
        if type(items) is not list or len(items) > MAX_BATCH_SIZE:
            return {"status": "INVALID_BATCH", "acked": 0}
        # Reject an ambiguous repeated ID rather than accepting whichever
        # envelope happens to be first. The real relay never returns repeats.
        seen, duplicate = set(), set()
        for item in items:
            mid = item.get("message_id") if type(item) is dict else None
            if _match(_ID, mid):
                if mid in seen:
                    duplicate.add(mid)
                seen.add(mid)
        acked, held = 0, 0
        for item in items:
            if self._stopped(stop_event):
                return {"status": "STOPPED", "acked": acked, "held": held}
            exact = verified_envelope(item, self.client.programme_id, kind)
            if exact is None or exact["message_id"] in duplicate:
                held += 1
                continue
            # The validated identity stays outside callback control. Detect
            # mutation of the exact detached envelope before acknowledging it.
            mid = exact["message_id"]
            before = _json_snapshot(exact)
            try:
                committed = self.persist_and_validate(exact)
                unchanged = _json_snapshot(exact) == before
            except Exception:
                committed = False
                unchanged = False
            if committed is not True or not unchanged:
                held += 1
                continue
            if self._stopped(stop_event):
                return {"status": "STOPPED", "acked": acked, "held": held + 1}
            try:
                receipt = self.client.acknowledge_message(mid)
            except Exception:
                receipt = None
            if exact_ack_receipt(receipt, mid):
                acked += 1
            else:
                # Do not immediately replay an ACK with uncertain outcome.
                held += 1
        return {"status": "HELD" if held else "OK", "acked": acked, "held": held}

    def run(self, stop_event: threading.Event, *, max_checks=None):
        """Foreground worker. Failed checks back off to 15 minutes."""
        if max_checks is not None and (type(max_checks) is not int or max_checks < 0):
            raise ValueError("max_checks must be a nonnegative integer")
        if max_checks == 0:
            return 0
        delay, count = self.interval_s, 0
        while not self._stopped(stop_event):
            result = self.once(stop_event=stop_event)
            count += 1
            if result["status"] == "STOPPED" or (max_checks is not None and count >= max_checks):
                break
            delay = self.interval_s if result["status"] == "OK" else min(900, max(self.interval_s, delay * 2))
            if stop_event.wait(delay):
                break
        return count
