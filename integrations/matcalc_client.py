"""Authenticated Agent Bridge client for the MAT Matcalc scientific API.

Pure standard library; no calculation logic is duplicated in Agent Bridge.
The MAT service remains the authoritative calculator and returns evidence metadata.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request


class MatcalcBridgeError(ValueError):
    pass


class MatcalcClient:
    def __init__(self, base_url: str, token: str, timeout: float = 15.0):
        parsed = urllib.parse.urlparse(base_url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise MatcalcBridgeError("base_url must be http(s)")
        if not isinstance(token, str) or not token:
            raise MatcalcBridgeError("token required")
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
            raise MatcalcBridgeError("timeout must be positive")
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = float(timeout)

    def _request(self, method: str, path: str, body: dict | None = None) -> dict:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(self.base_url + path, data=data, method=method,
                                     headers={"Authorization": "Bearer " + self.token,
                                              "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read(2_000_000)
                out = json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                err = json.loads(e.read(20000).decode("utf-8")).get("error", "http_error")
            except Exception:
                err = "http_error"
            raise MatcalcBridgeError("MAT API rejected request (HTTP %d: %s)" % (e.code, err)) from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise MatcalcBridgeError("MAT API transport failure: %s" % type(e).__name__) from e
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            raise MatcalcBridgeError("MAT API returned malformed JSON") from e
        if not isinstance(out, dict) or out.get("ok") is not True:
            raise MatcalcBridgeError("MAT API returned unsuccessful response")
        return out

    def capabilities(self) -> dict:
        return self._request("GET", "/api/v1/matcalc/capabilities")

    def calculate(self, calculation: str, inputs: dict, request_id: str | None = None) -> dict:
        if not isinstance(calculation, str) or not calculation:
            raise MatcalcBridgeError("calculation required")
        if not isinstance(inputs, dict):
            raise MatcalcBridgeError("inputs must be an object")
        body = {"calculation": calculation, "inputs": inputs}
        if request_id is not None:
            body["request_id"] = request_id
        out = self._request("POST", "/api/v1/matcalc/calculate", body)
        if "result" not in out or not isinstance(out["result"], dict):
            raise MatcalcBridgeError("MAT API response missing result")
        return out
