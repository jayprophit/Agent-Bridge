"""GitHub-backed communication transport (contract-compatible with RelayClient).

Uses GitHub Issues as the durable queue so no additional hosting is needed.
Each message is one issue, labelled:

    engineering-bridge  (channel marker, always)
    eb-report           outbound engineering report from Pi
    eb-review           inbound reviewer reply
    eb-ack              set on an issue once the consumer has acknowledged it
    eb-state            single state/checkpoint/control issue

Message body = an HTML marker line `<!-- eb-id:<message_id> -->` plus the JSON
envelope. Idempotency: submitting the same message_id twice finds the existing
matching open or closed issue with identical payload instead of creating another.
Incomplete enumeration prevents any mutation; issue API access is not cryptographic
authentication and the same-client lock is not a distributed transaction. Replay protection lives
in the bridge (inbound dedupe + latest-report binding); the queue is a
transport only and never executes instructions.

No token is ever stored, logged or returned; the token is read from the
environment variable named by token_env at call time.

The default `request` callable performs HTTPS against api.github.com with
urllib; tests inject an in-memory transport implementing the same REST calls.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

from .adapters import (Adapter, AdapterReceipt, InboundMessage,
                       STATUS_AUTH_REQUIRED, STATUS_BAD_REQUEST, STATUS_NOT_CONFIGURED,
                       STATUS_OK, STATUS_PROVIDER_UNAVAILABLE, STATUS_RATE_LIMITED)
from .security import redact_secrets
from .store import sha256_hex

API = "https://api.github.com"
LABEL_CHANNEL = "engineering-bridge"
LABEL_REPORT = "eb-report"
LABEL_REVIEW = "eb-review"
LABEL_ACK = "eb-ack"
LABEL_STATE = "eb-state"
MAX_BODY_CHARS = 60_000  # GitHub issue body limit is 65,536
MAX_RESPONSE_BYTES = 8 * 1024 * 1024
MAX_PAGES = 20
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", re.ASCII)
_REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}", re.ASCII)


class _LookupError(Exception):
    """Distinguish unavailable/ambiguous enumeration from a known empty list."""

    def __init__(self, result):
        self.result = result
        super().__init__(result.get("error", "QUEUE_LOOKUP_FAILED"))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Do not forward the GitHub credential or a mutation to another URL.
        return None


def _valid_id(value):
    return type(value) is str and _ID.fullmatch(value) is not None


def _strict_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError("nonfinite JSON value")


def _json_loads(value):
    return json.loads(value, object_pairs_hook=_strict_object,
                      parse_constant=_reject_constant)


def _canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


def _issue_number(issue):
    value = issue.get("number")
    if type(value) is not int or value <= 0:
        raise _LookupError({"ok": False, "error": "INVALID_ISSUE_NUMBER"})
    return value


def _labels(issue):
    raw = issue.get("labels", [])
    if type(raw) is not list or any(type(l) is not dict or type(l.get("name")) is not str for l in raw):
        raise _LookupError({"ok": False, "error": "INVALID_ISSUE_LABELS"})
    return {l["name"] for l in raw}


def _issue_envelope(issue, kind):
    """The exact leading marker and fenced JSON must agree on identity."""
    body = issue.get("body")
    if type(body) is not str:
        return None
    # Allow CRLF used by external editors, but not marker text in the payload.
    lines = body.replace("\r\n", "\n").split("\n")
    prefix = f"<!-- eb-{kind}:"
    if not lines[0].startswith(prefix):
        return None
    if len(body) > MAX_BODY_CHARS:
        raise _LookupError({"ok": False, "error": "INVALID_ISSUE_ENVELOPE"})
    mid = lines[0][len(prefix):-4] if lines[0].endswith(" -->") else ""
    if not _valid_id(mid) or len(lines) < 4 or lines[1] != "```json" or lines[-1] != "```":
        raise _LookupError({"ok": False, "error": "INVALID_ISSUE_ENVELOPE"})
    try:
        env = _json_loads("\n".join(lines[2:-1]))
    except (ValueError, RecursionError):
        raise _LookupError({"ok": False, "error": "INVALID_ISSUE_ENVELOPE"}) from None
    if type(env) is not dict or env.get("message_id") != mid:
        raise _LookupError({"ok": False, "error": "INVALID_ISSUE_ENVELOPE"})
    return mid, env


def _default_request(method: str, url: str, headers: dict[str, str],
                     payload: dict[str, Any] | None, timeout: float) -> tuple[int, dict[str, str], str]:
    data = json.dumps(payload, default=str).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.build_opener(_NoRedirect()).open(req, timeout=timeout) as r:
            body = r.read(MAX_RESPONSE_BYTES + 1)
            if len(body) > MAX_RESPONSE_BYTES:
                raise OSError("response exceeds bounded size")
            return r.status, dict(r.headers), body.decode("utf-8")
    except urllib.error.HTTPError as e:
        try:
            body = e.read(MAX_RESPONSE_BYTES).decode("utf-8", "replace")
        except Exception:
            body = ""
        return e.code, dict(e.headers or {}), body
    except Exception as e:
        raise OSError(f"{type(e).__name__}") from e


def _marker(kind: str, message_id: str) -> str:
    return f"<!-- eb-{kind}:{message_id} -->"


class GitHubQueueClient:
    """Same eight operations as RelayClient, backed by GitHub Issues."""

    def __init__(self, repo: str, *, token_env: str = "GITHUB_TOKEN",
                 api: str = API, timeout_s: float = 30.0,
                 env: dict[str, str] | None = None,
                 request: Callable = _default_request):
        if type(repo) is not str or not _REPO.fullmatch(repo) or repo.split("/")[1] in (".", ".."):
            raise ValueError("repo must be 'owner/name'")
        parts = urllib.parse.urlsplit(api)
        if (parts.scheme != "https" or not parts.hostname or parts.username is not None
                or parts.password is not None or parts.query or parts.fragment
                or any(p in (".", "..") for p in parts.path.split("/"))):
            raise ValueError("api base must be a credential-free HTTPS endpoint")
        self.repo = repo
        self.token_env = token_env
        self.api = api.rstrip("/")
        self.timeout_s = float(timeout_s)
        self._env = env
        self._request = request
        # Serializes lookup/write within this client only, not across hosts.
        self._mutation_lock = threading.RLock()

    # -- plumbing ------------------------------------------------------------
    def _token(self) -> str:
        env = self._env if self._env is not None else os.environ
        return (env.get(self.token_env) or "").strip()

    def _headers(self) -> dict[str, str]:
        h = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
             "User-Agent": "agent-bridge-engineering-queue"}
        tok = self._token()
        if tok:
            h["Authorization"] = "Bearer " + tok
        return h

    def _call(self, method: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        if not self._token():
            return {"ok": False, "error": "NO_CREDENTIAL_REF"}
        url = self.api + path
        try:
            status, hdrs, body = self._request(method, url, self._headers(), payload, self.timeout_s)
        except (OSError, UnicodeError, ValueError):
            return {"ok": False, "error": "TRANSPORT_ERROR", "retryable": True}
        low = {str(k).lower(): v for k, v in (hdrs or {}).items()}
        if status == 429 or (status == 403 and str(low.get("x-ratelimit-remaining", "")) == "0"):
            return {"ok": False, "error": "RATE_LIMITED", "retryable": True,
                    "reset": low.get("x-ratelimit-reset")}
        if status in (401, 403):
            return {"ok": False, "error": "AUTH_REQUIRED"}
        if status == 404:
            return {"ok": False, "error": "NOT_FOUND"}
        if status >= 500:
            return {"ok": False, "error": "RELAY_UNAVAILABLE", "retryable": True}
        if not 200 <= status < 300:
            return {"ok": False, "error": "BAD_REQUEST", "status": status}
        try:
            data = _json_loads(body) if body.strip() else {}
        except (ValueError, RecursionError):
            return {"ok": False, "error": "MALFORMED_JSON"}
        return {"ok": True, "status": status, "data": data,
                "has_next": bool(re.search(r'rel\s*=\s*"next"', str(low.get("link", ""))))}

    def _list_issues(self, labels: list[str], state: str = "open") -> list[dict[str, Any]]:
        items = []
        seen = set()
        for page in range(1, MAX_PAGES + 1):
            q = (f"/repos/{self.repo}/issues?labels={','.join(labels)}"
                 f"&state={state}&per_page=100&page={page}")
            res = self._call("GET", q)
            if not res.get("ok"):
                raise _LookupError(res)
            data = res["data"]
            if type(data) is not list or len(data) > 100:
                raise _LookupError({"ok": False, "error": "INVALID_ISSUE_LIST"})
            for issue in data:
                if type(issue) is not dict:
                    raise _LookupError({"ok": False, "error": "INVALID_ISSUE_LIST"})
                number = _issue_number(issue)
                if number in seen:
                    raise _LookupError({"ok": False, "error": "UNSTABLE_ISSUE_PAGINATION"})
                seen.add(number)
                if "pull_request" not in issue:
                    if not set(labels).issubset(_labels(issue)):
                        raise _LookupError({"ok": False, "error": "UNEXPECTED_ISSUE_LABELS"})
                    items.append(issue)
            if len(data) < 100 and not res.get("has_next"):
                return items
        # A bounded/incomplete search is never proof a message does not exist.
        raise _LookupError({"ok": False, "error": "ISSUE_PAGE_LIMIT"})

    def _find_by_marker(self, kind: str, message_id: str, label: str,
                        state: str = "open") -> dict[str, Any] | None:
        marker = _marker(kind, message_id)
        found = []
        for issue in self._list_issues([LABEL_CHANNEL, label], state):
            body = issue.get("body")
            # Only the exact leading line is an identity claim.
            if type(body) is str and body.splitlines() and body.splitlines()[0] == marker:
                parsed = _issue_envelope(issue, kind)
                if parsed is None or parsed[0] != message_id:
                    raise _LookupError({"ok": False, "error": "INVALID_ISSUE_ENVELOPE"})
                found.append(issue)
        if len(found) > 1:
            raise _LookupError({"ok": False, "error": "AMBIGUOUS_MESSAGE_ID"})
        return found[0] if found else None

    def _post_message(self, kind: str, label: str, message_id: str, envelope: dict[str, Any]) -> dict[str, Any]:
        if not _valid_id(message_id) or type(envelope) is not dict or envelope.get("message_id") != message_id:
            return {"ok": False, "error": "INVALID_MESSAGE_ID"}
        try:
            serialized = _canonical(envelope)
        except (TypeError, ValueError, RecursionError, UnicodeError):
            return {"ok": False, "error": "INVALID_ISSUE_ENVELOPE"}
        body = f"{_marker(kind, message_id)}\n```json\n{serialized}\n```"
        if len(body) > MAX_BODY_CHARS:
            return {"ok": False, "error": "PAYLOAD_TOO_LARGE"}
        with self._mutation_lock:
            try:
                # Closed history must prevent blind recreation on retry.
                existing = self._find_by_marker(kind, message_id, label, "all")
                if existing is not None:
                    parsed = _issue_envelope(existing, kind)
                    if _canonical(parsed[1]) != serialized:
                        return {"ok": False, "error": "MESSAGE_ID_CONFLICT"}
                    return {"ok": True, "duplicate": True,
                            "data": {"message_id": message_id, "issue": _issue_number(existing)}}
            except _LookupError as e:
                return e.result
            res = self._call("POST", f"/repos/{self.repo}/issues", {
                "title": f"[{kind}] {message_id}"[:240], "body": body,
                "labels": [LABEL_CHANNEL, label]})
            if not res.get("ok"):
                return res
            try:
                issue = res["data"]
                parsed = _issue_envelope(issue, kind) if type(issue) is dict else None
                if (parsed is None or parsed[0] != message_id
                        or _canonical(parsed[1]) != serialized):
                    return {"ok": False, "error": "CREATE_RECEIPT_UNCERTAIN"}
                num = _issue_number(issue)
            except (_LookupError, ValueError, RecursionError, TypeError):
                return {"ok": False, "error": "CREATE_RECEIPT_UNCERTAIN"}
            return {"ok": True, "duplicate": False,
                    "data": {"message_id": message_id, "issue": num}}

    def _pending(self, kind: str, label: str) -> dict[str, Any]:
        items: list[dict[str, Any]] = []
        seen = set()
        try:
            for issue in self._list_issues([LABEL_CHANNEL, label]):
                if LABEL_ACK in _labels(issue):
                    continue
                parsed = _issue_envelope(issue, kind)
                if parsed is None:
                    continue
                mid, payload = parsed
                if mid in seen:
                    return {"ok": False, "error": "AMBIGUOUS_MESSAGE_ID"}
                seen.add(mid)
                items.append({"message_id": mid, "issue": _issue_number(issue),
                              "raw": redact_secrets(issue["body"])[0], "envelope": payload,
                              "submitted_at": issue.get("created_at") or ""})
        except _LookupError as e:
            return e.result
        return {"ok": True, "data": {"items": items}}

    # -- contract methods ----------------------------------------------------
    def submit_report(self, envelope: dict[str, Any]) -> dict[str, Any]:
        return self._post_message("report", LABEL_REPORT, (envelope.get("message_id") if type(envelope) is dict else None), envelope)

    def get_pending_report(self) -> dict[str, Any]:
        return self._pending("report", LABEL_REPORT)

    def submit_review(self, envelope: dict[str, Any]) -> dict[str, Any]:
        return self._post_message("review", LABEL_REVIEW, (envelope.get("message_id") if type(envelope) is dict else None), envelope)

    def get_pending_review(self) -> dict[str, Any]:
        return self._pending("review", LABEL_REVIEW)

    def acknowledge_message(self, message_id: str) -> dict[str, Any]:
        if not _valid_id(message_id):
            return {"ok": False, "error": "INVALID_MESSAGE_ID"}
        with self._mutation_lock:
            try:
                matches = [issue for kind, label in (("review", LABEL_REVIEW), ("report", LABEL_REPORT))
                           if (issue := self._find_by_marker(kind, message_id, label)) is not None]
                if len(matches) > 1:
                    return {"ok": False, "error": "AMBIGUOUS_MESSAGE_ID"}
                if not matches:
                    return {"ok": True, "data": {"issue": None, "noop": True}}
                issue = matches[0]
                num = _issue_number(issue)
                if LABEL_ACK not in _labels(issue):
                    r1 = self._call("POST", f"/repos/{self.repo}/issues/{num}/labels",
                                    {"labels": [LABEL_ACK]})
                    if not r1.get("ok"):
                        return r1
                    receipt = r1.get("data")
                    if type(receipt) is list:
                        names = _labels({"labels": receipt})
                    elif type(receipt) is dict and _issue_number(receipt) == num:
                        names = _labels(receipt)
                    else:
                        return {"ok": False, "error": "ACK_LABEL_RECEIPT_UNCERTAIN"}
                    if LABEL_ACK not in names:
                        return {"ok": False, "error": "ACK_LABEL_RECEIPT_UNCERTAIN"}
                # If a prior label succeeded but close failed, only retry close.
                r2 = self._call("PATCH", f"/repos/{self.repo}/issues/{num}", {"state": "closed"})
                if not r2.get("ok"):
                    return r2
                data = r2.get("data")
                if (type(data) is not dict or _issue_number(data) != num
                        or data.get("state") != "closed" or LABEL_ACK not in _labels(data)):
                    return {"ok": False, "error": "ACK_RECEIPT_UNCERTAIN"}
                return {"ok": True, "data": {"issue": num}}
            except _LookupError as e:
                return e.result

    def _state_issue(self) -> dict[str, Any] | None:
        issues = self._list_issues([LABEL_CHANNEL, LABEL_STATE])
        if len(issues) > 1:
            raise _LookupError({"ok": False, "error": "AMBIGUOUS_STATE_ISSUE"})
        return issues[0] if issues else None

    def get_cycle_status(self) -> dict[str, Any]:
        try:
            issue = self._state_issue()
        except _LookupError as e:
            return e.result
        if not issue:
            return {"ok": True, "data": {"status": "unknown", "issue": None}}
        return {"ok": True, "data": {"status": "state", "issue": _issue_number(issue),
                                     "body": issue.get("body") or ""}}

    def get_checkpoint(self) -> dict[str, Any]:
        return self.get_cycle_status()

    def cancel_cycle(self) -> dict[str, Any]:
        with self._mutation_lock:
            try:
                issue = self._state_issue()
            except _LookupError as e:
                return e.result
            payload = {"cancel": True, "ts": time.time()}
            if issue:
                res = self._call("PATCH", f"/repos/{self.repo}/issues/{_issue_number(issue)}",
                                 {"body": json.dumps(payload)})
            else:
                res = self._call("POST", f"/repos/{self.repo}/issues",
                                 {"title": "[eb-state] control", "body": json.dumps(payload),
                                  "labels": [LABEL_CHANNEL, LABEL_STATE]})
            if not res.get("ok"):
                return res
            receipt = res.get("data")
            try:
                if (type(receipt) is not dict or (issue and _issue_number(receipt) != _issue_number(issue))
                        or _issue_number(receipt) <= 0
                        or not {LABEL_CHANNEL, LABEL_STATE}.issubset(_labels(receipt))
                        or _json_loads(receipt.get("body", "")) != payload):
                    return {"ok": False, "error": "CONTROL_RECEIPT_UNCERTAIN"}
            except (ValueError, TypeError, RecursionError, _LookupError):
                return {"ok": False, "error": "CONTROL_RECEIPT_UNCERTAIN"}
            return {"ok": True, "data": payload}


class GitHubQueueAdapter(Adapter):
    """Adapter façade for the engine (same shape as RelayAdapter)."""

    kind = "github_queue_relay"

    def __init__(self, client: GitHubQueueClient, name: str = "github"):
        self.client = client
        self.name = name
        self._inbox: list[InboundMessage] = []
        self.last_poll_status = "NOT_POLLED"

    def capabilities(self) -> dict[str, Any]:
        return {"kind": self.kind, "name": self.name, "fully_automated": True,
                "live_tested": False, "cost": "free", "requires_credential": True,
                "credential_ref": self.client.token_env, "repo": self.client.repo,
                "direction": "outbound_poll", "note": "GitHub Issues queue; no inbound device connection"}

    def send(self, message: dict[str, Any]) -> AdapterReceipt:
        envelope = {"message_id": message.get("message_id"),
                    "cycle_id": message.get("cycle_id"),
                    "idempotency_key": message.get("idempotency_key"),
                    "kind": message.get("kind"), "body": message.get("body")}
        res = self.client.submit_report(envelope)
        if res.get("ok"):
            return AdapterReceipt(True, STATUS_OK, self.name, provider="github", model="issue-queue",
                                  provider_message_id=str((res.get("data") or {}).get("issue") or ""),
                                  detail="duplicate" if res.get("duplicate") else "created")
        err = res.get("error") or ""
        status = {"NO_CREDENTIAL_REF": STATUS_NOT_CONFIGURED, "AUTH_REQUIRED": STATUS_AUTH_REQUIRED,
                  "RATE_LIMITED": STATUS_RATE_LIMITED, "PAYLOAD_TOO_LARGE": STATUS_BAD_REQUEST}.get(err, STATUS_PROVIDER_UNAVAILABLE)
        return AdapterReceipt(False, status, self.name, provider="github", model="issue-queue",
                              detail=err, retryable=bool(res.get("retryable")))

    def poll(self) -> list[InboundMessage]:
        res = self.client.get_pending_review()
        if not res.get("ok"):
            self.last_poll_status = "UNAVAILABLE"
            return []
        self.last_poll_status = "OK"
        out = list(self._inbox)
        self._inbox = []
        for item in (res.get("data") or {}).get("items", [])[:20]:
            env = item.get("envelope")
            if isinstance(env, dict):
                body_obj = env.get("body", env)
                text = body_obj if isinstance(body_obj, str) else json.dumps(body_obj, default=str)
            else:
                text = str(item.get("raw") or "")
            text, _ = redact_secrets(text)
            out.append(InboundMessage(
                external_id=f"gh-issue-{item.get('issue')}-{item.get('message_id')}",
                transport=self.name, sender=str((item.get("envelope") or {}).get("sender") or "github-reviewer")
                if isinstance(item.get("envelope"), dict) else "github-reviewer",
                body=text, received_at=0.0, reply_to=str(item.get("message_id") or ""),
                raw_sha256=sha256_hex(text), meta={"issue": item.get("issue"), "message_id": item.get("message_id")}))
        return out

    def ack(self, message_id: str) -> dict[str, Any]:
        return self.client.acknowledge_message(message_id)
