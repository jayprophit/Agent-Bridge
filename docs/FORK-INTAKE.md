# Fork Intake — Agent-Bridge

**Generated:** 2026-12-23 · **Assigned forks:** 8 · **Provenance:** live GitHub API 2026-12-23

> **Routing + provenance only.** Upstream source code has **not** been vendored or copied. Every entry requires licence, purpose, security and test review before adoption.

## Layers

| Layer | Forks |
|---|---:|
| `BACKEND` | 5 |
| `CONTAINERS` | 2 |
| `NETWORK` | 1 |

## Assigned forks with verified upstream provenance

| Fork | Upstream | Fork head SHA | Layer | Licence | Role / use | Adoption route |
|---|---|---|---|---|---|---|
| [firecracker](https://github.com/jayprophit/firecracker) | [firecracker-microvm/firecracker](https://github.com/firecracker-microvm/firecracker) | `9157d2e973bc` | `CONTAINERS` | Apache-2.0 | microVM isolation and fast disposable worker sandboxes | Study architecture and tests; reimplement/adapt only the required boot, isolation, process, VM/container, update or runtime patterns behind Aetherius-owned APIs. |
| [gvisor](https://github.com/jayprophit/gvisor) | [gvisor/gvisor](https://github.com/gvisor/gvisor) | `8865c1523f7a` | `CONTAINERS` | Apache-2.0 | userspace kernel/container isolation | Study architecture and tests; reimplement/adapt only the required boot, isolation, process, VM/container, update or runtime patterns behind Aetherius-owned APIs. |
| [inspector](https://github.com/jayprophit/inspector) | [modelcontextprotocol/inspector](https://github.com/modelcontextprotocol/inspector) | `795b1bb30ac8` | `BACKEND` | NOASSERTION | IDE/agent/developer workflow reference | Extract agent loops, browser control, code editing, terminal, workflow, extension and multi-agent patterns; keep Aetherius Orchestrator canonical. |
| [phone-harness](https://github.com/jayprophit/phone-harness) | [phone-harness/phone-harness](https://github.com/phone-harness/phone-harness) | `6e47f24cd1d6` | `NETWORK` | MIT | networking/messaging/device protocol reference | Use protocols and transport patterns through replaceable adapters; keep policy/identity in Aetherius, not in the external transport. |
| [playwright](https://github.com/jayprophit/playwright) | [microsoft/playwright](https://github.com/microsoft/playwright) | `d1ead3ecca23` | `BACKEND` | Apache-2.0 | deterministic browser automation/testing | Extract agent loops, browser control, code editing, terminal, workflow, extension and multi-agent patterns; keep Aetherius Orchestrator canonical. |
| [python-sdk](https://github.com/jayprophit/python-sdk) | [modelcontextprotocol/python-sdk](https://github.com/modelcontextprotocol/python-sdk) | `9972c21aa420` | `BACKEND` | MIT | compute/model runtime or compiler reference | Benchmark as replaceable engines/backends; wrap behind canonical inference/execution-target contracts rather than hard-code into Genesis. |
| [servers](https://github.com/jayprophit/servers) | [modelcontextprotocol/servers](https://github.com/modelcontextprotocol/servers) | `d73f99efbfd4` | `BACKEND` | NOASSERTION | purpose not safe to infer from repository name; upstream verification required | Identify upstream owner, exact purpose, license, default branch and unique capability first; then map to a canonical Aetherius/Genesis destination. |
| [typescript-sdk](https://github.com/jayprophit/typescript-sdk) | [modelcontextprotocol/typescript-sdk](https://github.com/modelcontextprotocol/typescript-sdk) | `5ecc791d81a7` | `BACKEND` | NOASSERTION | compute/model runtime or compiler reference | Benchmark as replaceable engines/backends; wrap behind canonical inference/execution-target contracts rather than hard-code into Genesis. |

Machine-readable provenance: `docs/UPSTREAM-PROVENANCE.json` and `docs/FORK-INTAKE.json`.
