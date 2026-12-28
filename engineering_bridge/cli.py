"""Command-line entry point: python -m engineering_bridge <command> ...

Commands (all operate on a SQLite file; nothing here calls a paid provider
unless the owner configured one deliberately):

    init              create the store, register the built-in protocol, create a programme
    register-protocol register the built-in protocol or an owner-export transcript
    status            print programme status as JSON
    configure         update configuration keys (JSON values)
    submit-reply      submit a reviewer reply (manual transfer / recovery)
    run               attempt one bounded run of the loop (stops honestly without hooks)
    recover           recover from the latest verified checkpoint
    checkpoint        write a checkpoint
    control-panel     write the HTML control panel to a file
"""
from __future__ import annotations

import argparse
import json
import sys

from .adapters import (AdapterRegistry, BrowserHandoffAdapter,
                       FileDropAdapter, ManualQueueAdapter,
                       MCPBridgeAdapter, WebhookInboxAdapter)
from .clipboard_bridge import ClipboardBridge
from .control_panel import render_control_panel
from .engine import EngineeringBridge
from .protocol import PROTOCOL_ID, ProtocolRegistry
from .store import BridgeStore


def _bridge(db: str, with_adapters: bool = False):
    store = BridgeStore(db)
    reg = AdapterRegistry()
    manual = ManualQueueAdapter(store, "manual")
    reg.register(manual)
    reg.register(BrowserHandoffAdapter())
    reg.register(MCPBridgeAdapter())
    reg.register(WebhookInboxAdapter())
    import os
    reg.register(FileDropAdapter(os.path.join(os.path.dirname(os.path.abspath(db)), "drop")))
    return store, reg, manual, EngineeringBridge(store, adapters=reg)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="engineering_bridge")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init")
    p.add_argument("--db", default="local/engineering_bridge.sqlite3")
    p.add_argument("--name", required=True)
    p.add_argument("--repo", default="")
    p.add_argument("--config", default="{}", help="JSON config overrides")

    p = sub.add_parser("register-protocol")
    p.add_argument("--db", default="local/engineering_bridge.sqlite3")
    p.add_argument("--owner-export", default="", help="path to owner's transcript file")
    p.add_argument("--title", default="Improved Development Loop")
    p.add_argument("--version", default="1.0.0-owner-export")

    p = sub.add_parser("status")
    p.add_argument("--db", default="local/engineering_bridge.sqlite3")
    p.add_argument("--programme", required=True)

    p = sub.add_parser("configure")
    p.add_argument("--db", default="local/engineering_bridge.sqlite3")
    p.add_argument("--programme", required=True)
    p.add_argument("--set", action="append", default=[], metavar="KEY=JSON")

    p = sub.add_parser("submit-reply")
    p.add_argument("--db", default="local/engineering_bridge.sqlite3")
    p.add_argument("--text", default="")
    p.add_argument("--file", default="")
    p.add_argument("--external-id", default="")

    p = sub.add_parser("run")
    p.add_argument("--db", default="local/engineering_bridge.sqlite3")
    p.add_argument("--programme", required=True)
    p.add_argument("--max-steps", type=int, default=10)

    p = sub.add_parser("recover")
    p.add_argument("--db", default="local/engineering_bridge.sqlite3")
    p.add_argument("--programme", required=True)

    p = sub.add_parser("checkpoint")
    p.add_argument("--db", default="local/engineering_bridge.sqlite3")
    p.add_argument("--programme", required=True)

    p = sub.add_parser("control-panel")
    p.add_argument("--db", default="local/engineering_bridge.sqlite3")
    p.add_argument("--programme", required=True)
    p.add_argument("--out", required=True)

    p = sub.add_parser("clip-stage")
    p.add_argument("--db", default="local/engineering_bridge.sqlite3")
    p.add_argument("--programme", required=True)
    p.add_argument("--dir", default="engineering_context/clipboard")

    p = sub.add_parser("clip-import")
    p.add_argument("--db", default="local/engineering_bridge.sqlite3")
    p.add_argument("--programme", required=True)
    p.add_argument("--dir", default="engineering_context/clipboard")
    p.add_argument("--file", default="")
    p.add_argument("--external-id", default="")

    p = sub.add_parser("clip-state")
    p.add_argument("--db", default="local/engineering_bridge.sqlite3")
    p.add_argument("--programme", required=True)
    p.add_argument("--dir", default="engineering_context/clipboard")

    a = ap.parse_args(argv)
    if a.cmd == "init":
        store, reg, manual, br = _bridge(a.db)
        proto = br.protocols.latest() if _has_protocol(br) else br.protocols.register_builtin()
        p = br.create_programme(a.name, repo_id=a.repo, config=json.loads(a.config))
        print(json.dumps({"programme": p, "protocol": {
            "protocol_id": proto["protocol_id"], "version": proto["version"],
            "sha256": proto["content_sha256"]}}, indent=1))
        return 0
    if a.cmd == "register-protocol":
        store = BridgeStore(a.db)
        reg = ProtocolRegistry(store)
        if a.owner_export:
            text = open(a.owner_export, encoding="utf-8").read()
            row = reg.register_owner_export(a.title, text, version=a.version)
        else:
            row = reg.register_builtin()
        print(json.dumps({"protocol_id": row["protocol_id"], "version": row["version"],
                          "sha256": row["content_sha256"], "source": row["source"],
                          "provenance": row["provenance"]}, indent=1))
        return 0
    if a.cmd == "status":
        store, reg, manual, br = _bridge(a.db)
        print(json.dumps(br.status(a.programme), indent=1, default=str))
        return 0
    if a.cmd == "configure":
        store, reg, manual, br = _bridge(a.db)
        over = {}
        for item in a.set:
            k, _, v = item.partition("=")
            over[k] = json.loads(v)
        print(json.dumps(br.configure(a.programme, **over), indent=1))
        return 0
    if a.cmd == "submit-reply":
        store, reg, manual, br = _bridge(a.db)
        text = a.text
        if a.file:
            text = open(a.file, encoding="utf-8").read()
        if not text:
            print("no reply text", file=sys.stderr)
            return 2
        im = manual.submit_reply(text, external_id=a.external_id)
        print(json.dumps({"queued_external_id": im.external_id}, indent=1))
        return 0
    if a.cmd == "run":
        store, reg, manual, br = _bridge(a.db)
        out = br.run_cycle(a.programme, hooks=None, max_steps=a.max_steps)
        print(json.dumps(out, indent=1, default=str))
        return 0
    if a.cmd == "recover":
        store, reg, manual, br = _bridge(a.db)
        print(json.dumps(br.recover(a.programme), indent=1, default=str))
        return 0
    if a.cmd == "checkpoint":
        store, reg, manual, br = _bridge(a.db)
        cyc = br.current_cycle(a.programme) or br.last_cycle(a.programme)
        print(json.dumps(br.checkpoint(a.programme, cyc["cycle_id"] if cyc else None),
                         indent=1, default=str))
        return 0
    if a.cmd == "clip-stage":
        store, reg, manual, br = _bridge(a.db)
        cb = ClipboardBridge(br, a.programme, exchange_dir=a.dir)
        print(json.dumps(cb.stage_report(), indent=1))
        return 0
    if a.cmd == "clip-import":
        store, reg, manual, br = _bridge(a.db)
        cb = ClipboardBridge(br, a.programme, exchange_dir=a.dir)
        text = ""
        if a.file:
            text = open(a.file, encoding="utf-8").read()
        if not text:
            print("no reply text (use --file path)", file=sys.stderr)
            return 2
        print(json.dumps(cb.import_response(text, external_id=a.external_id), indent=1, default=str))
        return 0
    if a.cmd == "clip-state":
        store, reg, manual, br = _bridge(a.db)
        cb = ClipboardBridge(br, a.programme, exchange_dir=a.dir)
        print(json.dumps(cb.state(), indent=1))
        return 0
    if a.cmd == "control-panel":
        store, reg, manual, br = _bridge(a.db)
        st = br.status(a.programme)
        st["features_note"] = "Implemented + tested with simulated reviewer; live ChatGPT API path not demonstrated."
        open(a.out, "w", encoding="utf-8").write(render_control_panel(st))
        print(a.out)
        return 0
    return 2


def _has_protocol(br: EngineeringBridge) -> bool:
    try:
        br.protocols.latest()
        return True
    except Exception:
        return False


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
