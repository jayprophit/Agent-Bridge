import unittest
from types import SimpleNamespace
from engineering_bridge.crabbox_provider import (
    CrabboxProvider, ExecutionRequest, ExecutionResult, ProviderError, PROVIDER_ID,
)


def req(**kw):
    base = dict(task_id="T1", repository="jayprophit/Genesis", commit="abc123",
                command=["python3", "-m", "unittest"], timeout_seconds=30, max_cost_gbp=0.0,
                provider="local-container")
    base.update(kw)
    return ExecutionRequest(**base)


class CrabboxProviderTests(unittest.TestCase):
    def test_discovery_and_health_with_fake_version(self):
        p = CrabboxProvider(version_runner=lambda: "0.86.0\n", job_runner=lambda r: None)
        self.assertEqual(p.discover()["version"], "0.86.0")
        self.assertEqual(p.health()["healthy"], False)
        self.assertTrue(p.capabilities()["available"] is False)

    def test_live_disabled_fails_closed(self):
        p = CrabboxProvider(version_runner=lambda: "0.86.0", job_runner=lambda r: None)
        with self.assertRaises(ProviderError) as cm:
            p.execute(req())
        self.assertEqual(cm.exception.kind, "not_qualified")

    def test_invalid_request_rejected(self):
        p = CrabboxProvider(live_enabled=True, job_runner=lambda r: None)
        for bad in [req(task_id=""), req(command=[]), req(timeout_seconds=0), req(max_cost_gbp=-1)]:
            with self.assertRaises(ProviderError):
                p.execute(bad)

    def test_nonzero_budget_rejected(self):
        p = CrabboxProvider(live_enabled=True, job_runner=lambda r: None)
        with self.assertRaises(ProviderError) as cm:
            p.execute(req(max_cost_gbp=0.01))
        self.assertEqual(cm.exception.kind, "budget_violation")

    def test_unauthorised_provider_rejected(self):
        p = CrabboxProvider(live_enabled=True, job_runner=lambda r: None,
                            allowed_providers=("local-container",))
        with self.assertRaises(ProviderError) as cm:
            p.execute(req(provider="github-codespaces"))
        self.assertEqual(cm.exception.kind, "provider_not_authorised")

    def test_structured_result_and_artifact_digest(self):
        raw = SimpleNamespace(status="completed", exit_code=0, stdout="OK\n", stderr="")
        p = CrabboxProvider(version_runner=lambda: "0.86.0", live_enabled=True,
                            job_runner=lambda r: raw, allowed_providers=("local-container",))
        result = p.execute(req())
        self.assertEqual(result.task_id, "T1")
        self.assertEqual(result.provider_id, PROVIDER_ID)
        self.assertEqual(result.exit_code, 0)
        self.assertIn("stdout_sha256", result.artifacts)
        receipt = p.receipt(result)
        self.assertEqual(receipt["status"], "completed")
        self.assertEqual(len(receipt["sha256"]), 64)

    def test_timeout_classified(self):
        def slow(r):
            raise TimeoutError()
        p = CrabboxProvider(live_enabled=True, job_runner=slow)
        with self.assertRaises(ProviderError) as cm:
            p.execute(req())
        self.assertEqual(cm.exception.kind, "timeout")

    def test_cancel_truthful_and_receipt_present(self):
        p = CrabboxProvider()
        self.assertFalse(p.cancel("T1")["cancelled"])
        r = ExecutionResult(task_id="T1", provider_id=PROVIDER_ID, status="failed")
        self.assertEqual(p.receipt(r)["task_id"], "T1")


if __name__ == "__main__":
    unittest.main()
