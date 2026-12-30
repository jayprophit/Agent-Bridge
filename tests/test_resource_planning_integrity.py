import unittest
from resources import (ResourceScheduler, WorkloadDescriptor, ResourcePool, ResourceDescriptor,
                       AdaptiveBalancer, CPU_COMPUTE, GPU_COMPUTE, MODEL_INFERENCE, TESTING)

class ResourcePlanningIntegrityTests(unittest.TestCase):
    def test_missing_dependency_and_cycle_do_not_manufacture_schedule(self):
        s=ResourceScheduler()
        for jobs in ([WorkloadDescriptor("a",TESTING,depends_on=["absent"])],
                     [WorkloadDescriptor("a",TESTING,depends_on=["b"]),WorkloadDescriptor("b",TESTING,depends_on=["a"])],
                     [WorkloadDescriptor("a",TESTING,depends_on=["a"])]):
            with self.assertRaises(ValueError):s.order(jobs)
    def test_plan_is_detached_and_never_mutates_inputs(self):
        original=WorkloadDescriptor("a",TESTING,writes_files=["report.txt"])
        jobs=[original]
        plan=ResourceScheduler().order(jobs)
        plan[0][0].writes_files.append("other.txt")
        self.assertEqual(original.writes_files,["report.txt"])
        self.assertEqual(len(jobs),1)
    def test_duplicate_workload_identity_rejected(self):
        with self.assertRaises(ValueError):
            ResourceScheduler().order([WorkloadDescriptor("a",TESTING),WorkloadDescriptor("a",TESTING)])
    def test_lexical_path_aliases_serialize_conservatively(self):
        jobs=[WorkloadDescriptor("a",TESTING,writes_files=["./out/Report.txt"]),
              WorkloadDescriptor("b",TESTING,writes_files=["out\\report.TXT"])]
        self.assertEqual(len(ResourceScheduler().order(jobs)),2)
    def test_unknown_parent_traversal_refused_without_path_root(self):
        with self.assertRaises(ValueError):
            ResourceScheduler().order([WorkloadDescriptor("a",TESTING,writes_files=["out/../result"])])
    def test_pool_snapshot_and_unavailable_resource_cannot_be_routed(self):
        cpu=ResourceDescriptor("cpu",CPU_COMPUTE,capacity=8,available=0,serves=[MODEL_INFERENCE])
        pool=ResourcePool([cpu])
        cpu.available=8
        pool.get("cpu").available=8
        self.assertTrue(AdaptiveBalancer(pool).place(WorkloadDescriptor("x",MODEL_INFERENCE)).deferred)
    def test_gpu_required_never_silently_falls_back_to_cpu(self):
        pool=ResourcePool([ResourceDescriptor("cpu",CPU_COMPUTE,capacity=8,available=8,serves=[MODEL_INFERENCE])])
        w=WorkloadDescriptor("x",MODEL_INFERENCE,needs_gpu=True)
        self.assertTrue(AdaptiveBalancer(pool).place(w).deferred)
        pool.add(ResourceDescriptor("gpu",GPU_COMPUTE,capacity=100,available=100,serves=[MODEL_INFERENCE]))
        self.assertEqual(AdaptiveBalancer(pool).place(w).resource_id,"gpu")
    def test_invalid_benchmark_data_is_not_credited(self):
        pool=ResourcePool([ResourceDescriptor("cpu",CPU_COMPUTE,capacity=8,available=8,serves=[MODEL_INFERENCE])])
        class Broken:
            def for_workload(self,*args):return {"reliability":float("nan"),"tokens_per_second":"9000"}
        decision=AdaptiveBalancer(pool,benchmark_summary=Broken()).place(WorkloadDescriptor("x",MODEL_INFERENCE))
        self.assertFalse(decision.benchmark_evidence_used)
        self.assertTrue(__import__("math").isfinite(decision.score))
        for weights in ({"benchmark":float("inf")},{"bad":1},{"reliability":-1}):
            with self.assertRaises(ValueError):AdaptiveBalancer(pool,weights=weights)
    def test_invalid_pressure_or_priority_not_scored(self):
        from resources import PressureState
        pool=ResourcePool([ResourceDescriptor("cpu",CPU_COMPUTE,capacity=8,available=8,serves=[MODEL_INFERENCE])])
        b=AdaptiveBalancer(pool)
        with self.assertRaises(ValueError):b.place(WorkloadDescriptor("x",MODEL_INFERENCE,priority=101))
        with self.assertRaises(ValueError):b.place(WorkloadDescriptor("x",MODEL_INFERENCE),PressureState(cpu=float("nan")))
    def test_invalid_capacity_rejected(self):
        for capacity,available in ((0,1),(8,9),(float("nan"),1),(8,float("inf")),(-1,0),(True,0),(10**1000,1)):
            with self.assertRaises(ValueError):
                ResourcePool([ResourceDescriptor("cpu",CPU_COMPUTE,capacity=capacity,available=available)])
    def test_ram_vram_minima_require_matching_declared_available_resources(self):
        pool=ResourcePool([ResourceDescriptor("local:gpu",GPU_COMPUTE,capacity=100,available=100,serves=[MODEL_INFERENCE]),
                           ResourceDescriptor("remote:vram","VRAM",capacity=8192,available=8192)])
        w=WorkloadDescriptor("x",MODEL_INFERENCE,needs_gpu=True,min_vram_mb=4096,min_ram_mb=4096)
        self.assertTrue(AdaptiveBalancer(pool).place(w).deferred)
        pool.add(ResourceDescriptor("local:vram","VRAM",capacity=8192,available=4096))
        pool.add(ResourceDescriptor("local:ram","MEMORY",capacity=8192,available=4096))
        self.assertEqual(AdaptiveBalancer(pool).place(w).resource_id,"local:gpu")
        pool.add(ResourceDescriptor("local:ram","MEMORY",capacity=8192,available=2048))
        self.assertTrue(AdaptiveBalancer(pool).place(w).deferred)

if __name__=="__main__": unittest.main()
