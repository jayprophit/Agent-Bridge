# UHEF HAR → Existing Mechanism Mapping (source audit)

Status legend: mapped (source/test mapping only), partial, missing. None are
independently accepted. Registered ≠ implemented. Enforcement: T=tell, S=show,
C=check, B=block.

The second pass covers 32 previously unaudited IDs at Bridge revision
`277a17e5fbc39e7543a5fa1d50621de4d3798186`. Each new row names the
source inspected and, when present, the test or workflow examined.
Missing means no matching implementation was located within the specified
repository. The cited symbol on a missing row is the closest mechanism
inspected. A source or test reference does not establish runtime success.

| HAR | Capability | Repo | Mechanism (source) | Enforcement | Tests / evidence | Status |
|---|---|---|---|---|---|---|
| HAR-001 | Repository instructions AGENTS.md | Agent-Bridge | docs/UNIVERSAL_COMMUNICATION_IMPLEMENTATION.md; docs/uhef | T | — | partial |
| HAR-002 | Hierarchical instruction management | Agent-Bridge | prompts_lib.py load_profile; no instruction precedence resolver found | — | — | missing |
| HAR-003 | Progressive context disclosure | Agent-Bridge | knowledge_fabric/context_broker.py ContextBroker.request_context; scoped disclosure without staged expansion | C | tests.test_ai_gateway_and_knowledge_fabric.test_context_package_privacy_filter | partial |
| HAR-004 | Context engineering | Agent-Bridge | memory.py SessionMemory.compact (local context only) | C | tests.test_memory_context.TestCompaction.test_preserves_critical_state | partial |
| HAR-005 | Prompt engineering | Agent-Bridge | prompts_lib.py load_profile | C | tests.test_prompts_presets.TestPromptProfiles.test_all_profiles_load | mapped |
| HAR-006 | Context window optimisation | Agent-Bridge | context.py ContextBudget.fit_results (character budget only) | C | tests.test_memory_context.TestBudget.test_measure_and_fit | partial |
| HAR-007 | Token and computational budgets | Agent-Bridge | task_dag.py TaskBudget; retry defaults only, no verified token ceiling | C | tests.test_task_dag.TestRetryBudget.test_budget_defaults | partial |
| HAR-008 | Dynamic skill discovery | Agent-Bridge | supply_chain_security.py SkillRegistry.get; explicit lookup only, no dynamic discovery found | — | — | missing |
| HAR-009 | Skill registry and versioning | Agent-Bridge | supply_chain_security.py SkillRegistry.trusted; in-memory version and commit checks | C | tests.test_supply_chain_security.TestRegistryPopularity.test_trust_requires_exact_version | partial |
| HAR-010 | Tool discovery and selection | Agent-Bridge | mcp_adapter.py parse_discovery; discovery metadata only | C | tests.test_mcp_adapter.TestDiscovery.test_parse_typed_records_with_opaque_remainder | partial |
| HAR-011 | MCP integration | Comm | comm_a2a_mcp.py (adapters only) | C/S | test_comm_a2a_mcp.py | partial (experimental) |
| HAR-012 | API and plugin integration | Agent-Bridge | mcp_adapter.py LoopbackTransport.request; loopback discovery only | C | tests.test_mcp_adapter.TestDiscovery.test_loopback_serves_discovery_only | partial |
| HAR-013 | Model-independent execution | Agent-Bridge | autonomous_loop.py AutonomousLoop.run; injected execution and verification callbacks | C | tests.test_autonomous_loop.LoopTests.test_success_path_verifies | partial |
| HAR-014 | Intelligent model routing | Agent-Bridge | models/model_router.py ModelRouter.route_by_requirements | C | tests.test_model_router_fitness.TestModelRouterFitnessIntegration.test_route_by_requirements_respects_resource_constraints | mapped |
| HAR-015 | Pre-execution hooks | Agent-Bridge | engineering_bridge/comm_runtime_adapter.py RuntimeAdapter.process | C/B | tests.test_engineering_comm_runtime.RuntimeAdapterTests.test_unauthorised_sender_and_wrong_recipient_rejected | partial |
| HAR-016 | Post-execution hooks | Agent-Bridge | engineering_bridge/comm_runtime_adapter.py RuntimeAdapter.process | C/B | tests.test_engineering_comm_runtime.RuntimeAdapterTests.test_authorised_execution_ack_and_evidence | partial |
| HAR-017 | File modification validation | Agent-Bridge | executor.py Executor.do_write | B | tests.test_m1c_policy_evidence.TestM1CRealExecutor.test_mocked_readback_mismatch_is_not_verified_success | mapped |
| HAR-018 | Automated error correction | Agent-Bridge | autonomous_loop.py AutonomousLoop.step; retry with injected repair and verifier | C | tests.test_autonomous_loop.LoopTests.test_fail_diagnose_change_retest_then_pass | partial |
| HAR-019 | Functional completion gates | Comm | qualification/qualification_gate.py | C | test_qualification_gate.py; run 52803486845 | mapped |
| HAR-020 | Automated regression testing | Comm | unittest manifests + Actions workflow | C | 103 tests, run 52803486845 | mapped |
| HAR-021 | Independent verification | Both | not implemented (CI is implementation-authored) | — | — | missing |
| HAR-022 | Architecture conformance testing | Agent-Bridge | system_adaptation.py LinuxKernelAdapter.facilities; platform contracts only | C | tests.test_system_adaptation.TestKernelContracts.test_linux_no_auto_modules | partial |
| HAR-023 | Circular reasoning detection | Agent-Bridge | errors.py FailureTracker.note; repeated errors do not detect circular reasoning | — | — | missing |
| HAR-024 | Repeated failure detection | Agent-Bridge | errors.py FailureTracker.exceeded | C | tests.test_failure_loops.TestFailureTracker.test_threshold | mapped |
| HAR-025 | Stalled execution recovery | Agent-Bridge | engineering_bridge/engine.py EngineeringBridge._recover_locked (ambiguous effects need reconciliation) | B | tests.test_engineering_execution_recovery.ExecutionRecovery.test_process_death_after_external_effect_never_replays | partial |
| HAR-026 | Deny/ask/allow policies | Comm | comm_acts.py authorize(); comm_http scopes | B/C | test_comm_acts.py, test_comm_security.py | partial |
| HAR-027 | Filesystem access controls | Comm | FileDropAdapter dir; comm_http static allowlist | C/B | test_comm_adapters.py, test_comm_http.py | partial |
| HAR-028 | Network access controls | Agent-Bridge | compute/ai_gateway.py AetheriusGateway.infer; provider privacy check only | B | tests.test_ai_gateway_and_knowledge_fabric.test_gateway_secret_local_only_blocks_remote | partial |
| HAR-029 | Secret/credential protection | Both | env-only tokens, prepublish hygiene, gate secret scan | C | test_engineering_prepublish; gate secret_patterns | mapped |
| HAR-030 | Sandboxed execution | Agent-Bridge | executor.py Sandbox; workspace path guard only, no process isolation | — | — | missing |
| HAR-031 | Permission boundary testing | Comm | strict boundary tests, scoped agents | C | test_comm_strict_boundary.py; test_comm_security.py | mapped |
| HAR-032 | Policy bypass resistance | Agent-Bridge | aether_policy_bridge.py evaluate_capability_request; session-scoped grant checks | B | tests.test_m1c_policy_evidence.TestM1CPolicy.test_other_session_cannot_use_exact_grant | partial |
| HAR-033 | Persistent memory | Agent-Bridge | memory.py SessionMemory.save | C | tests.test_memory_cache_log.TestMemory.test_record_and_persist | mapped |
| HAR-034 | Cross-session continuity | Agent-Bridge | autonomous_loop.py AutonomousLoop._restore | C | tests.test_autonomous_loop.LoopTests.test_checkpoint_resume | mapped |
| HAR-035 | Checkpoint and recovery | Both | SQLite outbox/inbox, leases, supervisor restart, execution reconciliation | C/B | test_comm_recovery.py, run_supervision_qualification | mapped |
| HAR-036 | Multi-agent collaboration | Agent-Bridge | engineering_bridge/comm_runtime_adapter.py RuntimeAdapter.process; synthetic delivery and acknowledgement | C | tests.test_engineering_comm_runtime.RuntimeAdapterTests.test_authorised_execution_ack_and_evidence | partial |
| HAR-037 | Planner, builder and tester separation | Agent-Bridge | routing.py RoleRouter.phase_role; planner and coder routing without tester isolation | C | tests.test_routing_review.TestRouting.test_phase_roles | partial |
| HAR-038 | Independent reviewer agents | Both | reviewer separation designed; no independent agent acceptance yet | — | — | missing |
| HAR-039 | Cost and resource optimisation | Agent-Bridge | resources/balancer.py AdaptiveBalancer.place (resource placement only) | B | tests.test_resource_planning_integrity.ResourcePlanningIntegrityTests.test_gpu_required_never_silently_falls_back_to_cpu | partial |
| HAR-040 | Harness performance benchmarking | Agent-Bridge | benchmarks/benchmark_history.py BenchmarkHistory.record; model observations only | C | tests.test_benchmark.BenchmarkHistoryTests.test_record_and_query | partial |
| HAR-041 | Component ablation testing | Agent-Bridge | benchmarks/benchmark_runner.py BenchmarkRunner.run_benchmark; no controlled component ablation found | — | — | missing |
| HAR-042 | Deterministic model-free testing | Both | stdlib unit tests, synthetic queue fixtures | C | all test suites | mapped |
| HAR-043 | Fault injection testing | Comm | qualification_gate negative control (11 mutations) | C | negative_control.json | mapped |
| HAR-044 | Continuous harness improvement | Agent-Bridge | benchmarks/benchmark_history.py BenchmarkHistory.record; no harness improvement cycle found | — | — | missing |
| HAR-045 | Automated blocker remediation | Agent-Bridge | autonomous_loop.py AutonomousLoop.step; bounded attempt switching only | B | tests.test_autonomous_loop.LoopTests.test_attempt_budget_blocks_and_switches | partial |
| HAR-046 | Evidence and provenance tracking | Comm | evidence manifests + SHA-256 digests in gate_result | C | gate_result.json, artifact digests | mapped |
| HAR-047 | Cryptographic attestations | Comm | HMAC message signing + artifact hashes; no independent attestation | C | test_comm_machine/security/crypto | partial |
| HAR-048 | Distributed harness federation | Both | pinned cross-repo runtime integration on clean runner | C | run_runtime_integration.py; run 52803486845 | partial |
| HAR-049 | Human authority and oversight | Agent-Bridge | policy.py ApprovalManager.decide | B | tests.test_events_approval.TestApprovalEvents.test_deny_emits_requested_and_denied | mapped |
| HAR-050 | Controlled self-building and self-management | Agent-Bridge | autonomous_loop.py AutonomousLoop.run; no qualified self-build and self-management cycle found | — | — | missing |
| HAR-051 | Harness versioning and rollback | Agent-Bridge | checkpoints.py GitManager.rollback; workspace snapshots only | C | tests.test_config_git.TestGitSafety.test_snapshot_and_rollback | partial |
| HAR-052 | Cross-platform qualification | Agent-Bridge | .github/workflows/m1k-crossos.yml; scoped checkpoint matrix only | C | ci/m1j_proof.py | partial |
| HAR-053 | Local, cloud and hybrid execution | Agent-Bridge | compute/ai_gateway.py AetheriusGateway.routing_dry_run; routing only | C | tests.test_ai_gateway_and_knowledge_fabric.test_gateway_routing_dry_run | partial |
| HAR-054 | Centralised and decentralised coordination | Agent-Bridge | nodes/node_router.py NodeRouter.route; simulated device delegation | C | tests.test_node_routing.WatchDesktopTests.test_watch_delegates_to_desktop | partial |
| HAR-055 | Nostr and blockchain integration | Agent-Bridge | engineering_bridge/comm_registry.py default_registry; Nostr catalogue entry only, no integrated transport found | — | — | missing |
| HAR-056 | Full-stack management dashboard | Agent-Bridge | nodes/supervisor.py SupervisorState.snapshot; state API only | C | tests.test_supervisor_dashboard.TestSupervisorAPI.test_state_snapshot | partial |
| HAR-057 | Observability/telemetry | Comm | /api/health, /api/ready, worker stats, audit chain | C | test_comm_workers, test_comm_recovery | mapped |
| HAR-058 | Requirements traceability | Both | lifecycle_ledger.py, programme_crosswalk.json, federation_registry.json | C | tests in Agent-Bridge PR #11 | partial |
| HAR-059 | Provider failure/fallback management | Comm | adapter failover, retry/dead-letter, queue fallback | C | test_comm_recovery.py | partial |
| HAR-060 | Continuous security qualification | Agent-Bridge | engineering_bridge/security.py redact_secrets; CI includes redaction regressions only | C | tests.test_engineering_security.TestRedact.test_github_tokens_masked | partial |

## Gaps requiring implementation next
- HAR-021 / HAR-038 independent reviewer separation and acceptance records.
- HAR-030 sandboxed execution (no isolation runtime integrated).
- No HAR capability is operationally qualified or independently accepted at this stage.
