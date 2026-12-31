"""ResourceScheduler (v0.8). Dependency/parallelism-aware work ordering.

Orders workloads respecting dependencies and write collisions; independent
workloads may run in parallel within lane budgets. Never schedules two
concurrent writers to the same file.
"""
from __future__ import annotations

from resources.descriptors import WorkloadDescriptor
from copy import deepcopy
import posixpath


def _write_identity(path: str) -> str:
    """Conservative lexical comparison, not a real filesystem lock."""
    if not isinstance(path,str) or not path.strip() or "\x00" in path:
        raise ValueError("invalid declared write path")
    value=path.replace("\\","/")
    if ".." in value.split("/"):
        raise ValueError("parent traversal requires an explicit workspace resolver")
    normalized=posixpath.normpath(value).casefold()
    if normalized in (".","/"):
        raise ValueError("write target must identify a path")
    return normalized


class ResourceScheduler:
    """Plans execution waves for a set of workloads."""

    def order(self, workloads: list[WorkloadDescriptor]) -> list[list[WorkloadDescriptor]]:
        """Group workloads into waves. Later waves depend on earlier ones.

        Within a wave, workloads are independent and collision-free.
        """
        remaining = deepcopy(list(workloads))
        if not all(isinstance(w,WorkloadDescriptor) and
                   isinstance(w.workload_id,str) and w.workload_id.strip()
                   for w in remaining):
            raise ValueError("valid workload identities required")
        by_id = {w.workload_id: w for w in remaining}
        if len(by_id) != len(remaining):
            raise ValueError("duplicate workload identity")
        paths = {}
        for w in remaining:
            if (not isinstance(w.depends_on,list)
                    or not all(isinstance(d,str) and d in by_id for d in w.depends_on)):
                raise ValueError("missing dependency")
            if w.workload_id in w.depends_on:
                raise ValueError("self dependency")
            if not isinstance(w.writes_files,list):
                raise ValueError("declared write targets must be a list")
            paths[w.workload_id] = {_write_identity(f) for f in w.writes_files}
        done: set[str] = set()
        waves: list[list[WorkloadDescriptor]] = []
        while remaining:
            wave: list[WorkloadDescriptor] = []
            claimed_files: set[str] = set()
            for w in list(remaining):
                if any(d not in done for d in w.depends_on):
                    continue
                if paths[w.workload_id] & claimed_files:
                    continue
                wave.append(w)
                claimed_files.update(paths[w.workload_id])
                remaining.remove(w)
            if not wave:
                # A cycle is not a restriction that serial order can solve.
                raise ValueError("cyclic dependencies; no valid schedule")
            for w in wave:
                done.add(w.workload_id)
            waves.append(wave)
        return waves

    def parallelizable(self, workloads: list[WorkloadDescriptor]) -> bool:
        """True if more than one workload can run concurrently."""
        waves = self.order(workloads)
        return any(len(wave) > 1 for wave in waves)
