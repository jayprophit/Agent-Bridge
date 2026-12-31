"""Agent-Bridge runtime adapter for Agent-Bridge-Comm (Priority A slice).

Consumes the comm service through an injected transport implementing the
Agent-Bridge-Comm HTTP contract (or any compatible test double). Enforces
sender allowlist, act allowlist, exactly-once execution claim binding and
evidence digests; never re-executes a duplicate or uncertain execution.
Stdlib only; no embedded credentials.
"""
from __future__ import annotations

import hashlib
import json
import ssl
import urllib.error
import urllib.request
from typing import Any, Callable

ALLOWED_RUNTIME_ACTS = frozenset({"REQUEST", "REPORT", "INFORM", "RESPOND", "DELEGATE", "HANDOFF", "CHECKPOINT"})


def canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def digest(obj: Any) -> str:
    return hashlib.sha256(canonical(obj).encode("utf-8")).hexdigest()


class ExecutionLedger:
    """In-memory reference ledger; production should bind to Agent-Bridge store."""
    def __init__(self):
        self._rows: dict[str, dict[str, Any]] = {}

    def claim(self, key: str, message_id: str) -> dict[str, Any]:
        if key in self._rows:
            return {"claimed": False, **self._rows[key]}
        self._rows[key] = {"status": "claimed", "message_id": message_id}
        return {"claimed": True, "status": "claimed", "message_id": message_id}

    def complete(self, key: str, status: str, evidence: str) -> None:
        self._rows[key]["status"] = status
        self._rows[key]["evidence"] = evidence

    def get(self, key: str) -> dict[str, Any] | None:
        return self._rows.get(key)


class RuntimeAdapter:
    def __init__(self, transport, *, recipient: str, allowed_senders: tuple[str, ...],
                 handlers: dict[str, Callable[[dict], Any]],
                 ledger: ExecutionLedger | None = None):
        if not recipient:
            raise ValueError("recipient required")
        self.transport = transport
        self.recipient = recipient
        # Any connected agent/model/sub-agent can be added or removed at runtime.
        self.allowed_senders = set(allowed_senders or ())
        self.handlers = dict(handlers or {})
        self.ledger = ledger or ExecutionLedger()

    def add_sender(self, agent_id: str) -> None:
        if not agent_id:
            raise ValueError("agent_id required")
        self.allowed_senders.add(agent_id)

    def remove_sender(self, agent_id: str) -> bool:
        if agent_id in self.allowed_senders:
            self.allowed_senders.remove(agent_id); return True
        return False

    def add_handler(self, act: str, fn) -> None:
        if act not in ALLOWED_RUNTIME_ACTS or not callable(fn):
            raise ValueError("unsupported act or handler")
        self.handlers[act] = fn

    def remove_handler(self, act: str) -> bool:
        return self.handlers.pop(act, None) is not None

    def process(self, message: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(message, dict):
            return {"ok": False, "error": "BAD_MESSAGE"}
        sender = message.get("sender")
        act = message.get("act")
        mid = message.get("message_id")
        if sender not in self.allowed_senders:
            return {"ok": False, "error": "UNAUTHORISED_SENDER"}
        if message.get("recipient") != self.recipient:
            return {"ok": False, "error": "WRONG_RECIPIENT"}
        if act not in ALLOWED_RUNTIME_ACTS or act not in self.handlers:
            return {"ok": False, "error": "UNSUPPORTED_ACT"}
        if not isinstance(mid, str) or not mid:
            return {"ok": False, "error": "BAD_MESSAGE_ID"}
        execution_key = "exec:" + mid
        claim = self.ledger.claim(execution_key, mid)
        if not claim.get("claimed"):
            return {"ok": True, "duplicate": True, "status": claim.get("status"),
                    "message_id": mid, "evidence": claim.get("evidence")}
        try:
            result = self.handlers[act](message.get("payload") or {})
        except Exception as e:
            # Uncertain external side effects must not be blindly re-executed.
            self.ledger.complete(execution_key, "uncertain", "error:" + type(e).__name__)
            return {"ok": False, "error": "EXECUTION_UNCERTAIN", "message_id": mid}
        evidence = digest(result)
        self.ledger.complete(execution_key, "completed", evidence)
        ack = {"recipient": self.recipient}
        if message.get("signature"):
            ack["expected_signature"] = message["signature"]
        ack_result = self.transport.ack(mid, **ack)
        return {"ok": bool(ack_result.get("ok")), "duplicate": False, "message_id": mid,
                "evidence": evidence, "result": result, "ack": ack_result}


class CommHttpClient:
    """Minimal stdlib HTTPS client for the Agent-Bridge-Comm HTTP API."""
    def __init__(self, base_url: str, token: str, *, cafile: str | None = None, timeout: float = 15.0):
        if not base_url.startswith(("https://", "http://")) or not token:
            raise ValueError("base_url and token required")
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = float(timeout)
        self.context = ssl.create_default_context(cafile=cafile) if base_url.startswith("https://") else None

    def _call(self, method: str, path: str, body: Any = None) -> dict[str, Any]:
        data = None if body is None else json.dumps(body).encode("utf-8")
        headers = {"Authorization": "Bearer " + self.token, "Content-Type": "application/json"}
        req = urllib.request.Request(self.base_url + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=self.context) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                return json.loads(e.read().decode("utf-8"))
            except Exception:
                return {"ok": False, "error": "HTTP_%d" % e.code}

    def send(self, sender: str, recipient: str, act: str, payload: Any, **extra) -> dict[str, Any]:
        return self._call("POST", "/api/messages", {"sender": sender, "recipient": recipient,
                                                    "act": act, "payload": payload, **extra})

    def inbox(self, recipient: str) -> dict[str, Any]:
        return self._call("GET", "/api/inbox?recipient=" + recipient)

    def get(self, message_id: str) -> dict[str, Any]:
        return self._call("GET", "/api/message/" + message_id)

    def ack(self, message_id: str, recipient: str, **extra) -> dict[str, Any]:
        return self._call("POST", "/api/message/" + message_id + "/ack", {"recipient": recipient, **extra})
