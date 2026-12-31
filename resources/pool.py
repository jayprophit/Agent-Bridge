"""ResourcePool (v0.8). Builds the capability pool from profiler output.

Consumes DeviceCapabilityProfile dicts (and optional trusted-node summaries).
Never probes hardware itself.
"""
from __future__ import annotations

from typing import Any
from copy import deepcopy
import math
import threading

from resources.descriptors import (
    BACKEND_CONTROL_UNAVAILABLE, CACHE, CPU_COMPUTE, GPU_COMPUTE,
    MEDIA_ACCELERATOR, MEMORY, NETWORK_IO, NPU_COMPUTE, REMOTE_NODE_COMPUTE,
    STORAGE_IO, VRAM, ResourceDescriptor,
    BACKGROUND_INDEXING, BROWSER_RENDERING, CACHE_BUILD, CODE_ANALYSIS,
    COMPILATION, DATABASE_QUERY, EMBEDDINGS, FILE_ANALYSIS, MODEL_INFERENCE,
    NETWORK_TRANSFER, OCR, RAG_INDEXING, RENDER_3D, TESTING, TOKENIZATION,
    TTS, VIDEO_DECODE, VIDEO_ENCODE, VISION,
)

# Ollama exposes per-request GPU offload ("options": {"num_gpu": N}).
# Declared-partial: documented control, not benchmark-verified here.
OLLAMA_OFFLOAD_CONTROLS = ["num_gpu", "num_thread"]


def pool_from_device_profile(profile: dict[str, Any],
                             node_id: str = "local") -> list[ResourceDescriptor]:
    """Build pool resources from a DeviceCapabilityProfile dict."""
    pool: list[ResourceDescriptor] = []
    cpu = profile.get("cpu", {}) or {}
    gpu = profile.get("gpu", {}) or {}
    memory = profile.get("memory", {}) or {}
    network = profile.get("network", {}) or {}
    accelerators = profile.get("accelerators", []) or []
    media = profile.get("media", {}) or {}

    logical = int(cpu.get("logical_cores", 0) or 0)
    if logical:
        pool.append(ResourceDescriptor(
            resource_id=f"{node_id}:cpu", kind=CPU_COMPUTE,
            display_name=f"CPU ({cpu.get('model', 'unknown')})",
            capacity=float(logical), available=float(logical),
            backend="psutil", controls=["num_thread", "worker_count"],
            serves=[TOKENIZATION, FILE_ANALYSIS, CODE_ANALYSIS, COMPILATION,
                    TESTING, DATABASE_QUERY, CACHE_BUILD, BACKGROUND_INDEXING,
                    RAG_INDEXING, EMBEDDINGS, MODEL_INFERENCE]))
    ram_mb = int(memory.get("total_mb", 0) or 0)
    if ram_mb:
        pool.append(ResourceDescriptor(
            resource_id=f"{node_id}:ram", kind=MEMORY,
            display_name=f"RAM ({ram_mb} MB)",
            capacity=float(ram_mb),
            available=float(memory.get("available_mb", 0) or 0),
            backend="psutil", controls=["cache_size_mb", "concurrency"],
            serves=[MODEL_INFERENCE, RAG_INDEXING, EMBEDDINGS, CACHE_BUILD,
                    BACKGROUND_INDEXING, DATABASE_QUERY]))
    if gpu.get("vendor") and gpu.get("model"):
        vram = int(gpu.get("vram_mb", 0) or 0)
        serves = [MODEL_INFERENCE, VISION, OCR, RENDER_3D, BROWSER_RENDERING,
                  VIDEO_ENCODE, VIDEO_DECODE]
        controls = list(OLLAMA_OFFLOAD_CONTROLS) if vram else [BACKEND_CONTROL_UNAVAILABLE]
        pool.append(ResourceDescriptor(
            resource_id=f"{node_id}:gpu", kind=GPU_COMPUTE,
            display_name=f"GPU ({gpu.get('model')})",
            capacity=100.0, available=100.0,
            backend="ollama/vulkan/directml", controls=controls, serves=serves))
        if vram:
            pool.append(ResourceDescriptor(
                resource_id=f"{node_id}:vram", kind=VRAM,
                display_name=f"VRAM ({vram} MB)",
                capacity=float(vram), available=float(vram),
                backend="ollama", controls=list(OLLAMA_OFFLOAD_CONTROLS),
                serves=[MODEL_INFERENCE, VISION]))
    for acc in accelerators:
        if isinstance(acc, dict) and acc.get("available"):
            pool.append(ResourceDescriptor(
                resource_id=f"{node_id}:npu", kind=NPU_COMPUTE,
                display_name=f"NPU ({acc.get('model', 'unknown')})",
                capacity=100.0, available=100.0,
                backend=str(acc.get("vendor", "")) or "unknown",
                controls=[BACKEND_CONTROL_UNAVAILABLE],
                serves=[MODEL_INFERENCE, VISION, OCR]))
    if network.get("connected"):
        pool.append(ResourceDescriptor(
            resource_id=f"{node_id}:net", kind=NETWORK_IO,
            display_name=f"Network ({network.get('interface_type', 'unknown')})",
            capacity=100.0, available=100.0, backend="psutil",
            controls=[BACKEND_CONTROL_UNAVAILABLE],
            serves=[NETWORK_TRANSFER, BROWSER_RENDERING]))
    storage = profile.get("storage", {}) or {}
    if int(storage.get("total_mb", 0) or 0):
        pool.append(ResourceDescriptor(
            resource_id=f"{node_id}:storage", kind=STORAGE_IO,
            display_name="Storage I/O", capacity=100.0, available=100.0,
            backend="psutil", controls=["cache_size_mb"],
            serves=[CACHE_BUILD, RAG_INDEXING, BACKGROUND_INDEXING,
                    DATABASE_QUERY]))
        pool.append(ResourceDescriptor(
            resource_id=f"{node_id}:cache", kind=CACHE,
            display_name="Storage cache", capacity=100.0, available=100.0,
            backend="bridge-cache", controls=["cache_size_mb"],
            serves=[CACHE_BUILD, RAG_INDEXING, EMBEDDINGS]))
    if media.get("camera_present") or media.get("microphone_present"):
        pool.append(ResourceDescriptor(
            resource_id=f"{node_id}:media", kind=MEDIA_ACCELERATOR,
            display_name="Media devices (presence only)",
            capacity=1.0, available=1.0, backend="os-enumeration",
            controls=[BACKEND_CONTROL_UNAVAILABLE],
            serves=[VISION, OCR]))
    return pool


