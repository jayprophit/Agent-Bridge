"""VM-B compute provider registry + routing policy (P9).

Providers describe EXTERNAL compute (the VM-B laboratory): Genesis never
runs inside them and they never define Genesis identity. Simulated
backends (ternary emulator, quantum simulator) are labeled simulated and
are never credited with physical performance they do not possess.
"""
from __future__ import annotations

import socket
import threading
from dataclasses import replace
from dataclasses import dataclass, field
from typing import Callable

STATUS_AVAILABLE = "available"
STATUS_DEGRADED = "degraded"
STATUS_UNAVAILABLE = "unavailable"
STATUS_SIMULATED = "simulated"

EVIDENCE_OBSERVED = "observed"
EVIDENCE_DECLARED = "declared"
EVIDENCE_SIMULATED = "simulated"

PRIVACY_LOCAL_FIRST = "local-first"
PRIVACY_BALANCED = "balanced"
PRIVACY_REMOTE_OK = "remote-ok"


@dataclass
class ComputeRecord:
    provider_id: str
    kind: str  # local-cpu | ollama | ternary-emu | sim-qpu
    backend: str
    local_or_remote: str = "unknown"  # local | remote | unknown
    status: str = STATUS_UNAVAILABLE
    evidence: str = EVIDENCE_DECLARED
    controls: str = "BACKEND_CONTROL_UNAVAILABLE"
    note: str = ""


@dataclass
class ComputeDecision:
    provider_id: str
    kind: str
    reasons: list[str] = field(default_factory=list)
    fallback_used: bool = False
    fallback_from: str = ""
    simulated: bool = False


class ComputeRegistry:
    """Catalog of VM-B compute providers with honest status labels."""

    def __init__(self) -> None:
        self._providers: dict[str, ComputeRecord] = {}
        self._lock = threading.RLock()

    def register(self, record: ComputeRecord) -> None:
        if not isinstance(record, ComputeRecord) or not isinstance(record.provider_id, str) or not record.provider_id.strip():
            raise ValueError("provider_id is required")
        if not all(isinstance(getattr(record, name), str) for name in
                   ("kind", "backend", "local_or_remote", "status", "evidence", "controls", "note")):
            raise ValueError("provider metadata must be strings")
        if record.status not in (STATUS_AVAILABLE, STATUS_DEGRADED, STATUS_UNAVAILABLE, STATUS_SIMULATED):
            raise ValueError("unknown provider status")
        if record.evidence not in (EVIDENCE_OBSERVED, EVIDENCE_DECLARED, EVIDENCE_SIMULATED):
            raise ValueError("unknown provider evidence")
        if record.local_or_remote not in ("local", "remote", "unknown"):
            raise ValueError("unknown provider locality")
        if record.status != STATUS_UNAVAILABLE:
            if (record.status == STATUS_SIMULATED) != (record.evidence == EVIDENCE_SIMULATED):
                raise ValueError("simulated status and evidence disagree")
            if record.kind in ("sim-qpu", "ternary-emu") and record.status != STATUS_SIMULATED:
                raise ValueError("simulator cannot claim actual hardware status")
        with self._lock:
            self._providers[record.provider_id] = replace(record)

    def describe(self, provider_id: str) -> ComputeRecord | None:
        with self._lock:
            value = self._providers.get(provider_id)
            return replace(value) if value is not None else None

    def __len__(self) -> int:
        with self._lock:
            return len(self._providers)

    def list_available(self) -> list[ComputeRecord]:
        with self._lock:
            return [replace(r) for r in self._providers.values()
                    if r.status in (STATUS_AVAILABLE, STATUS_DEGRADED, STATUS_SIMULATED)]

    @staticmethod
    def default_records(ollama_reachable: bool = False) -> list[ComputeRecord]:
        return [
            ComputeRecord(
                provider_id="local-cpu",
                kind="local-cpu",
                backend="cpu",
                local_or_remote="local",
                status=STATUS_AVAILABLE,
                evidence=EVIDENCE_OBSERVED,
                controls="local-process",
                note="Host CPU via local process execution.",
            ),
            ComputeRecord(
                provider_id="ollama",
                kind="ollama",
                backend="ollama:/api/chat",
                local_or_remote="local",
                status=STATUS_AVAILABLE if ollama_reachable else STATUS_UNAVAILABLE,
                evidence=EVIDENCE_OBSERVED if ollama_reachable else EVIDENCE_DECLARED,
                controls="local-daemon" if ollama_reachable else "BACKEND_CONTROL_UNAVAILABLE",
                note="Local Ollama daemon." if ollama_reachable
                else "Ollama daemon not reached; not used.",
            ),
            ComputeRecord(
                provider_id="ternary-emu",
                kind="ternary-emu",
                backend="emulated-encoder",
                local_or_remote="local",
                status=STATUS_SIMULATED,
                evidence=EVIDENCE_SIMULATED,
                note="Ternary/bitpacked emulation only; no ternary silicon.",
            ),
            ComputeRecord(
                provider_id="sim-qpu",
                kind="sim-qpu",
                backend="cpu-fallback",
                local_or_remote="local",
                status=STATUS_SIMULATED,
                evidence=EVIDENCE_SIMULATED,
                note="Quantum simulator on CPU; no quantum effects, no QPU.",
            ),
        ]


