"""Remote relay adapter — outbound HTTPS polling, no inbound device connection.

A small provider-independent HTTP client contract. Pi only makes OUTBOUND
requests, so neither the iPad nor the phone needs a reachable address.

Contract (all JSON, authenticated with `Authorization: Bearer <token>`):

    POST {base}/v1/{programme}/reports                  body: report envelope
    GET  {base}/v1/{programme}/reports/pending
    POST {base}/v1/{programme}/reviews                  body: review envelope
    GET  {base}/v1/{programme}/reviews/pending
    POST {base}/v1/{programme}/ack                      body: {"message_id": "..."}
    GET  {base}/v1/{programme}/status
    GET  {base}/v1/{programme}/checkpoint
    POST {base}/v1/{programme}/cancel

Every outbound envelope carries the message_id (content-hash derived), the
programme_id, cycle_id, idempotency_key and the report sha256. A relay is
only a transport: the relay never executes instructions. Pi validates every
inbound review through security.validate_any_review, binds it to the latest
report (rejecting stale/duplicate/replayed reviews) and enforces all local
permissions, budgets and owner gates before anything runs.

This module implements the client side only (there is no server to call yet,
so it is qualified against an injected in-memory transport in tests).
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
import urllib.parse
from typing import Any, Callable

from .adapters import (Adapter, AdapterReceipt, InboundMessage,
                       STATUS_AUTH_REQUIRED, STATUS_BAD_REQUEST, STATUS_NOT_CONFIGURED,
                       STATUS_OK, STATUS_PROVIDER_UNAVAILABLE, STATUS_RATE_LIMITED)
from .security import redact_secrets
from .store import sha256_hex

MAX_PAYLOAD_CHARS = 400_000
MAX_RESPONSE_BYTES = 500_000


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _read_bounded(response):
    data = response.read(MAX_RESPONSE_BYTES + 1)
    if len(data) > MAX_RESPONSE_BYTES:
        raise OSError("response too large")
    return data.decode("utf-8", "strict")


def _open(req, timeout):
    # Never forward an authenticated request to a redirect target.
    return urllib.request.build_opener(_NoRedirect()).open(req, timeout=timeout)


def _default_get(url: str, headers: dict[str, str], timeout: float = 30.0):
    req = urllib.request.Request(url, method="GET", headers=headers)
    try:
        with _open(req, timeout) as r:
            return r.status, dict(r.headers), _read_bounded(r)
    except urllib.error.HTTPError as e:
        try:
            body = _read_bounded(e)
        except Exception:
            body = ""
        return e.code, dict(e.headers or {}), body
    except Exception as e:  # transport failure
        raise OSError(f"{type(e).__name__}") from e


def _default_post(url: str, headers: dict[str, str], payload: dict[str, Any], timeout: float = 30.0):
    data = json.dumps(payload, default=str).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": "application/json", **headers})
    try:
        with _open(req, timeout) as r:
            return r.status, dict(r.headers), _read_bounded(r)
    except urllib.error.HTTPError as e:
        try:
            body = _read_bounded(e)
        except Exception:
            body = ""
        return e.code, dict(e.headers or {}), body
    except Exception as e:
        raise OSError(f"{type(e).__name__}") from e


class RelayClient:
    """Outbound HTTPS client for a remote relay. Never logs the token."""

    def __init__(self, base_url: str, programme_id: str, *, token_env: str = "ENGINEERING_RELAY_TOKEN",
                 timeout_s: float = 30.0, env: dict[str, str] | None = None,
                 http_get: Callable = _default_get, http_post: Callable = _default_post):
        if not isinstance(base_url, str):
            raise ValueError("relay base_url must be https://")
        parsed = urllib.parse.urlsplit(base_url)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username
                or parsed.password or parsed.query or parsed.fragment):
            raise ValueError("relay base_url must be HTTPS without userinfo/query/fragment")
        if not isinstance(programme_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", programme_id):
            raise ValueError("invalid relay programme ID")
        self.base_url = base_url.rstrip("/")
        self.programme_id = programme_id
        self.token_env = token_env
        self.timeout_s = float(timeout_s)
        self._env = env
        self._get = http_get
        self._post = http_post

    def _token(self) -> str:
        env = self._env if self._env is not None else os.environ
        return (env.get(self.token_env) or "").strip()

    def _url(self, suffix: str) -> str:
        return f"{self.base_url}/v1/{self.programme_id}/{suffix}"

    def _headers(self) -> dict[str, str]:
        tok = self._token()
        h = {"Accept": "application/json"}
        if tok:
            h["Authorization"] = "Bearer " + tok
        return h

    def _result(self, status: int, body: str) -> tuple[bool, int, Any]:
        if 300 <= status < 400:
            return False, status, {"error": "REDIRECT_REFUSED"}
        if status in (401, 403):
            return False, status, {"error": "AUTH_REQUIRED"}
        if status == 404:
            return False, status, {"error": "NOT_FOUND"}
        if status == 429:
            return False, status, {"error": "RATE_LIMITED", "retryable": True}
        if status >= 500:
            return False, status, {"error": "RELAY_UNAVAILABLE", "retryable": True}
        if status >= 400:
            return False, status, {"error": "BAD_REQUEST"}
        try:
            return True, status, json.loads(body) if body.strip() else {}
        except ValueError:
            return False, status, {"error": "MALFORMED_JSON"}

    # -- contract methods ----------------------------------------------------
    def submit_report(self, envelope: dict[str, Any]) -> dict[str, Any]:
        if len(json.dumps(envelope, default=str).encode("utf-8")) > MAX_PAYLOAD_CHARS:
            return {"ok": False, "error": "PAYLOAD_TOO_LARGE"}
        try:
            status, _h, body = self._post(self._url("reports"), self._headers(), envelope, self.timeout_s)
        except OSError as e:
            return {"ok": False, "error": "TRANSPORT_ERROR", "detail": str(e), "retryable": True}
        ok, status, data = self._result(status, body)
        return {"ok": ok, "status": status, "data": data}

    def get_pending_report(self) -> dict[str, Any]:
        try:
            status, _h, body = self._get(self._url("reports/pending"), self._headers(), self.timeout_s)
        except OSError as e:
            return {"ok": False, "error": "TRANSPORT_ERROR", "detail": str(e), "retryable": True}
        ok, status, data = self._result(status, body)
        return {"ok": ok, "status": status, "data": data}

    def submit_review(self, envelope: dict[str, Any]) -> dict[str, Any]:
        if len(json.dumps(envelope, default=str).encode("utf-8")) > MAX_PAYLOAD_CHARS:
            return {"ok": False, "error": "PAYLOAD_TOO_LARGE"}
        try:
            status, _h, body = self._post(self._url("reviews"), self._headers(), envelope, self.timeout_s)
        except OSError as e:
            return {"ok": False, "error": "TRANSPORT_ERROR", "detail": str(e), "retryable": True}
        ok, status, data = self._result(status, body)
        return {"ok": ok, "status": status, "data": data}

    def get_pending_review(self) -> dict[str, Any]:
        try:
            status, _h, body = self._get(self._url("reviews/pending"), self._headers(), self.timeout_s)
        except OSError as e:
            return {"ok": False, "error": "TRANSPORT_ERROR", "detail": str(e), "retryable": True}
        ok, status, data = self._result(status, body)
        return {"ok": ok, "status": status, "data": data}

    def acknowledge_message(self, message_id: str) -> dict[str, Any]:
        try:
            status, _h, body = self._post(self._url("ack"), self._headers(),
                                          {"message_id": message_id}, self.timeout_s)
        except OSError as e:
            return {"ok": False, "error": "TRANSPORT_ERROR", "detail": str(e), "retryable": True}
        ok, status, data = self._result(status, body)
        return {"ok": ok, "status": status, "data": data}

    def get_cycle_status(self) -> dict[str, Any]:
        try:
            status, _h, body = self._get(self._url("status"), self._headers(), self.timeout_s)
        except OSError as e:
            return {"ok": False, "error": "TRANSPORT_ERROR", "detail": str(e), "retryable": True}
        ok, status, data = self._result(status, body)
        return {"ok": ok, "status": status, "data": data}

    def get_checkpoint(self) -> dict[str, Any]:
        try:
            status, _h, body = self._get(self._url("checkpoint"), self._headers(), self.timeout_s)
        except OSError as e:
            return {"ok": False, "error": "TRANSPORT_ERROR", "detail": str(e), "retryable": True}
        ok, status, data = self._result(status, body)
        return {"ok": ok, "status": status, "data": data}

    def cancel_cycle(self) -> dict[str, Any]:
        try:
            status, _h, body = self._post(self._url("cancel"), self._headers(), {}, self.timeout_s)
        except OSError as e:
            return {"ok": False, "error": "TRANSPORT_ERROR", "detail": str(e), "retryable": True}
        ok, status, data = self._result(status, body)
        return {"ok": ok, "status": status, "data": data}


class RelayAdapter(Adapter):
    """Adapter façade so the engine can use a relay like any other transport."""

    kind = "relay"

    def __init__(self, client: RelayClient, name: str = "relay"):
        self.client = client
        self.name = name
        self._pending_ack: list[str] = []
        self._inbox: list[InboundMessage] = []

    def capabilities(self) -> dict[str, Any]:
        return {"kind": self.kind, "name": self.name, "fully_automated": True,
                "live_tested": False, "cost": "free", "requires_credential": True,
                "credential_ref": self.client.token_env, "direction": "outbound_poll",
                "note": "outbound HTTPS polling; no inbound device connection"}

    def send(self, message: dict[str, Any]) -> AdapterReceipt:
        envelope = {"message_id": message.get("message_id"),
                    "programme_id": self.client.programme_id,
                    "cycle_id": message.get("cycle_id"),
                    "idempotency_key": message.get("idempotency_key"),
                    "kind": message.get("kind"),
                    "body": message.get("body")}
        envelope["payload_sha256"] = sha256_hex(json.dumps(envelope.get("body"), default=str, sort_keys=True))
        res = self.client.submit_report(envelope)
        if res.get("ok"):
            return AdapterReceipt(True, STATUS_OK, self.name, provider="relay", model="relay",
                                  provider_message_id=str((res.get("data") or {}).get("message_id") or ""),
                                  detail="submitted")
        err = res.get("error") or (res.get("data") or {}).get("error") or ""
        status = {"AUTH_REQUIRED": STATUS_AUTH_REQUIRED, "RATE_LIMITED": STATUS_RATE_LIMITED,
                  "BAD_REQUEST": STATUS_BAD_REQUEST, "PAYLOAD_TOO_LARGE": STATUS_BAD_REQUEST}.get(err, STATUS_PROVIDER_UNAVAILABLE)
        return AdapterReceipt(False, status, self.name, provider="relay", model="relay",
                              detail=err, retryable=bool(res.get("retryable")))

    def poll(self) -> list[InboundMessage]:
        res = self.client.get_pending_review()
        if not res.get("ok"):
            return []
        items = (res.get("data") or {}).get("items") or []
        out = list(self._inbox)
        self._inbox = []
        for item in items[:20]:
            if not isinstance(item, dict):
                continue
            text = item.get("body")
            if not isinstance(text, str):
                text = json.dumps(text, default=str)
            text, _ = redact_secrets(text[:MAX_PAYLOAD_CHARS])
            out.append(InboundMessage(
                external_id=str(item.get("message_id") or ("relay:" + sha256_hex(text)[:20])),
                transport=self.name, sender=str(item.get("sender") or "relay-reviewer"),
                body=text, received_at=float(item.get("submitted_at") or 0.0),
                reply_to=str(item.get("reply_to") or ""), raw_sha256=sha256_hex(text),
                meta={"relay_message_id": item.get("message_id"),
                      "programme_id": item.get("programme_id"), "cycle_id": item.get("cycle_id")}))
            self._pending_ack.append(str(item.get("message_id") or ""))
        return out

    def ack(self, message_id: str) -> dict[str, Any]:
        return self.client.acknowledge_message(message_id)
