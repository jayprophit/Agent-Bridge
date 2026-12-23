# Fork Intake — Agent-Bridge

**Generated:** 2026-12-23 · **Assigned forks:** 8 · **Source:** `FORK-ABSORPTION-MAP.json`

> **Routing assignment only.** Upstream code has **not** been imported or adopted. Every entry requires upstream purpose, licence and security review plus tests before any code reuse. No fork secrets/credentials are included.

## Layers

| Layer | Forks |
|---|---:|
| `BACKEND` | 5 |
| `CONTAINERS` | 2 |
| `NETWORK` | 1 |

## Assigned forks

| Fork | Upstream | Layer | Licence | Role / use | Adoption route |
|---|---|---|---|---|---|
| [firecracker](https://github.com/jayprophit/firecracker) | [firecracker](https://github.com/jayprophit/firecracker) | `CONTAINERS` | Apache-2.0 | microVM isolation and fast disposable worker sandboxes | Study architecture and tests; reimplement/adapt only the required boot, isolation, process, VM/container, update or runtime patterns behind Aetherius-owned APIs. |
| [gvisor](https://github.com/jayprophit/gvisor) | [gvisor](https://github.com/jayprophit/gvisor) | `CONTAINERS` | Apache-2.0 | userspace kernel/container isolation | Study architecture and tests; reimplement/adapt only the required boot, isolation, process, VM/container, update or runtime patterns behind Aetherius-owned APIs. |
| [inspector](https://github.com/jayprophit/inspector) | [inspector](https://github.com/jayprophit/inspector) | `BACKEND` | null | IDE/agent/developer workflow reference | Extract agent loops, browser control, code editing, terminal, workflow, extension and multi-agent patterns; keep Aetherius Orchestrator canonical. |
| [phone-harness](https://github.com/jayprophit/phone-harness) | [phone-harness](https://github.com/jayprophit/phone-harness) | `NETWORK` | MIT | networking/messaging/device protocol reference | Use protocols and transport patterns through replaceable adapters; keep policy/identity in Aetherius, not in the external transport. |
| [playwright](https://github.com/jayprophit/playwright) | [playwright](https://github.com/jayprophit/playwright) | `BACKEND` | Apache-2.0 | deterministic browser automation/testing | Extract agent loops, browser control, code editing, terminal, workflow, extension and multi-agent patterns; keep Aetherius Orchestrator canonical. |
| [python-sdk](https://github.com/jayprophit/python-sdk) | [python-sdk](https://github.com/jayprophit/python-sdk) | `BACKEND` | MIT | compute/model runtime or compiler reference | Benchmark as replaceable engines/backends; wrap behind canonical inference/execution-target contracts rather than hard-code into Genesis. |
| [servers](https://github.com/jayprophit/servers) | [servers](https://github.com/jayprophit/servers) | `BACKEND` | NOASSERTION | purpose not safe to infer from repository name; upstream verification required | Identify upstream owner, exact purpose, license, default branch and unique capability first; then map to a canonical Aetherius/Genesis destination. |
| [typescript-sdk](https://github.com/jayprophit/typescript-sdk) | [typescript-sdk](https://github.com/jayprophit/typescript-sdk) | `BACKEND` | NOASSERTION | compute/model runtime or compiler reference | Benchmark as replaceable engines/backends; wrap behind canonical inference/execution-target contracts rather than hard-code into Genesis. |
