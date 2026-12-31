"""Synthetic authorities and workloads only. No real acceptance is issued."""
from concurrent.futures import ThreadPoolExecutor
import json
import shutil
import subprocess
import threading
import unittest
from unittest.mock import patch

from engineering_bridge.acceptance import ReviewError
from engineering_bridge.engine import EngineeringBridge
from engineering_bridge.isolated_wasm import IsolatedWasm, Workload
from engineering_bridge.review_registry import ReviewRegistry
from engineering_bridge.store import BridgeStore
from tests.test_engineering_bridge import Base, SimHooks, instr, review
from tests.test_engineering_uhef import Ed25519PrivateKey

ADD_ONE = bytes.fromhex("0061736d01000000 01060160017f017f 03020100 0707010372756e0000 0a09010700200041016a0b")


class Fixture:
    def execute(self, task):
        return {"ok": True, "integrated": True}

    def verify(self, task, outcome):
        return {"ok": True}

    def independent_review(self, task, outcome):
        return {"ok": True, "reviewer": "checker"}

    def security_scan(self, task, outcome):
        return {"ok": True}

    def publish(self, task, outcome):
        return {"ok": True, "commit_sha": "a"*40, "ci_status": "success"}


@unittest.skipUnless(Ed25519PrivateKey, "optional signature backend")
class RegistryTests(Base):
    def setUp(self):
        super().setUp()
        self.owner = Ed25519PrivateKey.generate()
        self.root = self.owner.public_key().public_bytes_raw()
        self.registry = ReviewRegistry(self.bridge, self.root)
        self.author = self.enrol("pi", "implementer")
        self.reader = self.enrol("reader", "reviewer")
        self.bridge.configure(self.pid, auto_publish=True)
        self.bridge.run_cycle(self.pid, hooks=Fixture())
        self.submit(review(instructions=[dict(instr(), requirement_ids=["HAR-021"])]))
        self.bridge.run_cycle(self.pid, hooks=Fixture())
        self.task = self.store.rows("tasks")[0]["task_id"]

    def enrol(self, identity, role, key=None):
        key = key or Ed25519PrivateKey.generate()
        public = key.public_key().public_bytes_raw()
        payload = self.registry.enrolment(identity, role, public)
        self.registry.enrol(identity, role, public, self.owner.sign(payload), key.sign(payload))
        return key

    def issue(self):
        return self.registry.issue(self.task, repository="jayprophit/agent-bridge",
                                   commit="a"*40, tree="b"*40, requirement="HAR-021",
                                   implementer="pi", reviewer="reader", ttl=60)

    def test_proof_and_owner_required(self):
        key = Ed25519PrivateKey.generate()
        public = key.public_key().public_bytes_raw()
        data = self.registry.enrolment("other", "reviewer", public)
        for owner, proof in [(key, key), (self.owner, self.author)]:
            with self.assertRaises(ReviewError):
                self.registry.enrol("other", "reviewer", public, owner.sign(data), proof.sign(data))
        with self.assertRaises(ReviewError):
            ReviewRegistry(self.bridge, public)
        with self.assertRaises(ReviewError):
            self.enrol("alias", "reviewer", self.author)

    def test_replay_restart_and_revocation(self):
        nonce, payload, evidence = self.issue()
        self.assertEqual(json.loads(evidence)["task_id"], self.task)
        with self.assertRaises(ReviewError):
            self.registry.consume(nonce, self.author.sign(payload))
        sig = self.reader.sign(payload)
        receipt = self.registry.consume(nonce, sig)
        self.store.close()
        self.store = BridgeStore(self.db)
        self.registry = ReviewRegistry(EngineeringBridge(self.store), self.root)
        self.assertEqual(self.registry.current(receipt)["payload"], payload)
        with self.assertRaises(ReviewError):
            self.registry.consume(nonce, sig)
        outstanding, data, _ = self.issue()
        self.registry.revoke("reader", self.reader.public_key().public_bytes_raw())
        self.enrol("reader", "reviewer")
        with self.assertRaises(ReviewError):
            self.registry.current(receipt)
        with self.assertRaises(ReviewError):
            self.registry.consume(outstanding, self.reader.sign(data))
        with self.assertRaises(ReviewError):
            self.enrol("reader", "reviewer", self.reader)

    def test_expiry_and_changed_evidence(self):
        with patch.object(self.store, "now", return_value=100):
            nonce, data, _ = self.issue()
        for now in (99, 160):
            with patch.object(self.store, "now", return_value=now), self.assertRaises(ReviewError):
                self.registry.consume(nonce, self.reader.sign(data))
        nonce, data, _ = self.issue()
        self.store.update("tasks", "task_id", self.task, {"evidence_sha256": "0"*64})
        with self.assertRaises(ReviewError):
            self.registry.consume(nonce, self.reader.sign(data))

    def test_tampered_enrolment_no_longer_authorises(self):
        nonce, data, _ = self.issue()
        with self.store.tx() as db:
            db.execute("UPDATE review_keys_v1 SET owner_sig=? WHERE identity='reader'", (bytes(64),))
        with self.assertRaises(ReviewError):
            self.registry.consume(nonce, self.reader.sign(data))

    def test_two_database_connections_one_winner(self):
        nonce, data, _ = self.issue()
        sig = self.reader.sign(data)
        barrier = threading.Barrier(2)
        def worker(_):
            store = BridgeStore(self.db)
            try:
                registry = ReviewRegistry(EngineeringBridge(store), self.root)
                barrier.wait(timeout=10)
                return registry.consume(nonce, sig)
            except ReviewError as exc:
                return str(exc)
            finally:
                store.close()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(worker, range(2)))
        results.remove("unknown or spent nonce")
        self.assertEqual(self.registry.current(results[0])["signature"], sig)