def remote_node_resource(node_id: str, display_name: str = "",
                         capacity_jobs: float = 2.0) -> ResourceDescriptor:
    """Advertise a trusted remote node as a compute resource."""
    return ResourceDescriptor(
        resource_id=f"node:{node_id}", kind=REMOTE_NODE_COMPUTE,
        display_name=display_name or f"Remote node {node_id}",
        capacity=capacity_jobs, available=capacity_jobs,
        backend=f"node:{node_id}", controls=["delegate", "cancel"],
        serves=[MODEL_INFERENCE, CODE_ANALYSIS, FILE_ANALYSIS, TESTING,
                RAG_INDEXING, EMBEDDINGS])


class ResourcePool:
    """ID-keyed declared snapshots, not a reservation or hardware verifier."""
    def __init__(self, resources: list[ResourceDescriptor] | None = None):
        self._resources: dict[str, ResourceDescriptor] = {}
        self._lock = threading.RLock()
        for r in resources or []:
            self.add(r)

    def add(self, resource: ResourceDescriptor) -> None:
        if (not isinstance(resource,ResourceDescriptor) or
                not isinstance(resource.resource_id,str) or not resource.resource_id.strip()):
            raise ValueError("valid resource identity required")
        value=deepcopy(resource)
        try:
            valid = (type(value.capacity) in (int,float) and type(value.available) in (int,float)
                     and 0 <= value.available <= value.capacity
                     and math.isfinite(value.capacity) and math.isfinite(value.available))
        except OverflowError:
            valid=False
        if not valid:
            raise ValueError("resource capacity and availability must be finite and consistent")
        if (not isinstance(value.backend,str) or not isinstance(value.serves,list)
                or not all(isinstance(w,str) for w in value.serves)):
            raise ValueError("invalid resource backend or workload declarations")
        with self._lock:
            self._resources[value.resource_id]=value

    def get(self, resource_id: str) -> ResourceDescriptor:
        with self._lock:
            return deepcopy(self._resources[resource_id])

    def ids(self) -> list[str]:
        with self._lock:
            return sorted(self._resources)

    def __len__(self) -> int:
        with self._lock:
            return len(self._resources)

    def by_kind(self, kind: str) -> list[ResourceDescriptor]:
        with self._lock:
            return deepcopy([r for r in self._resources.values() if r.kind == kind])

    def compatible(self, workload) -> list[ResourceDescriptor]:
        """Honor declared workload kind, backend, availability and hard minima.

        Same-node RAM and VRAM minima require explicit matching ID namespace
        (e.g. local:gpu, local:ram, local:vram). No claim of reservations,
        measured capacity, permission to use the device, or actual placement.
        """
        if (type(workload.needs_gpu) is not bool or
            type(workload.min_ram_mb) is not int or workload.min_ram_mb < 0 or
            type(workload.min_vram_mb) is not int or workload.min_vram_mb < 0):
            raise ValueError("invalid workload hardware requirements")
        with self._lock:
            resources=deepcopy(self._resources)

        def adequate(resource, suffix, kind, minimum):
            if not minimum:
                return True
            prefix,sep,_=resource.resource_id.rpartition(":")
            if not sep or not prefix:
                return False
            support=resources.get(prefix+":"+suffix)
            return support is not None and support.kind == kind and support.available >= minimum

        out=[]
        for r in resources.values():
            if r.available <= 0 or workload.kind not in r.serves:
                continue
            if workload.kind == MODEL_INFERENCE and r.kind not in (
                    CPU_COMPUTE,GPU_COMPUTE,NPU_COMPUTE,REMOTE_NODE_COMPUTE):
                continue
            if (workload.needs_gpu or workload.min_vram_mb) and r.kind != GPU_COMPUTE:
                continue
            if workload.backend and workload.backend != r.backend and workload.backend not in r.backend.split("/"):
                continue
            if not adequate(r,"ram",MEMORY,workload.min_ram_mb):
                continue
            if not adequate(r,"vram",VRAM,workload.min_vram_mb):
                continue
            out.append(r)
        return out

    def to_dict(self) -> dict[str, Any]:
        with self._lock:
            return {"resources":[r.to_dict() for r in self._resources.values()]}
