"""Owner-attended clipboard bridge (permanent communication adapter).

The ChatGPT web composer is not reachable through the browser accessibility
snapshot (large-page limitation of the tool layer; verified with a local probe
page where contenteditable, shadow DOM and iframes ARE reachable). This module
implements the supported, owner-attended transfer path:

    Pi prepares report text -> file in the exchange dir -> Pi's shell runs
    `pbcopy < file` -> owner pastes into the already-open conversation ->
    owner copies ChatGPT's reply -> Pi imports the reply (paste into an
    import step) -> the bridge validates it and registers tasks.

Design rules:
  * Nothing here is unattended or hidden: every outbound message is staged in
    a file the owner can inspect, and the owner performs the submit.
  * No processes are spawned from Python (iOS Python has no subprocess); the
    module writes/reads files and returns the exact shell command to copy.
  * Inbound replies go through the same security.validate_review and
    process_review path as any other adapter — deletion, shell, purchase or
    credential instructions are refused before anything executes.
  * Every exchange is idempotent: the staged text has a content hash and the
    imported reply is deduplicated by external id / body hash.
"""
from __future__ import annotations

import json
import os
import shlex
import stat
import time
from typing import Any

from .engine import BridgeError, EngineeringBridge, _loads
from .security import redact_secrets
from .store import canonical_json, sha256_hex

REPLY_SCHEMA_HINT = (
    'Reply as JSON: {"verdict":"approve|revise|reject|hold","summary":"...",'
    '"findings":["..."],"instructions":[{"op":"develop|fix|test|refactor|document|'
    'research|specify|analyse|verify","title":"...","description":"...",'
    '"priority":1-9,"requirement_ids":[]}]}'
)


