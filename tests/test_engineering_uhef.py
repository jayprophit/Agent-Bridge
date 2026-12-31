import json
import sys
import unittest
from dataclasses import replace
from unittest.mock import patch

from engineering_bridge.acceptance import ReviewError, ReviewTarget, verify_acceptance
from engineering_bridge.engine import BridgeError
from engineering_bridge.security import validate_any_review
from engineering_bridge.store import canonical_json
from tests.test_engineering_bridge import Base, SimHooks, instr, review
from executor import Executor
from protocol import parse_model_output, validate_action

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
except ImportError:
    Ed25519PrivateKey = None


def target():
    return ReviewTarget("jayprophit/agent-bridge", "a"*40, "b"*40,
                        "HAR-021", "pi", "reviewer", "c"*64)


class Controls(Base):
    def test_programme_denies_before_hooks(self):
        with self.assertRaises(BridgeError):
            self.bridge.configure(self.pid, requires_isolation="false")
        self.bridge.configure(self.pid, requires_isolation=True)
        hooks = SimHooks()
        self.bridge.run_cycle(self.pid, hooks=hooks)
        self.submit(review(instructions=[instr()]))
        self.bridge.run_cycle(self.pid, hooks=hooks)
        task = self.store.rows("tasks")[0]
        self.assertEqual(task["status"], "blocked")
        self.assertIn("ISOLATION_UNAVAILABLE", task["detail"])
        self.assertFalse(any(hooks.calls.values()))

    def test_no_conversion_loses_isolation_request(self):
        for flag in (True, 0, None, "false"):
            item = dict(instr(), requires_isolation=flag)
            for raw in (review(instructions=[item]), {"decision": "revise", "tasks": [item]}):
                self.assertFalse(validate_any_review(raw).ok)
            action = {"action": "list", "requires_isolation": flag}
            self.assertFalse(validate_action(action)[0])
            self.assertIsNone(parse_model_output(json.dumps(dict(action, arguments={})))[0])
            self.assertFalse(Executor(self.tmp).dispatch(action, approval_override=True)["executed"])

    def test_backend_missing(self):
        t = target()
        with patch.dict(sys.modules, {"cryptography.hazmat.primitives.asymmetric.ed25519": None}), self.assertRaisesRegex(ReviewError, "unavailable"):
            verify_acceptance(t, b"x", t.payload(b"x", "accept"), bytes(64),
                              trusted_keys={"pi": b"a"*32, "reviewer": b"b"*32})


@unittest.skipUnless(Ed25519PrivateKey, "requires optional verification backend")
class Decisions(Base):
    def setUp(self):
        super().setUp()
        self.key = Ed25519PrivateKey.generate()
        self.keys = {name: key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
                     for name, key in (("pi", Ed25519PrivateKey.generate()), ("reviewer", self.key))}

    def test_exact_binding(self):
        t = target()
        raw = t.payload(b"proof", "accept")
        sig = self.key.sign(raw)
        def check(expected=t, evidence=b"proof", record=raw, signature=sig, keys=None):
            return verify_acceptance(expected, evidence, record, signature,
                                     trusted_keys=self.keys if keys is None else keys)
        self.assertEqual(check(), check())
        for field, value in dict(repository="other/repo", commit="e"*40, tree="f"*40,
                                 requirement="HAR-038", implementer="other", reviewer="other",
                                 challenge="1"*64).items():
            with self.subTest(field=field), self.assertRaises(ReviewError):
                check(replace(t, **{field: value}))
        reject = t.payload(b"proof", "reject")
        for kwargs in (dict(evidence=b"other"), dict(record=raw+b" "), dict(keys={}),
                       dict(signature=bytes(64)), dict(record=reject, signature=self.key.sign(reject)),
                       dict(keys=dict(self.keys, pi=self.keys["reviewer"])),
                       dict(keys=dict(self.keys, reviewer=b"x"*32))):
            with self.assertRaises(ReviewError):
                check(**kwargs)
        with self.assertRaises(ReviewError):
            replace(t, reviewer="pi").payload(b"proof", "accept")

    def test_durable_binding(self):
        self.bridge.configure(self.pid, auto_publish=True)
        hooks = SimHooks()
        self.bridge.run_cycle(self.pid, hooks=hooks)
        self.submit(review(instructions=[dict(instr(), requirement_ids=["HAR-021"])]))
        self.bridge.run_cycle(self.pid, hooks=hooks)
        task = self.store.rows("tasks")[0]
        t = replace(target(), commit=task["commit_sha"])
        detail = json.loads(task["detail"])
        def verify():
            core = {k: task[k] for k in ("task_id","cycle_id","op","title","description","attempt")}
            core.update({k: detail[k] for k in ("execute","tests","independent_review","security_scan")})
            raw = t.payload(canonical_json(core).encode(), "accept")
            return self.bridge.verify_task_acceptance(task["task_id"], t, raw, self.key.sign(raw),
                                                      trusted_keys=self.keys)
        with self.assertRaisesRegex(ReviewError, "simulated"):
            verify()

    def test_signed_fixture_and_changed_durable_evidence(self):
        # Synthetic unit fixture for the successful branch, never external acceptance.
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
                return {"ok": True, "commit_sha": target().commit, "ci_status": "success"}

        self.bridge.configure(self.pid, auto_publish=True)
        self.bridge.run_cycle(self.pid, hooks=Fixture())
        self.submit(review(instructions=[dict(instr(), requirement_ids=["HAR-021"])]))
        self.bridge.run_cycle(self.pid, hooks=Fixture())
        task = self.store.rows("tasks")[0]
        detail = json.loads(task["detail"])
        core = {k: task[k] for k in ("task_id","cycle_id","op","title","description","attempt")}
        core.update({k: detail[k] for k in ("execute","tests","independent_review","security_scan")})
        raw = target().payload(canonical_json(core).encode(), "accept")
        sig = self.key.sign(raw)

        def verify():
            return self.bridge.verify_task_acceptance(task["task_id"], target(), raw, sig,
                                                      trusted_keys=self.keys)
        self.assertEqual(len(verify()), 64)
        detail["tests"]["new"] = True
        self.store.update("tasks", "task_id", task["task_id"], {"detail": canonical_json(detail)})
        with self.assertRaisesRegex(ReviewError, "evidence changed"):
            verify()
