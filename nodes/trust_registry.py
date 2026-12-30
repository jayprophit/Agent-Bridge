"""TrustRegistry (v0.7). Node trust and pairing management.

Manages trust relationships between nodes for secure cross-device coordination.
"""
from __future__ import annotations

import time
import threading
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from typing import Any

from nodes.node_descriptor import (
    OWNER_NODE, TRUSTED_NODE, LIMITED_NODE, UNTRUSTED_NODE,
    TRUST_LEVELS,
)


@dataclass
class TrustRecord:
    """Record of trust relationship between nodes."""
    node_id: str
    trust_level: str = UNTRUSTED_NODE
    paired_at: float | None = None
    last_verified: float | None = None
    capabilities_verified: list[str] = field(default_factory=list)
    notes: str = ""
    
    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_PRIORITY = {OWNER_NODE: 4, TRUSTED_NODE: 3, LIMITED_NODE: 2, UNTRUSTED_NODE: 1}


class TrustRegistry:
    """Registry of trust relationships between nodes.
    
    Trust levels:
    - OWNER_NODE: This device (highest trust)
    - TRUSTED_NODE: Explicitly paired and verified node
    - LIMITED_NODE: Known node with limited capabilities
    - UNTRUSTED_NODE: Unknown or unverified node (default)
    
    Discovery does NOT imply trust. Nodes must be explicitly paired.
    """
    
    def __init__(self, local_node_id: str):
        self.local_node_id = local_node_id
        self._trust_records: dict[str, TrustRecord] = {}
        self._lock = threading.RLock()
        
        # Local node is always OWNER_NODE
        self._trust_records[local_node_id] = TrustRecord(
            node_id=local_node_id,
            trust_level=OWNER_NODE,
            paired_at=time.monotonic(),
            last_verified=time.monotonic(),
        )
    
    def get_trust_level(self, node_id: str) -> str:
        """Get trusted local metadata, never a peer-supplied descriptor claim."""
        with self._lock:
            if node_id == self.local_node_id:
                return OWNER_NODE
            record = self._trust_records.get(node_id)
            return record.trust_level if record else UNTRUSTED_NODE

    def is_trusted(self, node_id: str, min_level: str = TRUSTED_NODE) -> bool:
        """Fail closed on an unknown trust threshold."""
        if not isinstance(min_level, str) or min_level not in _PRIORITY:
            return False
        return _PRIORITY[self.get_trust_level(node_id)] >= _PRIORITY[min_level]

    def pair_node(self, node_id: str, trust_level: str = TRUSTED_NODE,
                  capabilities_verified: list[str] | None = None,
                  notes: str = "") -> TrustRecord:
        """Explicit local pairing record; returned data cannot mutate authority."""
        if not isinstance(node_id, str) or not node_id.strip():
            raise ValueError("node_id required")
        if trust_level not in TRUST_LEVELS:
            raise ValueError(f"Invalid trust level: {trust_level}")
        if node_id == self.local_node_id:
            # Existing callers may refresh the local record as a peer;
            # the immutable local-owner identity always wins.
            trust_level = OWNER_NODE
        elif trust_level == OWNER_NODE:
            raise ValueError("remote peer cannot be local owner")
        if capabilities_verified is not None and (
            not isinstance(capabilities_verified, list) or
            not all(isinstance(cap, str) and cap for cap in capabilities_verified)
        ):
            raise ValueError("verified capability IDs must be strings")
        with self._lock:
            record = self._trust_records.get(node_id)
            if record is None:
                record = TrustRecord(node_id=node_id, paired_at=time.monotonic())
                self._trust_records[node_id] = record
            record.trust_level = trust_level
            record.last_verified = time.monotonic()
            if capabilities_verified is not None:
                record.capabilities_verified = list(capabilities_verified)
            record.notes = notes
            return deepcopy(record)

    def unpair_node(self, node_id: str) -> bool:
        with self._lock:
            if node_id == self.local_node_id:
                return False
            return self._trust_records.pop(node_id, None) is not None

    def downgrade_trust(self, node_id: str, reason: str = "") -> TrustRecord | None:
        with self._lock:
            if node_id == self.local_node_id:
                return None
            record = self._trust_records.get(node_id)
            if record:
                if record.trust_level == TRUSTED_NODE:
                    record.trust_level = LIMITED_NODE
                elif record.trust_level == LIMITED_NODE:
                    record.trust_level = UNTRUSTED_NODE
                record.notes = f"{record.notes}; Downgraded: {reason}".strip("; ")
                record.last_verified = time.monotonic()
            return deepcopy(record)

    def get_trusted_nodes(self, min_level: str = TRUSTED_NODE) -> list[str]:
        if not isinstance(min_level, str) or min_level not in _PRIORITY:
            return []
        with self._lock:
            return [nid for nid, rec in self._trust_records.items()
                    if _PRIORITY[rec.trust_level] >= _PRIORITY[min_level]]

    def get_all_records(self) -> list[TrustRecord]:
        with self._lock:
            return deepcopy(list(self._trust_records.values()))

    def to_dict(self) -> dict[str, Any]:
        with self._lock:
            return {"local_node_id": self.local_node_id,
                    "records": {nid: rec.to_dict() for nid, rec in self._trust_records.items()}}


def create_trust_registry(local_node_id: str) -> TrustRegistry:
    """Factory to create a TrustRegistry."""
    return TrustRegistry(local_node_id)