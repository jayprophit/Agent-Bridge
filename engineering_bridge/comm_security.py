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
import math
import re
import threading
from dataclasses import dataclass
import os
import sqlite3
import time

ALGORITHMS = {"hmac-sha256": hashlib.sha256}
CLASSIFICATION_ORDER = {"public": 0, "internal": 1, "restricted": 2, "secret": 3}
MIN_KEY_BYTES = 32
MAX_CLOCK_SKEW = 300.0
_MAX_AUTH_BODY_BYTES = 2 * 1024 * 1024
_HEX = re.compile(r"[0-9a-f]{64}", re.ASCII)


class SecurityError(ValueError):
    pass


def finite_time(value, label: str = "clock") -> float:
    if type(value) not in (int, float):
        raise SecurityError("invalid " + label)
    try:
        if not math.isfinite(value):
            raise SecurityError("invalid " + label)
        return float(value)
    except (OverflowError, TypeError):
        raise SecurityError("invalid " + label) from None


def validate_clock_skew(value) -> float:
    skew = finite_time(value, "clock skew")
    if not 0 <= skew <= MAX_CLOCK_SKEW:
        raise SecurityError("invalid clock skew")
    return skew


def canonical_bytes(envelope: dict) -> bytes:
    if type(envelope) is not dict or any(type(k) is not str for k in envelope):
        raise SecurityError("invalid authenticated envelope object")
    body = {k: v for k, v in envelope.items() if k != "auth"}
    try:
        encoded = json.dumps(body, sort_keys=True, separators=(",", ":"),
                             ensure_ascii=True, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, OverflowError, UnicodeError, RecursionError):
        raise SecurityError("non-canonical authenticated envelope") from None
    if len(encoded) > _MAX_AUTH_BODY_BYTES:
        raise SecurityError("authenticated envelope exceeds size bound")
    return encoded


def _mac(secret: bytes, data: bytes) -> str:
    return hmac.new(secret, data, hashlib.sha256).hexdigest()


class KeyRegistry:
    """Trusted sender keys.  Every key belongs to exactly one identity; unknown
    kids, revoked keys, inactive windows and algorithm confusion fail closed."""

    def __init__(self):
        self._keys: dict[str, dict] = {}
        self._lock = threading.RLock()

    def add(self, kid: str, identity: str, secret: bytes, *, not_before: float = 0.0,
            not_after: float | None = None) -> None:
        with self._lock:
            if type(kid) is not str or not kid or kid in self._keys:
                raise SecurityError("invalid or duplicate key id")
            if type(identity) is not str or not identity:
                raise SecurityError("key identity required")
            if not isinstance(secret, (bytes, bytearray)) or len(secret) < MIN_KEY_BYTES:
                raise SecurityError("key material too weak")
            material = bytes(secret)
            # The v1 MAC authenticates the body; reusing material on another
            # kid would let the old key's MAC be relabelled after revocation.
            if any(hmac.compare_digest(material, entry["secret"]) for entry in self._keys.values()):
                raise SecurityError("key material cannot be reused")
            start = finite_time(not_before, "key not_before")
            end = None if not_after is None else finite_time(not_after, "key not_after")
            if end is not None and end < start:
                raise SecurityError("invalid key validity window")
            self._keys[kid] = {"identity": identity, "secret": material, "status": "active",
                               "not_before": start, "not_after": end}

    def rotate(self, old_kid: str, new_kid: str, secret: bytes, *, now: float) -> None:
        with self._lock:
            instant = finite_time(now)
            old = self._require(old_kid)
            if old["status"] != "active":
                raise SecurityError("only an active key can be rotated")
            self.resolve(old_kid, instant)
            # Validate/register the replacement before retiring the old one.
            # The shared lock prevents another thread observing a half-rotation.
            self.add(new_kid, old["identity"], secret, not_before=instant)
            old["status"] = "rotated"
            old["not_after"] = instant

    def revoke(self, kid: str) -> None:
        with self._lock:
            self._require(kid)["status"] = "revoked"

    def _require(self, kid: str) -> dict:
        if type(kid) is not str or not kid:
            raise SecurityError("invalid key id")
        entry = self._keys.get(kid)
        if entry is None:
            raise SecurityError("unknown key id")
        return entry

    def resolve(self, kid: str, now: float) -> dict:
        with self._lock:
            instant = finite_time(now)
            entry = self._require(kid)
            if entry["status"] == "revoked":
                raise SecurityError("key revoked")
            if instant < entry["not_before"]:
                raise SecurityError("key not yet valid")
            if entry["not_after"] is not None and (instant > entry["not_after"]
                    or (entry["status"] == "rotated" and instant >= entry["not_after"])):
                raise SecurityError("key expired")
            return dict(entry)


