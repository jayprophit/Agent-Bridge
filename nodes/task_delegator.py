"""TaskDelegator (v0.7). Cross-device task execution and delegation.

Handles delegating tasks to remote nodes and receiving results.
"""
from __future__ import annotations

import time
import math
import threading
from copy import deepcopy
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Callable

from nodes.node_descriptor import NodeDescriptor
from nodes.node_registry import NodeRegistry
from nodes.node_router import NodeRouter, TaskRequirements, RoutingDecision
from nodes.trust_registry import TrustRegistry


# Delegation statuses
DELEGATION_PENDING = "PENDING"
DELEGATION_ACCEPTED = "ACCEPTED"
DELEGATION_RUNNING = "RUNNING"
DELEGATION_COMPLETED = "COMPLETED"
DELEGATION_FAILED = "FAILED"
DELEGATION_CANCELLED = "CANCELLED"
DELEGATION_TIMEOUT = "TIMEOUT"
DELEGATION_REJECTED = "REJECTED"
DELEGATION_NODE_OFFLINE = "NODE_OFFLINE"
DELEGATION_UNAVAILABLE = "UNAVAILABLE"
DELEGATION_UNCERTAIN = "UNCERTAIN"
DELEGATION_SIMULATED = "SIMULATED"

DELEGATION_STATUSES = (
    DELEGATION_PENDING,
    DELEGATION_ACCEPTED,
    DELEGATION_RUNNING,
    DELEGATION_COMPLETED,
    DELEGATION_FAILED,
    DELEGATION_CANCELLED,
    DELEGATION_TIMEOUT,
    DELEGATION_REJECTED,
    DELEGATION_NODE_OFFLINE,
    DELEGATION_UNAVAILABLE, DELEGATION_UNCERTAIN, DELEGATION_SIMULATED,
)


@dataclass
class DelegationRequest:
    """Request to delegate a task to a node."""
    delegation_id: str
    task_id: str
    source_node_id: str
    target_node_id: str
    
    # Task specification
    task_type: str = ""
    prompt: str = ""
    context: dict[str, Any] = field(default_factory=dict)
    requirements: TaskRequirements | None = None
    
    # Execution
    selected_agent_id: str = ""
    selected_model_id: str = ""
    selected_provider_id: str = ""
    selected_ide_id: str = ""
    tool_ids: list[str] = field(default_factory=list)
    
    # Privacy
    privacy_policy: str = "LOCAL_FIRST"
    data_locality: str = "local"
    
    # Timing
    created_at: float = field(default_factory=time.monotonic)
    timeout_s: int = 300
    
    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        if self.requirements:
            data["requirements"] = self.requirements.to_dict()
        return data


@dataclass
class DelegationResult:
    """Result of a delegated task execution."""
    delegation_id: str
    task_id: str
    source_node_id: str
    target_node_id: str
    
    # Execution details
    selected_agent: str = ""
    selected_model: str = ""
    selected_provider: str = ""
    selected_ide: str = ""
    tools_used: list[str] = field(default_factory=list)
    
    # Timing
    started_at: float = 0.0
    completed_at: float = 0.0
    duration_ms: int = 0
    
    # Status
    status: str = DELEGATION_PENDING
    error: str = ""
    
    # Result
    result_reference: str = ""  # ArtifactRegistry reference
    result_summary: str = ""
    result_metadata: dict[str, Any] = field(default_factory=dict)
    
    # Verification
    verified: bool = False
    verification_notes: str = ""
    
    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class DelegationStatus:
    """Status update for a delegation."""
    delegation_id: str
    status: str
    progress: float = 0.0
    message: str = ""
    timestamp: float = field(default_factory=time.monotonic)
    metadata: dict[str, Any] = field(default_factory=dict)
    
    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_TERMINAL = frozenset((DELEGATION_COMPLETED, DELEGATION_FAILED, DELEGATION_CANCELLED,
                       DELEGATION_TIMEOUT, DELEGATION_REJECTED, DELEGATION_NODE_OFFLINE,
                       DELEGATION_UNAVAILABLE, DELEGATION_UNCERTAIN, DELEGATION_SIMULATED))


