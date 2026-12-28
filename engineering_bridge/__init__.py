"""Agent-Bridge: autonomous multi-AI engineering communication bridge.

Package layout:
    security.py   untrusted-input validation, review schema, browser policy
    store.py      SQLite durable state (WAL, transactions, locks, ledger)
    protocol.py   versioned Improved Development Loop protocol registry
    adapters.py   interchangeable transport adapters + registry
    engine.py     EngineeringBridge orchestrator (cycles, tasks, checkpoints)
    control_panel.py  self-contained HTML control panel renderer
"""
from .engine import EngineeringBridge, DEFAULT_CONFIG, FEATURE_LEVEL  # noqa: F401
from .store import BridgeStore                                       # noqa: F401
from .protocol import ProtocolRegistry, STAGES, PROTOCOL_ID         # noqa: F401
from .adapters import (AdapterRegistry, ManualQueueAdapter,         # noqa: F401
                       FileDropAdapter, OpenAICompatibleAdapter,
                       GitHubIssueQueueAdapter, WebhookInboxAdapter,
                       BrowserHandoffAdapter, MCPBridgeAdapter)

__version__ = "1.0.0"