def sign_envelope(envelope: dict, *, kid: str, registry: KeyRegistry, now: float) -> dict:
    entry = registry.resolve(kid, now)
    canonical_bytes(envelope)  # validate before projecting the signed body
    signed = {k: v for k, v in envelope.items() if k != "auth"}
    signed["auth"] = {"alg": "hmac-sha256", "kid": kid, "sender": entry["identity"],
                      "mac": _mac(entry["secret"], canonical_bytes(signed))}
    return signed


def verify_envelope(envelope: dict, registry: KeyRegistry, *, now: float,
                    authorisation: "AuthorisationPolicy | None" = None,
                    transport: str = "internal", clock_skew: float = 30.0) -> str:
    """Verify authentication, identity binding, expiry, authorisation and
    classification.  Returns the authenticated sender identity.  Raises SecurityError."""
    instant = finite_time(now)
    skew = validate_clock_skew(clock_skew)
    if type(envelope) is not dict:
        raise SecurityError("envelope must be object")
    auth = envelope.get("auth")
    if type(auth) is not dict or set(auth) != {"alg", "kid", "sender", "mac"}:
        raise SecurityError("malformed authentication block")
    if type(auth.get("alg")) is not str or auth["alg"] not in ALGORITHMS:
        raise SecurityError("unsupported authentication algorithm")
    kid = auth.get("kid")
    if not isinstance(kid, str) or not kid:
        raise SecurityError("missing key id")
    entry = registry.resolve(kid, instant)
    mac = auth.get("mac")
    if type(mac) is not str or not _HEX.fullmatch(mac):
        raise SecurityError("malformed signature")
    expected = _mac(entry["secret"], canonical_bytes(envelope))
    if not hmac.compare_digest(mac, expected):
        raise SecurityError("signature verification failed")
    for field in ("message_id", "sender", "recipient", "security_classification"):
        if not isinstance(envelope.get(field), str) or not envelope[field]:
            raise SecurityError("missing envelope field: " + field)
    if envelope["sender"] != entry["identity"] or auth.get("sender") != entry["identity"]:
        raise SecurityError("authenticated identity does not match sender claim")
    classification = envelope["security_classification"]
    if classification not in CLASSIFICATION_ORDER:
        raise SecurityError("unknown security classification")
    expires_at = finite_time(envelope.get("expires_at"), "expires_at")
    if instant - expires_at > skew:
        raise SecurityError("message expired")
    if authorisation is not None:
        authorisation.enforce(envelope, transport=transport, now=instant)
    return entry["identity"]


class AuthorisationPolicy:
    """Authority derived from trusted policy, never from message claims."""

    def __init__(self, grants: dict[str, dict[str, set[str]]] | None = None,
                 transport_ceilings: dict[str, str] | None = None):
        # grants[sender][act] = allowed recipients
        if grants is not None and type(grants) is not dict:
            raise SecurityError("invalid grants")
        self._grants = {}
        for sender, acts in (grants or {}).items():
            if type(sender) is not str or not sender or type(acts) is not dict:
                raise SecurityError("invalid sender grants")
            self._grants[sender] = {}
            for act, recipients in acts.items():
                if (type(act) is not str or not act
                        or type(recipients) not in (set, frozenset, list, tuple)
                        or any(type(r) is not str or not r for r in recipients)):
                    raise SecurityError("invalid action grants")
                self._grants[sender][act] = set(recipients)
        ceilings = {"internal": "secret", "public": "public"} if transport_ceilings is None else transport_ceilings
        if (type(ceilings) is not dict or any(type(k) is not str or not k
                or type(v) is not str or v not in CLASSIFICATION_ORDER for k, v in ceilings.items())):
            raise SecurityError("invalid transport ceilings")
        self._ceilings = dict(ceilings)

    def enforce(self, envelope: dict, *, transport: str, now: float) -> None:
        if type(transport) is not str or type(envelope.get("act")) is not str:
            raise SecurityError("invalid transport or act")
        ceiling = self._ceilings.get(transport)
        if type(ceiling) is not str or ceiling not in CLASSIFICATION_ORDER:
            raise SecurityError("unknown or invalid transport")
        if CLASSIFICATION_ORDER[envelope["security_classification"]] > CLASSIFICATION_ORDER[ceiling]:
            raise SecurityError("classification " + envelope["security_classification"] + " not permitted on transport " + transport)
        allowed = self._grants.get(envelope["sender"], {}).get(envelope.get("act"), set())
        if envelope["recipient"] not in allowed:
            raise SecurityError("recipient not authorised for this sender/action")


