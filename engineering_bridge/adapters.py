"""Interchangeable communication adapters for the engineering bridge.

Every adapter implements the same small contract:

    capabilities() -> dict
    send(message: dict) -> AdapterReceipt       # outbound (report / instruction request)
    poll() -> list[InboundMessage]              # inbound (review reply)

Implemented here (stdlib only):
  * ManualQueueAdapter           — durable manual transfer (owner/kai copy-paste)
                                   and the recovery path when automation is down.
  * FileDropAdapter              — local interprocess / cross-device drop folder.
  * OpenAICompatibleAdapter      — authorised provider HTTP API
                                   (OpenAI, OpenRouter, OpenCode Go, local Ollama,
                                   any /chat/completions compatible endpoint).
  * GitHubIssueQueueAdapter      — GitHub shared task queue (issues + labels).
  * WebhookInboxAdapter          — signed inbound webhook -> message.
  * BrowserHandoffAdapter        — owner-attended handoff only; automated
                                   extraction from the consumer ChatGPT web UI is
                                   refused by policy (see security.BROWSER_POLICY).
  * MCPBridgeAdapter             — reports whether Agent-Bridge's mcp_adapter is
                                   importable in this interpreter; calls are
                                   delegated to it when present.

Credentials are referenced by environment-variable NAME; values are read at
call time and never stored, logged or returned.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .security import BROWSER_POLICY, redact_secrets, scan_untrusted
from .store import BridgeStore, StoreError, finite_amount, canonical_json, sha256_hex

# Cost classes: only ZERO_COST providers may be called with a £0 budget.
COST_FREE = "FREE"
COST_PAID = "PAID"

STATUS_OK = "OK"
STATUS_QUEUED = "QUEUED"
STATUS_PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
STATUS_AUTH_REQUIRED = "AUTH_REQUIRED"
STATUS_NO_CREDENTIAL_REF = "NO_CREDENTIAL_REF"
STATUS_NOT_PERMITTED_BY_POLICY = "NOT_PERMITTED_BY_POLICY"
STATUS_MANUAL_HANDOFF = "MANUAL_HANDOFF"
STATUS_RATE_LIMITED = "RATE_LIMITED"
STATUS_BAD_REQUEST = "BAD_REQUEST"
STATUS_NOT_CONFIGURED = "NOT_CONFIGURED"


@dataclass
class AdapterReceipt:
    ok: bool
    status: str
    transport: str
    provider: str = ""
    model: str = ""
    provider_message_id: str = ""
    detail: str = ""
    retryable: bool = False
    cost_class: str = COST_FREE
    cost_gbp: float = 0.0
    payload: dict[str, Any] = field(default_factory=dict)
    # An ambiguous failed request is not safe to replay or reroute. A local
    # adapter may expressly attest it did not dispatch at all.
    effect_state: str = "unknown"

    def as_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


@dataclass
class InboundMessage:
    external_id: str
    transport: str
    sender: str
    body: str
    received_at: float
    reply_to: str = ""
    raw_sha256: str = ""
    meta: dict[str, Any] = field(default_factory=dict)


def _default_http_post(url: str, headers: dict[str, str], payload: dict[str, Any],
                       timeout: float = 30.0) -> tuple[int, dict[str, str], str]:
    """Returns (status_code, headers, body_text). Raises OSError on transport failure."""
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers), resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", "replace")
        except Exception:
            pass
        return e.code, dict(e.headers or {}), body


def _default_http_get(url: str, headers: dict[str, str],
                      timeout: float = 30.0) -> tuple[int, dict[str, str], str]:
    req = urllib.request.Request(url, method="GET", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers), resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", "replace")
        except Exception:
            pass
        return e.code, dict(e.headers or {}), body


class Adapter:
    name = "adapter"
    kind = "abstract"

    def capabilities(self) -> dict[str, Any]:
        return {"kind": self.kind, "name": self.name}

    def send(self, message: dict[str, Any]) -> AdapterReceipt:  # pragma: no cover
        raise NotImplementedError

    def poll(self) -> list[InboundMessage]:
        return []

    def describe(self) -> dict[str, Any]:
        caps = self.capabilities()
        caps["live_tested"] = bool(caps.get("live_tested", False))
        return caps


# ---------------------------------------------------------------------------
class ManualQueueAdapter(Adapter):
    """Durable queue for manual transfer; also the recovery path.

    Outbound reports stay QUEUED until a human delivers them. Replies arrive
    through submit_reply() (the owner pasting the reviewer's response) and are
    returned once by poll().
    """

    kind = "manual_queue"

    def __init__(self, store: BridgeStore, name: str = "manual"):
        self.store = store
        self.name = name

    def capabilities(self) -> dict[str, Any]:
        return {"kind": self.kind, "name": self.name, "fully_automated": False,
                "live_tested": True, "cost": "free", "requires_credential": False,
                "note": "manual/recovery transfer; outbound waits for human delivery"}

    def send(self, message: dict[str, Any]) -> AdapterReceipt:
        with self.store.tx() as c:
            cur = c.execute(
                "INSERT OR IGNORE INTO queue(adapter, direction, payload_json, status, "
                "idempotency_key, created_at, updated_at, detail) VALUES(?,?,?,?,?,?,?,?)",
                (self.name, "outbound", canonical_json(message), STATUS_QUEUED,
                 message.get("idempotency_key"), self.store.now(), self.store.now(),
                 "awaiting manual delivery"))
            inserted = cur.rowcount == 1
        return AdapterReceipt(ok=True, status=STATUS_QUEUED, transport=self.name,
                              detail="queued for manual delivery" if inserted
                              else "already queued (idempotent)")

    def submit_reply(self, text: str, *, reply_to: str = "",
                     sender: str = "owner-relayed-reviewer",
                     external_id: str = "") -> InboundMessage:
        ext = external_id or "in-" + sha256_hex(f"{time.time()}-{text}")[:16]
        now = self.store.now()
        body_sha = sha256_hex(text)
        with self.store.tx() as c:
            cur = c.execute(
                "INSERT OR IGNORE INTO queue(adapter, direction, payload_json, status, "
                "idempotency_key, created_at, updated_at, detail) VALUES(?,?,?,?,?,?,?,?)",
                (self.name, "inbound",
                 canonical_json({"external_id": ext, "sender": sender, "body": text,
                                 "reply_to": reply_to}),
                 "pending", ext, now, now, ""))
            if cur.rowcount == 0:
                # duplicate submit: return the original row, not a second copy
                row = self.store.rows(
                    "queue", "adapter=? AND direction='inbound' AND idempotency_key=?",
                    (self.name, ext), limit=1)[0]
                payload = json.loads(row["payload_json"])
                return InboundMessage(external_id=ext, transport=self.name,
                                      sender=payload.get("sender", sender),
                                      body=payload.get("body", text),
                                      received_at=row["created_at"],
                                      reply_to=payload.get("reply_to", reply_to),
                                      raw_sha256=body_sha, meta={"duplicate": True})
        return InboundMessage(external_id=ext, transport=self.name, sender=sender,
                              body=text, received_at=now, reply_to=reply_to,
                              raw_sha256=body_sha)

    def pending_outbound(self, limit: int = 50) -> list[dict[str, Any]]:
        return self.store.rows("queue",
                               "adapter=? AND direction='outbound' AND status in "
                               "('QUEUED','MANUAL_HANDOFF')", (self.name,),
                               "queue_id ASC", limit)

    def poll(self) -> list[InboundMessage]:
        out: list[InboundMessage] = []
        rows = self.store.rows("queue",
                               "adapter=? AND direction='inbound' AND status='pending'",
                               (self.name,), "queue_id ASC", 200)
        for r in rows:
            payload = json.loads(r["payload_json"])
            self.store.update("queue", "queue_id", r["queue_id"], {"status": "delivered"})
            out.append(InboundMessage(
                external_id=payload.get("external_id", ""), transport=self.name,
                sender=payload.get("sender", "unknown"),
                body=payload.get("body", ""), received_at=r["created_at"],
                reply_to=payload.get("reply_to", ""),
                raw_sha256=sha256_hex(payload.get("body", "")),
                meta={"queue_id": r["queue_id"]}))
        return out


# ---------------------------------------------------------------------------
class FileDropAdapter(Adapter):
    """Local interprocess / cross-device drop folder.

    send() writes outbox/<id>.json; poll() reads inbox/*.json, moves each to
    inbox/.done/ after reading (at-most-once per file), deduping by filename.
    """

    kind = "file_drop"

    def __init__(self, root: str | Path, name: str = "filedrop"):
        self.root = Path(root)
        self.name = name
        (self.root / "outbox").mkdir(parents=True, exist_ok=True)
        (self.root / "inbox").mkdir(parents=True, exist_ok=True)
        (self.root / "inbox" / ".done").mkdir(parents=True, exist_ok=True)

    def capabilities(self) -> dict[str, Any]:
        return {"kind": self.kind, "name": self.name, "fully_automated": True,
                "live_tested": True, "cost": "free", "requires_credential": False,
                "note": "local/mounted drop folder"}

    def send(self, message: dict[str, Any]) -> AdapterReceipt:
        key = message.get("idempotency_key") or message.get("message_id") or ""
        fname = sha256_hex(str(key))[:24] + ".json"
        target = self.root / "outbox" / fname
        if not target.exists():
            tmp = target.with_suffix(".tmp")
            tmp.write_text(json.dumps(message, indent=1, default=str), encoding="utf-8")
            os.replace(tmp, target)
        return AdapterReceipt(ok=True, status=STATUS_OK, transport=self.name,
                              provider_message_id=fname, detail=str(target))

    def poll(self) -> list[InboundMessage]:
        out = []
        inbox = self.root / "inbox"
        for f in sorted(inbox.glob("*.json")):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            body = data.get("body", "")
            if not isinstance(body, str):
                body = json.dumps(body)
            out.append(InboundMessage(
                external_id=data.get("message_id") or f.stem,
                transport=self.name, sender=str(data.get("sender", "unknown")),
                body=body, received_at=float(data.get("received_at") or f.stat().st_mtime),
                reply_to=str(data.get("reply_to", "")),
                raw_sha256=sha256_hex(body), meta={"file": f.name}))
            os.replace(f, inbox / ".done" / f.name)
        return out


# ---------------------------------------------------------------------------
class OpenAICompatibleAdapter(Adapter):
    """Authorised provider API adapter (OpenAI-compatible /chat/completions).

    Works with OpenAI, OpenRouter, OpenCode Go, local Ollama
    (http://localhost:11434/v1) and any compatible endpoint. The API key is
    read from the environment variable named by config["api_key_env"] at call
    time and is never stored or logged.
    """

    kind = "provider_api"

    def __init__(self, name: str, base_url: str, model: str, *,
                 provider: str = "", api_key_env: str = "",
                 cost_class: str = COST_FREE, cost_per_1k_tokens_gbp: float = 0.0,
                 timeout_s: float = 30.0, system_prompt: str = "",
                 max_call_cost_gbp: float = 0.0,
                 http_post: Callable = _default_http_post,
                 env: dict[str, str] | None = None):
        self.name = name
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.provider = provider or name
        self.api_key_env = api_key_env
        self.cost_class = cost_class
        self.cost_per_1k_tokens_gbp = float(finite_amount(cost_per_1k_tokens_gbp))
        self.max_call_cost_gbp = float(finite_amount(max_call_cost_gbp))
        if cost_class not in (COST_FREE,COST_PAID):
            raise StoreError("unknown provider cost class")
        if cost_class == COST_FREE and (self.cost_per_1k_tokens_gbp or self.max_call_cost_gbp):
            raise StoreError("free provider cannot declare nonzero price")
        self.timeout_s = float(timeout_s)
        self.system_prompt = system_prompt
        self._http_post = http_post
        self._env = env
        self._inbox: list[InboundMessage] = []

    def capabilities(self) -> dict[str, Any]:
        return {"kind": self.kind, "name": self.name, "provider": self.provider,
                "model": self.model, "fully_automated": True,
                "live_tested": False, "cost_class": self.cost_class,
                "max_call_cost_gbp": self.max_call_cost_gbp,
                "cost": "usage-based" if self.cost_class == COST_PAID else "free",
                "requires_credential": bool(self.api_key_env),
                "credential_ref": self.api_key_env or None}

    def _credential(self) -> str:
        if not self.api_key_env:
            return ""
        env = self._env if self._env is not None else os.environ
        return env.get(self.api_key_env, "")

    def send(self, message: dict[str, Any]) -> AdapterReceipt:
        if self.api_key_env and not self._credential():
            return AdapterReceipt(False, STATUS_NO_CREDENTIAL_REF, self.name,
                                  provider=self.provider, model=self.model,
                                  detail=f"credential env var {self.api_key_env} is not set",
                                  cost_class=self.cost_class,effect_state="not_sent")
        if self.cost_class==COST_PAID and not (self.max_call_cost_gbp>0 and self.cost_per_1k_tokens_gbp>0):
            return AdapterReceipt(False,STATUS_NOT_PERMITTED_BY_POLICY,self.name,
                provider=self.provider,model=self.model,cost_class=self.cost_class,
                detail="explicit positive paid price and maximum required",effect_state="not_sent")
        body = message.get("body")
        text = body if isinstance(body, str) else json.dumps(body, indent=1, default=str)
        messages = []
        if self.system_prompt:
            messages.append({"role": "system", "content": self.system_prompt})
        messages.append({"role": "user", "content": text})
        payload = {"model": self.model, "messages": messages, "temperature": 0}
        headers = {"Accept": "application/json"}
        key = self._credential()
        if key:
            headers["Authorization"] = f"Bearer {key}"
        try:
            status, _hdrs, resp_body = self._http_post(
                self.base_url + "/chat/completions", headers, payload, self.timeout_s)
        except Exception as e:  # transport failure (DNS, timeout, refused)
            return AdapterReceipt(False, STATUS_PROVIDER_UNAVAILABLE, self.name,
                                  provider=self.provider, model=self.model,
                                  detail=f"transport: {type(e).__name__}",
                                  retryable=True, cost_class=self.cost_class)
        if status == 429:
            return AdapterReceipt(False, STATUS_RATE_LIMITED, self.name,
                                  provider=self.provider, model=self.model,
                                  detail="HTTP 429", retryable=True,
                                  cost_class=self.cost_class)
        if status >= 500:
            return AdapterReceipt(False, STATUS_PROVIDER_UNAVAILABLE, self.name,
                                  provider=self.provider, model=self.model,
                                  detail=f"HTTP {status}", retryable=True,
                                  cost_class=self.cost_class)
        if status in (401, 403):
            return AdapterReceipt(False, STATUS_AUTH_REQUIRED, self.name,
                                  provider=self.provider, model=self.model,
                                  detail=f"HTTP {status}", retryable=False,
                                  cost_class=self.cost_class)
        if status >= 400:
            return AdapterReceipt(False, STATUS_BAD_REQUEST, self.name,
                                  provider=self.provider, model=self.model,
                                  detail=f"HTTP {status}", retryable=False,
                                  cost_class=self.cost_class)
        try:
            data = json.loads(resp_body)
            content = data["choices"][0]["message"]["content"]
            if not isinstance(content, str):
                raise ValueError("content not text")
        except Exception:
            return AdapterReceipt(False, STATUS_PROVIDER_UNAVAILABLE, self.name,
                                  provider=self.provider, model=self.model,
                                  detail="unparseable provider response",
                                  retryable=True, cost_class=self.cost_class)
        usage=data.get("usage")
        raw_tokens=usage.get("total_tokens") if isinstance(usage,dict) else None
        if self.cost_class==COST_PAID and (type(raw_tokens) is not int or raw_tokens<0):
            return AdapterReceipt(False,STATUS_PROVIDER_UNAVAILABLE,self.name,provider=self.provider,
                                  model=self.model,cost_class=self.cost_class,
                                  detail="paid usage missing or invalid; charge unknown")
        tokens=raw_tokens if type(raw_tokens) is int and raw_tokens>=0 else 0
        try:
            cost=float(finite_amount(round(tokens / 1000.0 * self.cost_per_1k_tokens_gbp,6)))
        except (StoreError,OverflowError):
            return AdapterReceipt(False,STATUS_PROVIDER_UNAVAILABLE,self.name,provider=self.provider,
                                  model=self.model,cost_class=self.cost_class,
                                  detail="reported charge invalid")
        if self.cost_class==COST_PAID and cost>self.max_call_cost_gbp:
            return AdapterReceipt(False,STATUS_PROVIDER_UNAVAILABLE,self.name,provider=self.provider,
                                  model=self.model,cost_class=self.cost_class,cost_gbp=cost,
                                  detail="reported charge exceeds declared bound")
        pm_id = str(data.get("id") or ("http-" + sha256_hex(content)[:16]))
        red, _ = redact_secrets(content)
        self._inbox.append(InboundMessage(
            external_id=pm_id, transport=self.name,
            sender=f"{self.provider}:{self.model}", body=red,
            received_at=time.time(),
            reply_to=str(message.get("message_id") or ""),
            raw_sha256=sha256_hex(content),
            meta={"tokens": tokens, "request_id": pm_id}))
        return AdapterReceipt(True, STATUS_OK, self.name, provider=self.provider,
                              model=self.model, provider_message_id=pm_id,
                              detail=f"{tokens} tokens", cost_class=self.cost_class,
                              cost_gbp=cost,
                              payload={"reply_text": content, "tokens": tokens})

    def poll(self) -> list[InboundMessage]:
        out, self._inbox = self._inbox, []
        return out


# ---------------------------------------------------------------------------
class GitHubIssueQueueAdapter(Adapter):
    """GitHub shared task queue over the REST API.

    send(): opens (or reuses) an issue labelled `engineering-bridge` carrying
            the message; the issue URL is the provider message id.
    poll(): reads comments on open labelled issues that carry a structured
            review marker and have not been seen yet.
    """

    kind = "github_queue"
    API = "https://api.github.com"

    def __init__(self, repo: str, *, name: str = "github", label: str = "engineering-bridge",
                 token_env: str = "GITHUB_TOKEN", http_post: Callable = _default_http_post,
                 http_get: Callable = _default_http_get, env: dict[str, str] | None = None):
        self.repo = repo
        self.name = name
        self.label = label
        self.token_env = token_env
        self._http_post = http_post
        self._http_get = http_get
        self._env = env
        self._seen: set[str] = set()

    def capabilities(self) -> dict[str, Any]:
        return {"kind": self.kind, "name": self.name, "repo": self.repo,
                "fully_automated": True, "live_tested": False, "cost": "free",
                "requires_credential": True, "credential_ref": self.token_env,
                "note": "issues labelled engineering-bridge; replies as comments"}

    def _token(self) -> str:
        env = self._env if self._env is not None else os.environ
        return env.get(self.token_env, "")

    def send(self, message: dict[str, Any]) -> AdapterReceipt:
        token = self._token()
        if not token:
            return AdapterReceipt(False, STATUS_NO_CREDENTIAL_REF, self.name,
                                  detail=f"credential env var {self.token_env} is not set",effect_state="not_sent")
        body = message.get("body")
        text = body if isinstance(body, str) else json.dumps(body, indent=1, default=str)
        title = f"[engineering-bridge] {message.get('kind', 'message')} {message.get('message_id', '')}"[:250]
        marker = f"<!-- engineering-bridge:{message.get('message_id', '')} -->"
        payload = {"title": title, "body": f"{text}\n\n{marker}", "labels": [self.label]}
        headers = {"Authorization": f"Bearer {token}",
                   "Accept": "application/vnd.github+json",
                   "X-GitHub-Api-Version": "2022-11-28"}
        try:
            status, _h, resp = self._http_post(
                f"{self.API}/repos/{self.repo}/issues", headers, payload)
        except Exception as e:
            return AdapterReceipt(False, STATUS_PROVIDER_UNAVAILABLE, self.name,
                                  detail=f"transport: {type(e).__name__}", retryable=True)
        if status == 429 or status >= 500:
            return AdapterReceipt(False, STATUS_RATE_LIMITED if status == 429
                                  else STATUS_PROVIDER_UNAVAILABLE, self.name,
                                  detail=f"HTTP {status}", retryable=True)
        if status in (401, 403, 404):
            return AdapterReceipt(False, STATUS_AUTH_REQUIRED, self.name,
                                  detail=f"HTTP {status}", retryable=False)
        if status >= 400:
            return AdapterReceipt(False, STATUS_BAD_REQUEST, self.name,
                                  detail=f"HTTP {status}", retryable=False)
        try:
            data = json.loads(resp)
            return AdapterReceipt(True, STATUS_OK, self.name,
                                  provider="github", model="issue-queue",
                                  provider_message_id=str(data.get("html_url") or data.get("number")),
                                  detail="issue created")
        except ValueError:
            return AdapterReceipt(False, STATUS_PROVIDER_UNAVAILABLE, self.name,
                                  detail="unparseable response", retryable=True)

    def poll(self) -> list[InboundMessage]:
        token = self._token()
        if not token:
            return []
        headers = {"Authorization": f"Bearer {token}",
                   "Accept": "application/vnd.github+json",
                   "X-GitHub-Api-Version": "2022-11-28"}
        out: list[InboundMessage] = []
        try:
            status, _h, resp = self._http_get(
                f"{self.API}/repos/{self.repo}/issues?labels={self.label}&state=open&per_page=20",
                headers)
            if status != 200:
                return []
            issues = json.loads(resp)
        except Exception:
            return []
        for issue in issues:
            num = issue.get("number")
            try:
                status, _h, resp = self._http_get(
                    f"{self.API}/repos/{self.repo}/issues/{num}/comments?per_page=50",
                    headers)
                if status != 200:
                    continue
                comments = json.loads(resp)
            except Exception:
                continue
            for c in comments:
                cid = str(c.get("id"))
                if cid in self._seen:
                    continue
                body = c.get("body") or ""
                if "engineering-bridge-review" not in body:
                    continue
                self._seen.add(cid)
                out.append(InboundMessage(
                    external_id=f"gh-comment-{cid}", transport=self.name,
                    sender=str((c.get("user") or {}).get("login", "unknown")),
                    body=body, received_at=time.time(),
                    reply_to=str(num), raw_sha256=sha256_hex(body),
                    meta={"issue": num}))
        return out


# ---------------------------------------------------------------------------
class WebhookInboxAdapter(Adapter):
    """Signed inbound webhook adapter (HMAC-SHA256 over the raw body)."""

    kind = "webhook"

    def __init__(self, name: str = "webhook", secret_env: str = "ENGINEERING_WEBHOOK_SECRET",
                 env: dict[str, str] | None = None):
        self.name = name
        self.secret_env = secret_env
        self._env = env
        self._inbox: list[InboundMessage] = []

    def capabilities(self) -> dict[str, Any]:
        return {"kind": self.kind, "name": self.name, "fully_automated": True,
                "live_tested": True, "cost": "free", "requires_credential": True,
                "credential_ref": self.secret_env, "direction": "inbound"}

    def send(self, message: dict[str, Any]) -> AdapterReceipt:
        return AdapterReceipt(False, STATUS_NOT_CONFIGURED, self.name,
                              detail="webhook adapter is inbound-only",effect_state="not_sent")

    def ingest(self, headers: dict[str, str], raw_body: bytes) -> InboundMessage | None:
        """Verify signature; queue an inbound message. Returns None if rejected/dupe."""
        env = self._env if self._env is not None else os.environ
        secret = env.get(self.secret_env, "").encode()
        if not secret:
            return None
        supplied = ""
        for k, v in headers.items():
            if k.lower() == "x-signature-256":
                supplied = v
        expect = "sha256=" + hmac.new(secret, raw_body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(supplied, expect):
            return None
        try:
            data = json.loads(raw_body.decode("utf-8"))
            event_id = str(data["event_id"])
            text = data["body"]
        except Exception:
            return None
        inbound = InboundMessage(
            external_id=event_id, transport=self.name,
            sender=str(data.get("sender", "webhook")),
            body=text if isinstance(text, str) else json.dumps(text),
            received_at=time.time(), reply_to=str(data.get("reply_to", "")),
            raw_sha256=sha256_hex(raw_body), meta={"verified_signature": True})
        self._inbox.append(inbound)
        return inbound

    def poll(self) -> list[InboundMessage]:
        out, self._inbox = self._inbox, []
        return out


# ---------------------------------------------------------------------------
class BrowserHandoffAdapter(Adapter):
    """Browser boundary. Auto-extraction from consumer ChatGPT is refused."""

    kind = "browser_handoff"

    def __init__(self, name: str = "browser_handoff",
                 target_url: str = "https://chatgpt.com/"):
        self.name = name
        self.target_url = target_url

    def capabilities(self) -> dict[str, Any]:
        return {"kind": self.kind, "name": self.name, "fully_automated": False,
                "live_tested": False, "cost": "free", "requires_credential": False,
                "policy": dict(BROWSER_POLICY),
                "note": "owner-attended handoff packet only; no automated extraction"}

    def send(self, message: dict[str, Any]) -> AdapterReceipt:
        text = json.dumps(message, indent=1, default=str)
        scan = scan_untrusted(text, source="browser_handoff")
        return AdapterReceipt(
            ok=False, status=STATUS_NOT_PERMITTED_BY_POLICY, transport=self.name,
            detail=BROWSER_POLICY["reason"],effect_state="not_sent",
            payload={"owner_attended_handoff": {
                "url": self.target_url,
                "copy_text": text,
                "instruction": "Paste into the designated conversation, wait for the reply, "
                               "then submit it through ManualQueueAdapter.submit_reply().",
                "scan_risk": scan["risk"],
            }})

    def poll(self) -> list[InboundMessage]:
        return []


# ---------------------------------------------------------------------------
class MCPBridgeAdapter(Adapter):
    """MCP boundary: delegates to Agent-Bridge mcp_adapter when importable."""

    kind = "mcp"

    def __init__(self, name: str = "mcp"):
        self.name = name
        self._delegate = None
        try:  # reuse the existing runtime adapter if present beside this package
            import importlib
            mod = importlib.import_module("mcp_adapter")
            self._delegate = mod
        except Exception:
            self._delegate = None

    def capabilities(self) -> dict[str, Any]:
        return {"kind": self.kind, "name": self.name, "fully_automated": False,
                "live_tested": False, "cost": "free", "requires_credential": True,
                "available": self._delegate is not None,
                "note": ("Agent-Bridge mcp_adapter importable in this interpreter"
                         if self._delegate is not None else
                         "mcp_adapter not importable here; connect via an authorised MCP client")}

    def send(self, message: dict[str, Any]) -> AdapterReceipt:
        if self._delegate is None:
            return AdapterReceipt(False, STATUS_NOT_CONFIGURED, self.name,
                                  detail="mcp_adapter not importable in this interpreter",effect_state="not_sent")
        return AdapterReceipt(False, STATUS_NOT_CONFIGURED, self.name,
                              detail="MCP tool invocation is performed by the MCP host "
                                     "(the Pi app), not by this library; no call made",effect_state="not_sent")

    def poll(self) -> list[InboundMessage]:
        return []


# ---------------------------------------------------------------------------
class AdapterRegistry:
    def __init__(self) -> None:
        self._adapters: dict[str, Adapter] = {}

    def register(self, adapter: Adapter) -> None:
        self._adapters[adapter.name] = adapter

    def get(self, name: str) -> Adapter:
        if name not in self._adapters:
            raise KeyError(f"adapter not registered: {name!r}")
        return self._adapters[name]

    def has(self, name: str) -> bool:
        return name in self._adapters

    def names(self) -> list[str]:
        return sorted(self._adapters)

    def describe_all(self) -> list[dict[str, Any]]:
        return [self._adapters[n].describe() for n in self.names()]
