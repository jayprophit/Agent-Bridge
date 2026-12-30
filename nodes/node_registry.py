"""Node registry: detached, coherent in-process capability snapshots.

This catalog is not an authenticated device-identity system. Registration and
updates are explicit local caller operations; reading or retaining a descriptor
does not grant authority to mutate the registry.
"""
from __future__ import annotations

import copy
from dataclasses import fields
import math
import threading
import time
from typing import Any

from nodes.node_descriptor import (LIMITED_NODE, NODE_OFFLINE, NODE_ONLINE, OWNER_NODE, TRUSTED_NODE,
                                   UNTRUSTED_NODE, NodeDescriptor)


_FIELDS = frozenset(f.name for f in fields(NodeDescriptor))
_UPDATE_FIELDS = _FIELDS - {"node_id", "last_seen"}


def _load(value):
    if type(value) not in (int, float) or not 0 <= value <= 1 or not math.isfinite(value):
        raise ValueError("current_load must be a finite value from zero to one")
    return float(value)


class NodeRegistry:
    """Thread-safe catalog; public reads return detached point-in-time copies."""

    def __init__(self):
        self._nodes: dict[str, NodeDescriptor] = {}
        self._local_node_id: str = ""
        self._lock = threading.RLock()

    def register(self, node: NodeDescriptor) -> None:
        """Replace/register a local snapshot under its immutable registry ID."""
        if not isinstance(node, NodeDescriptor):
            raise ValueError("NodeDescriptor required")
        detached = copy.deepcopy(node)
        if not isinstance(detached.node_id, str) or not detached.node_id.strip():
            raise ValueError("node_id must be non-empty")
        detached.current_load = _load(detached.current_load)
        with self._lock:
            self._nodes[detached.node_id] = detached

    def unregister(self, node_id: str) -> None:
        with self._lock:
            self._nodes.pop(node_id, None)

    def get(self, node_id: str) -> NodeDescriptor:
        with self._lock:
            if node_id not in self._nodes:
                raise KeyError(f"node not found: {node_id}")
            return copy.deepcopy(self._nodes[node_id])

    def update(self, node_id: str, updates: dict[str, Any]) -> NodeDescriptor:
        """Apply an entire explicit field update; never rebind the registry ID."""
        if not isinstance(updates, dict) or not set(updates) <= _UPDATE_FIELDS:
            raise ValueError("unknown, immutable or registry-managed node field")
        change = copy.deepcopy(updates)
        if "current_load" in change:
            change["current_load"] = _load(change["current_load"])
        with self._lock:
            if node_id not in self._nodes:
                raise KeyError(f"node not found: {node_id}")
            updated = copy.deepcopy(self._nodes[node_id])
            for key, value in change.items():
                setattr(updated, key, value)
            updated.last_seen = time.monotonic()
            self._nodes[node_id] = updated
            return copy.deepcopy(updated)

    def set_local_node(self, node_id: str) -> None:
        with self._lock:
            self._local_node_id = node_id

    def get_local_node(self) -> NodeDescriptor | None:
        with self._lock:
            node = self._nodes.get(self._local_node_id)
            return copy.deepcopy(node) if node is not None else None

    def list_nodes(self, online_only: bool = False,
                   trust_level: str = "") -> list[NodeDescriptor]:
        with self._lock:
            nodes = [n for n in self._nodes.values()
                     if (not online_only or n.online) and (not trust_level or n.trust_level == trust_level)]
            return copy.deepcopy(sorted(nodes, key=lambda n: n.node_id))

    def online_nodes(self) -> list[NodeDescriptor]:
        return self.list_nodes(online_only=True)

    def trusted_nodes(self) -> list[NodeDescriptor]:
        return [n for n in self.list_nodes() if n.trust_level in (OWNER_NODE, TRUSTED_NODE)]

    def find_by_capability(self, tool_id: str) -> list[NodeDescriptor]:
        return [n for n in self.list_nodes() if n.is_capable_of(tool_id)]

    def find_by_model(self, model_id: str) -> list[NodeDescriptor]:
        return [n for n in self.list_nodes() if n.has_model(model_id)]

    def find_by_device_class(self, device_class: str) -> list[NodeDescriptor]:
        return [n for n in self.list_nodes() if n.device_class == device_class]

    def search(self, query: str, limit: int = 20) -> list[NodeDescriptor]:
        words = [w.lower() for w in query.split() if w]
        scored = []
        for node in self.list_nodes():
            hay = f"{node.node_id} {node.display_name} {node.description} " \
                  f"{node.platform} {node.device_class} " \
                  f"{' '.join(node.tools)} {' '.join(node.models)}".lower()
            score = sum(2 for w in words if w in hay)
            if score:
                scored.append((score, node))
        scored.sort(key=lambda t: (-t[0], t[1].node_id))
        return [n for _, n in scored[:limit]]

    def mark_offline(self, node_id: str) -> None:
        with self._lock:
            if node_id in self._nodes:
                self._nodes[node_id].online = False
                self._nodes[node_id].last_seen = time.monotonic()

    def mark_online(self, node_id: str) -> None:
        with self._lock:
            if node_id in self._nodes:
                self._nodes[node_id].online = True
                self._nodes[node_id].last_seen = time.monotonic()

    def update_heartbeat(self, node_id: str, load: float = 0.0) -> None:
        observed = _load(load)
        with self._lock:
            if node_id in self._nodes:
                self._nodes[node_id].last_seen = time.monotonic()
                self._nodes[node_id].current_load = observed
                self._nodes[node_id].online = True

    def cleanup_stale(self, timeout_seconds: int = 300) -> list[str]:
        with self._lock:
            now = time.monotonic()
            stale = [node_id for node_id,node in self._nodes.items()
                     if now-node.last_seen>timeout_seconds]
            for node_id in stale:
                del self._nodes[node_id]
            return stale

    def __len__(self) -> int:
        with self._lock:
            return len(self._nodes)

    def ids(self) -> list[str]:
        with self._lock:
            return sorted(self._nodes)
