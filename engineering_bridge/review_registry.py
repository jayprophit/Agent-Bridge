"""Local authority for signed enrolment, one-use review requests and decisions."""
from dataclasses import asdict
import json
import secrets
import sqlite3

from .acceptance import ReviewError, ReviewTarget, _check
from .store import canonical_json


def _verify(key, signature, data):
    if type(key) is not bytes or len(key) != 32 or not any(key):
        raise ReviewError("invalid public key")
    if type(signature) is not bytes or len(signature) != 64:
        raise ReviewError("invalid signature")
    try:
        from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError as exc:
        raise ReviewError("verification unavailable") from exc
    try:
        Ed25519PublicKey.from_public_bytes(key).verify(signature, data)
    except (InvalidSignature, ValueError, UnsupportedAlgorithm, ImportError) as exc:
        raise ReviewError("invalid enrolment proof") from exc


class ReviewRegistry:
    """Only the trusted host may open this store, issue challenges or revoke keys."""

    def __init__(self, bridge, owner_key: bytes):
        if type(owner_key) is not bytes or len(owner_key) != 32 or not any(owner_key):
            raise ReviewError("invalid owner")
        self.bridge = bridge
        self.store = bridge.store
        self.owner = owner_key
        with self.store.tx() as db:
            db.execute("CREATE TABLE IF NOT EXISTS review_root_v1(id INTEGER PRIMARY KEY CHECK(id=1), key BLOB)")
            db.execute("INSERT OR IGNORE INTO review_root_v1 VALUES(1,?)", (owner_key,))
            if db.execute("SELECT key FROM review_root_v1").fetchone()[0] != owner_key:
                raise ReviewError("owner mismatch")
            db.execute("""CREATE TABLE IF NOT EXISTS review_keys_v1(
                key BLOB PRIMARY KEY, identity TEXT NOT NULL, role TEXT NOT NULL,
                registered REAL NOT NULL, revoked REAL, owner_sig BLOB, proof BLOB)""")
            db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS review_active_v1
                ON review_keys_v1(identity) WHERE revoked IS NULL""")
            db.execute("""CREATE TABLE IF NOT EXISTS review_requests_v1(
                nonce TEXT PRIMARY KEY, task TEXT NOT NULL, target TEXT NOT NULL,
                author BLOB NOT NULL, reviewer BLOB NOT NULL, issued REAL NOT NULL,
                expires REAL NOT NULL, payload BLOB NOT NULL, consumed REAL,
                signature BLOB, receipt TEXT UNIQUE)""")

    def enrolment(self, identity, role, key):
        _check(identity, r"[a-z0-9][a-z0-9._@-]{0,127}", "identity")
        _check(role, "implementer|reviewer", "role")
        if type(key) is not bytes or len(key) != 32 or not any(key) or key == self.owner:
            raise ReviewError("invalid enrolment key")
        return canonical_json(dict(schema="agent-bridge.enrol.v1", owner=self.owner.hex(),
                                   identity=identity, role=role, key=key.hex())).encode()

    def enrol(self, identity, role, key, owner_signature, proof):
        data = self.enrolment(identity, role, key)
        _verify(self.owner, owner_signature, data)
        _verify(key, proof, data)
        with self.store.tx() as db:
            if db.execute("SELECT 1 FROM review_keys_v1 WHERE identity=? AND role<>?",
                          (identity, role)).fetchone():
                raise ReviewError("identity cannot switch roles")
            try:
                db.execute("INSERT INTO review_keys_v1 VALUES(?,?,?,?,NULL,?,?)",
                           (key, identity, role, self.store.now(), owner_signature, proof))
            except sqlite3.IntegrityError as exc:
                raise ReviewError("key already used or identity active") from exc

    def revoke(self, identity, key):
        with self.store.tx() as db:
            if db.execute("UPDATE review_keys_v1 SET revoked=? WHERE identity=? AND key=? AND revoked IS NULL",
                          (self.store.now(), identity, key)).rowcount != 1:
                raise ReviewError("no matching active key")

    def _keys(self, db, target):
        keys = {}
        for identity, role in ((target.implementer, "implementer"), (target.reviewer, "reviewer")):
            row = db.execute("SELECT key,owner_sig,proof FROM review_keys_v1 WHERE identity=? AND role=? AND revoked IS NULL",
                             (identity, role)).fetchone()
            if not row:
                raise ReviewError("identity inactive or wrong role")
            enrolment = self.enrolment(identity, role, row["key"])
            _verify(self.owner, row["owner_sig"], enrolment)
            _verify(row["key"], row["proof"], enrolment)
            keys[identity] = row["key"]
        return keys

    def issue(self, task_id, *, repository, commit, tree, requirement, implementer, reviewer, ttl=600):
        if type(ttl) is not int or not 1 <= ttl <= 3600:
            raise ReviewError("invalid lifetime")
        target = ReviewTarget(repository, commit, tree, requirement, implementer, reviewer,
                              secrets.token_hex(32))
        with self.store.tx() as db:
            evidence = self.bridge._task_review_evidence(task_id, target)
            payload = target.payload(evidence, "accept")
            keys = self._keys(db, target)
            now = self.store.now()
            db.execute("""INSERT INTO review_requests_v1
                (nonce,task,target,author,reviewer,issued,expires,payload) VALUES(?,?,?,?,?,?,?,?)""",
                       (target.challenge, task_id, canonical_json(asdict(target)),
                        keys[implementer], keys[reviewer], now, now + ttl, payload))
            return target.challenge, payload, evidence

    def _verify_request(self, db, row, signature):
        target = ReviewTarget(**json.loads(row["target"]))
        keys = self._keys(db, target)
        if (target.challenge != row["nonce"] or keys[target.implementer] != row["author"]
                or keys[target.reviewer] != row["reviewer"]):
            raise ReviewError("request or key changed")
        return self.bridge.verify_task_acceptance(row["task"], target, row["payload"],
                                                  signature, trusted_keys=keys)

    def consume(self, nonce, signature):
        with self.store.tx() as db:
            row = db.execute("SELECT * FROM review_requests_v1 WHERE nonce=?", (nonce,)).fetchone()
            if not row or row["consumed"] is not None:
                raise ReviewError("unknown or spent nonce")
            receipt = self._verify_request(db, row, signature)
            now = self.store.now()
            if not row["issued"] <= now < row["expires"]:
                raise ReviewError("challenge outside valid window")
            if db.execute("""UPDATE review_requests_v1 SET consumed=?,signature=?,receipt=?
                WHERE nonce=? AND consumed IS NULL""", (now, signature, receipt, nonce)).rowcount != 1:
                raise ReviewError("nonce consumed")
            return receipt

    def current(self, receipt):
        """Return a historical decision only while both keys and task evidence remain valid."""
        with self.store.tx() as db:
            row = db.execute("SELECT * FROM review_requests_v1 WHERE receipt=?", (receipt,)).fetchone()
            if not row or row["consumed"] is None or not row["issued"] <= row["consumed"] < row["expires"]:
                raise ReviewError("no valid decision")
            if self._verify_request(db, row, row["signature"]) != receipt:
                raise ReviewError("decision changed")
            return dict(row)
