"""Persistent SQLite store for the engineering communication bridge.

One file (WAL mode) holds protocol registry, programmes, cycles, tasks,
messages, checkpoints (hash-chained), the expenditure ledger, locks, the
adapter queue and runtime settings. Every mutation is a BEGIN IMMEDIATE
transaction, so two processes cannot interleave a read-modify-write.

Stdlib only (sqlite3). The store never stores credential values: adapters
keep an environment-variable *name* (a credential reference), not a secret.
"""
from __future__ import annotations

import contextlib
import math
from decimal import Decimal
import hashlib
import json
import os
import sqlite3
import threading
import time
from typing import Any, Iterator

SCHEMA_VERSION = 2

_TABLES = (
    "protocols", "programmes", "cycles", "tasks", "messages", "checkpoints",
    "ledger", "locks", "queue", "events", "settings", "inbound_dedupe", "outbound_dispatch",
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS protocols (
    protocol_id TEXT NOT NULL, version TEXT NOT NULL, title TEXT NOT NULL,
    content_sha256 TEXT NOT NULL, content TEXT NOT NULL,
    source TEXT NOT NULL, provenance TEXT NOT NULL, registered_at REAL NOT NULL,
    PRIMARY KEY (protocol_id, version, content_sha256)
);
CREATE TABLE IF NOT EXISTS programmes (
    programme_id TEXT PRIMARY KEY, name TEXT NOT NULL, project_id TEXT,
    repo_id TEXT, created_at REAL NOT NULL, protocol_id TEXT, protocol_version TEXT
);
CREATE TABLE IF NOT EXISTS cycles (
    cycle_id TEXT PRIMARY KEY, programme_id TEXT NOT NULL, seq INTEGER NOT NULL,
    stage TEXT NOT NULL, status TEXT NOT NULL, started_at REAL NOT NULL,
    finished_at REAL, report_message_id TEXT, review_message_id TEXT,
    checkpoint_id TEXT
);
CREATE TABLE IF NOT EXISTS tasks (
    task_id TEXT PRIMARY KEY, programme_id TEXT NOT NULL, project_id TEXT,
    repo_id TEXT, cycle_id TEXT NOT NULL, requirement_ids TEXT NOT NULL,
    op TEXT NOT NULL, title TEXT NOT NULL, description TEXT NOT NULL,
    priority INTEGER NOT NULL, owner_gate TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL, attempt INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3, depends_on TEXT NOT NULL DEFAULT '[]',
    commit_sha TEXT, ci_status TEXT, evidence_sha256 TEXT, detail TEXT,
    created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    message_id TEXT PRIMARY KEY, programme_id TEXT NOT NULL, project_id TEXT,
    repo_id TEXT, cycle_id TEXT, task_id TEXT, parent_message_id TEXT,
    direction TEXT NOT NULL, kind TEXT NOT NULL, sender_id TEXT NOT NULL,
    recipient_id TEXT NOT NULL, transport TEXT NOT NULL, status TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE, body_sha256 TEXT NOT NULL,
    body_json TEXT NOT NULL, prompt_version TEXT, provider TEXT, model TEXT,
    reviewer_identity TEXT, executor_identity TEXT, evidence_sha256 TEXT,
    commit_sha TEXT, ci_status TEXT, findings_json TEXT, next_actions_json TEXT,
    expenditure_gbp REAL NOT NULL DEFAULT 0.0, acceptance TEXT,
    attempts INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_prog ON messages(programme_id, created_at);
CREATE TABLE IF NOT EXISTS outbound_dispatch (
    message_id TEXT PRIMARY KEY, programme_id TEXT NOT NULL,
    request_sha256 TEXT NOT NULL, claim_id TEXT,
    state TEXT NOT NULL, adapter TEXT, estimate_gbp REAL NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_dispatch_programme ON outbound_dispatch(programme_id, state);
CREATE TABLE IF NOT EXISTS checkpoints (
    checkpoint_id TEXT PRIMARY KEY, programme_id TEXT NOT NULL, cycle_id TEXT,
    seq INTEGER NOT NULL, state_json TEXT NOT NULL, sha256 TEXT NOT NULL,
    prev_sha256 TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_checkpoints_prog ON checkpoints(programme_id, seq);
CREATE TABLE IF NOT EXISTS ledger (
    entry_id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL,
    programme_id TEXT, provider TEXT NOT NULL, model TEXT, kind TEXT NOT NULL,
    amount_gbp REAL NOT NULL, note TEXT
);
CREATE TABLE IF NOT EXISTS locks (
    name TEXT PRIMARY KEY, owner TEXT NOT NULL, acquired_at REAL NOT NULL,
    expires_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS queue (
    queue_id INTEGER PRIMARY KEY AUTOINCREMENT, adapter TEXT NOT NULL,
    direction TEXT NOT NULL, payload_json TEXT NOT NULL, status TEXT NOT NULL,
    idempotency_key TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL,
    detail TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_queue_idem
    ON queue(adapter, direction, idempotency_key)
    WHERE idempotency_key IS NOT NULL;
CREATE TABLE IF NOT EXISTS inbound_dedupe (
    transport TEXT NOT NULL, external_id TEXT NOT NULL, body_sha256 TEXT NOT NULL,
    first_seen REAL NOT NULL, message_row_id TEXT,
    PRIMARY KEY (transport, external_id)
);
CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL,
    programme_id TEXT, cycle_id TEXT, kind TEXT NOT NULL, detail_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    programme_id TEXT NOT NULL, key TEXT NOT NULL, value_json TEXT NOT NULL,
    updated_at REAL NOT NULL, PRIMARY KEY (programme_id, key)
);
"""


class StoreError(Exception):
    pass


class DuplicateError(StoreError):
    pass


class LockHeld(StoreError):
    pass


def finite_amount(value: Any) -> Decimal:
    """Validate a declared GBP amount without boolean coercion or NaN comparisons."""
    if type(value) not in (int, float):
        raise StoreError("amount must be numeric")
    try:
        if value < 0 or not math.isfinite(value):
            raise StoreError("amount must be finite and nonnegative")
    except OverflowError:
        raise StoreError("amount out of range") from None
    return Decimal(str(value))


def sha256_hex(data: str | bytes) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


class BridgeStore:
    """SQLite-backed durable state. Thread- and process-safe transactions."""

    def __init__(self, path: str, *, clock=time.time):
        self.path = str(path)
        self._clock = clock
        self._lock = threading.RLock()
        if self.path != ":memory:":
            parent = os.path.dirname(os.path.abspath(self.path))
            if parent:
                os.makedirs(parent, exist_ok=True)
        self.conn = sqlite3.connect(self.path, timeout=30.0,
                                    isolation_level=None, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=FULL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA busy_timeout=30000")
        with self._lock:
            # Schema creation and version advancement are one migration. The
            # additive v2 table never rewrites existing messages or ledger rows.
            try:
                self.conn.executescript("BEGIN IMMEDIATE;\n" + _SCHEMA)
                row = self.conn.execute(
                    "SELECT value FROM meta WHERE key='schema_version'").fetchone()
                if row is None:
                    self.conn.execute("INSERT INTO meta(key,value) VALUES('schema_version',?)",
                                      (str(SCHEMA_VERSION),))
                elif row["value"] == "1":
                    self.conn.execute("UPDATE meta SET value=? WHERE key='schema_version'",
                                      (str(SCHEMA_VERSION),))
                elif row["value"] != str(SCHEMA_VERSION):
                    raise StoreError("unsupported bridge schema version")
                self.conn.execute("COMMIT")
            except BaseException:
                if self.conn.in_transaction:
                    self.conn.execute("ROLLBACK")
                self.conn.close()
                raise

    def close(self) -> None:
        with self._lock:
            self.conn.close()

    def now(self) -> float:
        try:
            observed=self._clock()
            if type(observed) not in (int,float) or observed<0 or not math.isfinite(observed):
                raise ValueError("invalid time")
            return float(observed)
        except Exception:
            raise StoreError("trusted clock unavailable") from None

    @contextlib.contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        """Write transaction; nested store helpers use local savepoints.

        The reentrant lock is held until the outermost commit, including while
        reads and helper mutations execute. Other connections are serialized
        by BEGIN IMMEDIATE. A helper cannot accidentally commit its caller's
        larger authority transition.
        """
        with self._lock:
            if self.conn.in_transaction:
                self.conn.execute("SAVEPOINT bridge_nested")
                try:
                    yield self.conn
                except BaseException:
                    self.conn.execute("ROLLBACK TO SAVEPOINT bridge_nested")
                    self.conn.execute("RELEASE SAVEPOINT bridge_nested")
                    raise
                else:
                    self.conn.execute("RELEASE SAVEPOINT bridge_nested")
                return
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                yield self.conn
                self.conn.execute("COMMIT")
            except BaseException:
                if self.conn.in_transaction:
                    self.conn.execute("ROLLBACK")
                raise

    # --- generic helpers (table names validated against the schema) ---------
    def _check_table(self, table: str) -> str:
        if table not in _TABLES:
            raise StoreError(f"unknown table: {table!r}")
        return table

    def row(self, table: str, key: str, value: Any) -> dict[str, Any] | None:
        t = self._check_table(table)
        with self._lock:
            r = self.conn.execute(f"SELECT * FROM {t} WHERE {key}=?", (value,)).fetchone()
        return dict(r) if r else None

    def rows(self, table: str, where: str = "1=1", params: tuple = (),
             order: str = "", limit: int = 500) -> list[dict[str, Any]]:
        t = self._check_table(table)
        sql = f"SELECT * FROM {t} WHERE {where}"
        if order:
            sql += f" ORDER BY {order}"
        sql += " LIMIT ?"
        with self._lock:
            cur = self.conn.execute(sql, tuple(params) + (int(limit),))
            return [dict(r) for r in cur.fetchall()]

    def insert(self, table: str, values: dict[str, Any]) -> None:
        t = self._check_table(table)
        cols = ", ".join(values)
        marks = ", ".join("?" for _ in values)
        with self.tx() as c:
            c.execute(f"INSERT INTO {t} ({cols}) VALUES ({marks})", tuple(values.values()))

    def update(self, table: str, key: str, key_value: Any, changes: dict[str, Any]) -> int:
        t = self._check_table(table)
        if not changes:
            return 0
        assigns = ", ".join(f"{k}=?" for k in changes)
        with self.tx() as c:
            cur = c.execute(f"UPDATE {t} SET {assigns} WHERE {key}=?",
                            tuple(changes.values()) + (key_value,))
            return cur.rowcount

    # --- events -------------------------------------------------------------
    def event(self, kind: str, detail: dict[str, Any] | None = None,
              programme_id: str | None = None, cycle_id: str | None = None) -> None:
        # secrets are redacted at the persistence sink, not only by callers
        from .security import redact
        payload = redact(canonical_json(detail or {}))
        with self.tx() as c:
            c.execute(
                "INSERT INTO events(ts, programme_id, cycle_id, kind, detail_json) "
                "VALUES(?,?,?,?,?)",
                (self.now(), programme_id, cycle_id, kind, payload))

    def recent_events(self, programme_id: str | None = None,
                      limit: int = 100) -> list[dict[str, Any]]:
        if programme_id:
            rs = self.rows("events", "programme_id=? OR programme_id IS NULL",
                           (programme_id,), "seq DESC", limit)
        else:
            rs = self.rows("events", "1=1", (), "seq DESC", limit)
        out = []
        for r in rs:
            r = dict(r)
            try:
                r["detail"] = json.loads(r.pop("detail_json"))
            except ValueError:
                r["detail"] = {}
            out.append(r)
        return out

    # --- settings -----------------------------------------------------------
    def set_setting(self, programme_id: str, key: str, value: Any) -> None:
        with self.tx() as c:
            c.execute(
                "INSERT INTO settings(programme_id, key, value_json, updated_at) "
                "VALUES(?,?,?,?) ON CONFLICT(programme_id, key) DO UPDATE SET "
                "value_json=excluded.value_json, updated_at=excluded.updated_at",
                (programme_id, key, canonical_json(value), self.now()))

    def get_setting(self, programme_id: str, key: str, default: Any = None) -> Any:
        with self._lock:
            r = self.conn.execute(
                "SELECT value_json FROM settings WHERE programme_id=? AND key=?",
                (programme_id, key)).fetchone()
        if not r:
            return default
        try:
            return json.loads(r["value_json"])
        except ValueError:
            return default

    def get_setting_strict(self, programme_id: str, key: str, default: Any = None) -> Any:
        with self._lock:
            row=self.conn.execute("SELECT value_json FROM settings WHERE programme_id=? AND key=?",
                                  (programme_id,key)).fetchone()
        if row is None:return default
        try:
            return json.loads(row["value_json"],parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite")))
        except (ValueError,TypeError):
            raise StoreError("invalid persisted control state") from None

    # --- locks --------------------------------------------------------------
    def acquire_lock(self, name: str, owner: str, ttl_s: float = 300.0) -> None:
        if (not isinstance(name,str) or not name.strip() or not isinstance(owner,str) or not owner.strip()):
            raise StoreError("lock identity required")
        duration=finite_amount(ttl_s)
        if duration<=0:
            raise StoreError("lock lease must be positive")
        with self.tx() as c:
            now=self.now()
            deadline=now+float(duration)
            if not math.isfinite(deadline) or deadline<=now:
                raise StoreError("invalid lock deadline")
            r = c.execute("SELECT owner, expires_at FROM locks WHERE name=?",
                          (name,)).fetchone()
            if r is not None and r["expires_at"] > now and r["owner"] != owner:
                raise LockHeld(f"lock {name!r} held by {r['owner']!r}")
            c.execute(
                "INSERT INTO locks(name, owner, acquired_at, expires_at) VALUES(?,?,?,?) "
                "ON CONFLICT(name) DO UPDATE SET owner=excluded.owner, "
                "acquired_at=excluded.acquired_at, expires_at=excluded.expires_at",
                (name, owner, now, deadline))

    def release_lock(self, name: str, owner: str) -> None:
        with self.tx() as c:
            c.execute("DELETE FROM locks WHERE name=? AND owner=?", (name, owner))

    # --- ledger -------------------------------------------------------------
    def add_expenditure(self, programme_id: str | None, provider: str,
                        model: str | None, kind: str, amount_gbp: float,
                        note: str = "") -> None:
        amount = finite_amount(amount_gbp)
        with self.tx() as c:
            c.execute(
                "INSERT INTO ledger(ts, programme_id, provider, model, kind, amount_gbp, note) "
                "VALUES(?,?,?,?,?,?,?)",
                (self.now(), programme_id, provider, model, kind, float(amount), note))

    def expenditure_decimal(self, programme_id: str) -> Decimal:
        with self._lock:
            rows = self.conn.execute(
                "SELECT amount_gbp FROM ledger WHERE programme_id=?", (programme_id,)).fetchall()
            return sum((finite_amount(r["amount_gbp"]) for r in rows), Decimal(0))

    def expenditure_total(self, programme_id: str) -> float:
        total = self.expenditure_decimal(programme_id)
        result = float(total)
        if not math.isfinite(result):
            raise StoreError("expenditure total out of range")
        return result