class IsolationTests(Base):
    def prepare(self, node, job, **options):
        self.bridge.configure(self.pid, requires_isolation=True, execution_mode="manual_approval")
        self.bridge.run_cycle(self.pid, hooks=SimHooks())
        self.submit(review(instructions=[instr()]))
        self.bridge.run_cycle(self.pid, hooks=SimHooks())
        task = self.store.rows("tasks")[0]
        self.store.set_setting(self.pid, "owner_manual_approval", True)
        self.store.set_setting(self.pid, "approved_task:" + task["task_id"], True)
        backend = IsolatedWasm(node, {task["task_id"]: job}, **options)
        bridge = EngineeringBridge(self.store, isolated_backend=backend)
        hooks = SimHooks()
        bridge.run_task(task["task_id"], hooks)
        self.assertEqual(hooks.calls["execute"], 0)
        return self.store.rows("tasks")[0]

    @unittest.skipUnless(shutil.which("node"), "Node required")
    def test_real_module_with_host_verification(self):
        task = self.prepare(shutil.which("node"), Workload(ADD_ONE, 41, 42))
        self.assertEqual(task["status"], "verified", task["detail"])
        self.assertEqual(json.loads(task["detail"])["execute"]["result"], 42)

    def test_slow_start_uses_host_budget(self):
        def slow_run(command, *, timeout, **kwargs):
            if timeout < 4:
                raise subprocess.TimeoutExpired(command, timeout)
            return subprocess.CompletedProcess(command, 0, stdout=b"42")

        with patch("subprocess.run", side_effect=slow_run) as run:
            task = self.prepare(self.tmp+"/node", Workload(ADD_ONE, 41, 42))
        self.assertEqual(run.call_args.kwargs["timeout"], 15.0)
        self.assertEqual(task["status"], "verified", task["detail"])

    def test_host_timeout_blocks_without_retry(self):
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("node", 1.5)) as run:
            task = self.prepare(self.tmp+"/node", Workload(ADD_ONE, 41, 42), timeout_s=1.5)
        run.assert_called_once()
        self.assertEqual(run.call_args.kwargs["timeout"], 1.5)
        self.assertEqual(task["status"], "blocked")
        self.assertEqual(json.loads(task["detail"])["blocker"],
                         "ISOLATED_EXECUTION_FAILED: TimeoutExpired")

    def test_reject_invalid_timeout(self):
        for value in (True, False, None, "1", -1, 0, 0.01, 15.01, float("nan"), float("inf")):
            with self.subTest(timeout=value), self.assertRaises(ValueError):
                IsolatedWasm(self.tmp+"/node", {}, timeout_s=value)

    def test_missing_runtime_does_not_fall_back(self):
        task = self.prepare(self.tmp+"/absent", Workload(ADD_ONE, 3, 4))
        self.assertEqual(task["status"], "blocked")

    def test_reject_extra_sections_before_start(self):
        for module in (ADD_ONE+b"\x00", ADD_ONE[:8]+b"\x02\x01\x00"+ADD_ONE[8:]):
            with patch("subprocess.run") as run, self.assertRaises(ValueError):
                IsolatedWasm(self.tmp+"/absent", {"id": Workload(module, 3, 4)}).execute("id")
            run.assert_not_called()

    @unittest.skipUnless(shutil.which("node"), "Node required")
    def test_timeout_and_wrong_output(self):
        loop = ADD_ONE[:-10] + bytes.fromhex("0b01090003400c000b41000b")
        node = shutil.which("node")
        with self.assertRaises(subprocess.TimeoutExpired):
            IsolatedWasm(node, {"id": Workload(loop, 0, 2)}, timeout_s=1.5).execute("id")
        with self.assertRaises(ValueError):
            IsolatedWasm(node, {"id": Workload(ADD_ONE, 0, 2)}).execute("id")
