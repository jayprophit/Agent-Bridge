#!/usr/bin/env python3
"""Agent-Bridge bounded capability proxy (Stage 109C-P2).

A deliberately narrow, authenticated proxy between Hive Mind nodes and the Ergynth
engineering capability service. It is NOT a generic HTTP forwarder:

- loopback bind only (127.0.0.1);
- fixed upstream destination from the environment (never from the request);
- capability allowlist per scoped bearer token, with optional expiry;
- strict capability-name grammar and fixed request path;
- bounded request bodies and timeouts, bounded concurrency;
- redirects refused (no redirect following);
- idempotency key deduplication with durable state: identical duplicate returns the
  recorded result; a different payload under the same key is a conflict;
- after restart an uncertain ("dispatched") request is not replayed: it returns
  reconcile_required so the caller reconciles instead of blindly re-executing;
- credentials are read from the environment and never logged or recorded.

Env:
  AB_CAP_UPSTREAM       fixed upstream base URL (http://127.0.0.1:<port>)
  AB_CAP_UPSTREAM_TOKEN bearer token for the upstream capability service
  AB_CAP_TOKENS         JSON: {"<client-token>": {"capabilities": ["engineering.discover", ...],
                                                  "expires_at": <unix epoch seconds>}}
  AB_CAP_STATE          durable state file path (default ./capability-proxy-state.json)
  AB_CAP_MAX_CONCURRENCY default 4
  AB_CAP_TIMEOUT        default 30 seconds
  AB_CAP_MAX_BODY       default 400000 bytes
  AB_CAP_PORT           optional fixed port (default 0 ephemeral)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CAPABILITY_RE = re.compile(r"^engineering\.[a-z_]{3,40}$")
MAX_BODY_DEFAULT = 400_000


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("redirects are refused")


_opener = urllib.request.build_opener(NoRedirect)


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _atomic_write(path, payload):
    directory = os.path.dirname(os.path.abspath(path)) or "."
    fd, tmp = tempfile.mkstemp(prefix=".abcap-", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, sort_keys=True)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class ProxyState:
    def __init__(self, state_path, tokens, upstream, upstream_token, *, timeout=30.0,
                 max_body=MAX_BODY_DEFAULT, max_concurrency=4, clock=time.time):
        self.state_path = state_path
        self.tokens = tokens or {}
        self.upstream = upstream.rstrip("/")
        self.upstream_token = upstream_token
        self.timeout = float(timeout)
        self.max_body = int(max_body)
        self.max_concurrency = max(1, int(max_concurrency))
        self.clock = clock
        self._lock = threading.Lock()
        self._sem = threading.BoundedSemaphore(self.max_concurrency)
        self.requests = 0
        self.upstream_calls = 0
        self._load()

    # ---- durable request state ----
    def _load(self):
        self.records = {}
        if self.state_path and os.path.exists(self.state_path):
            try:
                data = json.loads(Path(self.state_path).read_text(encoding="utf-8"))
                if isinstance(data.get("records"), dict):
                    self.records = data["records"]
            except (OSError, ValueError):
                self.records = {}

    def _save(self):
        if not self.state_path:
            return
        _atomic_write(self.state_path, {"schema": "agent-bridge.capability-proxy-state/v1",
                                        "records": self.records})

    # ---- token scope ----
    def authorise(self, token, capability):
        if not token:
            return False, "missing_token"
        entry = self.tokens.get(token)
        if not isinstance(entry, dict):
            return False, "invalid_token"
        expires = entry.get("expires_at")
        if expires is not None and float(expires) <= self.clock():
            return False, "token_expired"
        allowed = entry.get("capabilities") or []
        if capability not in allowed:
            return False, "capability_not_allowed"
        return True, "ok"

    def _upstream_post(self, capability, body):
        request = urllib.request.Request(
            self.upstream + "/capability/" + capability, data=body, method="POST",
            headers={"Content-Type": "application/json",
                     "Authorization": "Bearer " + self.upstream_token})
        try:
            with _opener.open(request, timeout=self.timeout) as response:
                raw = response.read()
                return response.status, json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try:
                body_obj = json.loads(exc.read().decode("utf-8"))
            except Exception:
                body_obj = {"ok": False, "error": {"code": "upstream_http_%d" % exc.code,
                                                   "message": "upstream returned an error"}}
            return exc.code, body_obj
        except ValueError as exc:
            return 502, {"ok": False, "error": {"code": "redirect_refused" if "redirect" in str(exc).lower() else "invalid_upstream_response",
                                                "message": str(exc)[:200]}}
        except TimeoutError:
            return 504, {"ok": False, "error": {"code": "upstream_timeout", "message": "upstream timed out"}}
        except Exception as exc:
            return 502, {"ok": False, "error": {"code": "upstream_unreachable", "message": type(exc).__name__}}

    def handle(self, capability, token, body, headers):
        """Process one proxied capability call. Returns (http_status, payload dict)."""
        self.requests += 1
        if not isinstance(capability, str) or not CAPABILITY_RE.match(capability):
            return 403, {"ok": False, "error": {"code": "capability_not_allowed", "message": "invalid capability name"}}
        ok, reason = self.authorise(token, capability)
        if not ok:
            return (401 if reason in ("missing_token", "invalid_token") else 403), {
                "ok": False, "error": {"code": reason, "message": "not authorised for this capability"}}
        if not isinstance(body, dict) or "payload" not in body:
            return 400, {"ok": False, "error": {"code": "invalid_request", "message": "payload object required"}}
        payload = body.get("payload") if isinstance(body.get("payload"), dict) else {}
        idem = str(body.get("idempotency_key") or "")
        if not idem or len(idem) > 200 or not re.match(r"^[A-Za-z0-9_.:-]{1,200}$", idem):
            return 400, {"ok": False, "error": {"code": "invalid_request", "message": "idempotency_key required"}}
        correlation = str(body.get("correlation_id") or headers.get("X-Correlation-Id") or ("corr-" + secrets.token_hex(8)))
        if len(correlation) > 120 or not re.match(r"^[A-Za-z0-9_.:-]{1,120}$", correlation):
            return 400, {"ok": False, "error": {"code": "invalid_request", "message": "invalid correlation_id"}}
        payload_digest = _sha(_canon(payload))
        upstream_body = json.dumps({"payload": payload,
                                    "task_id": str(body.get("task_id") or ""),
                                    "agent_id": str(body.get("agent_id") or "agent-bridge-proxy")}).encode("utf-8")
        if len(upstream_body) > self.max_body:
            return 413, {"ok": False, "error": {"code": "payload_too_large", "message": "bounded payload exceeded"}}
        record_key = capability + "|" + idem
        with self._lock:
            existing = self.records.get(record_key)
            if existing is not None:
                if existing.get("payload_sha256") != payload_digest:
                    return 409, {"ok": False, "error": {"code": "conflict",
                                                        "message": "idempotency key already used with a different payload"}}
                if existing.get("state") == "completed":
                    out = dict(existing.get("response") or {})
                    out["duplicate_suppressed"] = True
                    return 200, out
                if existing.get("state") == "dispatched":
                    return 409, {"ok": False, "error": {
                        "code": "reconcile_required",
                        "message": "a previous attempt with this key has an uncertain outcome; reconcile before retrying"}}
            self.records[record_key] = {"state": "dispatched", "payload_sha256": payload_digest,
                                         "correlation_id": correlation, "started_at": self.clock()}
            self._save()
        acquired = self._sem.acquire(timeout=self.timeout)
        if not acquired:
            with self._lock:
                self.records.pop(record_key, None)
                self._save()
            return 429, {"ok": False, "error": {"code": "overloaded", "message": "concurrency limit reached"}}
        try:
            self.upstream_calls += 1
            status, response = self._upstream_post(capability, upstream_body)
        finally:
            self._sem.release()
        if isinstance(response, dict):
            response = dict(response)
            response["proxy"] = {"service": "agent-bridge.capability-proxy/v1", "correlation_id": correlation,
                                 "capability": capability, "upstream_status": status}
        with self._lock:
            self.records[record_key] = {"state": "completed" if status == 200 else "failed",
                                         "payload_sha256": payload_digest, "correlation_id": correlation,
                                         "response": response if status == 200 else None,
                                         "upstream_status": status, "finished_at": self.clock()}
            self._save()
        return status, response


def make_server(state, host="127.0.0.1", port=0):
    if host not in ("127.0.0.1", "localhost"):
        raise ValueError("capability proxy must bind to loopback only")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, code, payload):
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _auth_token(self):
            header = self.headers.get("Authorization", "")
            if header.startswith("Bearer "):
                return header[len("Bearer "):]
            return ""

        def do_GET(self):
            if self.path == "/health":
                return self._send(200, {"ok": True, "service": "agent-bridge.capability-proxy/v1",
                                        "loopback_only": True, "requests": state.requests,
                                        "upstream_calls": state.upstream_calls,
                                        "capabilities": sorted({c for e in state.tokens.values()
                                                                for c in (e.get("capabilities") or [])})})
            self._send(404, {"error": "not_found"})

        def do_POST(self):
            if not self.path.startswith("/v1/capability/"):
                return self._send(404, {"error": "not_found"})
            capability = self.path[len("/v1/capability/"):]
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length > state.max_body * 2:
                return self._send(413, {"ok": False, "error": {"code": "payload_too_large"}})
            try:
                body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
            except ValueError:
                return self._send(400, {"ok": False, "error": {"code": "invalid_json"}})
            if not isinstance(body, dict):
                return self._send(400, {"ok": False, "error": {"code": "invalid_request"}})
            try:
                status, payload = state.handle(capability, self._auth_token(), body, self.headers)
            except Exception as exc:  # never leak details/credentials
                status, payload = 500, {"ok": False, "error": {"code": "proxy_error", "message": type(exc).__name__}}
            self._send(status, payload)

    return ThreadingHTTPServer((host, port), Handler)


def load_tokens(raw):
    if not raw:
        return {}
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("AB_CAP_TOKENS must map token -> scope object")
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(description="Agent-Bridge bounded capability proxy")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=int(os.environ.get("AB_CAP_PORT", "0")))
    parser.add_argument("--state", default=os.environ.get("AB_CAP_STATE", "capability-proxy-state.json"))
    args = parser.parse_args(argv)
    upstream = os.environ.get("AB_CAP_UPSTREAM", "")
    if not upstream.startswith("http://127.0.0.1:") and not upstream.startswith("http://localhost:"):
        raise SystemExit("AB_CAP_UPSTREAM must be a loopback http URL")
    state = ProxyState(args.state, load_tokens(os.environ.get("AB_CAP_TOKENS", "")), upstream,
                       os.environ.get("AB_CAP_UPSTREAM_TOKEN", ""),
                       timeout=float(os.environ.get("AB_CAP_TIMEOUT", "30")),
                       max_body=int(os.environ.get("AB_CAP_MAX_BODY", str(MAX_BODY_DEFAULT))),
                       max_concurrency=int(os.environ.get("AB_CAP_MAX_CONCURRENCY", "4")))
    server = make_server(state, "127.0.0.1", args.port)
    print("READY %d" % server.server_address[1], flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