def _write_exact_exchange_file(path: str, text: str) -> None:
    """Create only a new file, or verify an existing identical regular file.

    The name is generated locally; don't follow an existing symlink or
    overwrite an unrelated/corrupt receipt. No cross-device sandbox claim.
    """
    data=text.encode("utf-8")
    try:
        with open(path,"xb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        return
    except FileExistsError:
        before=os.lstat(path)
        if not stat.S_ISREG(before.st_mode):
            raise BridgeError("unsafe exchange file")
        flags=os.O_RDONLY | getattr(os,"O_NOFOLLOW",0) | getattr(os,"O_BINARY",0)
        fd=os.open(path,flags)
        with os.fdopen(fd,"rb") as f:
            actual=os.fstat(f.fileno())
            if (not stat.S_ISREG(actual.st_mode) or
                    (actual.st_dev,actual.st_ino)!=(before.st_dev,before.st_ino) or
                    f.read(len(data)+1)!=data):
                raise BridgeError("existing exchange file does not match exact content")


def render_report_for_paste(report: dict[str, Any], *, conversation_title: str = "",
                            schema_hint: str = REPLY_SCHEMA_HINT) -> str:
    """Render an engineering report as plain text suitable for pasting."""
    lines = ["## Engineering report from Pi"]
    if conversation_title:
        lines.append(f"Conversation: {conversation_title}")
    lines.append("")
    lines.append("```json")
    lines.append(json.dumps(report, indent=1, default=str, ensure_ascii=False))
    lines.append("```")
    lines.append("")
    lines.append(schema_hint)
    lines.append("")
    return "\n".join(lines)


class ClipboardBridge:
    """Stages outgoing reports and imports reviewer replies from the clipboard."""

    def __init__(self, bridge: EngineeringBridge, programme_id: str,
                 exchange_dir: str = "engineering_context/clipboard",
                 conversation_title: str = "Continue Repo Work"):
        self.bridge = bridge
        self.store = bridge.store
        self.programme_id = programme_id
        self.exchange_dir = exchange_dir
        self.conversation_title = conversation_title
        for sub in ("outbox", "inbox", "applied"):
            os.makedirs(os.path.join(exchange_dir, sub), exist_ok=True)

    # ------------------------------------------------------------- outbound
    def stage_report(self, cycle_id: str | None = None,
                     text: str | None = None) -> dict[str, Any]:
        """Prepare the next message for the owner to paste.

        Creates (or reuses, idempotently) an outbound message row with
        transport='clipboard', writes the paste-ready text to outbox/, and
        returns {message_id, path, sha256, chars, copy_command}.
        """
        cyc = (self.store.row("cycles", "cycle_id", cycle_id) if cycle_id
               else self.bridge.current_cycle(self.programme_id) or self.bridge.last_cycle(self.programme_id))
        if text is None:
            if not cyc:
                raise ValueError("no cycle exists; run a cycle first")
            report = self.bridge.build_report(self.programme_id, cyc["cycle_id"])
            text = render_report_for_paste(report, conversation_title=self.conversation_title)
        text = redact_secrets(text)[0]
        digest = sha256_hex(text)
        msg = self.bridge.send_message(
            self.programme_id, cyc["cycle_id"] if cyc else None, kind="clipboard_report",
            body={"sha256": digest, "chars": len(text)}, body_text=text,
            sender_id=self.bridge.get_config(self.programme_id)["executor"],
            recipient_id="reviewer", idempotency_key="clipboard:" + digest,
            transport="clipboard", task_id="")
        path = os.path.join(self.exchange_dir, "outbox", f"{msg['message_id']}.md")
        _write_exact_exchange_file(path,text)
        with self.store.tx():
            current=self.store.row("messages","message_id",msg["message_id"])
            if not current or current["programme_id"]!=self.programme_id:
                raise BridgeError("clipboard report scope mismatch")
            if current["status"]!="owner_pasted":
                self.store.update("messages", "message_id", msg["message_id"], {
                    "status": "prepared_for_clipboard", "updated_at": self.store.now()})
            self.store.event("clipboard.staged", {
                "message_id": msg["message_id"], "path": path, "sha256": digest, "chars": len(text)},
                programme_id=self.programme_id, cycle_id=cyc["cycle_id"] if cyc else None)
        return {"message_id": msg["message_id"], "path": path, "sha256": digest,
                "chars": len(text), "copy_command": f"pbcopy < {shlex.quote(path)}",
                "duplicate": bool(msg.get("duplicate_send_suppressed"))}

    def latest_outbox(self) -> dict[str, Any] | None:
        rows = self.store.rows("messages",
                               "programme_id=? AND transport='clipboard' AND direction='outbound'",
                               (self.programme_id,), "created_at DESC", 1)
        if not rows:
            return None
        m = rows[0]
        return {"message_id": m["message_id"], "status": m["status"],
                "body_sha256": m["body_sha256"], "created_at": m["created_at"]}

    def mark_owner_sent(self, message_id: str) -> None:
        with self.store.tx():
            row=self.store.row("messages","message_id",message_id)
            if (not row or row["programme_id"]!=self.programme_id
                    or row["direction"]!="outbound" or row["kind"]!="clipboard_report"
                    or row["transport"]!="clipboard"
                    or row["status"] not in ("prepared_for_clipboard","owner_pasted")):
                raise BridgeError("clipboard sent marker requires own prepared report")
            if row["status"]=="owner_pasted":
                return
            self.store.update("messages", "message_id", message_id,
                              {"status": "owner_pasted", "updated_at": self.store.now()})
            self.store.event("clipboard.owner_sent", {"message_id": message_id},
                             programme_id=self.programme_id,cycle_id=row["cycle_id"])

    # -------------------------------------------------------------- inbound
    def import_response(self, text: str, *, external_id: str = "",
                        require_programme_cycle: bool = True) -> dict[str, Any]:
        """Import the reviewer reply the owner copied from ChatGPT.

        Stores the raw text, runs strict validation and (when valid) registers
        the bounded tasks. Idempotent for identical content.
        """
        if not isinstance(text, str) or not text.strip():
            return {"ok": False, "status": "EMPTY"}
        text = redact_secrets(text)[0]
        digest = sha256_hex(text)
        ext = external_id or ("clip:" + digest[:24])
        if not isinstance(ext,str):
            raise BridgeError("invalid clipboard external identity")
        # An external receipt ID is data, never a path. Keep different
        # bodies for conflicting IDs separately for later audit.
        path=os.path.join(self.exchange_dir,"inbox",sha256_hex(ext)+"-"+digest+".md")
        _write_exact_exchange_file(path,text)
        cyc = None
        rows = self.store.rows("messages",
                               "programme_id=? AND transport='clipboard' AND direction='outbound'",
                               (self.programme_id,), "created_at DESC", 1)
        reply_to = rows[0]["message_id"] if rows else ""
        if require_programme_cycle:
            # attach to the cycle of the most recent clipboard outbound message
            parent = self.store.row("messages", "message_id", reply_to) if reply_to else None
            cyc = self.store.row("cycles", "cycle_id", parent["cycle_id"]) if parent and parent.get("cycle_id") else None
            if cyc is None:
                cyc = self.bridge.current_cycle(self.programme_id) or self.bridge.last_cycle(self.programme_id)
        row = self.bridge.store_inbound(
            self.programme_id, cyc["cycle_id"] if cyc else None, "clipboard", text,
            sender="owner-relayed-reviewer", reply_to=reply_to, external_id=ext)
        if row is None:
            return {"ok": True, "status": "DUPLICATE_SUPPRESSED", "external_id": ext,
                    "sha256": digest}
        result = self.bridge.process_review(row["message_id"])
        self.store.event("clipboard.imported", {
            "message_id": row["message_id"], "sha256": digest, "result_status": result.get("status")},
            programme_id=self.programme_id, cycle_id=cyc["cycle_id"] if cyc else None)
        return {"ok": bool(result.get("status") == "accepted"), "external_id": ext,
                "sha256": digest, "message_id": row["message_id"], "review": result}

    # --------------------------------------------------------------- summary
    def state(self) -> dict[str, Any]:
        msgs = self.store.rows(
            "messages", "programme_id=? AND transport='clipboard'",
            (self.programme_id,), "created_at DESC", 20)
        return {
            "exchange_dir": os.path.abspath(self.exchange_dir),
            "outbox_count": len(os.listdir(os.path.join(self.exchange_dir, "outbox"))),
            "inbox_count": len(os.listdir(os.path.join(self.exchange_dir, "inbox"))),
            "messages": [{"message_id": m["message_id"], "direction": m["direction"],
                          "status": m["status"], "sha256": m["body_sha256"],
                          "chars": len(m["body_json"] or "")} for m in msgs],
            "owner_steps": [
                "1. Pi stages the report file and copies it:  pbcopy < <path>",
                "2. In the open ChatGPT conversation: tap the prompt box, clear it, long-press Paste, Send.",
                "3. Copy ChatGPT's JSON reply.",
                "4. Pi imports it:  python3 -m engineering_bridge clip-import --db <db> --text-file <file>  (or --paste-import)",
            ],
        }