def _same_identity(request: DelegationRequest, result: DelegationResult) -> bool:
    return isinstance(result, DelegationResult) and all(
        getattr(request, field) == getattr(result, field)
        for field in ("delegation_id", "task_id", "source_node_id", "target_node_id"))


class NodeTransport:
    """Local in-memory test transport, never an authenticated remote executor."""
    def __init__(self, local_node_id: str):
        self.local_node_id = local_node_id
        self._pending_requests: dict[str, DelegationRequest] = {}
        self._results: dict[str, DelegationResult] = {}
        self._status_callbacks: dict[str, list[Callable]] = {}
        self._closed_ids: set[str] = set()
        self._lock = threading.RLock()

    def send_delegation(self, request: DelegationRequest) -> bool:
        if not isinstance(request, DelegationRequest) or request.source_node_id != self.local_node_id:
            return False
        with self._lock:
            identity = request.delegation_id
            if identity in self._pending_requests or identity in self._closed_ids:
                return False
            self._pending_requests[identity] = deepcopy(request)
            return True

    def get_pending_request(self, delegation_id: str) -> DelegationRequest | None:
        with self._lock:
            return deepcopy(self._pending_requests.get(delegation_id))

    def complete_delegation(self, result: DelegationResult) -> bool:
        """Settle only the exact pending fixture; never imply real execution."""
        if not isinstance(result, DelegationResult):
            return False
        with self._lock:
            request = self._pending_requests.get(result.delegation_id)
            if request is None or not _same_identity(request, result):
                return False
            if result.status not in (DELEGATION_COMPLETED, DELEGATION_FAILED, DELEGATION_CANCELLED):
                return False
            receipt = deepcopy(result)
            receipt.result_metadata = {"execution_mode":"in_memory_fixture",
                                       "simulated": True, "reported_status": result.status}
            receipt.status = DELEGATION_SIMULATED
            receipt.verified = False
            receipt.verification_notes = "In-memory fixture; no remote execution verified"
            self._pending_requests.pop(result.delegation_id)
            self._closed_ids.add(result.delegation_id)
            self._results[result.delegation_id] = receipt
            callbacks = self._status_callbacks.pop(result.delegation_id, [])
        for callback in callbacks:
            try:
                callback(deepcopy(receipt))
            except Exception:
                # Observer errors cannot invalidate a settled local receipt.
                continue
        return True

    def get_result(self, delegation_id: str) -> DelegationResult | None:
        with self._lock:
            return deepcopy(self._results.get(delegation_id))

    def register_status_callback(self, delegation_id: str, callback: Callable) -> None:
        with self._lock:
            if delegation_id in self._pending_requests:
                self._status_callbacks.setdefault(delegation_id, []).append(callback)

    def cancel_delegation(self, delegation_id: str) -> bool:
        with self._lock:
            if delegation_id not in self._pending_requests:
                return False
            self._pending_requests.pop(delegation_id)
            self._status_callbacks.pop(delegation_id, None)
            self._closed_ids.add(delegation_id)
            return True