def probe_ollama(host: str = "127.0.0.1", port: int = 11434,
                 timeout_s: float = 1.0) -> bool:
    """True when a local Ollama daemon answers TCP. Never blocks long."""
    try:
        with socket.create_connection((host, port), timeout=timeout_s):
            return True
    except OSError:
        return False


def route_compute(capability: str,
                  privacy: str = PRIVACY_LOCAL_FIRST,
                  registry: ComputeRegistry | None = None,
                  preferred_provider: str = "",
                  ollama_probe: Callable[[], bool] | None = None) -> ComputeDecision:
    """Return a local placement decision, never execute a provider.

    Only explicit remote-ok opts into a remote catalog entry. Unknown locality
    is never eligible. This legacy catalog does not authenticate remote hosts
    or authorize disclosure even when a remote placement is selected.
    """
    if privacy not in (PRIVACY_LOCAL_FIRST, PRIVACY_BALANCED, PRIVACY_REMOTE_OK):
        raise ValueError("unknown compute privacy policy")
    if registry is None:
        registry = ComputeRegistry()
        for record in ComputeRegistry.default_records(
                ollama_reachable=(ollama_probe or probe_ollama)()):
            registry.register(record)
    eligible_localities = ("local", "remote") if privacy == PRIVACY_REMOTE_OK else ("local",)
    available = {r.provider_id: r for r in registry.list_available()
                 if r.local_or_remote in eligible_localities}
    capability = (capability or "").lower()
    # No ordinary CPU or unrelated preferred provider may masquerade as a
    # successful low-bit/quantum request. Only explicitly labelled simulators
    # are represented in this catalog.
    required_kind = ("sim-qpu" if capability in ("qpu", "quantum", "quantum-sim")
                     else "ternary-emu" if capability in ("ternary", "bitnet", "low-bit")
                     else "")
    if required_kind:
        available = {pid:r for pid,r in available.items()
                     if r.kind == required_kind and r.status == STATUS_SIMULATED}

    def decide(record: ComputeRecord, reason: str, fallback_from: str = "") -> ComputeDecision:
        return ComputeDecision(provider_id=record.provider_id, kind=record.kind,
                               reasons=[reason], fallback_used=bool(fallback_from),
                               fallback_from=fallback_from,
                               simulated=record.status == STATUS_SIMULATED)

    if capability in ("ml-inference", "llm", "chat"):
        available = {pid:r for pid,r in available.items() if r.kind in ("ollama", "local-cpu")}
    if preferred_provider in available:
        return decide(available[preferred_provider], "preferred eligible provider")
    fallback = preferred_provider if preferred_provider else ""
    # Deterministic selection independent of insertion order; prefer actual
    # local placement within the eligible set.
    ranked = sorted(available.values(), key=lambda r: (r.local_or_remote != "local",r.provider_id))
    if not ranked:
        raise RuntimeError("no compute provider available for requested capability and privacy")
    if required_kind:
        return decide(ranked[0], "requested capability is simulator-only", fallback)
    if capability in ("ml-inference", "llm", "chat"):
        for kind in ("ollama", "local-cpu"):
            matching = [r for r in ranked if r.kind == kind]
            if matching:
                return decide(matching[0], "local model preferred for inference" if kind == "ollama"
                              else "inference falls back to host CPU",
                              fallback or ("ollama" if kind == "local-cpu" else ""))
        raise RuntimeError("no compatible inference provider in this catalog")
    cpu = [r for r in ranked if r.kind == "local-cpu"]
    if cpu:
        return decide(cpu[0], "default host-CPU placement", fallback)
    return decide(ranked[0], "eligible non-CPU provider selected", fallback or "local-cpu")
