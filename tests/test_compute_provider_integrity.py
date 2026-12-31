"""Local placement is explicit, no real provider execution."""
import unittest
from compute.providers import (
    ComputeRecord, ComputeRegistry, route_compute, STATUS_AVAILABLE,
    STATUS_SIMULATED, EVIDENCE_SIMULATED,
)

class ComputeProviderIntegrityTests(unittest.TestCase):
    def rec(self, pid, local, kind="local-cpu", status=STATUS_AVAILABLE, evidence="declared"):
        return ComputeRecord(pid,kind,"fixture",local,status,evidence)
    def registry(self,*records):
        r=ComputeRegistry()
        for record in records:
            r.register(record)
        return r
    def test_explicit_empty_catalog_does_not_probe_or_invent_cpu(self):
        with self.assertRaises(RuntimeError):
            route_compute("general",registry=ComputeRegistry(),
                          ollama_probe=lambda: self.fail("explicit registry must not probe"))
    def test_unknown_privacy_and_remote_or_unknown_locality_fail_closed(self):
        r=self.registry(self.rec("remote","remote","remote-gpu"),self.rec("other","unknown"))
        for privacy in ("local-first","typo"):
            with self.assertRaises((ValueError,RuntimeError)):
                route_compute("general",privacy=privacy,registry=r,preferred_provider="remote")
        decision=route_compute("general",privacy="remote-ok",registry=r,preferred_provider="remote")
        self.assertEqual(decision.provider_id,"remote")
        with self.assertRaises(RuntimeError):
            route_compute("general",privacy="remote-ok",registry=self.registry(self.rec("other","unknown")))
    def test_local_first_never_prefers_remote_over_local(self):
        r=self.registry(self.rec("remote","remote","remote-gpu"),self.rec("local-cpu","local"))
        d=route_compute("general",registry=r,preferred_provider="remote")
        self.assertEqual(d.provider_id,"local-cpu")
        self.assertTrue(d.fallback_used)
    def test_quantum_or_ternary_cannot_succeed_with_ordinary_cpu_label(self):
        r=self.registry(self.rec("local-cpu","local"))
        for capability in ("quantum","bitnet"):
            with self.assertRaises(RuntimeError):
                route_compute(capability,registry=r,preferred_provider="local-cpu")
    def test_simulator_cannot_be_registered_as_observed_physical_backend(self):
        with self.assertRaises(ValueError):
            self.registry(self.rec("sim-qpu","local","sim-qpu"))
        with self.assertRaises(ValueError):
            self.registry(self.rec("ternary-emu","local","ternary-emu",STATUS_SIMULATED))
    def test_inference_rejects_unrelated_preference_and_invalid_declared_metadata(self):
        r=self.registry(self.rec("local-cpu","local"),
                        self.rec("sim-qpu","local","sim-qpu",STATUS_SIMULATED,EVIDENCE_SIMULATED))
        self.assertEqual(route_compute("llm",registry=r,preferred_provider="sim-qpu").provider_id,"local-cpu")
        with self.assertRaises(ValueError):
            self.registry(self.rec("bad",{"unknown":True}))
    def test_catalog_reads_and_input_record_are_detached(self):
        rec=self.rec("local-cpu","local")
        r=self.registry(rec)
        rec.local_or_remote="remote"
        r.describe("local-cpu").status="unavailable"
        r.list_available()[0].provider_id="spoof"
        self.assertEqual(r.describe("local-cpu").local_or_remote,"local")
        self.assertEqual(route_compute("general",registry=r).provider_id,"local-cpu")
    def test_capability_specific_route_uses_matching_kind_not_arbitrary_id(self):
        r=self.registry(self.rec("local-cpu","local"),
                        self.rec("custom-sim","local","sim-qpu",STATUS_SIMULATED,EVIDENCE_SIMULATED))
        d=route_compute("quantum",registry=r,preferred_provider="local-cpu")
        self.assertEqual(d.provider_id,"custom-sim")
        self.assertTrue(d.simulated)

if __name__ == "__main__":
    unittest.main()
