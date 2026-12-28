"""Capability lifecycle ledger for Agent-Bridge-Comm (universal expansion s29).

Every capability must be tracked through the stage ladder:

  discovered -> registered -> mapped -> specified -> implemented -> connected
  -> integrated -> simulated -> executed -> tested -> fine_tuned
  -> security_qualified -> deployed -> independently_verified
  -> functionally_accepted

Rules enforced (fail-closed, stdlib only):
- A stage cannot be claimed unless all its prerequisites are claimed.
- A claimed stage requires a non-empty evidence string.
- A batch/module being "registered" never implies implemented.
- Ladder order is not forced between simulation/execution/testing branches;
  only the prerequisites in PREREQUISITES matter.

The ledger is data-only; it does not execute adapters or grant authority.
"""
from __future__ import annotations

from typing import Any

STAGES = (
    "discovered", "registered", "mapped", "specified", "implemented",
    "connected", "integrated", "simulated", "executed", "tested",
    "fine_tuned", "security_qualified", "deployed", "independently_verified",
    "functionally_accepted",
)

PREREQUISITES: dict[str, tuple[str, ...]] = {
    "discovered": (),
    "registered": ("discovered",),
    "mapped": ("registered",),
    "specified": ("mapped",),
    "implemented": ("specified",),
    "connected": ("implemented",),
    "integrated": ("connected",),
    "simulated": ("specified",),
    "executed": ("implemented",),
    "tested": ("implemented",),
    "fine_tuned": ("tested",),
    "security_qualified": ("tested",),
    "deployed": ("integrated", "security_qualified"),
    "independently_verified": ("tested",),
    "functionally_accepted": ("independently_verified",),
}

_PLACEHOLDER_EVIDENCE = {"", "-", "todo", "tbd", "n/a", "claimed", "done"}


class LedgerError(ValueError):
    pass


def validate_claims(claims: dict[str, str]) -> list[str]:
    """Return a list of validation errors for a {stage: evidence} mapping."""
    errors: list[str] = []
    for stage in claims:
        if stage not in STAGES:
            errors.append(f"UNKNOWN_STAGE:{stage}")
    for stage, evidence in claims.items():
        if stage not in STAGES:
            continue
        if not isinstance(evidence, str) or evidence.strip().lower() in _PLACEHOLDER_EVIDENCE:
            errors.append(f"MISSING_EVIDENCE:{stage}")
        for req in PREREQUISITES[stage]:
            if req not in claims:
                errors.append(f"MISSING_PREREQUISITE:{stage}<-{req}")
    return errors


def claim(claims: dict[str, str], stage: str, evidence: str) -> dict[str, str]:
    """Advance a capability by one stage, enforcing prerequisites and evidence."""
    if stage not in STAGES:
        raise LedgerError("unknown stage: " + str(stage))
    if not isinstance(evidence, str) or evidence.strip().lower() in _PLACEHOLDER_EVIDENCE:
        raise LedgerError("evidence required for stage: " + stage)
    missing = [r for r in PREREQUISITES[stage] if r not in claims]
    if missing:
        raise LedgerError(f"cannot claim {stage} before {missing}")
    out = dict(claims)
    out[stage] = evidence.strip()
    return out


def gaps(claims: dict[str, str]) -> list[str]:
    """Stages that are unclaimed but whose prerequisites are satisfied."""
    out = []
    for stage in STAGES:
        if stage in claims:
            continue
        if all(r in claims for r in PREREQUISITES[stage]):
            out.append(stage)
    return out


def summary(records: dict[str, dict[str, str]]) -> dict[str, Any]:
    """Validate a ledger of {capability_id: {stage: evidence}} and count stages."""
    counts = {s: 0 for s in STAGES}
    invalid: dict[str, list[str]] = {}
    for cid, claims in records.items():
        errs = validate_claims(claims)
        if errs:
            invalid[cid] = errs
        for s in claims:
            if s in counts:
                counts[s] += 1
    return {
        "capabilities": len(records),
        "stage_counts": counts,
        "invalid": invalid,
        "ok": not invalid,
    }


def registered_record(capability_id: str, source: str) -> dict[str, str]:
    """Baseline ledger record: only discovery/registration are honestly claimed."""
    return {
        "discovered": source,
        "registered": f"comm_registry:{capability_id}",
    }
