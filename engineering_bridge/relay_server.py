"""Durable, transport-only partner for RelayClient.

Run on loopback behind an independently configured authenticated HTTPS reverse
proxy. No model calls, shell, Git operations, public listener, or billing.
One configured programme per database. Pi retains the execution authority.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import sqlite3
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from .security import redact_secrets, validate_any_review

MAX_BYTES = 400_000
MAX_PENDING = 20
MAX_MESSAGES = 10_000
_ID = re.compile(r"[a-zA-Z0-9_-]{1,100}", re.ASCII)
_SHA = re.compile(r"[a-f0-9]{64}", re.ASCII)


class RelayError(Exception):
    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status, self.code = status, code


def _require(condition, status=400, code="BAD_REQUEST"):
    if not condition:
        raise RelayError(status, code)


def _json(obj):
    return json.dumps(obj, sort_keys=True, allow_nan=False)


def _hash(obj):
    return hashlib.sha256(_json(obj).encode()).hexdigest()


def _id(value):
    return isinstance(value, str) and _ID.fullmatch(value) is not None


def _pairs(pairs):
    result = {}
    for key, val in pairs:
        _require(key not in result, 400, "DUPLICATE_JSON_KEY")
        result[key] = val
    return result


def _parse(raw):
    try:
        return json.loads(raw, object_pairs_hook=_pairs,
                          parse_constant=lambda _: _require(False))
    except (ValueError, UnicodeError, RecursionError):
        raise RelayError(400, "INVALID_JSON") from None


class RelayStore:
    """SQLite transactions serialize claims and preserve receipts across restarts."""

    def __init__(self, path, programme_id):
        _require(_id(programme_id))
        self.path = str(path)
        self.programme_id = programme_id
        _require(self.path != ":memory:")
        with self._tx() as db:
            db.execute("CREATE TABLE IF NOT EXISTS control (singleton INTEGER PRIMARY KEY CHECK(singleton=1), programme TEXT NOT NULL, cancelled INTEGER NOT NULL)")
            db.execute("INSERT OR IGNORE INTO control VALUES(1,?,0)", (programme_id,))
            _require(db.execute("SELECT programme FROM control").fetchone()[0] == programme_id,
                     409, "DATABASE_PROGRAMME_MISMATCH")
            db.execute("""CREATE TABLE IF NOT EXISTS messages (
                seq INTEGER PRIMARY KEY AUTOINCREMENT, message_id TEXT NOT NULL UNIQUE,
                kind TEXT NOT NULL, cycle TEXT NOT NULL, reply_to TEXT, idempotency_key TEXT NOT NULL,
                request_sha TEXT NOT NULL, payload_sha TEXT NOT NULL,
                envelope TEXT NOT NULL, acked INTEGER NOT NULL DEFAULT 0,
                submitted_at REAL NOT NULL)""")
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS unique_idempotency ON messages(kind,idempotency_key)")
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_review_per_report ON messages(reply_to) WHERE kind='review'")
            db.execute("CREATE INDEX IF NOT EXISTS latest_report ON messages(kind,cycle,seq)")
            db.execute("CREATE INDEX IF NOT EXISTS pending_messages ON messages(kind,acked,seq)")

    @contextmanager
    def _tx(self):
        conn = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA busy_timeout=10000")
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    @staticmethod
    def _active(db):
        _require(not db.execute("SELECT cancelled FROM control").fetchone()[0],
                 409, "CANCELLED")

    def submit(self, kind, env):
        _require(kind in ("report", "review") and isinstance(env, dict))
        allowed = {"message_id", "programme_id", "cycle_id", "kind",
                   "idempotency_key", "body", "payload_sha256",
                   "reply_to", "report_sha256", "protocol_version"}
        _require(set(env) <= allowed)
        mid, cycle = env.get("message_id"), env.get("cycle_id")
        _require(_id(mid) and _id(cycle) and env.get("programme_id") == self.programme_id)
        key = env.get("idempotency_key") or mid
        _require(isinstance(key, str) and 0 < len(key) <= 200 and key.isascii())
        body = env.get("body")
        _require(isinstance(body, (str, dict)) and bool(body))
        raw = _json(env)
        _require(len(raw.encode()) <= MAX_BYTES, 413, "PAYLOAD_TOO_LARGE")
        _require(redact_secrets(raw)[1] == 0, 400, "CREDENTIAL_PATTERN")
        payload_sha = _hash(body)
        _require(env.get("payload_sha256") == payload_sha, 400, "PAYLOAD_DIGEST_MISMATCH")
        version = env.get("protocol_version")
        _require(version is None or (isinstance(version, str) and 0 < len(version) <= 100))
        parent = env.get("reply_to")
        report_sha = env.get("report_sha256")
        if kind == "review":
            _require(_id(parent) and isinstance(report_sha, str) and _SHA.fullmatch(report_sha))
            _require(validate_any_review(body, source="relay").ok, 400, "INVALID_REVIEW")
        else:
            _require(parent is None and report_sha is None)
        request_sha = _hash(env)
        with self._tx() as db:
            # An identical replay (including after ACK or cancellation) is a
            # read of the existing receipt, not a second message.
            existing = db.execute("SELECT * FROM messages WHERE message_id=?", (mid,)).fetchone()
            if existing:
                _require(existing["request_sha"] == request_sha and existing["kind"] == kind,
                         409, "MESSAGE_CONFLICT")
                return 200, {"message_id": mid, "duplicate": True, "acknowledged": bool(existing["acked"])}
            self._active(db)
            _require(not db.execute("SELECT 1 FROM messages WHERE kind=? AND idempotency_key=?", (kind, key)).fetchone(),
                     409, "IDEMPOTENCY_CONFLICT")
            _require(db.execute("SELECT count(*) FROM messages").fetchone()[0] < MAX_MESSAGES,
                     507, "STORE_CAPACITY")
            if kind == "review":
                report = db.execute("SELECT * FROM messages WHERE kind='report' AND cycle=? ORDER BY seq DESC LIMIT 1",
                                    (cycle,)).fetchone()
                _require(report and report["message_id"] == parent and report["payload_sha"] == report_sha,
                         409, "STALE_OR_UNBOUND_REVIEW")
                report_version = json.loads(report["envelope"]).get("protocol_version")
                _require(report_version is None or report_version == version,
                         409, "PROTOCOL_MISMATCH")
                _require(not db.execute("SELECT 1 FROM messages WHERE kind='review' AND reply_to=?",
                                        (parent,)).fetchone(), 409, "REPORT_ALREADY_REVIEWED")
            # Sender is derived from the authenticated write route, never
            # from reviewer-provided text or a caller-controlled sender field.
            stored = dict(env, sender="executor" if kind == "report" else "reviewer",
                          submitted_at=time.time())
            db.execute("INSERT INTO messages(message_id,kind,cycle,reply_to,idempotency_key,request_sha,payload_sha,envelope,submitted_at) VALUES(?,?,?,?,?,?,?,?,?)",
                       (mid, kind, cycle, parent, key, request_sha, payload_sha, _json(stored), stored["submitted_at"]))
            return 201, {"message_id": mid, "duplicate": False}

    def pending(self, kind):
        with self._tx() as db:
            self._active(db)
            rows = db.execute("SELECT envelope FROM messages WHERE kind=? AND acked=0 ORDER BY seq LIMIT ?",
                              (kind, MAX_PENDING)).fetchall()
            items, size = [], 0
            for row in rows:
                n = len(row["envelope"].encode()) + 2
                if items and size + n > MAX_BYTES:
                    break
                items.append(json.loads(row["envelope"]))
                size += n
            return {"items": items}

    def acknowledge(self, role, body):
        _require(isinstance(body, dict) and set(body) == {"message_id"} and _id(body["message_id"]))
        mid = body["message_id"]
        with self._tx() as db:
            row = db.execute("SELECT kind,acked FROM messages WHERE message_id=?", (mid,)).fetchone()
            _require(row is not None, 404, "NOT_FOUND")
            _require((role, row["kind"]) in {("executor", "review"), ("reviewer", "report")}, 403, "FORBIDDEN")
            db.execute("UPDATE messages SET acked=1 WHERE message_id=?", (mid,))
            return {"message_id": mid, "acknowledged": True, "duplicate": bool(row["acked"])}

    def status(self):
        with self._tx() as db:
            cancelled = bool(db.execute("SELECT cancelled FROM control").fetchone()[0])
            counts = {k: db.execute("SELECT count(*) FROM messages WHERE kind=? AND acked=0", (k,)).fetchone()[0]
                      for k in ("report", "review")}
            row = db.execute("SELECT seq,message_id,payload_sha FROM messages ORDER BY seq DESC LIMIT 1").fetchone()
            return {"programme_id": self.programme_id, "cancelled": cancelled,
                    "pending": counts, "last_message": dict(row) if row else None}

    def cancel(self):
        with self._tx() as db:
            db.execute("UPDATE control SET cancelled=1")
        return {"cancelled": True}


class RelayAPI:
    """Scope each token to one role and one programme; only owner can stop."""

    def __init__(self, store, tokens):
        self.store = store
        _require(set(tokens) == {"executor", "reviewer", "owner"})
        _require(all(isinstance(t, str) and 32 <= len(t) <= 256 and t.isascii()
                     and not any(ch.isspace() for ch in t) for t in tokens.values()))
        _require(len(set(tokens.values())) == 3)
        self._hashes = {role: hashlib.sha256(t.encode()).digest() for role, t in tokens.items()}

    def authenticate(self, authorization):
        _require(isinstance(authorization, str) and authorization.startswith("Bearer ")
                 and len(authorization) <= 263, 401, "AUTH_REQUIRED")
        digest = hashlib.sha256(authorization[7:].encode()).digest()
        matches = [role for role, expected in self._hashes.items() if hmac.compare_digest(digest, expected)]
        _require(len(matches) == 1, 401, "AUTH_REQUIRED")
        return matches[0]

    def request(self, role, method, path, body=None):
        prefix = f"/v1/{self.store.programme_id}/"
        _require(path.startswith(prefix), 404, "NOT_FOUND")
        op = path[len(prefix):]
        if method == "POST" and op in ("reports", "reviews"):
            kind = op[:-1]
            _require(role == ("executor" if kind == "report" else "reviewer"), 403, "FORBIDDEN")
            return self.store.submit(kind, body)
        if method == "GET" and op in ("reports/pending", "reviews/pending"):
            kind = op.split("/")[0][:-1]
            _require(role == ("reviewer" if kind == "report" else "executor"), 403, "FORBIDDEN")
            return 200, self.store.pending(kind)
        if method == "POST" and op == "ack":
            return 200, self.store.acknowledge(role, body)
        if method == "GET" and op in ("status", "checkpoint"):
            status = self.store.status()
            if op == "checkpoint":
                # Transport summary only, not engineering acceptance evidence.
                status = dict(status, transport_checkpoint_sha256=_hash(status))
            return 200, status
        if method == "POST" and op == "cancel":
            _require(role == "owner" and body == {}, 403, "FORBIDDEN")
            return 200, self.store.cancel()
        raise RelayError(404, "NOT_FOUND")


def make_server(api, port=8765):
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(15)
            super().setup()

        def log_message(self, *args):
            pass  # no request, header, token, report or response logging

        def do_GET(self):
            self._handle("GET")

        def do_POST(self):
            self._handle("POST")

        def _handle(self, method):
            try:
                auth = self.headers.get_all("Authorization") or []
                _require(len(auth) == 1, 401, "AUTH_REQUIRED")
                role = api.authenticate(auth[0])
                _require(not self.headers.get_all("Transfer-Encoding"))
                body = None
                if method == "POST":
                    lengths = self.headers.get_all("Content-Length") or []
                    _require(len(lengths) == 1 and lengths[0].isascii() and lengths[0].isdigit())
                    size = int(lengths[0])
                    _require(0 < size <= MAX_BYTES, 413, "PAYLOAD_TOO_LARGE")
                    _require(self.headers.get_content_type() == "application/json")
                    raw = self.rfile.read(size)
                    _require(len(raw) == size)
                    body = _parse(raw)
                code, result = api.request(role, method, self.path, body)
            except RelayError as exc:
                code, result = exc.status, {"error": exc.code}
            except (ValueError, RecursionError):
                code, result = 400, {"error": "INVALID_JSON"}
            except (OSError, sqlite3.Error):
                code, result = 503, {"error": "RELAY_UNAVAILABLE"}
            payload = _json(result).encode()
            try:
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            except OSError:
                pass  # client may have disconnected after a committed request

    # Deliberately single-threaded and loopback-only; storage also serializes
    # concurrent requests from multiple instances. TLS is external.
    return HTTPServer(("127.0.0.1", port), Handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True)
    parser.add_argument("--programme", required=True)
    parser.add_argument("--port", default=8765, type=int)
    args = parser.parse_args()
    # Require private storage; deployment operator manages filesystem ACLs,
    # reverse proxy, TLS, network limits and encrypted backups.
    os.umask(0o077)
    tokens = {role: os.environ.get("ENGINEERING_RELAY_" + role.upper() + "_TOKEN", "")
              for role in ("executor", "reviewer", "owner")}
    try:
        api = RelayAPI(RelayStore(Path(args.database), args.programme), tokens)
    except (RelayError, sqlite3.Error):
        parser.error("invalid relay configuration or database")
    with make_server(api, args.port) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
