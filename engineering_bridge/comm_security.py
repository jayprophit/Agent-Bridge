"""Authenticated, replay-safe communication core (ABC-REMEDIATE).

Uses established primitives only: HMAC-SHA256 from the Python standard library
over canonical JSON (no custom cipher construction).  Provides the enforcement
layer that ``comm_envelope`` explicitly left out: authenticated sender identity,
signature verification with trusted key lifecycle (rotation/revocation),
recipient/capability authorisation, classification enforcement, persistent
replay protection and transactional inbox/outbox acknowledgement.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import sqlite3
import time

ALGORITHMS = {"hmac-sha256": hashlib.sha256}
CLASSIFICATION_ORDER = {"public": 0, "internal": 1, "restricted": 2, "secret": 3}
MIN_KEY_BYTES = 32


class SecurityError(ValueError):
    pass


def canonical_bytes(envelope: dict) -> bytes:
    body = {k: v for k, v in envelope.items() if k != "auth"}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def _mac(secret: bytes, data: bytes) -> str:
    return hmac.new(secret, data, hashlib.sha256).hexdigest()


class KeyRegistry:
    """Trusted sender keys.  Every key belongs to exactly one identity; unknown
    kids, revoked keys, inactive windows and algorithm confusion fail closed."""

    def __init__(self):
        self._keys: dict[str, dict] = {}

    def add(self, kid: str, identity: str, secret: bytes, *, not_before: float = 0.0,
            not_after: float | None = None) -> None:
        if not isinstance(kid, str) or not kid or kid in self._keys:
            raise SecurityError("invalid or duplicate key id")
        if not isinstance(identity, str) or not identity:
            raise SecurityError("key identity required")
        if not isinstance(secret, (bytes, bytearray)) or len(secret) < MIN_KEY_BYTES:
            raise SecurityError("key material too weak")
        self._keys[kid] = {"identity": identity, "secret": bytes(secret), "status": "active",
                           "not_before": float(not_before), "not_after": not_after}

    def rotate(self, old_kid: str, new_kid: str, secret: bytes, *, now: float) -> None:
        old = self._require(old_kid)
        old["status"] = "rotated"
        old["not_after"] = float(now)
        self.add(new_kid, old["identity"], secret, not_before=now)

    def revoke(self, kid: str) -> None:
        self._require(kid)["status"] = "revoked"

    def _require(self, kid: str) -> dict:
        entry = self._keys.get(kid)
        if entry is None:
            raise SecurityError("unknown key id")
        return entry

    def resolve(self, kid: str, now: float) -> dict:
        entry = self._require(kid)
        if entry["status"] == "revoked":
            raise SecurityError("key revoked")
        if now < entry["not_before"]:
            raise SecurityError("key not yet valid")
        if entry["not_after"] is not None and now > entry["not_after"]:
            raise SecurityError("key expired")
        return entry


def sign_envelope(envelope: dict, *, kid: str, registry: KeyRegistry, now: float) -> dict:
    entry = registry.resolve(kid, now)
    signed = {k: v for k, v in envelope.items() if k != "auth"}
    signed["auth"] = {"alg": "hmac-sha256", "kid": kid, "sender": entry["identity"],
                      "mac": _mac(entry["secret"], canonical_bytes(signed))}
    return signed


def verify_envelope(envelope: dict, registry: KeyRegistry, *, now: float,
                    authorisation: "AuthorisationPolicy | None" = None,
                    transport: str = "internal", clock_skew: float = 30.0) -> str:
    """Verify authentication, identity binding, expiry, authorisation and
    classification.  Returns the authenticated sender identity.  Raises SecurityError."""
    if not isinstance(envelope, dict):
        raise SecurityError("envelope must be object")
    auth = envelope.get("auth")
    if not isinstance(auth, dict):
        raise SecurityError("unauthenticated envelope")
    if auth.get("alg") not in ALGORITHMS:
        raise SecurityError("unsupported authentication algorithm")
    kid = auth.get("kid")
    if not isinstance(kid, str) or not kid:
        raise SecurityError("missing key id")
    entry = registry.resolve(kid, now)
    mac = auth.get("mac")
    if not isinstance(mac, str) or len(mac) != 64:
        raise SecurityError("malformed signature")
    expected = _mac(entry["secret"], canonical_bytes(envelope))
    if not hmac.compare_digest(mac, expected):
        raise SecurityError("signature verification failed")
    for field in ("message_id", "sender", "recipient", "security_classification"):
        if not isinstance(envelope.get(field), str) or not envelope[field]:
            raise SecurityError("missing envelope field: " + field)
    if envelope["sender"] != entry["identity"]:
        raise SecurityError("authenticated identity does not match sender claim")
    classification = envelope["security_classification"]
    if classification not in CLASSIFICATION_ORDER:
        raise SecurityError("unknown security classification")
    expires_at = envelope.get("expires_at")
    if not isinstance(expires_at, (int, float)) or isinstance(expires_at, bool):
        raise SecurityError("expires_at required")
    if now > float(expires_at) + clock_skew:
        raise SecurityError("message expired")
    if authorisation is not None:
        authorisation.enforce(envelope, transport=transport, now=now)
    return entry["identity"]


class AuthorisationPolicy:
    """Authority derived from trusted policy, never from message claims."""

    def __init__(self, grants: dict[str, dict[str, set[str]]] | None = None,
                 transport_ceilings: dict[str, str] | None = None):
        # grants[sender][act] = allowed recipients
        self._grants = {s: {a: set(r) for a, r in acts.items()} for s, acts in (grants or {}).items()}
        self._ceilings = dict(transport_ceilings or {"internal": "secret", "public": "public"})

    def enforce(self, envelope: dict, *, transport: str, now: float) -> None:
        ceiling = self._ceilings.get(transport)
        if ceiling is None:
            raise SecurityError("unknown transport: " + transport)
        if CLASSIFICATION_ORDER[envelope["security_classification"]] > CLASSIFICATION_ORDER[ceiling]:
            raise SecurityError("classification " + envelope["security_classification"] + " not permitted on transport " + transport)
        allowed = self._grants.get(envelope["sender"], {}).get(envelope.get("act"), set())
        if envelope["recipient"] not in allowed:
            raise SecurityError("recipient not authorised for this sender/action")


class DurableMessageStore:
    """SQLite transactional inbox with durable message identity, conflict
    rejection, replay protection, attempt accounting and atomic acknowledgement."""

    def __init__(self, path: str):
        self.path = path
        self._db = sqlite3.connect(path, isolation_level=None, timeout=30.0)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(
            "PRAGMA journal_mode=WAL;"
            "CREATE TABLE IF NOT EXISTS inbox ("
            " message_id TEXT PRIMARY KEY, digest TEXT NOT NULL, sender TEXT NOT NULL, recipient TEXT NOT NULL,"
            " classification TEXT NOT NULL, envelope TEXT NOT NULL, status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,"
            " result TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL, updated_at REAL NOT NULL);"
            "CREATE TABLE IF NOT EXISTS outbox ("
            " message_id TEXT PRIMARY KEY, envelope TEXT NOT NULL, status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,"
            " created_at REAL NOT NULL, updated_at REAL NOT NULL);")

    def close(self) -> None:
        self._db.close()

    def _digest(self, envelope: dict) -> str:
        return hashlib.sha256(canonical_bytes(envelope)).hexdigest()

    def accept(self, envelope: dict, *, now: float) -> str:
        """Transactional inbox insert.  Returns 'accepted' or 'duplicate'.
        A duplicate message_id with different content is a conflict and is rejected."""
        mid = envelope.get("message_id")
        if not isinstance(mid, str) or not mid or len(mid) > 300:
            raise SecurityError("invalid message_id")
        digest = self._digest(envelope)
        payload = json.dumps(envelope, sort_keys=True, separators=(",", ":"))
        self._db.execute("BEGIN IMMEDIATE")
        try:
            row = self._db.execute("SELECT digest, status FROM inbox WHERE message_id=?", (mid,)).fetchone()
            if row is not None:
                if not hmac.compare_digest(row["digest"], digest):
                    raise SecurityError("conflicting duplicate message_id")
                self._db.execute("COMMIT")
                return "duplicate"
            self._db.execute(
                "INSERT INTO inbox (message_id,digest,sender,recipient,classification,envelope,status,attempts,result,created_at,updated_at)"
                " VALUES (?,?,?,?,?,?,'pending',0,'',?,?)",
                (mid, digest, envelope["sender"], envelope["recipient"], envelope["security_classification"], payload, now, now))
            self._db.execute("COMMIT")
            return "accepted"
        except Exception:
            self._db.execute("ROLLBACK")
            raise

    def claim(self, message_id: str, *, now: float, max_attempts: int = 3) -> dict | None:
        """Atomically move a pending message to processing.  Returns the stored
        envelope, or None when already processed/acked/dead/pending-elsewhere."""
        self._db.execute("BEGIN IMMEDIATE")
        try:
            row = self._db.execute("SELECT * FROM inbox WHERE message_id=?", (message_id,)).fetchone()
            if row is None or row["status"] != "pending":
                self._db.execute("COMMIT")
                return None
            if row["attempts"] >= max_attempts:
                self._db.execute("UPDATE inbox SET status='dead', updated_at=? WHERE message_id=?", (now, message_id))
                self._db.execute("COMMIT")
                return None
            self._db.execute("UPDATE inbox SET status='processing', attempts=attempts+1, updated_at=? WHERE message_id=?", (now, message_id))
            self._db.execute("COMMIT")
            return json.loads(row["envelope"])
        except Exception:
            self._db.execute("ROLLBACK")
            raise

    def acknowledge(self, message_id: str, *, now: float, result: str) -> str:
        """Durable acknowledgement in one transaction.  Returns 'acked' or 'conflict'."""
        self._db.execute("BEGIN IMMEDIATE")
        try:
            cur = self._db.execute("UPDATE inbox SET status='acked', result=?, updated_at=? WHERE message_id=? AND status='processing'",
                                   (result, now, message_id))
            if cur.rowcount != 1:
                self._db.execute("ROLLBACK")
                return "conflict"
            self._db.execute("COMMIT")
            return "acked"
        except Exception:
            self._db.execute("ROLLBACK")
            raise

    def process(self, envelope: dict, verify, handler, *, now: float) -> str:
        """verify(envelope) -> authenticated sender (raises on failure);
        handler(envelope) runs only after a durable claim and its outcome is
        recorded atomically with the acknowledgement."""
        # An unauthenticated envelope must never mutate stored state: a forged
        # message reusing a legitimate message_id cannot reject, overwrite or
        # reserve that identity.  A stored message whose own exact bytes now
        # fail verification (e.g. its key was revoked or it expired) is durably
        # rejected only if the complete stored signed envelope matches, not
        # just its body digest (which deliberately excludes authentication).
        # An independent ingress attempt must not interrupt a claimed handler.
        try:
            verify(envelope)
        except SecurityError as exc:
            if isinstance(envelope, dict) and isinstance(envelope.get("message_id"), str):
                try:
                    digest = self._digest(envelope)
                    serialized = json.dumps(envelope, sort_keys=True, separators=(",", ":"))
                except (TypeError, ValueError, OverflowError):
                    digest = ""
                if digest:
                    self._db.execute(
                        "UPDATE inbox SET status='rejected', result=?, updated_at=? "
                        "WHERE message_id=? AND digest=? AND envelope=? AND status='pending'",
                        ("verification_failed:" + str(exc)[:160], now, envelope["message_id"],
                         digest, serialized))
            raise
        state = self.accept(envelope, now=now)
        if state == "duplicate":
            row = self._db.execute("SELECT status FROM inbox WHERE message_id=?", (envelope["message_id"],)).fetchone()
            if row["status"] != "pending":
                return "duplicate:" + row["status"]
            # a pending duplicate (e.g. recovered after a crash) may be claimed and retried
        claimed = self.claim(envelope["message_id"], now=now)
        if claimed is None:
            row = self._db.execute("SELECT status FROM inbox WHERE message_id=?", (envelope["message_id"],)).fetchone()
            return "not_claimed:" + row["status"]
        # Revalidate at execution time: key revocation, expiry or authorisation
        # changes between acceptance and a (possibly recovered) retry must block
        # execution.  A rejected message is durably closed and never runs.
        try:
            verify(claimed, now=now)
        except SecurityError as exc:
            # Lifecycle mutation is bound to the exact stored digest and to the
            # processing state only: a rejection can never overwrite an acked
            # or dead message, nor a row with different content.
            self._db.execute("UPDATE inbox SET status='rejected', result=?, updated_at=? WHERE message_id=? AND status='processing' AND digest=?",
                             ("revalidation_failed:" + str(exc)[:160], now, envelope["message_id"], self._digest(claimed)))
            raise
        try:
            outcome = handler(claimed)
        except Exception as exc:  # leave pending for retry/recovery, bounded by attempts
            self._db.execute("UPDATE inbox SET status='pending', result=?, updated_at=? WHERE message_id=? AND status='processing'",
                             ("failed:" + type(exc).__name__, now, envelope["message_id"]))
            raise
        ack = self.acknowledge(envelope["message_id"], now=now, result="ok:" + str(outcome)[:200])
        return "processed:" + ack

    def recover(self, *, now: float) -> int:
        """Restart recovery: processing rows return to pending for bounded retry;
        rows that exhausted attempts go to dead."""
        self._db.execute("BEGIN IMMEDIATE")
        try:
            exhausted = self._db.execute("UPDATE inbox SET status='dead', updated_at=? WHERE status='processing' AND attempts>=3", (now,)).rowcount
            recovered = self._db.execute("UPDATE inbox SET status='pending', updated_at=? WHERE status='processing' AND attempts<3", (now,)).rowcount
            self._db.execute("COMMIT")
            return recovered + exhausted
        except Exception:
            self._db.execute("ROLLBACK")
            raise

    def status(self, message_id: str) -> dict | None:
        row = self._db.execute("SELECT message_id,status,attempts,result FROM inbox WHERE message_id=?", (message_id,)).fetchone()
        return dict(row) if row else None