class TaskDelegator:
    """Track local execution and transport receipts without inventing completion.

    The optional local_executor is an explicitly injected, trusted caller-side
    callback, not an arbitrary prompt interpreter. A successful callback receipt
    is not independent verification. The legacy NodeTransport is a fixture.
    The separately implemented authenticated HttpNodeTransport is not silently
    substituted here.
    """
    def __init__(self, node_registry: NodeRegistry, trust_registry: TrustRegistry,
                 node_router: NodeRouter, transport: NodeTransport | None = None,
                 local_node_id: str = "",
                 local_executor: Callable[[DelegationRequest], dict[str, Any]] | None = None):
        self.node_registry = node_registry
        self.trust_registry = trust_registry
        self.node_router = node_router
        self.transport = transport if transport is not None else NodeTransport(local_node_id)
        self.local_node_id = local_node_id
        self.local_executor = local_executor
        self._active_delegations: dict[str, DelegationRequest] = {}
        self._delegation_results: dict[str, DelegationResult] = {}
        self._delegation_history: list[DelegationResult] = []
        self._lock = threading.RLock()

    def _record(self, receipt: DelegationResult) -> DelegationResult:
        with self._lock:
            result = deepcopy(receipt)
            self._delegation_results[result.delegation_id] = result
            self._delegation_history.append(deepcopy(result))
            return deepcopy(result)

    @staticmethod
    def _receipt(request: DelegationRequest, status: str, *, error: str = "",
                 mode: str = "route_only") -> DelegationResult:
        return DelegationResult(
            request.delegation_id, request.task_id, request.source_node_id,
            request.target_node_id, status=status, error=error,
            started_at=request.created_at,
            completed_at=time.monotonic() if status in _TERMINAL else 0.0,
            result_metadata={"execution_mode":mode},
            verified=False)

    def delegate(self, task_id: str, task_type: str, prompt: str,
                 requirements: TaskRequirements, context: dict[str, Any] | None = None,
                 selected_agent: str = "", selected_model: str = "",
                 selected_provider: str = "", selected_ide: str = "",
                 tool_ids: list[str] | None = None) -> DelegationResult:
        requirements = deepcopy(requirements)
        decision = self.node_router.route(task_id, requirements)
        target = decision.selected_node_id or ""
        request = DelegationRequest(
            delegation_id=f"del-{uuid.uuid4().hex}", task_id=task_id,
            source_node_id=self.local_node_id, target_node_id=target,
            task_type=task_type, prompt=prompt, context=deepcopy(context or {}),
            requirements=requirements, selected_agent_id=selected_agent,
            selected_model_id=selected_model, selected_provider_id=selected_provider,
            selected_ide_id=selected_ide, tool_ids=list(tool_ids or []),
            privacy_policy=requirements.privacy_policy, data_locality=requirements.data_locality)
        if not target:
            return self._record(self._receipt(request, DELEGATION_FAILED,
                                               error="No eligible node"))
        if requirements.required_provider_id and selected_provider != requirements.required_provider_id:
            return self._record(self._receipt(request, DELEGATION_REJECTED,
                                               error="Selected provider does not match required provider"))
        if target == self.local_node_id:
            return self._execute_locally(request)
        return self._delegate_remote(request)

    def _execute_locally(self, request: DelegationRequest) -> DelegationResult:
        if not callable(self.local_executor):
            return self._record(self._receipt(request, DELEGATION_UNAVAILABLE,
                                               error="No local executor configured"))
        try:
            output = self.local_executor(deepcopy(request))
        except Exception:
            return self._record(self._receipt(request, DELEGATION_UNCERTAIN,
                                               error="Local callback raised; effect not established",
                                               mode="local_callback"))
        if isinstance(output, dict) and output.get("ok") is False:
            return self._record(self._receipt(request, DELEGATION_FAILED,
                                               error="Local callback reported failure",
                                               mode="local_callback"))
        if (not isinstance(output, dict) or output.get("ok") is not True
                or not isinstance(output.get("result_reference"), str)
                or not output["result_reference"].strip()
                or len(output["result_reference"]) > 4096
                or not isinstance(output.get("result_summary", ""), str)
                or len(output.get("result_summary", "")) > 4096):
            return self._record(self._receipt(request, DELEGATION_UNCERTAIN,
                                               error="Local callback receipt malformed",
                                               mode="local_callback"))
        receipt = self._receipt(request, DELEGATION_COMPLETED, mode="local_callback")
        receipt.result_reference = output["result_reference"]
        receipt.result_summary = output.get("result_summary", "")
        receipt.verification_notes = "Caller-provided callback receipt; not independently verified"
        receipt.duration_ms = max(0,int((receipt.completed_at-receipt.started_at)*1000))
        return self._record(receipt)

    def _delegate_remote(self, request: DelegationRequest) -> DelegationResult:
        # Local routing is not authorization. Recheck the locally configured
        # trust before giving even an injected transport the request.
        if not self.trust_registry.is_trusted(request.target_node_id):
            return self._record(self._receipt(request, DELEGATION_REJECTED,
                                               error="Trusted peer required"))
        try:
            accepted = self.transport.send_delegation(deepcopy(request))
        except Exception:
            return self._record(self._receipt(request, DELEGATION_UNCERTAIN,
                                               error="Transport submission effect not established"))
        if accepted is not True:
            status = DELEGATION_REJECTED if accepted is False else DELEGATION_UNCERTAIN
            return self._record(self._receipt(request, status,
                                               error="No exact transport admission receipt"))
        with self._lock:
            self._active_delegations[request.delegation_id] = deepcopy(request)
            return self._record(self._receipt(request, DELEGATION_PENDING, mode="transport_submission"))

    def get_delegation_status(self, delegation_id: str) -> DelegationResult | None:
        with self._lock:
            request = deepcopy(self._active_delegations.get(delegation_id))
            known = deepcopy(self._delegation_results.get(delegation_id))
        if request is None:
            return known
        try:
            observed = self.transport.get_result(delegation_id)
        except Exception:
            observed = self._receipt(request, DELEGATION_UNCERTAIN,
                                      error="Transport result unavailable")
        if observed is None:
            return known
        with self._lock:
            if delegation_id not in self._active_delegations:
                return deepcopy(self._delegation_results.get(delegation_id))
            if not _same_identity(request, observed):
                # Do not settle another request using an unrelated receipt.
                return deepcopy(self._delegation_results.get(delegation_id))
            self._active_delegations.pop(delegation_id)
            if observed.status == DELEGATION_SIMULATED:
                receipt=self._receipt(request, DELEGATION_SIMULATED, mode="in_memory_fixture")
                receipt.result_metadata.update(simulated=True,
                    reported_status=observed.result_metadata.get("reported_status", "unknown")
                    if isinstance(observed.result_metadata,dict) else "unknown")
                receipt.verification_notes="Fixture receipt only; not real remote completion"
            else:
                receipt=self._receipt(request, DELEGATION_UNCERTAIN,
                    error="No authenticated remote terminal receipt supported")
            return self._record(receipt)

    def cancel_delegation(self, delegation_id: str) -> bool:
        with self._lock:
            request = deepcopy(self._active_delegations.get(delegation_id))
        if request is None:
            return False
        try:
            cancelled = self.transport.cancel_delegation(delegation_id)
        except Exception:
            cancelled = None
        if cancelled is not True:
            return False
        with self._lock:
            if self._active_delegations.pop(delegation_id, None) is None:
                return False
            self._record(self._receipt(request, DELEGATION_CANCELLED,
                                       mode="transport_cancel_receipt"))
            return True

    def get_delegation_history(self, limit: int = 100) -> list[DelegationResult]:
        if type(limit) is not int or limit <= 0:
            return []
        with self._lock:
            return deepcopy(self._delegation_history[-limit:])

    def wait_for_result(self, delegation_id: str, timeout_s: int = 300) -> DelegationResult | None:
        if type(timeout_s) not in (float,int) or not 0 <= timeout_s <= 86400 or not math.isfinite(timeout_s):
            raise ValueError("timeout must be finite and within one day")
        start = time.monotonic()
        while True:
            result = self.get_delegation_status(delegation_id)
            if result and result.status in _TERMINAL:
                return result
            if time.monotonic()-start >= timeout_s:
                # Timeout reports the observation only; does not cancel an effect.
                return DelegationResult(delegation_id, result.task_id if result else "",
                    self.local_node_id, result.target_node_id if result else "",
                    status=DELEGATION_TIMEOUT, error="No terminal receipt before timeout")
            time.sleep(min(0.1,max(0,timeout_s-(time.monotonic()-start))))


def create_task_delegator(node_registry: NodeRegistry, trust_registry: TrustRegistry,
                          node_router: NodeRouter, local_node_id: str,
                          transport: NodeTransport | None = None,
                          local_executor: Callable[[DelegationRequest], dict[str, Any]] | None = None) -> TaskDelegator:
    return TaskDelegator(node_registry, trust_registry, node_router, transport,
                         local_node_id, local_executor)
