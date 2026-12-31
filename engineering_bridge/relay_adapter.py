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
import math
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
from .network_poller import (verified_envelope, exact_ack_receipt, MAX_BATCH_SIZE,
                             strict_json_native)

MAX_PAYLOAD_CHARS = 400_000
MAX_RESPONSE_BYTES = 500_000
_ID = re.compile(r"[A-Za-z0-9_-]{1,100}", re.ASCII)


def _id(value):
    return type(value) is str and _ID.fullmatch(value) is not None


def _strict_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


def _finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("nonfinite JSON number")
    return number


def _reject_constant(value):
    raise ValueError("nonfinite JSON constant")


def _payload_error(envelope):
    try:
        if type(envelope) is not dict or not strict_json_native(envelope):
            return "INVALID_PAYLOAD"
        text = json.dumps(envelope, allow_nan=False)
        if len(text.encode("utf-8")) > MAX_PAYLOAD_CHARS:
            return "PAYLOAD_TOO_LARGE"
        if redact_secrets(text)[1] != 0:
            return "CREDENTIAL_PATTERN"
        return None
    except (TypeError, ValueError, RecursionError, UnicodeError, OverflowError):
        return "INVALID_PAYLOAD"


def _payload_ok(envelope):
    return _payload_error(envelope) is None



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
    data = json.dumps(payload, allow_nan=False).encode("utf-8")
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
        if (type(base_url) is not str or not base_url
                or any(ch.isspace() or ord(ch) < 0x21 or ord(ch) == 0x7f for ch in base_url)):
            raise ValueError("relay base_url must be https://")
        try:
            parsed = urllib.parse.urlsplit(base_url)
            port = parsed.port
            if (parsed.scheme != "https" or not parsed.hostname or parsed.username
                    or parsed.password or parsed.query or parsed.fragment
                    or (port is not None and not 1 <= port <= 65535)):
                raise ValueError("invalid endpoint")
        except ValueError:
            raise ValueError("relay base_url must be valid HTTPS without userinfo/query/fragment") from None
        if not isinstance(programme_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", programme_id):
            raise ValueError("invalid relay programme ID")
        self.base_url = base_url.rstrip("/")
        self.programme_id = programme_id
        self.token_env = token_env
        if (type(timeout_s) not in (int, float) or not math.isfinite(timeout_s)
                or not 0 < timeout_s <= 120):
            raise ValueError("relay timeout must be finite and between 0 and 120 seconds")
        self.timeout_s = float(timeout_s)
        self._env = env
        self._get = http_get
        self._post = http_post

    def _token(self) -> str:
        env = self._env if self._env is not None else os.environ
        token = env.get(self.token_env)
        return (token if type(token) is str and 0 < len(token) <= 256
                and token.isascii() and all(0x21 <= ord(ch) <= 0x7e for ch in token) else "")

    def _url(self, suffix: str) -> str:
        return f"{self.base_url}/v1/{self.programme_id}/{suffix}"

    def _headers(self) -> dict[str, str]:
        tok = self._token()
        h = {"Accept": "application/json"}
        if tok:
            h["Authorization"] = "Bearer " + tok
        return h

    def _result(self, status: int, body: str) -> tuple[bool, int, Any]:
        if type(status) is not int or not 100 <= status <= 599:
            return False, 0, {"error": "INVALID_HTTP_STATUS"}
        if status < 200:
            return False, status, {"error": "INCOMPLETE_HTTP_STATUS"}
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
            if type(body) is not str or not 0 < len(body.encode("utf-8")) <= MAX_RESPONSE_BYTES:
                raise ValueError("invalid response length")
            data = json.loads(body, object_pairs_hook=_strict_pairs,
                              parse_float=_finite_float, parse_constant=_reject_constant)
            if type(data) is not dict or not strict_json_native(data):
                raise ValueError("expected bounded JSON object")
            return True, status, data
        except (ValueError, TypeError, UnicodeError, RecursionError, OverflowError):
            return False, status, {"error": "MALFORMED_JSON"}

    @staticmethod
    def _response(ok, status, data):
        result = {"ok": ok, "status": status, "data": data}
        if not ok and type(data) is dict and data.get("retryable") is True:
            result["retryable"] = True
        return result

    def _submission_result(self, status, body, message_id):
        ok, status, data = self._result(status, body)
        if ok and (not _id(message_id) or data.get("message_id") != message_id
                   or type(data.get("duplicate")) is not bool):
            return {"ok": False, "status": status, "error": "UNCERTAIN_REPORT_RECEIPT"}
        return self._response(ok, status, data)

    # -- contract methods ----------------------------------------------------
    def submit_report(self, envelope: dict[str, Any]) -> dict[str, Any]:
        error = _payload_error(envelope)
        if error:
            return {"ok": False, "error": error}
        try:
            status, _h, body = self._post(self._url("reports"), self._headers(), envelope, self.timeout_s)
        except Exception:
            return {"ok": False, "error": "TRANSPORT_ERROR", "retryable": True}
        return self._submission_result(status, body, envelope.get("message_id"))

    def get_pending_report(self) -> dict[str, Any]:
        try:
            status, _h, body = self._get(self._url("reports/pending"), self._headers(), self.timeout_s)
        except Exception:
            return {"ok": False, "error": "TRANSPORT_ERROR", "retryable": True}
        ok, status, data = self._result(status, body)
        return self._response(ok, status, data)

    def submit_review(self, envelope: dict[str, Any]) -> dict[str, Any]:
        error = _payload_error(envelope)
        if error:
            return {"ok": False, "error": error}
        try:
            status, _h, body = self._post(self._url("reviews"), self._headers(), envelope, self.timeout_s)
        except Exception:
            return {"ok": False, "error": "TRANSPORT_ERROR", "retryable": True}
        return self._submission_result(status, body, envelope.get("message_id"))

    def get_pending_review(self) -> dict[str, Any]:
        try:
            status, _h, body = self._get(self._url("reviews/pending"), self._headers(), self.timeout_s)
        except Exception:
            return {"ok": False, "error": "TRANSPORT_ERROR", "retryable": True}
        ok, status, data = self._result(status, body)
        return self._response(ok, status, data)

    def acknowledge_message(self, message_id: str) -> dict[str, Any]:
        if not _id(message_id):
            return {"ok": False, "error": "BAD_REQUEST"}
        try:
            status, _h, body = self._post(self._url("ack"), self._headers(),
                                          {"message_id": message_id}, self.timeout_s)
        except Exception:
            return {"ok": False, "error": "TRANSPORT_ERROR", "retryable": True}
        ok, status, data = self._result(status, body)
        result = self._response(ok, status, data)
        if ok and not exact_ack_receipt(result, message_id):
            return {"ok": False, "status": status, "error": "UNCERTAIN_ACK_RECEIPT"}
        return result

    def get_cycle_status(self) -> dict[str, Any]:
        try:
            status, _h, body = self._get(self._url("status"), self._headers(), self.timeout_s)
        except Exception:
            return {"ok": False, "error": "TRANSPORT_ERROR", "retryable": True}
        ok, status, data = self._result(status, body)
        return self._response(ok, status, data)

    def get_checkpoint(self) -> dict[str, Any]:
        try:
            status, _h, body = self._get(self._url("checkpoint"), self._headers(), self.timeout_s)
        except Exception:
            return {"ok": False, "error": "TRANSPORT_ERROR", "retryable": True}
        ok, status, data = self._result(status, body)
        return self._response(ok, status, data)

    def cancel_cycle(self) -> dict[str, Any]:
        try:
            status, _h, body = self._post(self._url("cancel"), self._headers(), {}, self.timeout_s)
        except Exception:
            return {"ok": False, "error": "TRANSPORT_ERROR", "retryable": True}
        ok, status, data = self._result(status, body)
        return self._response(ok, status, data)


class RelayAdapter(Adapter):
    """Adapter façade so the engine can use a relay like any other transport."""

    kind = "relay"

    def __init__(self, client: RelayClient, name: str = "relay"):
        self.client = client
        self.name = name

    def capabilities(self) -> dict[str, Any]:
        return {"kind": self.kind, "name": self.name, "fully_automated": True,
                "live_tested": False, "cost": "free", "requires_credential": True,
                "credential_ref": self.client.token_env, "direction": "outbound_poll",
                "note": "outbound HTTPS polling; no inbound device connection"}

    def send(self, message: dict[str, Any]) -> AdapterReceipt:
        bad = AdapterReceipt(False, STATUS_BAD_REQUEST, self.name, provider="relay",
                             model="relay", detail="INVALID_REPORT_ENVELOPE")
        if (type(message) is not dict or not _id(message.get("message_id"))
                or not _id(message.get("cycle_id"))
                or message.get("programme_id", self.client.programme_id) != self.client.programme_id
                or message.get("kind") not in ("engineering_report", "relay_report")
                or type(message.get("body")) not in (str, dict) or not message["body"]
                or not strict_json_native(message["body"])):
            return bad
        envelope = {"message_id": message["message_id"],
                    "programme_id": self.client.programme_id,
                    "cycle_id": message["cycle_id"],
                    "idempotency_key": message.get("idempotency_key"),
                    "kind": message["kind"], "body": message["body"]}
        try:
            envelope["payload_sha256"] = sha256_hex(json.dumps(envelope["body"], sort_keys=True,
                                                                allow_nan=False))
        except (TypeError, ValueError, UnicodeError, RecursionError, OverflowError):
            return bad
        if not _payload_ok(envelope):
            return bad
        try:
            res = self.client.submit_report(envelope)
        except Exception:
            res = None
        if type(res) is not dict:
            return AdapterReceipt(False, STATUS_PROVIDER_UNAVAILABLE, self.name, provider="relay",
                                  model="relay", detail="UNCERTAIN_REPORT_RECEIPT")
        data = res.get("data")
        if (res.get("ok") is True and type(data) is dict
                and data.get("message_id") == envelope["message_id"]
                and type(data.get("duplicate")) is bool):
            return AdapterReceipt(True, STATUS_OK, self.name, provider="relay", model="relay",
                                  provider_message_id=envelope["message_id"], detail="submitted")
        if res.get("ok") is True:
            return AdapterReceipt(False, STATUS_PROVIDER_UNAVAILABLE, self.name, provider="relay",
                                  model="relay", detail="UNCERTAIN_REPORT_RECEIPT")
        err = res.get("error") or (data.get("error") if type(data) is dict else "")
        status = {"AUTH_REQUIRED": STATUS_AUTH_REQUIRED, "RATE_LIMITED": STATUS_RATE_LIMITED,
                  "BAD_REQUEST": STATUS_BAD_REQUEST, "PAYLOAD_TOO_LARGE": STATUS_BAD_REQUEST}.get(
                      err if type(err) is str else "", STATUS_PROVIDER_UNAVAILABLE)
        # The remote error text is not a trusted or redacted status message.
        return AdapterReceipt(False, status, self.name, provider="relay", model="relay",
                              detail=status, retryable=res.get("retryable") is True)

    def poll(self) -> list[InboundMessage]:
        try:
            res = self.client.get_pending_review()
        except Exception:
            return []
        if type(res) is not dict or res.get("ok") is not True:
            return []
        data = res.get("data")
        items = data.get("items") if type(data) is dict else None
        if type(items) is not list or len(items) > MAX_BATCH_SIZE:
            return []
        seen, duplicates = set(), set()
        for item in items:
            mid = item.get("message_id") if type(item) is dict else None
            if _id(mid):
                if mid in seen:
                    duplicates.add(mid)
                seen.add(mid)
        out = []
        for item in items:
            exact = verified_envelope(item, self.client.programme_id, "review")
            if exact is None or exact["message_id"] in duplicates:
                continue
            text = exact["body"]
            if type(text) is not str:
                text = json.dumps(text, sort_keys=True, allow_nan=False)
            # Never manufacture a digest over a truncated/redacted prefix.
            if redact_secrets(text)[1] != 0:
                continue
            out.append(InboundMessage(
                external_id=exact["message_id"], transport=self.name,
                sender=exact["sender"], body=text, received_at=float(exact["submitted_at"]),
                reply_to=exact["reply_to"], raw_sha256=sha256_hex(text),
                meta={"relay_message_id": exact["message_id"],
                      "programme_id": exact["programme_id"], "cycle_id": exact["cycle_id"],
                      "report_sha256": exact["report_sha256"]}))
        return out

    def ack(self, message_id: str) -> dict[str, Any]:
        if not _id(message_id):
            return {"ok": False, "error": "BAD_REQUEST"}
        try:
            result = self.client.acknowledge_message(message_id)
        except Exception:
            result = None
        if not exact_ack_receipt(result, message_id):
            return {"ok": False, "error": "UNCERTAIN_ACK_RECEIPT"}
        return result