@dataclass(frozen=True)
class ClaimReceipt:
    message_id: str
    attempt: int
    digest: str
    envelope: dict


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
        now = finite_time(now)
        mid = envelope.get("message_id")
        if not isinstance(mid, str) or not mid or len(mid) > 300:
            raise SecurityError("invalid message_id")
        digest = self._digest(envelope)
        payload = json.dumps(envelope, sort_keys=True, separators=(",", ":"), allow_nan=False)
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

    def claim_with_receipt(self, message_id: str, *, now: float,
                           max_attempts: int = 3) -> ClaimReceipt | None:
        """Atomically claim pending work with its immutable attempt fence."""
        now = finite_time(now)
        if type(max_attempts) is not int or max_attempts < 1:
            raise SecurityError("invalid max_attempts")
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
            try:
                body = json.loads(row["envelope"])
                if (type(body) is not dict or body.get("message_id") != message_id
                        or not hmac.compare_digest(self._digest(body), row["digest"])):
                    raise SecurityError("stored message binding mismatch")
            except (SecurityError, ValueError, TypeError, RecursionError):
                self._db.execute("UPDATE inbox SET status='rejected', result='stored_envelope_invalid', updated_at=? WHERE message_id=?",
                                 (now, message_id))
                self._db.execute("COMMIT")
                return None
            attempt = row["attempts"] + 1
            self._db.execute("UPDATE inbox SET status='processing', attempts=?, updated_at=? WHERE message_id=?",
                             (attempt, now, message_id))
            self._db.execute("COMMIT")
            return ClaimReceipt(message_id, attempt, row["digest"], body)
        except Exception:
            if self._db.in_transaction:
                self._db.execute("ROLLBACK")
            raise

    def claim(self, message_id: str, *, now: float, max_attempts: int = 3) -> dict | None:
        """Legacy envelope-only claim; new handlers must retain claim_with_receipt().

        Acknowledgements without the exact attempt and digest fail closed.
        """
        receipt = self.claim_with_receipt(message_id, now=now, max_attempts=max_attempts)
        return receipt.envelope if receipt is not None else None

    def _settle(self, receipt: ClaimReceipt, *, now: float, status: str, result: str) -> bool:
        # One UPDATE is atomic, and a stale attempt must not mutate a newer claim.
        cur = self._db.execute(
            "UPDATE inbox SET status=?, result=?, updated_at=? "
            "WHERE message_id=? AND status='processing' AND attempts=? AND digest=?",
            (status, result, finite_time(now), receipt.message_id, receipt.attempt, receipt.digest))
        return cur.rowcount == 1

    def acknowledge(self, message_id: str, *, now: float, result: str,
                    expected_attempt: int | None = None, expected_digest: str | None = None) -> str:
        """Settle only the exact claim; a message ID alone conveys no authority."""
        if (type(expected_attempt) is not int or expected_attempt < 1
                or type(expected_digest) is not str or not _HEX.fullmatch(expected_digest)):
            return "conflict"
        receipt = ClaimReceipt(message_id, expected_attempt, expected_digest, {})
        return "acked" if self._settle(receipt, now=now, status="acked", result=result) else "conflict"

    def process(self, envelope: dict, verify, handler, *, now: float,
                _started: float | None = None) -> str:
        """verify(envelope, now=...) -> authenticated sender (raises on failure);
        handler(envelope) runs only after a durable claim and its outcome is
        recorded atomically with the acknowledgement."""
        now = finite_time(now)
        # Gateway supplies its trusted entry anchor, so earlier verification
        # and time blocked on locks are included in both verification checks.
        started = time.monotonic() if _started is None else finite_time(_started, "monotonic anchor")
        def current_time():
            elapsed = time.monotonic() - started
            if elapsed < 0:
                raise SecurityError("invalid monotonic elapsed time")
            return finite_time(now + elapsed)
        # An unauthenticated envelope must never mutate stored state: a forged
        # message reusing a legitimate message_id cannot reject, overwrite or
        # reserve that identity.  A stored message whose own exact bytes now
        # fail verification (e.g. its key was revoked or it expired) is durably
        # rejected only if the complete stored signed envelope matches, not
        # just its body digest (which deliberately excludes authentication).
        # An independent ingress attempt must not interrupt a claimed handler.
        try:
            verify(envelope, now=current_time())
        except SecurityError as exc:
            if isinstance(envelope, dict) and isinstance(envelope.get("message_id"), str):
                try:
                    digest = self._digest(envelope)
                    serialized = json.dumps(envelope, sort_keys=True, separators=(",", ":"), allow_nan=False)
                except (TypeError, ValueError, OverflowError, RecursionError):
                    digest = ""
                if digest:
                    self._db.execute(
                        "UPDATE inbox SET status='rejected', result=?, updated_at=? "
                        "WHERE message_id=? AND digest=? AND envelope=? AND status='pending'",
                        ("verification_failed:" + str(exc)[:160], current_time(), envelope["message_id"],
                         digest, serialized))
            raise
        state = self.accept(envelope, now=current_time())
        if state == "duplicate":
            row = self._db.execute("SELECT status FROM inbox WHERE message_id=?", (envelope["message_id"],)).fetchone()
            if row["status"] != "pending":
                return "duplicate:" + row["status"]
            # a pending duplicate (e.g. recovered after a crash) may be claimed and retried
        receipt = self.claim_with_receipt(envelope["message_id"], now=current_time())
        if receipt is None:
            row = self._db.execute("SELECT status FROM inbox WHERE message_id=?", (envelope["message_id"],)).fetchone()
            return "not_claimed:" + row["status"]
        claimed = receipt.envelope
        # Revalidate after the durable claim. Elapsed time is measured from the
        # caller's trusted entry clock; rejected claims cannot settle later attempts.
        try:
            verify(claimed, now=current_time())
        except SecurityError as exc:
            self._settle(receipt, now=current_time(), status="rejected",
                         result="revalidation_failed:" + str(exc)[:160])
            raise
        row = self._db.execute(
            "SELECT status,attempts,digest FROM inbox WHERE message_id=?", (receipt.message_id,)).fetchone()
        if (row is None or row["status"] != "processing"
                or row["attempts"] != receipt.attempt or row["digest"] != receipt.digest):
            return "not_claimed:stale"
        try:
            outcome = handler(claimed)
            # The handler may have had an external effect even if serialization fails.
            result = "ok:" + str(outcome)[:200]
        except Exception as exc:
            self._settle(receipt, now=current_time(), status="uncertain",
                         result="handler_outcome_unknown:" + type(exc).__name__)
            raise
        ack = self.acknowledge(receipt.message_id, now=current_time(), result=result,
                               expected_attempt=receipt.attempt, expected_digest=receipt.digest)
        return "processed:" + ack

    def recover(self, *, now: float) -> int:
        """Quarantine interrupted work; never automatically retry unknown effects."""
        return self._db.execute(
            "UPDATE inbox SET status='uncertain',result='restart_outcome_unknown',updated_at=? "
            "WHERE status='processing'", (finite_time(now),)).rowcount

    def retry_uncertain(self, message_id: str, *, expected_attempt: int,
                        expected_digest: str, no_effect_verified: bool, now: float,
                        prior_attempt_quiescent: bool = False, max_attempts: int = 3) -> str:
        """Trusted local reconciliation: retry only an exact uncertain claim
        after its trusted caller establishes the prior worker is terminated or
        unable to start/resume, AND verifies no effect committed. This method
        does not itself verify worker quiescence or external effects.
        """
        if (no_effect_verified is not True or prior_attempt_quiescent is not True
                or type(expected_attempt) is not int
                or expected_attempt < 1 or type(expected_digest) is not str
                or not _HEX.fullmatch(expected_digest) or type(max_attempts) is not int
                or max_attempts < 1):
            return "conflict"
        status = "dead" if expected_attempt >= max_attempts else "pending"
        cur = self._db.execute(
            "UPDATE inbox SET status=?, result='quiescence_no_effect_asserted_by_local_caller', updated_at=? "
            "WHERE message_id=? AND status='uncertain' AND attempts=? AND digest=?",
            (status, finite_time(now), message_id, expected_attempt, expected_digest))
        return status if cur.rowcount == 1 else "conflict"

    def status(self, message_id: str) -> dict | None:
        row = self._db.execute("SELECT message_id,status,attempts,result FROM inbox WHERE message_id=?", (message_id,)).fetchone()
        return dict(row) if row else None
