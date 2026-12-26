# Polsia intake: pinned reconnaissance and first Knowledge Fabric connection

Source: [jayprophit/Polsia-free-v1-unlimited](https://github.com/jayprophit/Polsia-free-v1-unlimited/tree/8a650412e862b98e90e75bdc7c9884743ccd03bb8a52784f0337dd9aabe60bf2), main at `8a650412e862b98e90e75bdc7c9884743ccd03bb8a52784f0337dd9aabe60bf2`. Git tree `cdf469ccae6171b4a209a9252aea382e20208517a6f35f815fca9d61906148ab`. Complete nontruncated Git tree metadata fetched 2026-12-26. Destination refs are pinned in the accompanying JSON. This is a read-only source assessment, not a product migration or retirement decision.

## Inventory evidence

- 8,246 Git blobs/files, 833 directory entries, 465,375,905 summed file bytes.
- 5,285 unique blob identities: 2,961 repeated file entries (109,055,990 repeated bytes). These are exact object-identity repetitions within the source repository; do not remove any before reachability and restoration checks.
- `app/`: 2,404 files, including 2,111 vendored node_modules files, 144 files in current and previous distributions, 47 src files, 8 JS test files, 16 bridge files (including cache/log files).
- `graphify-out/`: 2,770 files including 2,760 cache entries, manifest, graph and report. Graphify CLI execution and data ingestion were not performed. Existing Genesis graph import should be audited for namespace collisions and evidence/privacy filtering.
- `investigation.cany/`: 2,329 files, including 2,305 evidence files. `checks/`: 568 files. `capture/`: 30 files. Preserve as restricted research evidence; do not use screenshots/assets, copied wording or pixel-diff targets as production UI.
- `.hive/knowledge.db`: 51,761,152 bytes; `.hive/knowledge.json`: 1,766,244 bytes. Both exist in the public source tree, but neither has been opened, evaluated, ingested or copied. Treat as potentially sensitive until the owner verifies schema, row contents, secrets, private communications and third-party rights. Prefer an owner-controlled private backup and a strict approved-field export, not a wholesale public database copy.
- No project-level licence file was found outside vendored dependencies by conventional licence/notice filenames. The Node package is marked private; do not infer a redistribution licence from repository visibility or comments. Preserve dependency notices, provenance and owner-original code boundaries.

The source's historical handoff reports 63 JS and 10 Python tests passing in November; those tests and the build were not re-executed in this intake. Static source inspection included main JS mechanism modules, Python bridge contracts and selected tests/documentation, not every file or asset. Some catalogued paths are metadata references only. No claim of source correctness, licensing clearance or product completeness is made.

## Reuse and qualification

The accompanying manifest has 15 component groups with 45 distinct source file references and destination paths that exist at the recorded canonical revisions. Each group has one proposed owner; project-scoped retrieval preserves that ownership. Dispositions are recommendations pending code review, tests and rights review, not permanent requirement IDs.

| Owner | First functional work after intake |
| --- | --- |
| Aetherius ONE | Adapt role/team lifecycle and action/approval UI to the existing Hive Mind, ProgrammeControlStore, task board and budget authority; register work through the authoritative task lifecycle. |
| Agent Bridge | Adapt local search, provider capability negotiation and authenticated connectors to the existing Knowledge Fabric, ToolRegistry and runtime. This branch implements ranked retrieval of curated intake metadata, not arbitrary source files. |
| Genesis | Link user interaction and knowledge concepts to native Hive Mind, identity, memory and KnowledgeGraphStore. Analyse the SQLite export schema read-only before mapping approved data; validate Graphify compatibility and namespacing. |
| Aetherius OS | Extend existing commerce/finance/cloud/knowledge applications with original business workspace, organisation, order/receipt/procurement, privacy, and reporting functionality. Use distinct original UI. All payments and trading remain test/paper-only until separately qualified and authorised. |
| MAT | Reuse research workflow/evidence patterns through existing provenance and scientific interfaces only; no Polsia business/finance claims become scientific records. |

## Security and preservation blocker candidates

Static observations from source `app/bridge/server.py`, `connectors.py`, `payments.py` and the app modules:

- HTTP bridge token optional, wildcard CORS, no explicit request body size limit before read. Do not transfer this server or enable it as a production endpoint.
- Web-fetch host checks appear to validate literal IP addresses only, not DNS resolution, redirects or alternate address encodings. Integrate via existing safe network boundaries; adversarial tests required.
- File-backed idempotency is read/check/write in a threaded server; payload binding, concurrency and crash recovery require verification. Reuse existing authoritative action/approval and transactional mechanisms.
- Browser/HTTP connectors, provider integration, invoicing, paper/live trading, and other external side effects need separate sandbox, authentication, explicit per-action approval, idempotency and security qualification. No credentials or live calls were used.
- Captures, screenshots, competitor text/assets and visual comparison outputs are evidence only. No proprietary UI recreation or asset copying. Use original Aetherius design for any equivalent functionality.
- Source repository remains intact. No deletion, licence change, paid expenditure or canonical merge is part of this intake.
- Existing requirement/acceptance registers should cross-reference this manifest after requirement reconciliation; independent acceptance remains unmeasured by this work.

## Runnable first intake

The new adapter is an explicit opt-in extension of the canonical KnowledgeSourceAdapter and ContextBroker. It validates a bounded manifest, deduplicates IDs, restricts retrieval by destination project, exposes only reviewed metadata with a pinned source URL and source Git object IDs, derives canonical record SHA-256 (not an underlying source-file digest), and ranks search terms with in-memory FTS5/BM25 plus term-overlap fallback only when FTS5 is unavailable. It never opens paths in the manifest, clones a repo, or makes network calls.

```python
from knowledge_fabric.component_intake import ComponentIntakeAdapter
from knowledge_fabric.context_broker import ContextBroker, ContextRequest

broker = ContextBroker()
source = ComponentIntakeAdapter(
    "knowledge_fabric/evidence/polsia-component-intake.v1.json",
    owner_authorised=True,
)
broker.register_adapter(source)
package = broker.request_context(ContextRequest(
    project="Agent-Bridge",
    worker_role="coding_worker",
    local_only=True,
    include_sources=["component_intake"],
    required_topics=["SQLite", "FTS5"],
))
assert package.source_refs
```

Tests: `python -m unittest discover -s tests -p test_component_intake.py -v`. Eight local tests passed using extracted pinned source_adapter, context_broker, source_provenance and inference_contract modules (Python 3.12). Tests cover the actual manifest, scope and ranking, fallback, canonical record hash, malformed metadata, explicit authorisation, real broker provenance and public-worker privacy filter. Full repository CI and independent review remain separate gates.
