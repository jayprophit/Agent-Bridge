"""Replaceable Crabbox execution-provider adapter (offline-qualified pilot).

Live execution is disabled by default. A caller must inject a runner and
explicitly set live_enabled=True after the provider has been qualified.
No credentials are stored, logged or returned.
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable

PROVIDER_ID = "EXEC-005"


class ProviderError(Exception):
    def __init__(self, message: str, *, kind: str = "error", detail: Any = None):
        super().__init__(message)
        self.kind = kind
        self.detail = detail


@dataclass
class ExecutionRequest:
    task_id: str
    repository: str
    commit: str
    command: list[str]
    timeout_seconds: int = 60
    max_cost_gbp: float = 0.0
    provider: str = ""

    def validate(self) -> None:
        if not self.task_id or not self.repository or not self.commit:
            raise ProviderError("task_id, repository and commit are required", kind="invalid_request")
        if not self.command or any(not isinstance(x, str) or not x for x in self.command):
            raise ProviderError("command must be a non-empty list of strings", kind="invalid_request")
        if self.timeout_seconds <= 0 or self.timeout_seconds > 3600:
            raise ProviderError("timeout_seconds must be 1..3600", kind="invalid_request")
        if self.max_cost_gbp < 0:
            raise ProviderError("max_cost_gbp cannot be negative", kind="budget_violation")


@dataclass
class ExecutionResult:
    task_id: str
    provider_id: str
    status: str
    exit_code: int | None = None
    stdout: str = ""
    stderr: str = ""
    duration_seconds: float = 0.0
    artifacts: dict[str, str] = field(default_factory=dict)
    detail: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


class CrabboxProvider:
    """Provider contract for Agent-Bridge without owning scheduling/transport."""

    def __init__(self, *, version_runner: Callable[[], Any] | None = None,
                 job_runner: Callable[[ExecutionRequest], Any] | None = None,
                 live_enabled: bool = False, allowed_providers: tuple[str, ...] = ()):
        self._version_runner = version_runner
        self._job_runner = job_runner
        self.live_enabled = live_enabled
        self.allowed_providers = tuple(allowed_providers)

    def capabilities(self) -> dict[str, Any]:
        available = bool(self._version_runner and self._job_runner and self.live_enabled)
        return {"provider_id": PROVIDER_ID, "name": "crabbox", "available": available,
                "live_enabled": self.live_enabled, "providers": list(self.allowed_providers),
                "cost_class": "FREE_OR_PROVIDER_DEPENDENT", "supports_cancel": False}

    def discover(self) -> dict[str, Any]:
        if self._version_runner is None:
            return {"available": False, "version": "", "detail": "runner unavailable"}
        try:
            out = self._version_runner()
            text = out if isinstance(out, str) else getattr(out, "stdout", "") or ""
            version = text.strip().splitlines()[0] if text.strip() else ""
            return {"available": bool(version), "version": version}
        except Exception as exc:
            return {"available": False, "version": "", "detail": type(exc).__name__}

    def health(self) -> dict[str, Any]:
        d = self.discover()
        return {"provider_id": PROVIDER_ID, "healthy": bool(d["available"] and self.live_enabled),
                "version": d.get("version", ""), "detail": d.get("detail", "")}

    def execute(self, request: ExecutionRequest) -> ExecutionResult:
        request.validate()
        if not self.live_enabled:
            raise ProviderError("live Crabbox execution is not qualified/enabled", kind="not_qualified")
        if self._job_runner is None:
            raise ProviderError("job runner is not configured", kind="provider_unavailable")
        if request.max_cost_gbp != 0:
            raise ProviderError("non-zero execution budget is not authorised", kind="budget_violation")
        if self.allowed_providers and request.provider not in self.allowed_providers:
            raise ProviderError("provider is not authorised", kind="provider_not_authorised")
        started = time.monotonic()
        try:
            raw = self._job_runner(request)
            if isinstance(raw, ExecutionResult):
                result = raw
            else:
                result = ExecutionResult(
                    task_id=request.task_id, provider_id=PROVIDER_ID,
                    status=str(getattr(raw, "status", "completed")),
                    exit_code=getattr(raw, "exit_code", None),
                    stdout=str(getattr(raw, "stdout", "") or ""),
                    stderr=str(getattr(raw, "stderr", "") or ""),
                    detail={"provider": request.provider})
        except TimeoutError as exc:
            raise ProviderError("execution timed out", kind="timeout") from exc
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderError("execution runner failed: %s" % type(exc).__name__,
                                kind="execution_failed") from exc
        result.task_id = request.task_id
        result.provider_id = result.provider_id or PROVIDER_ID
        result.duration_seconds = result.duration_seconds or round(time.monotonic() - started, 6)
        if result.stdout:
            result.artifacts["stdout_sha256"] = hashlib.sha256(result.stdout.encode()).hexdigest()
        if result.stderr:
            result.artifacts["stderr_sha256"] = hashlib.sha256(result.stderr.encode()).hexdigest()
        return result

    def cancel(self, task_id: str) -> dict[str, Any]:
        return {"task_id": task_id, "cancelled": False, "detail": "cancellation is not qualified"}

    def receipt(self, result: ExecutionResult) -> dict[str, Any]:
        body = json.dumps(result.as_dict(), sort_keys=True, separators=(",", ":")).encode()
        return {"provider_id": PROVIDER_ID, "task_id": result.task_id,
                "sha256": hashlib.sha256(body).hexdigest(), "status": result.status}
