"""Opt-in Agent-Bridge-Comm HTTPS transport for engineering reports/reviews.

Comm is a transport, not an execution or acceptance authority. The authenticated
service signs rows; its signing key is trusted separately from the bearer token.
The v1 engineering payload binds the outer message ID into the signed payload.
Only a committed, exact local inbound record permits a remote ACK.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import time
import os
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request

from .adapters import (Adapter, AdapterReceipt, STATUS_BAD_REQUEST,
                       STATUS_QUEUED, STATUS_PROVIDER_UNAVAILABLE)
from .security import validate_any_review
from .store import BridgeStore, canonical_json, sha256_hex

_ID = re.compile(r"[A-Za-z0-9_-]{1,100}")
_SHA = re.compile(r"[a-f0-9]{64}")
_SCHEMA = "agent-bridge.engineering/v1"
_LIMIT = 2_000_000
_PAGE_LIMIT = 20
_MAX_SEQUENCE = 2**63 - 1


def _matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _wire_json(value):
    # Matches Comm's canonical wire format, not BridgeStore's historical format.
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False)


def _unique_pairs(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("duplicate JSON key")
        out[key] = value
    return out


def _finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("nonfinite JSON number")
    return number


def _reject_constant(value):
    raise ValueError("nonfinite JSON number")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class CommClient:
    def __init__(self, base_url: str, *, identity: str, token_env: str,
                 key_refs: dict[str, str], ca_file: str | None = None,
                 timeout_s: int = 10, signature_version: int = 1, paged_inbox: bool = False):
        parsed = urllib.parse.urlsplit(base_url)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username
                or parsed.password or parsed.path not in ("", "/")
                or parsed.query or parsed.fragment):
            raise ValueError("HTTPS service origin required")
        if (not _matches(_ID, identity) or not token_env or not key_refs
                or not all(_matches(_ID, k) and isinstance(v, str) and v
                           for k, v in key_refs.items())
                or type(timeout_s) is not int or not 1 <= timeout_s <= 30
                or type(signature_version) is not int or signature_version not in (1, 2)
                or type(paged_inbox) is not bool or (paged_inbox and signature_version != 2)):
            raise ValueError("invalid Comm client configuration")
        self.base = base_url.rstrip("/")
        self.identity, self.token_env = identity, token_env
        self._key_refs = dict(key_refs)
        self._timeout = timeout_s
        self.signature_version = signature_version
        self.paged_inbox = paged_inbox
        self._opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), _NoRedirect(),
            urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=ca_file)))

    def _request(self, path, body=None):
        token = os.environ.get(self.token_env, "")
        if not token:
            return None
        try:
            raw = None if body is None else _wire_json(body).encode("utf-8")
            if raw is not None and len(raw) > _LIMIT:
                return None
            req = urllib.request.Request(
                self.base + path, data=raw, method="GET" if raw is None else "POST",
                headers={"Authorization": "Bearer " + token,
                         "Accept": "application/json", "Content-Type": "application/json"})
            with self._opener.open(req, timeout=self._timeout) as response:
                data = response.read(_LIMIT + 1)
                if len(data) > _LIMIT or response.status not in (200, 201):
                    return None
            result = json.loads(data, object_pairs_hook=_unique_pairs,
                                parse_float=_finite_float, parse_constant=_reject_constant)
            return result if isinstance(result, dict) and result.get("ok") is True else None
        except (OSError, ValueError, TypeError, RecursionError):
            return None

    def send(self, *, recipient, act, payload, expires_at=None):
        if not isinstance(payload, dict):
            return False
        mid = payload.get("message_id")
        programme = payload.get("programme_id")
        if not all(_matches(_ID, v) for v in (mid, programme, recipient)):
            return False
        reply_to = payload.get("reply_to")
        body = {"sender": self.identity, "recipient": recipient, "act": act,
                "message_id": mid, "dedupe_key": mid, "correlation_id": programme,
                "reply_to": reply_to, "payload": payload}
        if self.signature_version == 2:
            body["signature_version"] = 2
            if expires_at is not None:
                try:
                    if type(expires_at) not in (int, float) or not math.isfinite(expires_at):
                        return False
                    expires_at = float(expires_at)
                except (ValueError, OverflowError):
                    return False
                body["expires_at"] = expires_at
        elif expires_at is not None:
            return False
        result = self._request("/api/messages", body)
        if not result or result.get("message_id") != mid:
            return False
        # HTTP success is an envelope, not proof the message remains
        # deliverable. Exact duplicate receipts may describe dead/expired
        # rows or a retained terminal identity after body retention.
        duplicate, status = result.get("duplicate"), result.get("status")
        retained = result.get("retained_identity", False)
        if (type(duplicate) is not bool or type(retained) is not bool
                or status not in ("queued", "delivering", "delivered", "acked")
                or (not duplicate and status != "queued")
                or (retained and not (duplicate and status == "acked"))):
            return False
        version = result.get("signature_version", 1)
        if type(version) is not int or version != self.signature_version:
            return False
        returned_expiry = result.get("expires_at")
        if self.signature_version == 1:
            return returned_expiry is None
        if expires_at is None:
            return returned_expiry is None
        if (type(returned_expiry) not in (int, float) or returned_expiry != expires_at
                or not math.isfinite(returned_expiry)):
            return False
        # Recognize a previously acknowledged exact retry without pretending
        # an unacknowledged expired report is still queued for delivery.
        return bool(status == "acked" or expires_at > time.time())

    def inbox(self):
        return self._request("/api/inbox?" + urllib.parse.urlencode({"recipient": self.identity}))

    def inbox_page(self, *, after_sequence=0, through_sequence=None, limit=_PAGE_LIMIT):
        """Fetch and validate a bounded page. No fallback to the legacy route."""
        if (not self.paged_inbox or type(limit) is not int or not 1 <= limit <= _PAGE_LIMIT
                or type(after_sequence) is not int or not 0 <= after_sequence <= _MAX_SEQUENCE
                or (through_sequence is None and after_sequence != 0)
                or (through_sequence is not None and
                    (type(through_sequence) is not int
                     or not after_sequence <= through_sequence <= _MAX_SEQUENCE))):
            return None
        query = {"recipient": self.identity, "limit": limit, "after_sequence": after_sequence}
        if through_sequence is not None:
            query["through_sequence"] = through_sequence
        page = self._request("/api/inbox-page?" + urllib.parse.urlencode(query))
        if (not isinstance(page, dict)
                or set(page) != {"ok", "page_version", "messages", "after_sequence",
                                 "through_sequence", "next_sequence", "has_more"}
                or page["ok"] is not True or type(page["page_version"]) is not int
                or page["page_version"] != 1 or type(page["after_sequence"]) is not int
                or page["after_sequence"] != after_sequence
                or type(page["through_sequence"]) is not int
                or not after_sequence <= page["through_sequence"] <= _MAX_SEQUENCE
                or (through_sequence is not None and page["through_sequence"] != through_sequence)
                or type(page["next_sequence"]) is not int
                or type(page["has_more"]) is not bool
                or not isinstance(page["messages"], list) or len(page["messages"]) > limit):
            return None
        last = after_sequence
        for row in page["messages"]:
            if (not isinstance(row, dict) or type(row.get("sequence")) is not int
                    or not last < row["sequence"] <= page["through_sequence"]):
                return None
            if "unreadable" in row and (row["unreadable"] is not True or set(row) != {"sequence","unreadable"}):
                return None
            last = row["sequence"]
        if (page["next_sequence"] != last
                or (page["has_more"] and (not page["messages"] or last >= page["through_sequence"]))):
            return None
        return page

    def verify(self, row, *, sender, act):
        """Verify local digest/HMAC, signed identity binding, and server revocation."""
        try:
            payload = row["payload"]
            mid = row["message_id"]
            if (not isinstance(payload, dict) or payload.get("schema") != _SCHEMA
                    or not _matches(_ID, mid) or payload.get("message_id") != mid
                    or row.get("dedupe_key") != mid or row.get("sender") != sender
                    or row.get("recipient") != self.identity or row.get("act") != act
                    or row.get("correlation_id") != payload.get("programme_id")
                    or row.get("reply_to") != payload.get("reply_to")):
                return False
            digest = sha256_hex(_wire_json(payload))
            if row.get("payload_digest") != digest or not _matches(_SHA, row.get("signature")):
                return False
            ref = self._key_refs.get(row.get("key_id"))
            key = os.environ.get(ref, "") if ref else ""
            if not key:
                return False
            signed = {k: row.get(k) for k in ("sender", "recipient", "act", "payload_digest",
                                              "correlation_id", "reply_to", "dedupe_key")}
            version = row.get("signature_version", 1)
            expiry = row.get("expires_at")
            if type(version) is not int or version != self.signature_version:
                return False
            if version == 1 and expiry is not None:
                return False
            if version == 2:
                if expiry is not None:
                    if type(expiry) not in (int, float) or not math.isfinite(expiry) or expiry <= time.time():
                        return False
                    expiry = float(expiry)
                signed.update(signature_version=2, message_id=mid, expires_at=expiry,
                              key_id=row.get("key_id"))
            expected = hmac.new(key.encode(), _wire_json(signed).encode(), hashlib.sha256).hexdigest()
            if not hmac.compare_digest(expected, row["signature"]):
                return False
            # Consult the authenticated service for its current revocation state.
            fresh = self._request("/api/message/" + mid)
            return bool(fresh and fresh.get("signature_valid") is True
                        and isinstance(fresh.get("message"), dict)
                        and all(fresh["message"].get(k) == row.get(k) for k in
                                (*signed, "message_id", "signature", "key_id", "payload", "expires_at", "signature_version"))
                        and fresh["message"].get("status") in ("queued", "delivering", "delivered", "acked"))
        except (KeyError, TypeError, ValueError, OverflowError, RecursionError):
            return False

    def ack(self, mid, *, expected_signature=None):
        if not _matches(_ID, mid):
            return False
        body = {"recipient": self.identity}
        if self.signature_version == 2:
            if not _matches(_SHA, expected_signature):
                return False
            body["expected_signature"] = expected_signature
        result = self._request("/api/message/" + mid + "/ack", body)
        return bool(result and result.get("message_id") == mid)


class CommReviewTransport(Adapter):
    """Register explicitly with an existing EngineeringBridge; no new store.

    The designated remote reviewer may send a review, not grant permissions.
    poll() persists rows first, and lets the existing engine process its
    received rows through its ordinary validation/task/owner-gate mechanisms.
    """
    name = "agent-bridge-comm"
    kind = "secure_comm_transport"

    def __init__(self, store: BridgeStore, programme_id: str, client: CommClient, *, reviewer: str):
        if (store.path == ":memory:" or not _matches(_ID, programme_id)
                or not _matches(_ID, reviewer) or reviewer == client.identity):
            raise ValueError("durable store and distinct configured identities required")
        self.store, self.programme_id, self.client, self.reviewer = store, programme_id, client, reviewer

    def capabilities(self):
        return {"kind": self.kind, "name": self.name, "requires_credential": True,
                "cost_class": "FREE", "max_call_cost_gbp": 0.0,
                "live_tested": False, "fully_automated": False}

    def _configured(self, c):
        row = c.execute("SELECT value_json FROM settings WHERE programme_id=? AND key='config'",
                        (self.programme_id,)).fetchone()
        config = json.loads(row[0]) if row else {}
        settings = {r["key"]: json.loads(r["value_json"]) for r in c.execute(
            "SELECT key,value_json FROM settings WHERE programme_id=? "
            "AND key IN ('emergency_stop','paused','owner_manual_approval')", (self.programme_id,))}
        return (config.get("designated_reviewer") == self.name
                and config.get("executor") == self.client.identity
                and not settings.get("emergency_stop") and not settings.get("paused")
                and settings.get("owner_manual_approval") is not False)

    def send(self, message):
        """Only send an exact existing report for the configured programme."""
        mid = message.get("message_id")
        with self.store.tx() as c:
            row = c.execute("SELECT * FROM messages WHERE message_id=?", (mid,)).fetchone()
            allowed = (self._configured(c) and row and row["programme_id"] == self.programme_id
                       and row["kind"] == "engineering_report" and row["direction"] == "outbound"
                       and row["sender_id"] == self.client.identity
                       and message.get("programme_id") == self.programme_id
                       and message.get("cycle_id") == row["cycle_id"]
                       and message.get("body") == json.loads(row["body_json"])
                       and sha256_hex(row["body_json"]) == row["body_sha256"])
            if not allowed:
                return AdapterReceipt(False, STATUS_BAD_REQUEST, self.name)
            payload = {"schema": _SCHEMA, "message_id": mid, "programme_id": self.programme_id,
                       "cycle_id": row["cycle_id"], "report_sha256": row["body_sha256"],
                       "body": message["body"]}
        if self.client.send(recipient=self.reviewer, act="REPORT", payload=payload):
            return AdapterReceipt(True, STATUS_QUEUED, self.name, provider=self.name,
                                  provider_message_id=mid, detail="transport queued, not accepted")
        return AdapterReceipt(False, STATUS_PROVIDER_UNAVAILABLE, self.name, retryable=True)

    def _persist(self, payload):
        mid, cycle, parent, digest = (payload.get(k) for k in
                                    ("message_id", "cycle_id", "reply_to", "report_sha256"))
        body = payload.get("body")
        if (payload.get("programme_id") != self.programme_id
                or not all(_matches(_ID, x) for x in (mid, cycle, parent))
                or not _matches(_SHA, digest) or not isinstance(body, dict)
                or body.get("report_sha256") != digest):
            return False
        text = canonical_json(body)
        if not validate_any_review(text, source=self.name).ok:
            return False
        body_sha = sha256_hex(text)
        local_mid = "msg-" + sha256_hex("|".join((self.programme_id, "inbound", self.name, mid)))[:20]
        with self.store.tx() as c:
            if not self._configured(c):
                return False
            dedupe = c.execute(
                "SELECT d.body_sha256 AS dedupe_sha, m.* FROM inbound_dedupe d "
                "JOIN messages m ON m.message_id=d.message_row_id "
                "WHERE d.transport=? AND d.external_id=?", (self.name, mid)).fetchone()
            if dedupe is not None:
                # Exact previously durable message may be ACKed even after cycle advancement.
                return (dedupe["message_id"] == local_mid and dedupe["programme_id"] == self.programme_id
                        and dedupe["cycle_id"] == cycle and dedupe["parent_message_id"] == parent
                        and dedupe["sender_id"] == self.reviewer and dedupe["recipient_id"] == self.client.identity
                        and dedupe["body_json"] == text and dedupe["body_sha256"] == dedupe["dedupe_sha"] == body_sha
                        and dedupe["direction"] == "inbound" and dedupe["transport"] == self.name)
            report = c.execute("SELECT m.*, c.status AS cycle_status, c.report_message_id "
                               "FROM messages m JOIN cycles c ON c.cycle_id=m.cycle_id "
                               "AND c.programme_id=m.programme_id WHERE m.message_id=?", (parent,)).fetchone()
            if (not report or report["programme_id"] != self.programme_id
                    or report["cycle_id"] != cycle or report["cycle_status"] != "awaiting_review"
                    or report["report_message_id"] != parent or report["body_sha256"] != digest
                    or sha256_hex(report["body_json"]) != digest or report["direction"] != "outbound"
                    or report["kind"] != "engineering_report" or report["transport"] != self.name):
                return False
            # Do not admit competing reviews for the same report.
            if c.execute("SELECT 1 FROM messages WHERE parent_message_id=? AND direction='inbound' "
                         "AND status IN ('received','accepted')", (parent,)).fetchone():
                return False
            now = self.store.now()
            c.execute(
                "INSERT INTO messages(message_id,programme_id,project_id,repo_id,cycle_id,"
                "parent_message_id,direction,kind,sender_id,recipient_id,transport,status,"
                "idempotency_key,body_sha256,body_json,reviewer_identity,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (local_mid, self.programme_id, report["project_id"], report["repo_id"], cycle, parent,
                 "inbound", "review_reply", self.reviewer, self.client.identity, self.name, "received",
                 "inbound:" + self.name + ":" + mid, body_sha, text, self.reviewer, now, now))
            c.execute("INSERT INTO inbound_dedupe(transport,external_id,body_sha256,first_seen,message_row_id)"
                      " VALUES(?,?,?,?,?)", (self.name, mid, body_sha, now, local_mid))
        return True

    def _cursor_key(self):
        return "comm_page_cursor:" + sha256_hex(canonical_json(
            [self.client.base, self.client.identity, self.programme_id, self.reviewer]))[:32]

    def _cursor_snapshot(self, c):
        row = c.execute("SELECT value_json FROM settings WHERE programme_id=? AND key=?",
                        (self.programme_id, self._cursor_key())).fetchone()
        raw = row[0] if row else None
        if raw is None:
            return raw, {"after_sequence": 0, "through_sequence": None, "generation": 0}
        try:
            value = json.loads(raw, object_pairs_hook=_unique_pairs, parse_constant=_reject_constant)
            if (not isinstance(value, dict)
                    or set(value) != {"after_sequence", "through_sequence", "generation"}
                    or type(value["after_sequence"]) is not int
                    or not 0 <= value["after_sequence"] <= _MAX_SEQUENCE
                    or type(value["generation"]) is not int or not 0 <= value["generation"] < _MAX_SEQUENCE
                    or (value["through_sequence"] is None and value["after_sequence"] != 0)
                    or (value["through_sequence"] is not None and
                        (type(value["through_sequence"]) is not int
                         or not value["after_sequence"] < value["through_sequence"] <= _MAX_SEQUENCE))):
                raise ValueError("invalid cursor")
            return raw, value
        except (ValueError, TypeError, RecursionError):
            return raw, None

    def _advance_cursor(self, prior_raw, prior, page):
        # CAS prevents a slower concurrent poll from moving a cursor back.
        # A new generation prevents an ABA at the end-of-sweep reset.
        with self.store.tx() as c:
            if not self._configured(c):
                return False
            current_raw, current = self._cursor_snapshot(c)
            if current is None:
                return False
            if current_raw != prior_raw:
                return True  # another poll already moved this cursor
            state = {"after_sequence": page["next_sequence"] if page["has_more"] else 0,
                     "through_sequence": page["through_sequence"] if page["has_more"] else None,
                     "generation": prior["generation"] + 1}
            c.execute("INSERT INTO settings(programme_id,key,value_json,updated_at) VALUES(?,?,?,?) "
                      "ON CONFLICT(programme_id,key) DO UPDATE SET value_json=excluded.value_json,"
                      "updated_at=excluded.updated_at",
                      (self.programme_id,self._cursor_key(),canonical_json(state),self.store.now()))
            return True

    def poll_once(self):
        paging = self.client.paged_inbox
        with self.store.tx() as c:
            if not self._configured(c):
                return {"status": "STOPPED", "acked": 0, "held": 0}
            prior_raw, prior = self._cursor_snapshot(c) if paging else (None, None)
        if paging:
            if prior is None:
                return {"status": "UNAVAILABLE", "acked": 0, "held": 0}
            result = self.client.inbox_page(after_sequence=prior["after_sequence"],
                                            through_sequence=prior["through_sequence"])
        else:
            result = self.client.inbox()
        messages = result.get("messages") if result else None
        if not isinstance(messages, list):
            return {"status": "UNAVAILABLE", "acked": 0, "held": 0}
        acked, held = 0, 0
        for row in messages[:20]:
            try:
                valid = (self.client.verify(row, sender=self.reviewer, act="RESPOND")
                         and self._persist(row["payload"]))
                with self.store.tx() as c:
                    allowed = self._configured(c)
                acked_exact = (valid and allowed and
                    (self.client.ack(row["message_id"], expected_signature=row.get("signature"))
                     if self.client.signature_version == 2 else self.client.ack(row["message_id"])))
                if acked_exact:
                    acked += 1
                else:
                    held += 1
            except Exception:
                held += 1  # a persistence failure never acknowledges the message
        if paging:
            try:
                advanced = self._advance_cursor(prior_raw, prior, result)
            except Exception:
                advanced = False  # safe replay; never advance on failed local commit
            more = result["has_more"]
            return {"status": "HELD" if held or not advanced else ("MORE" if more else "OK"),
                    "acked": acked, "held": held, "more_pending": more}
        held += max(0, len(messages) - 20)
        return {"status": "HELD" if held else "OK", "acked": acked, "held": held}

    def poll(self):
        self.poll_once()
        return []  # authoritative rows already committed; no second ingestion path
