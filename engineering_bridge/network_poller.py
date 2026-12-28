"""Bounded polling worker: call immediately, then every 5–15 minutes.

The callback must validate, durably persist and deduplicate the message in
the existing authority store before returning True. It is not a shell hook
and this module never calls a model or executes a review. A retry after a
crash is expected: callback idempotency must use the stable message ID.
"""
from __future__ import annotations

import json
import re
import threading
from .store import sha256_hex

_ID = re.compile(r"[A-Za-z0-9_-]{1,100}")
_SHA = re.compile(r"[a-f0-9]{64}")


def _match(regex, value):
    return isinstance(value, str) and regex.fullmatch(value) is not None


def verify_envelope(item, programme, kind):
    if not isinstance(item, dict) or item.get("programme_id") != programme:
        return False
    if not _match(_ID, item.get("message_id")) or not _match(_ID, item.get("cycle_id")):
        return False
    if item.get("sender") != ("executor" if kind == "report" else "reviewer"):
        return False
    body = item.get("body")
    if not isinstance(body, (str, dict)) or not body:
        return False
    try:
        digest = sha256_hex(json.dumps(body, sort_keys=True, allow_nan=False))
    except (ValueError, TypeError, RecursionError):
        return False
    if item.get("payload_sha256") != digest:
        return False
    if kind == "review":
        if not (_match(_ID, item.get("reply_to")) and _match(_SHA, item.get("report_sha256"))):
            return False
    return True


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

    def once(self):
        if self.stop_requested():
            return {"status": "STOPPED", "acked": 0}
        kind = "review" if self.role == "executor" else "report"
        result = (self.client.get_pending_review() if kind == "review"
                  else self.client.get_pending_report())
        if not result.get("ok"):
            return {"status": "UNAVAILABLE", "acked": 0}
        data = result.get("data")
        items = data.get("items") if isinstance(data, dict) else None
        if not isinstance(items, list) or len(items) > 20:
            return {"status": "INVALID_BATCH", "acked": 0}
        acked, held = 0, 0
        for item in items:
            if self.stop_requested():
                return {"status": "STOPPED", "acked": acked, "held": held}
            if not verify_envelope(item, self.client.programme_id, kind):
                held += 1
                continue
            # An exception or non-confirmed durable result must not ACK.
            try:
                committed = self.persist_and_validate(item)
            except Exception:
                committed = False
            if committed is not True:
                held += 1
                continue
            if self.stop_requested():
                return {"status": "STOPPED", "acked": acked, "held": held}
            receipt = self.client.acknowledge_message(item["message_id"])
            if receipt.get("ok") and (receipt.get("data") or {}).get("acknowledged") is True:
                acked += 1
            else:
                held += 1
        return {"status": "HELD" if held else "OK", "acked": acked, "held": held}

    def run(self, stop_event: threading.Event, *, max_checks=None):
        """Foreground worker; host app must actually keep it scheduled.

        Failures back off to 15 minutes. A stop event interrupts the waiting
        period. No detached process, paid fallback or unbounded busy loop.
        """
        delay, count = self.interval_s, 0
        while not stop_event.is_set() and not self.stop_requested():
            result = self.once()
            count += 1
            if result["status"] == "STOPPED" or (max_checks is not None and count >= max_checks):
                break
            delay = self.interval_s if result["status"] == "OK" else min(900, max(self.interval_s, delay * 2))
            if stop_event.wait(delay):
                break
        return count
