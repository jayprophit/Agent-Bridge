"""Adaptive communication selection and capability negotiation (B33).

Agents negotiate the most appropriate available communication mechanism using
recipient capabilities, security, latency, bandwidth, energy, privacy,
reliability, interpretability and cost, with deterministic fallback ordering.

Fail-closed rules:
- Candidates are rejected when they cannot carry the required modality,
  classification, payload size, or do not meet minimum privacy/reliability.
- Scores are deterministic; ties break by candidate name.
- Unknown/out-of-range candidate fields are rejected.
Stdlib only.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Iterable

CLASSIFICATION_RANK = {"public": 0, "internal": 1, "restricted": 2, "secret": 3}


class NegotiationError(ValueError):
    pass


def _valid_number(value: Any) -> bool:
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value) and value >= 0
    except OverflowError:
        return False


@dataclass(frozen=True)
class ChannelCandidate:
    name: str
    protocol: str
    modalities: tuple[str, ...]
    max_payload: int
    latency_ms: float
    bandwidth_bps: float
    energy_cost: float  # relative units >= 0, lower is better
    privacy: float      # 0..1, higher is better
    reliability: float  # 0..1, higher is better
    interpretability: float  # 0..1, higher is better
    financial_cost: float   # relative units >= 0, lower is better
    max_classification: str = "internal"
    available: bool = True
    extra: dict[str, Any] = field(default_factory=dict)

    def validate(self) -> "ChannelCandidate":
        if not isinstance(self.name, str) or not self.name.strip() or len(self.name) > 100:
            raise NegotiationError("invalid candidate name")
        if not isinstance(self.protocol, str) or not self.protocol.strip():
            raise NegotiationError("invalid protocol")
        if not isinstance(self.modalities, tuple) or not self.modalities or not all(
                isinstance(m, str) and m for m in self.modalities):
            raise NegotiationError("invalid modalities")
        if type(self.max_payload) is not int or self.max_payload <= 0:
            raise NegotiationError("invalid max_payload")
        for k in ("latency_ms", "bandwidth_bps", "energy_cost", "financial_cost"):
            v = getattr(self, k)
            if not _valid_number(v):
                raise NegotiationError("invalid " + k)
        for k in ("privacy", "reliability", "interpretability"):
            v = getattr(self, k)
            if not isinstance(v, (int, float)) or isinstance(v, bool) or not (0.0 <= v <= 1.0):
                raise NegotiationError("invalid " + k)
        if self.max_classification not in CLASSIFICATION_RANK:
            raise NegotiationError("invalid max_classification")
        if not isinstance(self.available, bool):
            raise NegotiationError("available must be bool")
        return self


@dataclass(frozen=True)
class Requirements:
    modality: str
    payload_bytes: int = 0
    classification: str = "internal"
    min_privacy: float = 0.0
    min_reliability: float = 0.0
    min_interpretability: float = 0.0
    max_latency_ms: float | None = None
    min_bandwidth_bps: float = 0.0
    max_energy: float | None = None
    max_cost: float | None = None

    def validate(self) -> "Requirements":
        if not isinstance(self.modality, str) or not self.modality:
            raise NegotiationError("invalid modality")
        if type(self.payload_bytes) is not int or self.payload_bytes < 0:
            raise NegotiationError("invalid payload_bytes")
        if self.classification not in CLASSIFICATION_RANK:
            raise NegotiationError("invalid classification")
        for k in ("min_privacy", "min_reliability", "min_interpretability"):
            v = getattr(self, k)
            if not _valid_number(v) or v > 1:
                raise NegotiationError("invalid " + k)
        for k in ("max_latency_ms", "max_energy", "max_cost"):
            v = getattr(self, k)
            if v is not None and not _valid_number(v):
                raise NegotiationError("invalid " + k)
        if not _valid_number(self.min_bandwidth_bps):
            raise NegotiationError("invalid min_bandwidth_bps")
        return self


DEFAULT_WEIGHTS: dict[str, float] = {
    "privacy": 1.2, "reliability": 1.2, "interpretability": 0.8,
    "latency": 0.6, "energy": 0.4, "cost": 0.4,
}


def _norm_lower_better(v: float, worst: float | None) -> float:
    # A common unit scale preserves ordering when the caller specifies no cap.
    if worst is None:
        return 1.0 / (1.0 + v)
    if worst <= 0:
        return 1.0
    return max(0.0, 1.0 - (v / worst))


def _score(cand: ChannelCandidate, req: Requirements, weights: dict[str, float]) -> float:
    latency_worst = req.max_latency_ms
    energy_worst = req.max_energy
    cost_worst = req.max_cost
    return (
        weights["privacy"] * cand.privacy
        + weights["reliability"] * cand.reliability
        + weights["interpretability"] * cand.interpretability
        + weights["latency"] * _norm_lower_better(cand.latency_ms, latency_worst)
        + weights["energy"] * _norm_lower_better(cand.energy_cost, energy_worst)
        + weights["cost"] * _norm_lower_better(cand.financial_cost, cost_worst)
    )


def _infeasible_reasons(cand: ChannelCandidate, req: Requirements) -> list[str]:
    reasons: list[str] = []
    if not cand.available:
        reasons.append("unavailable")
    if req.modality not in cand.modalities:
        reasons.append("modality_unsupported")
    if cand.max_payload < req.payload_bytes:
        reasons.append("payload_too_large")
    if CLASSIFICATION_RANK[req.classification] > CLASSIFICATION_RANK[cand.max_classification]:
        reasons.append("classification_not_supported")
    if cand.privacy < req.min_privacy:
        reasons.append("privacy_too_low")
    if cand.reliability < req.min_reliability:
        reasons.append("reliability_too_low")
    if cand.interpretability < req.min_interpretability:
        reasons.append("interpretability_too_low")
    if req.max_latency_ms is not None and cand.latency_ms > req.max_latency_ms:
        reasons.append("latency_too_high")
    if cand.bandwidth_bps < req.min_bandwidth_bps:
        reasons.append("bandwidth_too_low")
    if req.max_energy is not None and cand.energy_cost > req.max_energy:
        reasons.append("energy_too_high")
    if req.max_cost is not None and cand.financial_cost > req.max_cost:
        reasons.append("cost_too_high")
    return reasons


def negotiate(candidates: Iterable[ChannelCandidate], req: Requirements, *,
              weights: dict[str, float] | None = None) -> dict[str, Any]:
    req.validate()
    w = dict(DEFAULT_WEIGHTS)
    if weights is not None:
        for k, v in weights.items():
            if k not in w or not _valid_number(v):
                raise NegotiationError("invalid weight: " + str(k)[:30])
            w[k] = float(v)
    ranked: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    names: set[str] = set()
    if not math.isfinite(sum(w.values())):
        raise NegotiationError("combined weights exceed numeric range")
    for cand in candidates:
        cand.validate()
        if cand.name in names:
            raise NegotiationError("duplicate candidate name: " + cand.name)
        names.add(cand.name)
        reasons = _infeasible_reasons(cand, req)
        if reasons:
            rejected.append({"name": cand.name, "reasons": reasons})
        else:
            ranked.append({"name": cand.name, "protocol": cand.protocol,
                           "score": _score(cand, req, w)})
    ranked.sort(key=lambda r: (-r["score"], r["name"]))
    for row in ranked:
        row["score"] = round(row["score"], 6)
    rejected.sort(key=lambda r: r["name"])
    return {"selected": ranked[0] if ranked else None,
            "fallback": ranked[1] if len(ranked) > 1 else None,
            "ranked": ranked, "rejected": rejected}
