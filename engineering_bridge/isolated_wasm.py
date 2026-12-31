"""Narrow, import-free integer WebAssembly execution in a disposable child."""
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile


# WebAssembly v1. Exactly one (i32)->i32 function, exported as run.
# No imports, memory, tables, globals, start function or trailing sections.
_PREFIX = bytes.fromhex("0061736d01000000 01060160017f017f 03020100 0707010372756e0000 0a")
_DRIVER = """
const fs = require('node:fs');
const moduleBytes = fs.readFileSync(0);
const instance = new WebAssembly.Instance(new WebAssembly.Module(moduleBytes), {});
process.stdout.write(String(instance.exports.run(Number(process.argv[1]))));
"""


@dataclass(frozen=True)
class Workload:
    module: bytes
    argument: int
    expected: int


class IsolatedWasm:
    def __init__(self, node_path, assignments, *, timeout_s=15.0):
        # Trusted host setting only. The comparison also excludes NaN and infinity.
        if type(timeout_s) not in (int, float) or not 0.1 <= timeout_s <= 15:
            raise ValueError("timeout_s must be between 0.1 and 15 seconds")
        self._timeout_s = float(timeout_s)
        node = Path(node_path)
        if not node.is_absolute():
            raise ValueError("trusted absolute Node path required")
        self.node = str(node.resolve())
        self.assignments = dict(assignments)

    def execute(self, task_id):
        job = self.assignments.get(task_id)
        if type(job) is not Workload or type(job.module) is not bytes:
            raise ValueError("missing workload")
        if any(type(n) is not int or not -(2**31) <= n < 2**31 for n in (job.argument, job.expected)):
            raise ValueError("invalid i32")
        data = job.module
        size = len(data) - len(_PREFIX) - 1
        if not (4 <= size <= 127 and data.startswith(_PREFIX + bytes([size, 1, size - 2, 0]))):
            raise ValueError("unsupported module layout")
        with tempfile.TemporaryDirectory() as scratch:
            # Windows needs the system directory for runtime startup and DLL loading.
            env = {"SystemRoot": os.environ["SystemRoot"]} if os.name == "nt" else {}
            result = subprocess.run(
                [self.node, "--max-old-space-size=32", "-e", _DRIVER, "--", str(job.argument)],
                input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=self._timeout_s,
                env=env, cwd=scratch, close_fds=True, check=True)
        value = int(result.stdout)
        if value != job.expected:
            raise ValueError("unexpected result")
        return {"ok": True, "integrated": True, "runtime": "import-free-wasm-v1",
                "module_sha256": hashlib.sha256(data).hexdigest(),
                "argument": job.argument, "result": value}
