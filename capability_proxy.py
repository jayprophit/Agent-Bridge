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
- after restart any unresolved dispatch or non-200 upstream response is not
  replayed: it returns reconcile_required, since side effects may have occurred;
- POST /v1/receipt/<capability> with the identical request and scoped token
  reads a recorded result or uncertainty without invoking the upstream;
- durable request identity includes the entire upstream body and the caller;
  historical unbound records are held, never exposed or replayed;
- a corrupt or missing previously initialized ledger fails closed;
  retain the state, .initialized marker and .lock sidecar during operations;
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
import contextlib
import hashlib
import hmac
import json
import os
import re
import secrets
import tempfile
import threading
import time
import urllib.error
import urllib.request
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CAPABILITY_RE = re.compile(r"^engineering\.[a-z_]{3,40}$")
MAX_BODY_DEFAULT = 400_000


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("redirects are refused")


_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _atomic_write(path, payload):
    directory = os.path.dirname(os.path.abspath(path)) or "."
    fd, tmp = tempfile.mkstemp(prefix=".abcap-", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, sort_keys=True, allow_nan=False)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
        # On POSIX, persist the rename itself before allowing dispatch.
        if os.name != "nt":
            dfd = os.open(directory, os.O_RDONLY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


@contextlib.contextmanager
def _file_lock(path, timeout):
    """Serialize JSON ledger read/modify/write across independent processes."""
    fd = os.open(path + ".lock", os.O_CREAT | os.O_RDWR, 0o600)
    locked = False
    try:
        if os.name == "nt":
            import msvcrt
            if os.fstat(fd).st_size == 0:
                os.write(fd, b"0")
            def acquire():
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            def release():
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            def acquire():
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            def release():
                fcntl.flock(fd, fcntl.LOCK_UN)
        deadline = time.monotonic() + timeout
        while not locked:
            try:
                acquire()
                locked = True
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError("capability ledger lock unavailable")
                time.sleep(0.02)
        yield
    finally:
        try:
            if locked:
                release()
        finally:
            os.close(fd)


class ProxyState:
    def __init__(self, state_path, tokens, upstream, upstream_token, *, timeout=30.0,
                 max_body=MAX_BODY_DEFAULT, max_concurrency=4, clock=time.time):
        if not state_path:
            raise ValueError("durable capability state path required")
        parsed = urllib.parse.urlsplit(upstream)
        if (parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "localhost")
                or not parsed.port or parsed.username or parsed.password
                or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
            raise ValueError("fixed loopback upstream origin required")
        if not isinstance(upstream_token, str) or not upstream_token:
            raise ValueError("upstream token required")
        self.state_path = os.path.realpath(state_path)
        self.tokens = tokens or {}
        self.upstream = upstream.rstrip("/")
        self.upstream_token = upstream_token
        self.timeout = float(timeout)
        if not 0 < self.timeout <= 300:
            raise ValueError("bounded timeout required")
        self.max_body = int(max_body)
        self.max_concurrency = max(1, int(max_concurrency))
        self.clock = clock
        self._lock = threading.Lock()
        self._sem = threading.BoundedSemaphore(self.max_concurrency)
        self.requests = 0
        self.upstream_calls = 0
        with self._state_guard(initialise=True):
            pass

    # ---- durable request state ----
    def _load(self, *, initialise=False):
        try:
            raw = Path(self.state_path).read_text(encoding="utf-8")
        except FileNotFoundError:
            if not initialise or os.path.exists(self.state_path + ".initialized"):
                raise ValueError("capability ledger missing after initialisation")
            self.records = {}
            self._save()
            raw = Path(self.state_path).read_text(encoding="utf-8")
        data = json.loads(raw)
        if (not isinstance(data, dict) or data.get("schema") != "agent-bridge.capability-proxy-state/v1"
                or not isinstance(data.get("records"), dict)
                or any(not isinstance(k, str) or not isinstance(v, dict)
                       or v.get("state") not in ("dispatched", "completed", "failed", "uncertain")
                       for k, v in data["records"].items())):
            raise ValueError("capability ledger invalid; reconcile before restarting")
        self.records = data["records"]
        if initialise and not os.path.exists(self.state_path + ".initialized"):
            _atomic_write(self.state_path + ".initialized", {"initialized": True})

    @contextlib.contextmanager
    def _state_guard(self, *, initialise=False):
        with self._lock, _file_lock(self.state_path, self.timeout):
            self._load(initialise=initialise)
            yield

    def _save(self):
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
                raw = response.read(self.max_body + 1)
                if len(raw) > self.max_body:
                    return 502, {"ok": False, "error": {"code": "upstream_response_too_large"}}
                parsed = json.loads(raw.decode("utf-8"))
                if not isinstance(parsed, dict):
                    return 502, {"ok": False, "error": {"code": "invalid_upstream_response"}}
                return response.status, parsed
        except urllib.error.HTTPError as exc:
            try:
                raw = exc.read(self.max_body + 1)
                if len(raw) > self.max_body:
                    raise ValueError("response too large")
                body_obj = json.loads(raw.decode("utf-8"))
                if not isinstance(body_obj, dict):
                    raise ValueError("response not object")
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

    def handle(self, capability, token, body, headers, *, receipt_only=False):
        """Process a call or read an exact existing receipt without dispatching."""
        self.requests += 1
        if not isinstance(capability, str) or not CAPABILITY_RE.fullmatch(capability):
            return 403, {"ok": False, "error": {"code": "capability_not_allowed", "message": "invalid capability name"}}
        ok, reason = self.authorise(token, capability)
        if not ok:
            return (401 if reason in ("missing_token", "invalid_token") else 403), {
                "ok": False, "error": {"code": reason, "message": "not authorised for this capability"}}
        if not isinstance(body, dict) or not isinstance(body.get("payload"), dict):
            return 400, {"ok": False, "error": {"code": "invalid_request", "message": "payload object required"}}
        payload = body["payload"]
        idem = body.get("idempotency_key")
        if not isinstance(idem, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,200}", idem):
            return 400, {"ok": False, "error": {"code": "invalid_request", "message": "idempotency_key required"}}
        correlation = body.get("correlation_id") or headers.get("X-Correlation-Id") or ("corr-" + secrets.token_hex(8))
        if not isinstance(correlation, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,120}", correlation):
            return 400, {"ok": False, "error": {"code": "invalid_request", "message": "invalid correlation_id"}}
        task_id = body.get("task_id", "")
        agent_id = body.get("agent_id", "agent-bridge-proxy")
        if any(not isinstance(v, str) or len(v) > 200 or any(ord(c) < 32 for c in v)
               for v in (task_id, agent_id)):
            return 400, {"ok": False, "error": {"code": "invalid_request", "message": "invalid task/agent identifier"}}
        # The caller's agent_id is attribution, never authority. Bind every
        # upstream field plus the authenticated token owner to the durable record.
        try:
            upstream_body = _canon({"payload": payload, "task_id": task_id, "agent_id": agent_id})
            payload_digest = _sha(_canon(payload))
        except (ValueError, TypeError, RecursionError):
            return 400, {"ok": False, "error": {"code": "invalid_request", "message": "noncanonical payload"}}
        request_digest = _sha(upstream_body)
        owner_digest = hmac.new(self.upstream_token.encode(), token.encode(), hashlib.sha256).hexdigest()
        if len(upstream_body) > self.max_body:
            return 413, {"ok": False, "error": {"code": "payload_too_large", "message": "bounded payload exceeded"}}
        record_key = capability + "|" + idem
        attempt_id = secrets.token_hex(16)
        with self._state_guard():
            existing = self.records.get(record_key)
            if existing is not None:
                if not existing.get("owner_sha256") or not existing.get("request_sha256"):
                    return 409, {"ok": False, "error": {"code": "reconcile_required",
                        "message": "historical request lacks complete identity binding; reconcile without replay"}}
                if existing["owner_sha256"] != owner_digest or existing["request_sha256"] != request_digest:
                    return 409, {"ok": False, "error": {"code": "conflict",
                        "message": "idempotency key is already bound to another request or caller"}}
                if existing.get("state") == "completed" and isinstance(existing.get("response"), dict):
                    out = dict(existing["response"])
                    out["duplicate_suppressed"] = True
                    return 200, out
                return 409, {"ok": False, "error": {"code": "reconcile_required",
                    "message": "prior request has an uncertain outcome; reconcile before retrying"}}
            if receipt_only:
                return 404, {"ok": False, "error": {"code": "receipt_not_found",
                    "message": "no recorded dispatch for this key; no capability invoked"}}
            self.records[record_key] = {"state": "dispatched", "payload_sha256": payload_digest,
                                         "request_sha256": request_digest, "owner_sha256": owner_digest,
                                         "attempt_id": attempt_id,
                                         "correlation_id": correlation, "started_at": self.clock()}
            self._save()
        acquired = self._sem.acquire(timeout=self.timeout)
        if not acquired:
            with self._state_guard():
                existing = self.records.get(record_key, {})
                if existing.get("attempt_id") == attempt_id:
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
        with self._state_guard():
            existing = self.records.get(record_key, {})
            if existing.get("attempt_id") != attempt_id or existing.get("state") != "dispatched":
                return 409, {"ok": False, "error": {"code": "reconcile_required",
                    "message": "dispatch ledger claim changed; do not replay"}}
            self.records[record_key] = {**existing,
                "state": "completed" if status == 200 and isinstance(response, dict) else "uncertain",
                "response": response if status == 200 and isinstance(response, dict) else None,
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
            if self.path.startswith("/v1/capability/"):
                capability = self.path[len("/v1/capability/"):]
                receipt_only = False
            elif self.path.startswith("/v1/receipt/"):
                capability = self.path[len("/v1/receipt/"):]
                receipt_only = True
            else:
                return self._send(404, {"error": "not_found"})
            try:
                length = int(self.headers.get("Content-Length", "0") or 0)
            except ValueError:
                return self._send(400, {"ok": False, "error": {"code": "invalid_length"}})
            if length < 0:
                return self._send(400, {"ok": False, "error": {"code": "invalid_length"}})
            if length > state.max_body * 2:
                return self._send(413, {"ok": False, "error": {"code": "payload_too_large"}})
            try:
                body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
            except ValueError:
                return self._send(400, {"ok": False, "error": {"code": "invalid_json"}})
            if not isinstance(body, dict):
                return self._send(400, {"ok": False, "error": {"code": "invalid_request"}})
            try:
                status, payload = state.handle(capability, self._auth_token(), body, self.headers,
                                               receipt_only=receipt_only)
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
