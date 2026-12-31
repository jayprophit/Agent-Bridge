# UHEF HAR → Existing Mechanism Mapping (initial audit slice)

Status legend: mapped (source/test mapping only), partial, missing. None are
independently accepted. Registered ≠ implemented. Enforcement: T=tell, S=show,
C=check, B=block.

| HAR | Capability | Repo | Mechanism (source) | Enforcement | Tests / evidence | Status |
|---|---|---|---|---|---|---|
| HAR-001 | Repository instructions AGENTS.md | Agent-Bridge | docs/UNIVERSAL_COMMUNICATION_IMPLEMENTATION.md; docs/uhef | T | — | partial |
| HAR-004 | Context engineering | Agent-Bridge | memory.py SessionMemory.compact (local context only) | C | tests.test_memory_context.TestCompaction.test_preserves_critical_state | partial |
| HAR-006 | Context window optimisation | Agent-Bridge | context.py ContextBudget.fit_results (character budget only) | C | tests.test_memory_context.TestBudget.test_measure_and_fit | partial |
| HAR-011 | MCP integration | Comm | comm_a2a_mcp.py (adapters only) | C/S | test_comm_a2a_mcp.py | partial (experimental) |
| HAR-014 | Intelligent model routing | Agent-Bridge | models/model_router.py ModelRouter.route_by_requirements | C | tests.test_model_router_fitness.TestModelRouterFitnessIntegration.test_route_by_requirements_respects_resource_constraints | mapped |
| HAR-015 | Pre-execution hooks | Agent-Bridge | comm_runtime_adapter.py RuntimeAdapter.process | C/B | test_engineering_comm_runtime.py | partial |
| HAR-016 | Post-execution hooks | Agent-Bridge | comm_runtime_adapter.py RuntimeAdapter.process | C/B | test_engineering_comm_runtime.py | partial |
| HAR-019 | Functional completion gates | Comm | qualification/qualification_gate.py | C | test_qualification_gate.py; run 52803486845 | mapped |
| HAR-020 | Automated regression testing | Comm | unittest manifests + Actions workflow | C | 103 tests, run 52803486845 | mapped |
| HAR-021 | Independent verification | Both | not implemented (CI is implementation-authored) | — | — | missing |
| HAR-025 | Stalled execution recovery | Agent-Bridge | engineering_bridge/engine.py EngineeringBridge._recover_locked (ambiguous effects need reconciliation) | B | tests.test_engineering_execution_recovery.ExecutionRecovery.test_process_death_after_external_effect_never_replays | partial |
| HAR-026 | Deny/ask/allow policies | Comm | comm_acts.py authorize(); comm_http scopes | B/C | test_comm_acts.py, test_comm_security.py | partial |
| HAR-027 | Filesystem access controls | Comm | FileDropAdapter dir; comm_http static allowlist | C/B | test_comm_adapters.py, test_comm_http.py | partial |
| HAR-029 | Secret/credential protection | Both | env-only tokens, prepublish hygiene, gate secret scan | C | test_engineering_prepublish; gate secret_patterns | mapped |
| HAR-030 | Sandboxed execution | Agent-Bridge | not implemented | — | — | missing |
| HAR-031 | Permission boundary testing | Comm | strict boundary tests, scoped agents | C | test_comm_strict_boundary.py; test_comm_security.py | mapped |
| HAR-033 | Persistent memory | Agent-Bridge | memory.py SessionMemory.save | C | tests.test_memory_cache_log.TestMemory.test_record_and_persist | mapped |
| HAR-035 | Checkpoint and recovery | Both | SQLite outbox/inbox, leases, supervisor restart, execution reconciliation | C/B | test_comm_recovery.py, run_supervision_qualification | mapped |
| HAR-038 | Independent reviewer agents | Both | reviewer separation designed; no independent agent acceptance yet | — | — | missing |
| HAR-039 | Cost and resource optimisation | Agent-Bridge | resources/balancer.py AdaptiveBalancer.place (resource placement only) | B | tests.test_resource_planning_integrity.ResourcePlanningIntegrityTests.test_gpu_required_never_silently_falls_back_to_cpu | partial |
| HAR-042 | Deterministic model-free testing | Both | stdlib unit tests, synthetic queue fixtures | C | all test suites | mapped |
| HAR-043 | Fault injection testing | Comm | qualification_gate negative control (11 mutations) | C | negative_control.json | mapped |
| HAR-046 | Evidence and provenance tracking | Comm | evidence manifests + SHA-256 digests in gate_result | C | gate_result.json, artifact digests | mapped |
| HAR-047 | Cryptographic attestations | Comm | HMAC message signing + artifact hashes; no independent attestation | C | test_comm_machine/security/crypto | partial |
| HAR-048 | Distributed harness federation | Both | pinned cross-repo runtime integration on clean runner | C | run_runtime_integration.py; run 52803486845 | partial |
| HAR-057 | Observability/telemetry | Comm | /api/health, /api/ready, worker stats, audit chain | C | test_comm_workers, test_comm_recovery | mapped |
| HAR-058 | Requirements traceability | Both | lifecycle_ledger.py, programme_crosswalk.json, federation_registry.json | C | tests in Agent-Bridge PR #11 | partial |
| HAR-059 | Provider failure/fallback management | Comm | adapter failover, retry/dead-letter, queue fallback | C | test_comm_recovery.py | partial |

## Gaps requiring implementation next
- HAR-021 / HAR-038 independent reviewer separation and acceptance records.
- HAR-030 sandboxed execution (no isolation runtime integrated).
- No HAR capability is operationally qualified or independently accepted at this stage.
