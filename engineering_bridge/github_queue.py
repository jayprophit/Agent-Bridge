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
open issue and returns it instead of creating another. Replay protection lives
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
import time
import urllib.error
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


def _default_request(method: str, url: str, headers: dict[str, str],
                     payload: dict[str, Any] | None, timeout: float) -> tuple[int, dict[str, str], str]:
    data = json.dumps(payload, default=str).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        try:
            body = e.read().decode("utf-8", "replace")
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
        if not isinstance(repo, str) or repo.count("/") != 1:
            raise ValueError("repo must be 'owner/name'")
        if not api.startswith("https://"):
            raise ValueError("api base must be https://")
        self.repo = repo
        self.token_env = token_env
        self.api = api.rstrip("/")
        self.timeout_s = float(timeout_s)
        self._env = env
        self._request = request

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
        except OSError as e:
            return {"ok": False, "error": "TRANSPORT_ERROR", "detail": str(e), "retryable": True}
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
        if status >= 400:
            return {"ok": False, "error": "BAD_REQUEST", "status": status}
        try:
            data = json.loads(body) if body.strip() else {}
        except ValueError:
            return {"ok": False, "error": "MALFORMED_JSON"}
        return {"ok": True, "status": status, "data": data}

    def _list_issues(self, labels: list[str], state: str = "open") -> list[dict[str, Any]]:
        q = f"/repos/{self.repo}/issues?labels={','.join(labels)}&state={state}&per_page=100"
        res = self._call("GET", q)
        if not res.get("ok") or not isinstance(res["data"], list):
            return []
        return [i for i in res["data"] if isinstance(i, dict) and "pull_request" not in i]

    def _find_by_marker(self, kind: str, message_id: str, label: str) -> dict[str, Any] | None:
        marker = _marker(kind, message_id)
        for issue in self._list_issues([LABEL_CHANNEL, label]):
            if marker in (issue.get("body") or ""):
                return issue
        return None

    def _post_message(self, kind: str, label: str, message_id: str, envelope: dict[str, Any]) -> dict[str, Any]:
        existing = self._find_by_marker(kind, message_id, label)
        if existing is not None:
            return {"ok": True, "duplicate": True,
                    "data": {"message_id": message_id, "issue": existing.get("number")}}
        body = f"{_marker(kind, message_id)}\n```json\n{json.dumps(envelope, default=str)}\n```"
        if len(body) > MAX_BODY_CHARS:
            return {"ok": False, "error": "PAYLOAD_TOO_LARGE"}
        res = self._call("POST", f"/repos/{self.repo}/issues", {
            "title": f"[{kind}] {message_id}"[:240], "body": body,
            "labels": [LABEL_CHANNEL, label]})
        if not res.get("ok"):
            return res
        return {"ok": True, "duplicate": False,
                "data": {"message_id": message_id, "issue": res["data"].get("number")}}

    def _pending(self, kind: str, label: str) -> dict[str, Any]:
        items: list[dict[str, Any]] = []
        for issue in self._list_issues([LABEL_CHANNEL, label]):
            labels = {l.get("name") for l in issue.get("labels", []) if isinstance(l, dict)}
            if LABEL_ACK in labels:
                continue
            body = issue.get("body") or ""
            marker = f"<!-- eb-{kind}:"
            if marker not in body:
                continue
            mid = body.split(marker, 1)[1].split(" -->", 1)[0]
            start = body.find("```json")
            payload: Any = None
            if start >= 0:
                frag = body[start + 7:]
                if frag.startswith("\n"):
                    frag = frag[1:]
                end = frag.find("```")
                if end >= 0:
                    try:
                        payload = json.loads(frag[:end])
                    except ValueError:
                        payload = None
            items.append({"message_id": mid, "issue": issue.get("number"),
                          "raw": redact_secrets(body)[0], "envelope": payload,
                          "submitted_at": issue.get("created_at") or ""})
        return {"ok": True, "data": {"items": items}}

    # -- contract methods ----------------------------------------------------
    def submit_report(self, envelope: dict[str, Any]) -> dict[str, Any]:
        return self._post_message("report", LABEL_REPORT, str(envelope.get("message_id") or ""), envelope)

    def get_pending_report(self) -> dict[str, Any]:
        return self._pending("report", LABEL_REPORT)

    def submit_review(self, envelope: dict[str, Any]) -> dict[str, Any]:
        return self._post_message("review", LABEL_REVIEW, str(envelope.get("message_id") or ""), envelope)

    def get_pending_review(self) -> dict[str, Any]:
        return self._pending("review", LABEL_REVIEW)

    def acknowledge_message(self, message_id: str) -> dict[str, Any]:
        for kind, label in (("review", LABEL_REVIEW), ("report", LABEL_REPORT)):
            issue = self._find_by_marker(kind, message_id, label)
            if issue is not None:
                num = issue.get("number")
                r1 = self._call("POST", f"/repos/{self.repo}/issues/{num}/labels", {"labels": [LABEL_ACK]})
                r2 = self._call("PATCH", f"/repos/{self.repo}/issues/{num}", {"state": "closed"})
                return {"ok": bool(r1.get("ok") and r2.get("ok")), "data": {"issue": num}}
        return {"ok": True, "data": {"issue": None, "noop": True}}

    def _state_issue(self) -> dict[str, Any] | None:
        issues = self._list_issues([LABEL_CHANNEL, LABEL_STATE])
        return issues[0] if issues else None

    def get_cycle_status(self) -> dict[str, Any]:
        issue = self._state_issue()
        if not issue:
            return {"ok": True, "data": {"status": "unknown", "issue": None}}
        return {"ok": True, "data": {"status": "state", "issue": issue.get("number"),
                                     "body": issue.get("body") or ""}}

    def get_checkpoint(self) -> dict[str, Any]:
        return self.get_cycle_status()

    def cancel_cycle(self) -> dict[str, Any]:
        issue = self._state_issue()
        payload = {"cancel": True, "ts": time.time()}
        if issue:
            res = self._call("PATCH", f"/repos/{self.repo}/issues/{issue.get('number')}",
                             {"body": json.dumps(payload)})
        else:
            res = self._call("POST", f"/repos/{self.repo}/issues",
                             {"title": "[eb-state] control", "body": json.dumps(payload),
                              "labels": [LABEL_CHANNEL, LABEL_STATE]})
        return {"ok": bool(res.get("ok")), "data": payload}


class GitHubQueueAdapter(Adapter):
    """Adapter façade for the engine (same shape as RelayAdapter)."""

    kind = "github_queue_relay"

    def __init__(self, client: GitHubQueueClient, name: str = "github"):
        self.client = client
        self.name = name
        self._inbox: list[InboundMessage] = []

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
            return []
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
