"""Authenticated, versioned cross-repository contract transport (stdlib only).

Implements signed request/response envelopes over a real HTTP loopback service,
with strict schema/version checks, HMAC authentication, timestamp window,
nonce replay guard, bounded body size, timeouts and evidence digests. This is
the transport contract used between canonical repositories; callers remain
responsible for their domain operation and authorization.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import json
import time
import uuid
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable

CONTRACT_SCHEMA = "aetherius.repository-contract/v1"
MAX_BODY = 1_000_000
CLOCK_SKEW_S = 60.0


class ContractError(ValueError):
    pass


class ContractAuthError(ContractError):
    pass


class ContractReplayError(ContractError):
    pass


class ContractTimeoutError(ContractError):
    pass


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


def _digest(value: Any) -> str:
    return "sha256:" + hashlib.sha256(_canonical(value)).hexdigest()


def _sign(secret: bytes, value: Any) -> str:
    return hmac.new(secret, _canonical(value), hashlib.sha256).hexdigest()


@dataclass(frozen=True)
class ContractEnvelope:
    kind: str
    source_repo: str
    target_repo: str
    operation: str
    payload: dict[str, Any]
    request_id: str
    issued_at: float
    nonce: str
    timeout_ms: int
    reply_to: str | None = None
    error: str | None = None

    def body(self) -> dict[str, Any]:
        return {
            "schema": CONTRACT_SCHEMA, "kind": self.kind,
            "source_repo": self.source_repo, "target_repo": self.target_repo,
            "operation": self.operation, "payload": self.payload,
            "request_id": self.request_id, "issued_at": self.issued_at,
            "nonce": self.nonce, "timeout_ms": self.timeout_ms,
            "reply_to": self.reply_to, "error": self.error,
        }


class ContractSigner:
    def __init__(self, secret: bytes):
        if not isinstance(secret, (bytes, bytearray)) or len(secret) < 16:
            raise ContractError("contract secret must be at least 16 bytes")
        self._secret = bytes(secret)

    def signed(self, environment: ContractEnvelope) -> dict[str, Any]:
        body = environment.body()
        return {"body": body, "signature": _sign(self._secret, body),
                "body_digest": _digest(body)}

    def verify(self, message: Any, *, expected_kind: str | None = None,
               expected_target: str | None = None) -> ContractEnvelope:
        if not isinstance(message, dict) or not isinstance(message.get("body"), dict):
            raise ContractError("envelope body required")
        body = message["body"]
        if body.get("schema") != CONTRACT_SCHEMA:
            raise ContractError("unsupported contract schema")
        sig = message.get("signature")
        if not isinstance(sig, str) or not hmac.compare_digest(sig, _sign(self._secret, body)):
            raise ContractAuthError("contract signature mismatch")
        if message.get("body_digest") != _digest(body):
            raise ContractAuthError("contract body digest mismatch")
        if expected_kind is not None and body.get("kind") != expected_kind:
            raise ContractError("unexpected envelope kind")
        if expected_target is not None and body.get("target_repo") != expected_target:
            raise ContractError("unexpected target repository")
        for key in ("source_repo", "target_repo", "operation", "request_id", "nonce"):
            if not isinstance(body.get(key), str) or not body[key]:
                raise ContractError("missing " + key)
        if not isinstance(body.get("payload"), dict):
            raise ContractError("payload must be object")
        if isinstance(body.get("issued_at"), bool) or not isinstance(body.get("issued_at"), (int, float)):
            raise ContractError("issued_at required")
        if isinstance(body.get("timeout_ms"), bool) or not isinstance(body.get("timeout_ms"), int) or not 1 <= body["timeout_ms"] <= 120000:
            raise ContractError("timeout_ms must be 1..120000")
        return ContractEnvelope(**{k: body.get(k) for k in (
            "kind", "source_repo", "target_repo", "operation", "payload", "request_id",
            "issued_at", "nonce", "timeout_ms", "reply_to", "error")})


class ReplayGuard:
    def __init__(self, window_s: float = CLOCK_SKEW_S, max_entries: int = 4096):
        self.window_s = float(window_s)
        self.max_entries = int(max_entries)
        self.seen: dict[str, float] = {}

    def check_and_remember(self, nonce: str, issued_at: float, now: float | None = None) -> None:
        now = time.time() if now is None else now
        if abs(now - float(issued_at)) > self.window_s:
            raise ContractAuthError("contract timestamp outside allowed window")
        self.seen = {n: t for n, t in self.seen.items() if now - t <= self.window_s}
        if nonce in self.seen:
            raise ContractReplayError("contract nonce replayed")
        if len(self.seen) >= self.max_entries:
            oldest = min(self.seen, key=self.seen.get)
            del self.seen[oldest]
        self.seen[nonce] = now


class RepositoryContractServer:
    def __init__(self, repo_id: str, secret: bytes, handlers: dict[str, Callable[[ContractEnvelope], Any]],
                 *, host: str = "127.0.0.1", port: int = 0):
        if not repo_id or not handlers:
            raise ContractError("repo_id and handlers required")
        self.repo_id = repo_id
        self.signer = ContractSigner(secret)
        self.handlers = dict(handlers)
        self.replay = ReplayGuard()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, status: int, payload: dict[str, Any]) -> None:
                raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                if self.path == "/health":
                    self._send(200, {"ok": True, "repo": outer.repo_id, "schema": CONTRACT_SCHEMA})
                else:
                    self._send(404, {"ok": False, "error": "not_found"})

            def do_POST(self):
                if self.path != "/contracts/v1/invoke":
                    return self._send(404, {"ok": False, "error": "not_found"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    return self._send(400, {"ok": False, "error": "bad_length"})
                if length <= 0 or length > MAX_BODY:
                    return self._send(413 if length > MAX_BODY else 400, {"ok": False, "error": "bad_body_size"})
                try:
                    message = json.loads(self.rfile.read(length).decode("utf-8"))
                    envelope = outer.signer.verify(message, expected_kind="request", expected_target=outer.repo_id)
                    outer.replay.check_and_remember(envelope.nonce, envelope.issued_at)
                    handler = outer.handlers.get(envelope.operation)
                    if handler is None:
                        raise ContractError("unknown operation")
                    result = handler(envelope)
                    if not isinstance(result, dict):
                        result = {"value": result}
                    response = ContractEnvelope("response", outer.repo_id, envelope.source_repo,
                                                envelope.operation, result, envelope.request_id,
                                                time.time(), uuid.uuid4().hex, envelope.timeout_ms,
                                                reply_to=envelope.nonce)
                    return self._send(200, {"ok": True, **outer.signer.signed(response),
                                            "request_digest": _digest(envelope.body())})
                except ContractReplayError as exc:
                    return self._send(409, {"ok": False, "error": str(exc)})
                except ContractAuthError as exc:
                    return self._send(401, {"ok": False, "error": str(exc)})
                except ContractError as exc:
                    return self._send(400, {"ok": False, "error": str(exc)})
                except Exception as exc:
                    return self._send(500, {"ok": False, "error": "handler_failure:" + type(exc).__name__})

        self.server = ThreadingHTTPServer((host, port), Handler)
        self.thread = None

    def start(self) -> "RepositoryContractServer":
        import threading
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        return self

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    @property
    def url(self) -> str:
        host, port = self.server.server_address[:2]
        return "http://%s:%d" % (host, port)


class RepositoryContractClient:
    def __init__(self, source_repo: str, target_repo: str, base_url: str, secret: bytes,
                 *, timeout_s: float = 5.0):
        if not source_repo or not target_repo or not base_url.startswith(("http://", "https://")):
            raise ContractError("source/target repo and http(s) base_url required")
        self.source_repo = source_repo
        self.target_repo = target_repo
        self.base_url = base_url.rstrip("/")
        self.signer = ContractSigner(secret)
        self.timeout_s = float(timeout_s)

    def invoke(self, operation: str, payload: dict[str, Any], *, timeout_ms: int = 5000) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ContractError("payload must be object")
        envelope = ContractEnvelope("request", self.source_repo, self.target_repo, operation,
                                    payload, uuid.uuid4().hex, time.time(), uuid.uuid4().hex, int(timeout_ms))
        wire = self.signer.signed(envelope)
        req = urllib.request.Request(self.base_url + "/contracts/v1/invoke",
                                     data=json.dumps(wire, sort_keys=True, separators=(",", ":")).encode("utf-8"),
                                     headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=max(0.001, min(self.timeout_s, timeout_ms / 1000.0))) as resp:
                raw = json.loads(resp.read(MAX_BODY + 1).decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try:
                detail = json.loads(exc.read(20000).decode("utf-8")).get("error", "http_error")
            except Exception:
                detail = "http_error"
            raise ContractError("remote rejected request (HTTP %d: %s)" % (exc.code, detail)) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ContractTimeoutError("contract transport failure: " + type(exc).__name__) from exc
        if not isinstance(raw, dict) or raw.get("ok") is not True:
            raise ContractError("remote returned failure")
        response = self.signer.verify(raw, expected_kind="response", expected_target=self.source_repo)
        if response.request_id != envelope.request_id or response.reply_to != envelope.nonce:
            raise ContractAuthError("response correlation mismatch")
        if response.operation != operation:
            raise ContractError("response operation mismatch")
        return {"envelope": response, "request_digest": _digest(envelope.body()),
                "response_digest": _digest(response.body()),
                "evidence_digest": _digest({"request": envelope.body(), "response": response.body()})}


__all__ = ["CONTRACT_SCHEMA", "ContractError", "ContractAuthError", "ContractReplayError",
           "ContractTimeoutError", "ContractEnvelope", "ContractSigner", "ReplayGuard",
           "RepositoryContractServer", "RepositoryContractClient"]
