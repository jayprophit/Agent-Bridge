# Agent-Bridge

> **AI assistance disclosure:** This project was built with the assistance of AI coding assistants under the direction and review of Jonathan Powell. AI tools are not authors or copyright holders. See [AI_ASSISTANCE.md](AI_ASSISTANCE.md) and [LICENSE](LICENSE) for details.

A framework for connecting AI agents, models, tools and local resources through a unified runtime.

## Related repositories

- [`jayprophit/agent-bridge-comm`](https://github.com/jayprophit/agent-bridge-comm) — versioned communication, acknowledgements and reviewed engineering handoff evidence.
- [`jayprophit/hive-mind`](https://github.com/jayprophit/hive-mind) — intended permanent portfolio coordinator and local-first REA stack; Projects Pi remains the interim conversation pending qualification ([owner direction and candidate contract](https://github.com/jayprophit/hive-mind/pull/6)). Agent-Bridge retains its existing execution authority and permissions; this documentation does not enable any new provider or live integration.

## Layout

- Top-level `.py` modules + packages (`agent/`, `tools/`, `resources/`, …) are the runtime.
- `scripts/` — acceptance/evidence drivers (`python scripts/run_v08_acceptance.py`).
- `docs/releases/v0.8/` — human release reports (start with `V08_FINAL_VERIFICATION_REPORT.md`).
- `reports/v0.8/` — machine-readable evidence (`.json`).
- `docs/requirements/` — problem/solution registry + 450-item traceability.
- `docs/architecture/` — topical design docs. `config/` — example configs.

## Quick start

```powershell
python -m unittest discover -s tests -p "test_*.py"
python scripts/run_v08_acceptance.py --skip-regression
```

See `docs/REPRODUCIBLE_SETUP.md` for the full clean-machine path.

## What it is / is not

Agent Bridge is a local-first runtime that lets small AI models act as
tool-using agents: bridge loop (`bridge.py`) → policy/approvals →
workspace-scoped executor → verification. It is NOT a model, NOT an IDE,
NOT a cloud service, and NOT a robot controller.

## Architectural Principles

Agent Bridge is designed as a **language-neutral**, **toolchain-neutral**,
**frontend-neutral**, **backend-neutral**, **IDE-neutral**, and **project-neutral**
execution runtime. Its intended reusable execution architecture supports
full-stack and mixed-language projects.

Examples of supported language/toolchain families (architectural intent):
- C, C++, Rust, Python, JavaScript, TypeScript, Java, C#, Go, Swift, Kotlin, Dart
- SQL, Shell, PowerShell, assembly, shader languages, embedded C/C++
- and future adapters

**Important distinction**: ARCHITECTURAL INTENT ≠ CURRENTLY VERIFIED TOOL SUPPORT.
Not all listed languages are currently operational; support depends on
available local/connected toolchains. The runtime provides the orchestration
scaffolding; adapters must be implemented and verified per language/toolchain.

## Architecture

Flat top-level runtime modules (`bridge`, `runtime`, `executor`,
`policy`, providers under `models/providers/`, tools under
`tools/cat_*.py`, resources, voice, avatar, nodes, ides) — see
`docs/adr/ADR-001-flat-package-layout.md`. Tests live in `tests/`
(ADR-002). Release evidence: `docs/releases/`, `reports/`.
Schemas: `docs/*.json`. Configs: `bridge_config.json`, `config/`.

## Local data policy

Everything local/runtime/removable defaults under `local/` (acceptance,
sessions, logs, cache, workspaces, …), resolved from explicit path >
`AGENT_BRIDGE_LOCAL`/`AGENT_BRIDGE_ROOT` env > repository root
(`localdirs.py`). `local/` is git-ignored; release evidence stays in
`docs/`/`reports/`.

## Extension points

Providers (`models/providers/`), tool catalogs (`tools/cat_*.py` +
`ToolRegistry`), IDE embedding (`ides/embedding.py`), HTTP `/v1`
(`service.py`) and SDK (`client.py`). Examples: `examples/`.

## Security / versions

Model in `SECURITY.md`. Product line in `CHANGELOG.md` (runtime 0.6 /
API v1 independent of product releases). Licensed under AGPL-3.0-or-later (see LICENSE).

## Licence

First-party code and documentation in this repository are licensed under the
GNU Affero General Public License, version 3 or any later version
(`AGPL-3.0-or-later`). See [LICENSE](LICENSE). Third-party components and
dependencies remain under their own licences. The Aetherius estate multi-licence
model is described in [Aetherius-OS LICENSING.md](https://github.com/jayprophit/Aetherius-OS/blob/master/LICENSING.md).
