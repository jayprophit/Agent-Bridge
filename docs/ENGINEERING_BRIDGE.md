# Engineering Communication Bridge (engineering_bridge)

Closed-loop multi-AI engineering communication for Agent-Bridge.

## What it is
A stdlib-only Python package that lets an execution agent (Pi) exchange engineering reports and
reviewer instructions with a senior reviewer (ChatGPT/Kai or any authorised provider) through
interchangeable transports, with durable state, strict validation and recovery.

## Modules
| Module | Purpose |
|---|---|
| `engineering_bridge/security.py` | Untrusted-input scanning, strict review schema, external review mapping, secret redaction, browser policy |
| `engineering_bridge/store.py` | SQLite (WAL) durable store: protocols, programmes, cycles, tasks, messages (idempotency), hash-chained checkpoints, expenditure ledger, locks, queue, events |
| `engineering_bridge/protocol.py` | Versioned Improved Development Loop protocol registry (19 stages, evidence gates, owner-export registration) |
| `engineering_bridge/adapters.py` | ManualQueueAdapter, FileDropAdapter, OpenAICompatibleAdapter, GitHubIssueQueueAdapter, WebhookInboxAdapter, MCPBridgeAdapter, BrowserHandoffAdapter |
| `engineering_bridge/engine.py` | EngineeringBridge: cycles, reports, review binding, task registration/execution hooks, retry/block, checkpoints, recovery, budget, emergency stop |
| `engineering_bridge/clipboard_bridge.py` | Owner-attended clipboard transfer (stage report -> pbcopy; import reply) |
| `engineering_bridge/relay_adapter.py` | Outbound HTTPS relay client contract (no inbound device connection) |
| `engineering_bridge/github_queue.py` | GitHub Issues-backed queue implementing the relay contract (private repo) |
| `engineering_bridge/control_panel.py` | Self-contained HTML control panel |
| `engineering_bridge/cli.py` | `python -m engineering_bridge init|status|configure|clip-stage|clip-import|...` |

## Transport qualification (as of publication)
- Owner-attended clipboard: implemented, locally tested, device-tested (pbcopy/pbpaste round-trip, 329 KB Unicode).
- GitHub private queue (jayprophit/agent-bridge-comm): live bidirectional exchange verified with ChatGPT
  (probe comment 8139556606; review issue #3 accepted, validated, acknowledged).
- OpenRouter free-model reviewer: 1 live call verified; 3 consecutive cycles pending.
- Outbound relay: client implemented + locally tested; server not deployed.
- ChatGPT composer browser automation: blocked (main pane absent from accessibility snapshot).

## Security boundary
- Reviewer replies are untrusted data: strict schema, capability allowlist, bounded fields, no shell/purchase/credential ops.
- Reviews must bind to the latest report (id or sha256 digest); stale/duplicate/replayed reviews rejected.
- Budget: additional expenditure default GBP 0; paid providers refused; pre-call estimate enforced.
- Secrets never stored; credential references are env-var names only.

## Tests
`python -m unittest discover -s tests -p 'test_engineering*.py'` — 65 tests.
