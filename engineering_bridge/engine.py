"""EngineeringBridge — closed-loop, persisted engineering orchestration.

The bridge owns coordination only:
  * reviewer selection + routed delivery of engineering reports (adapter chain);
  * strict validation of reviewer replies (security.validate_review);
  * conversion of validated instructions into bounded, registered tasks;
  * delegate execution to injected hooks (Pi's build/test/publish capabilities);
  * evidence hashing, checkpoints, recovery, budget enforcement, audit events.

It never executes shell commands, never calls a paid provider at a zero budget,
never silently substitutes an independent reviewer, and never represents a
task as verified when a required hook was absent.
"""
from __future__ import annotations

import contextlib
from decimal import Decimal
import math
import sqlite3
import json
import re
import uuid
from typing import Any, Callable, Iterator

from . import security
from .adapters import (Adapter, AdapterReceipt, AdapterRegistry, InboundMessage,
                       STATUS_BAD_REQUEST, STATUS_NOT_PERMITTED_BY_POLICY,
                       STATUS_NO_CREDENTIAL_REF, STATUS_QUEUED, COST_FREE,
                       COST_PAID, ManualQueueAdapter, FileDropAdapter)
from .protocol import (EVIDENCE_GATES, PROTOCOL_ID, STAGES, ProtocolRegistry,
                       ProtocolError, next_stage, stage_index)
from .store import (BridgeStore, LockHeld, StoreError, canonical_json,
                    finite_amount, sha256_hex)

FEATURE_LEVEL = "implemented+tested(simulated reviewer)"

CYCLE_ACTIVE = "active"
CYCLE_AWAITING_REVIEW = "awaiting_review"
CYCLE_AWAITING_OWNER = "awaiting_owner"
CYCLE_COMPLETE = "complete"
CYCLE_STOPPED = "stopped"

TASK_PLANNED = "planned"
TASK_RUNNING = "running"
TASK_RETRY = "retry"
TASK_VERIFIED = "verified"           # verified, not yet published
TASK_DONE = "done"                   # verified + published/verified CI
TASK_BLOCKED = "blocked"
TASK_RECONCILE = "reconciliation_required"
TASK_AWAITING_OWNER = "awaiting_owner_gate"

MAX_REVIEW_ATTEMPTS = 3

DEFAULT_CONFIG: dict[str, Any] = {
    "designated_reviewer": "manual",
    "reviewer_chain": ["manual"],
    "independence_required": True,
    "executor": "pi",
    "execution_mode": "continuous",     # continuous | pause_stage | manual_approval
    "additional_expenditure_limit_gbp": 0.0,
    "controls": {
        "requires_isolation": False,
        "auto_test": True,
        "independent_review": True,
        "security_scan": True,
        "auto_publish": False,          # owner gate: pushing/merging stays opt-in
        "post_merge_ci": True,
        "checkpoint": True,
        "browser_takeover": True,
        "provider_limit_recovery": True,
    },
    "max_cycles": 0,                    # 0 = unbounded (still bounded per call)
    "max_attempts_per_task": 3,
    "protocol_id": PROTOCOL_ID,
    "protocol_version": "1.0.0",
}


class BridgeError(Exception):
    pass


class StopRequested(Exception):
    """Raised internally when emergency stop / pause halts the loop."""


def _uid(prefix: str, *parts: Any, n: int = 20) -> str:
    return prefix + sha256_hex("|".join(str(p) for p in parts))[:n]


class EngineeringBridge:
    def __init__(self, store: BridgeStore, *, adapters: AdapterRegistry | None = None,
                 clock: Callable[[], float] | None = None, isolated_backend=None):
        self.store = store
        self._isolated_backend = isolated_backend
        self.protocols = ProtocolRegistry(store)
        self.adapters = adapters or AdapterRegistry()
        self._instance = f"{uuid.uuid4().hex[:12]}"
        self.store.event("bridge.instance", {"instance": self._instance})

    # ------------------------------------------------------------------ setup
    def create_programme(self, name: str, *, repo_id: str = "", project_id: str = "",
                         config: dict[str, Any] | None = None) -> dict[str, Any]:
        with self.store.tx():
            if not isinstance(name, str) or not name.strip():
                raise BridgeError("programme name required")
            pid = _uid("prg-", name.strip(), self.store.now(), n=12)
            # ensure the protocol is registered and verified
            try:
                proto = self.protocols.latest()
                if not self.protocols.verify(proto):
                    raise BridgeError("registered protocol failed integrity verification")
            except ProtocolError:
                proto = self.protocols.register_builtin()
            now = self.store.now()
            self.store.insert("programmes", {
                "programme_id": pid, "name": name.strip(),
                "project_id": project_id or _uid("prj-", pid, n=8),
                "repo_id": repo_id or "",
                "created_at": now, "protocol_id": proto["protocol_id"],
                "protocol_version": proto["version"],
            })
            self.configure(pid, **(config or {}))
            self.store.set_setting(pid, "cycle_seq", 0)
            self.store.event("programme.created", {"name": name, "repo_id": repo_id},
                             programme_id=pid)
            return self.get_programme(pid)


    def get_programme(self, programme_id: str) -> dict[str, Any]:
        row = self.store.row("programmes", "programme_id", programme_id)
        if not row:
            raise BridgeError(f"unknown programme: {programme_id}")
        row["config"] = self.get_config(programme_id)
        return row

    def configure(self, programme_id: str, **overrides: Any) -> dict[str, Any]:
        with self.store.tx():
            if not self.store.row("programmes","programme_id",programme_id):
                raise BridgeError("unknown programme")
            return self._configure(programme_id, **overrides)

    def _configure(self, programme_id: str, **overrides: Any) -> dict[str, Any]:
        cfg = self.get_config(programme_id)
        controls = dict(cfg.get("controls", {}))
        if "controls" in overrides:
            newc = overrides.pop("controls")
            if not isinstance(newc, dict):
                raise BridgeError("controls must be an object")
            for k, v in newc.items():
                if k not in DEFAULT_CONFIG["controls"]:
                    raise BridgeError(f"unknown control: {k}")
                if not isinstance(v, bool):
                    raise BridgeError(f"control {k} must be boolean")
            controls.update(newc)
        control_keys = set(DEFAULT_CONFIG["controls"])
        for k, v in list(overrides.items()):
            if k in control_keys and k != "controls":
                if not isinstance(v, bool):
                    raise BridgeError(f"control {k} must be boolean")
                controls[k] = v
                overrides.pop(k)
        for k, v in overrides.items():
            if k not in DEFAULT_CONFIG:
                raise BridgeError(f"unknown config key: {k}")
            if k == "additional_expenditure_limit_gbp":
                try:
                    v = float(finite_amount(v))
                except StoreError as e:
                    raise BridgeError("budget must be a finite nonnegative number") from e
            if k == "independence_required" and type(v) is not bool:
                raise BridgeError("independence_required must be boolean")
            if k == "reviewer_chain":
                if not isinstance(v, list) or not v or not all(isinstance(x, str) for x in v):
                    raise BridgeError("reviewer_chain must be a non-empty list of adapter names")
            if k == "execution_mode" and v not in ("continuous", "pause_stage", "manual_approval"):
                raise BridgeError("bad execution_mode")
            cfg[k] = v
        cfg["controls"] = {**DEFAULT_CONFIG["controls"], **controls}
        self._validate_config(cfg)
        self.store.set_setting(programme_id, "config", cfg)
        self.store.event("config.updated", {"config": cfg}, programme_id=programme_id)
        return cfg

    @staticmethod
    def _validate_config(cfg):
        if not isinstance(cfg,dict) or set(cfg)-set(DEFAULT_CONFIG):
            raise BridgeError("invalid persisted configuration")
        controls=cfg.get("controls")
        if not isinstance(controls,dict) or set(controls)-set(DEFAULT_CONFIG["controls"]) or any(type(v) is not bool for v in controls.values()):
            raise BridgeError("invalid persisted control authority")
        if type(cfg.get("independence_required")) is not bool:
            raise BridgeError("invalid independence authority")
        if cfg.get("execution_mode") not in ("continuous","pause_stage","manual_approval"):
            raise BridgeError("invalid execution mode")
        for field in ("designated_reviewer","executor","protocol_id","protocol_version"):
            if not isinstance(cfg.get(field),str) or not cfg[field].strip():
                raise BridgeError("invalid configuration identity: "+field)
        chain=cfg.get("reviewer_chain")
        if not isinstance(chain,list) or not chain or not all(isinstance(v,str) and v.strip() for v in chain):
            raise BridgeError("invalid reviewer chain")
        if len(set(chain))!=len(chain):
            raise BridgeError("duplicate reviewer chain identity")
        if type(cfg.get("max_cycles")) is not int or cfg["max_cycles"]<0 or (
                type(cfg.get("max_attempts_per_task")) is not int or not 1<=cfg["max_attempts_per_task"]<=100):
            raise BridgeError("invalid execution bounds")
        try:
            finite_amount(cfg["additional_expenditure_limit_gbp"])
        except StoreError as exc:
            raise BridgeError("invalid budget authority") from exc

    def get_config(self, programme_id: str) -> dict[str, Any]:
        with self.store._lock:
            row=self.store.conn.execute("SELECT value_json FROM settings WHERE programme_id=? AND key='config'",
                                        (programme_id,)).fetchone()
        base=json.loads(json.dumps(DEFAULT_CONFIG))
        if row is not None:
            try:
                cfg=json.loads(row["value_json"])
            except (ValueError,TypeError):
                raise BridgeError("invalid persisted configuration JSON") from None
            if not isinstance(cfg,dict) or set(cfg)-set(DEFAULT_CONFIG):
                raise BridgeError("invalid persisted configuration")
            raw_controls=cfg.get("controls",{})
            if not isinstance(raw_controls,dict):
                raise BridgeError("invalid persisted control authority")
            base.update({k:v for k,v in cfg.items() if k!="controls"})
            base["controls"]={**DEFAULT_CONFIG["controls"],**raw_controls}
        self._validate_config(base)
        return base

    # ------------------------------------------------------- runtime controls
    def emergency_stop(self, programme_id: str, reason: str) -> None:
        with self.store.tx():
            self.store.set_setting(programme_id, "emergency_stop", {"reason": reason,
                                                                     "ts": self.store.now()})
            self.store.event("control.emergency_stop", {"reason": reason},
                             programme_id=programme_id)


    def clear_emergency_stop(self, programme_id: str, owner: str) -> None:
        with self.store.tx():
            self.store.set_setting(programme_id, "emergency_stop", None)
            self.store.event("control.emergency_stop_cleared", {"owner": owner},
                             programme_id=programme_id)


    def pause(self, programme_id: str, reason: str = "") -> None:
        with self.store.tx():
            self.store.set_setting(programme_id, "paused", {"reason": reason,
                                                             "ts": self.store.now()})
            self.store.event("control.paused", {"reason": reason}, programme_id=programme_id)


    def resume(self, programme_id: str) -> None:
        with self.store.tx():
            self.store.set_setting(programme_id, "paused", None)
            self.store.event("control.resumed", {}, programme_id=programme_id)


    def _stop_reason(self, programme_id: str) -> str:
        # Explicit null clears a control. Malformed persisted authority never
        # becomes an implicit permission to execute.
        try:
            es=self.store.get_setting_strict(programme_id,"emergency_stop")
            paused=self.store.get_setting_strict(programme_id,"paused")
            owner=self.store.get_setting_strict(programme_id,"owner_manual_approval")
        except StoreError:
            return "CONTROL_STATE_INVALID"
        if es is not None:return "EMERGENCY_STOP"
        if paused is not None:return "PAUSED"
        if owner is not None and owner is not True:return "AWAITING_OWNER_APPROVAL"
        return ""

    @contextlib.contextmanager
    def _programme_lock(self, programme_id: str, ttl_s: float = 120.0) -> Iterator[None]:
        owner = f"{self._instance}:{uuid.uuid4().hex[:6]}"
        name = f"programme:{programme_id}"
        self.store.acquire_lock(name, owner, ttl_s)
        try:
            yield
        finally:
            try:
                self.store.release_lock(name, owner)
            except StoreError:
                pass

    # ------------------------------------------------------------- messaging
    def _message_id(self, programme_id: str, idempotency_key: str) -> str:
        return _uid("msg-", programme_id, idempotency_key)

    def send_message(self, programme_id: str, cycle_id: str | None, *,
                     kind: str, body: Any, sender_id: str, recipient_id: str,
                     idempotency_key: str, parent_message_id: str = "",
                     task_id: str = "", transport: str = "internal",
                     body_text: str = "", **extra: Any) -> dict[str, Any]:
        if not isinstance(idempotency_key, str) or not idempotency_key.strip():
            raise BridgeError("nonempty idempotency key required")
        mid = self._message_id(programme_id, idempotency_key)
        body_json = body_text if isinstance(body_text, str) and body_text else canonical_json(body)
        request_sha = sha256_hex(canonical_json({
            "programme_id": programme_id, "cycle_id": cycle_id, "task_id": task_id,
            "parent_message_id": parent_message_id, "kind": kind, "sender_id": sender_id,
            "recipient_id": recipient_id, "transport": transport, "body_sha256": sha256_hex(body_json),
            "evidence_sha256": extra.get("evidence_sha256"), "commit_sha": extra.get("commit_sha"),
            "ci_status": extra.get("ci_status"),
        }))
        values = {
            "message_id": mid, "programme_id": programme_id,
            "project_id": self.get_programme(programme_id).get("project_id"),
            "repo_id": self.get_programme(programme_id).get("repo_id"),
            "cycle_id": cycle_id, "task_id": task_id,
            "parent_message_id": parent_message_id, "direction": "outbound",
            "kind": kind, "sender_id": sender_id, "recipient_id": recipient_id,
            "transport": transport, "status": "created",
            "idempotency_key": idempotency_key,
            "body_sha256": sha256_hex(body_json), "body_json": body_json,
            "prompt_version": self.get_config(programme_id).get("protocol_version"),
            "provider": extra.get("provider"), "model": extra.get("model"),
            "reviewer_identity": extra.get("reviewer_identity"),
            "executor_identity": sender_id,
            "evidence_sha256": extra.get("evidence_sha256"),
            "commit_sha": extra.get("commit_sha"), "ci_status": extra.get("ci_status"),
            "findings_json": canonical_json(extra.get("findings") or []),
            "next_actions_json": canonical_json(extra.get("next_actions") or []),
            "expenditure_gbp": float(extra.get("expenditure_gbp") or 0.0),
            "acceptance": extra.get("acceptance"),
            "attempts": 0, "created_at": self.store.now(),
            "updated_at": self.store.now(),
        }
        with self.store.tx() as c:
            if cycle_id is not None:
                cycle=self.store.row("cycles","cycle_id",cycle_id)
                if not cycle or cycle["programme_id"]!=programme_id:
                    raise BridgeError("outbound cycle belongs to another programme or is missing")
            if task_id:
                task=self.store.row("tasks","task_id",task_id)
                if not task or task["programme_id"]!=programme_id or (cycle_id and task["cycle_id"]!=cycle_id):
                    raise BridgeError("outbound task scope mismatch")
            if parent_message_id:
                parent=self.store.row("messages","message_id",parent_message_id)
                if not parent or parent["programme_id"]!=programme_id or (cycle_id and parent["cycle_id"]!=cycle_id):
                    raise BridgeError("outbound parent scope mismatch")
            existing = c.execute("SELECT * FROM messages WHERE message_id=?", (mid,)).fetchone()
            if existing:
                identity = c.execute("SELECT * FROM outbound_dispatch WHERE message_id=?", (mid,)).fetchone()
                if identity is None:
                    # Existing v1 deliveries lack the original immutable
                    # address fields after dispatch. Never invent identity.
                    if existing["status"] != "created" or any(existing[k] != values[k] for k in
                       ("programme_id","cycle_id","task_id","parent_message_id","kind","sender_id",
                        "recipient_id","transport","body_sha256","body_json","evidence_sha256","commit_sha","ci_status")):
                        raise BridgeError("LEGACY_OUTBOUND_IDENTITY_UNBOUND")
                    c.execute("INSERT INTO outbound_dispatch(message_id,programme_id,request_sha256,state,updated_at) "
                              "VALUES(?,?,?,'created',?)", (mid,programme_id,request_sha,self.store.now()))
                elif identity["request_sha256"] != request_sha or existing["body_sha256"] != sha256_hex(existing["body_json"]):
                    raise BridgeError("OUTBOUND_IDENTITY_CONFLICT")
                result=dict(existing);result["duplicate_send_suppressed"]=True
                return result
            if c.execute("SELECT 1 FROM messages WHERE idempotency_key=?", (idempotency_key,)).fetchone():
                raise BridgeError("OUTBOUND_IDENTITY_CONFLICT")
            self.store.insert("messages", values)
            c.execute("INSERT INTO outbound_dispatch(message_id,programme_id,request_sha256,state,updated_at) "
                      "VALUES(?,?,?,'created',?)", (mid,programme_id,request_sha,self.store.now()))
            return self.store.row("messages", "message_id", mid)

    def _budget_values(self, programme_id: str):
        limit = finite_amount(self.get_config(programme_id)["additional_expenditure_limit_gbp"])
        spent = self.store.expenditure_decimal(programme_id)
        reservations = self.store.rows("outbound_dispatch",
            "programme_id=? AND state IN ('reserved','uncertain')",(programme_id,),limit=100001)
        if len(reservations) > 100000:
            raise StoreError("reservation ledger bound exceeded")
        reserved = sum((finite_amount(row["estimate_gbp"]) for row in reservations),Decimal(0))
        return limit, spent, reserved, any(row["state"]=="uncertain" for row in reservations)

    def budget_status(self, programme_id: str) -> dict[str, Any]:
        with self.store.tx():
            limit,spent,reserved,uncertain=self._budget_values(programme_id)
            return {"limit_gbp":float(limit),"spent_gbp":round(float(spent),6),
                    "reserved_gbp":round(float(reserved),6),
                    "remaining_gbp":round(float(limit-spent-reserved),6),
                    "reconciliation_required":uncertain}

    def budget_permits(self, programme_id: str, cost_class: str,
                       estimate_gbp: float = 0.0) -> tuple[bool,str]:
        try:
            estimate=finite_amount(estimate_gbp)
            with self.store.tx():
                limit,spent,reserved,uncertain=self._budget_values(programme_id)
            if cost_class == COST_FREE and estimate==0:
                return True,"declared free"
            if cost_class != COST_PAID or estimate<=0:
                return False,"BUDGET_EXHAUSTED: unknown or invalid cost declaration"
            if uncertain:
                return False,"BUDGET_EXHAUSTED: unresolved delivery expenditure"
            if limit<=0 or spent+reserved+estimate>limit:
                return False,"BUDGET_EXHAUSTED: declared estimate exceeds unreserved limit"
            return True,"within declared budget"
        except (StoreError,ValueError,TypeError,OverflowError):
            return False,"BUDGET_EXHAUSTED: invalid accounting state"

    @staticmethod
    def _cost_declaration(caps):
        if not isinstance(caps,dict):
            raise StoreError("missing adapter cost declaration")
        if "cost_class" not in caps and caps.get("cost") == "free":
            # Explicit historical free declaration, not an absent default.
            cost,estimate=COST_FREE,caps.get("max_call_cost_gbp",0)
        else:
            cost,estimate=caps.get("cost_class"),caps.get("max_call_cost_gbp")
        amount=finite_amount(estimate)
        if not ((cost==COST_FREE and amount==0) or (cost==COST_PAID and amount>0)):
            raise StoreError("unknown or invalid adapter cost")
        return cost,float(amount)

    def _mark_delivery_uncertain(self, programme_id, mid, claim, name, reason, amount=None):
        with self.store.tx() as c:
            row=c.execute("SELECT * FROM outbound_dispatch WHERE message_id=? AND claim_id=?",
                          (mid,claim)).fetchone()
            if not row or row["state"] not in ("claimed","reserved"):
                return self.store.row("messages","message_id",mid)
            if amount is not None and amount>0:
                self.store.add_expenditure(programme_id,name,None,"provider_reported_uncertain",
                                           amount,"Reported charge; reconciliation required")
            c.execute("UPDATE outbound_dispatch SET state='uncertain',updated_at=? WHERE message_id=? AND claim_id=?",
                      (self.store.now(),mid,claim))
            self.store.update("messages","message_id",mid,{
                "status":"blocked:DELIVERY_RECONCILIATION_REQUIRED","transport":name,
                "updated_at":self.store.now(),"acceptance":None})
            self.store.event("delivery.reconciliation_required",{"adapter":name,"reason":reason},
                             programme_id=programme_id)
            return self.store.row("messages","message_id",mid)

    def _deliver(self, programme_id: str, msg: dict[str, Any], *,
                 require_independent: bool) -> dict[str, Any]:
        """Claim once, reserve declared cost, never replay an ambiguous effect.

        This is local admission accounting, not provider-enforced price capping
        or exactly-once external delivery. A crashed claim remains held.
        """
        mid=msg["message_id"];claim=uuid.uuid4().hex
        with self.store.tx() as c:
            current=self.store.row("messages","message_id",mid)
            identity=self.store.row("outbound_dispatch","message_id",mid)
            if (not current or current["programme_id"]!=programme_id
                    or current["direction"]!="outbound"
                    or current["body_json"]!=msg.get("body_json")
                    or current["body_sha256"]!=sha256_hex(current["body_json"])):
                raise BridgeError("OUTBOUND_IDENTITY_CONFLICT")
            if not identity:
                raise BridgeError("LEGACY_OUTBOUND_IDENTITY_UNBOUND")
            if identity["state"]!="created" or current["status"]!="created":
                return current
            if self._stop_reason(programme_id):
                return current
            c.execute("UPDATE outbound_dispatch SET claim_id=?,state='claimed',updated_at=? WHERE message_id=? AND state='created'",
                      (claim,self.store.now(),mid))
            self.store.update("messages","message_id",mid,{"status":"dispatching","updated_at":self.store.now()})
            msg=current
            cfg=self.get_config(programme_id)
        chain=list(cfg.get("reviewer_chain") or ["manual"])
        designated=cfg.get("designated_reviewer") or chain[0]
        if designated in chain:
            chain=[designated]+[c for c in chain if c!=designated]
        independence=cfg.get("independence_required") is not False and require_independent
        try:
            outbound_body=json.loads(msg["body_json"])
        except ValueError:
            outbound_body=msg["body_json"]
        payload={"message_id":mid,"kind":msg["kind"], "idempotency_key":msg["idempotency_key"],
                 "programme_id":programme_id,"cycle_id":msg.get("cycle_id"),"body":outbound_body}
        last_status,last_detail="NO_ADAPTER","no adapter available"
        if independence and designated not in chain:
            chain=[]
            last_status,last_detail=STATUS_NOT_PERMITTED_BY_POLICY,"designated reviewer not in configured chain"
        for idx,name in enumerate(chain):
            if idx>0 and independence:
                self.store.event("delivery.fallback_refused_independence",{"designated":designated,"candidate":name},
                                 programme_id=programme_id,cycle_id=msg.get("cycle_id"))
                continue
            if not self.adapters.has(name):
                last_status,last_detail="NO_ADAPTER","adapter not registered"
                continue
            adapter=self.adapters.get(name)
            try:
                cost_class,estimate=self._cost_declaration(adapter.capabilities())
            except Exception:
                last_status,last_detail="BUDGET_EXHAUSTED","unknown or invalid adapter cost declaration"
                self.store.event("delivery.budget_refused",{"adapter":name,"why":last_detail},
                                 programme_id=programme_id,cycle_id=msg.get("cycle_id"))
                continue
            with self.store.tx() as c:
                latest=self.get_config(programme_id)
                if (self._stop_reason(programme_id) or
                    any(latest.get(k)!=cfg.get(k) for k in ("designated_reviewer","reviewer_chain","independence_required"))):
                    last_status,last_detail=STATUS_NOT_PERMITTED_BY_POLICY,"delivery policy changed"
                    break
                ok,why=self.budget_permits(programme_id,cost_class,estimate)
                if not ok:
                    last_status,last_detail="BUDGET_EXHAUSTED",why
                    self.store.event("delivery.budget_refused",{"adapter":name,"why":why},
                                     programme_id=programme_id,cycle_id=msg.get("cycle_id"))
                    continue
                result=c.execute("UPDATE outbound_dispatch SET state='reserved',adapter=?,estimate_gbp=?,updated_at=? "
                                 "WHERE message_id=? AND claim_id=? AND state='claimed'",
                                 (name,estimate,self.store.now(),mid,claim))
                if result.rowcount!=1:
                    return self.store.row("messages","message_id",mid)
                self.store.event("delivery.reserved",{"adapter":name,"estimate_gbp":estimate},
                                 programme_id=programme_id,cycle_id=msg.get("cycle_id"))
            try:
                receipt=adapter.send(payload)
            except Exception:
                return self._mark_delivery_uncertain(programme_id,mid,claim,name,"adapter exception")
            amount=None
            if isinstance(receipt,AdapterReceipt):
                try:amount=float(finite_amount(receipt.cost_gbp))
                except StoreError:pass
            if (not isinstance(receipt,AdapterReceipt) or type(receipt.ok) is not bool
                    or receipt.transport!=name or receipt.cost_class!=cost_class or amount is None
                    or amount>estimate or not isinstance(receipt.payload,dict)
                    or (receipt.ok and receipt.status not in ("OK",STATUS_QUEUED))):
                return self._mark_delivery_uncertain(programme_id,mid,claim,name,"invalid or over-bound receipt",amount)
            if not receipt.ok and (amount>0 or receipt.effect_state!="not_sent"):
                return self._mark_delivery_uncertain(programme_id,mid,claim,name,"unconfirmed adapter effect",amount)
            try:
                with self.store.tx() as c:
                    matched=c.execute("SELECT 1 FROM outbound_dispatch WHERE message_id=? AND claim_id=? AND state='reserved'",
                                      (mid,claim)).fetchone()
                    if not matched:
                        return self.store.row("messages","message_id",mid)
                    if receipt.ok:
                        if amount>0:
                            self.store.add_expenditure(programme_id,receipt.provider or name,receipt.model,
                                                       "provider_call",amount,detail_note(receipt))
                        status="queued_for_reviewer" if receipt.status==STATUS_QUEUED else "delivered"
                        self.store.update("messages","message_id",mid,{
                            "status":status,"transport":name,"recipient_id":designated if status=="queued_for_reviewer" else receipt.provider or name,
                            "updated_at":self.store.now(),"attempts":int(msg.get("attempts") or 0)+1,
                            "provider":receipt.provider or name,"model":receipt.model or None,"expenditure_gbp":amount,
                        })
                        self.store.event("delivery.queued" if status=="queued_for_reviewer" else "delivery.ok",
                                         {"adapter":name,"provider_message_id":receipt.provider_message_id},
                                         programme_id=programme_id,cycle_id=msg.get("cycle_id"))
                        if status=="delivered" and isinstance(receipt.payload.get("reply_text"),str):
                            self.store_inbound(programme_id,msg.get("cycle_id"),name,receipt.payload["reply_text"],
                                               sender=f"{receipt.provider}:{receipt.model}",reply_to=mid,
                                               external_id=receipt.provider_message_id,used_fallback=(idx>0))
                        c.execute("UPDATE outbound_dispatch SET state='settled',estimate_gbp=0,updated_at=? WHERE message_id=? AND claim_id=?",
                                  (self.store.now(),mid,claim))
                        return self.store.row("messages","message_id",mid)
                    # Explicit no-dispatch acknowledgement releases reservation
                    # so another allowed adapter can be considered.
                    last_status,last_detail=receipt.status,receipt.detail
                    c.execute("UPDATE outbound_dispatch SET state='claimed',estimate_gbp=0,updated_at=? WHERE message_id=? AND claim_id=?",
                              (self.store.now(),mid,claim))
                    self.store.event("delivery.failed",{"adapter":name,"status":receipt.status,
                                      "effect_state":"not_sent"},programme_id=programme_id,cycle_id=msg.get("cycle_id"))
                if receipt.status in (STATUS_NOT_PERMITTED_BY_POLICY,STATUS_NO_CREDENTIAL_REF):
                    break
            except Exception:
                return self._mark_delivery_uncertain(programme_id,mid,claim,name,"local settlement failed",amount)
        # No adapter admitted this message; do not invent a manual queue.
        final="blocked:"+last_status
        with self.store.tx() as c:
            result=c.execute("UPDATE outbound_dispatch SET state='settled',estimate_gbp=0,updated_at=? "
                             "WHERE message_id=? AND claim_id=? AND state IN ('claimed','reserved')",
                             (self.store.now(),mid,claim))
            if result.rowcount!=1:
                return self.store.row("messages","message_id",mid)
            self.store.update("messages","message_id",mid,{"status":final,
                "transport":chain[0] if chain else "none","updated_at":self.store.now(),
                "attempts":int(msg.get("attempts") or 0)+1,"acceptance":None})
            row=self.store.row("messages","message_id",mid);row["delivery_detail"]=last_detail
            return row

    # --------------------------------------------------------------- inbound
    def store_inbound(self, programme_id: str, cycle_id: str | None, transport: str,
                      text: str, *, sender: str, reply_to: str,
                      external_id: str = "", used_fallback: bool = False
                      ) -> dict[str, Any] | None:
        """Deduplicate and persist an inbound reviewer message.

        Returns the new message row, or None if this exact external message was
        already seen (duplicate prevention). A same-id-different-body conflict
        is recorded as an event and rejected.
        """
        body_sha = sha256_hex(text)
        ext = external_id or ("sha:" + body_sha[:24])
        with self.store.tx() as c:
            programme = self.store.row("programmes", "programme_id", programme_id)
            if not programme:
                raise BridgeError("unknown inbound programme")
            if cycle_id is not None:
                cycle = self.store.row("cycles", "cycle_id", cycle_id)
                if not cycle or cycle["programme_id"] != programme_id:
                    raise BridgeError("inbound cycle belongs to another programme or is missing")
            row = c.execute(
                "SELECT d.body_sha256 AS dedupe_sha,m.* FROM inbound_dedupe d "
                "LEFT JOIN messages m ON m.message_id=d.message_row_id WHERE d.transport=? AND d.external_id=?",
                (transport, ext)).fetchone()
            if row is not None:
                exact=(row["dedupe_sha"]==body_sha and row["body_sha256"]==body_sha
                       and row["body_json"]==text and row["programme_id"]==programme_id
                       and row["cycle_id"]==cycle_id and row["sender_id"]==sender
                       and row["parent_message_id"]==reply_to and row["transport"]==transport
                       and row["direction"]=="inbound")
                if not exact:
                    self.store.event("inbound.conflict",{"transport":transport,"external_id":ext},
                                     programme_id=programme_id,cycle_id=cycle_id)
                return None
            mid = _uid("msg-", programme_id, "inbound", transport, ext)
            c.execute(
                "INSERT INTO messages(message_id, programme_id, project_id, repo_id, "
                "cycle_id, parent_message_id, direction, kind, sender_id, recipient_id, "
                "transport, status, idempotency_key, body_sha256, body_json, attempts, "
                "created_at, updated_at, reviewer_identity, findings_json, "
                "next_actions_json, expenditure_gbp) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (mid, programme_id,
                 (c.execute("SELECT project_id FROM programmes WHERE programme_id=?",
                            (programme_id,)).fetchone() or [None])[0],
                 (c.execute("SELECT repo_id FROM programmes WHERE programme_id=?",
                            (programme_id,)).fetchone() or [None])[0],
                 cycle_id, reply_to, "inbound", "review_reply", sender, "pi", transport,
                 "received", "inbound:" + transport + ":" + ext, body_sha, text, 0,
                 self.store.now(), self.store.now(), sender, "[]", "[]", 0.0))
            c.execute(
                "INSERT INTO inbound_dedupe(transport, external_id, body_sha256, "
                "first_seen, message_row_id) VALUES(?,?,?,?,?)",
                (transport, ext, body_sha, self.store.now(), mid))
        if used_fallback:
            self.store.update("messages", "message_id", mid,
                              {"acceptance": "used_fallback_reviewer"})
        return self.store.row("messages", "message_id", mid)

    def poll_replies(self, programme_id: str) -> list[dict[str, Any]]:
        """Poll every registered adapter; persist new inbound review replies."""
        cfg = self.get_config(programme_id)
        programme = self.get_programme(programme_id)
        out: list[dict[str, Any]] = []
        cycle = self.current_cycle(programme_id)
        cycle_id = cycle["cycle_id"] if cycle else None
        for name in self.adapters.names():
            adapter = self.adapters.get(name)
            try:
                if isinstance(adapter,ManualQueueAdapter):
                    awaiting=self.store.rows("cycles","status=?",(CYCLE_AWAITING_REVIEW,),limit=2)
                    inbound=adapter.poll(programme_id=programme_id,cycle_id=cycle_id,
                         allow_untagged=len(awaiting)==1 and awaiting[0]["cycle_id"]==cycle_id)
                elif isinstance(adapter,FileDropAdapter):
                    awaiting=self.store.rows("cycles","status=?",(CYCLE_AWAITING_REVIEW,),limit=2)
                    inbound=adapter.poll(store=self.store,programme_id=programme_id,cycle_id=cycle_id,
                                         allow_untagged=len(awaiting)==1 and awaiting[0]["cycle_id"]==cycle_id)
                else:
                    inbound=adapter.poll()
            except Exception as e:  # adapter fault must not stop the loop
                self.store.event("poll.failed", {"adapter": name, "error": type(e).__name__},
                                 programme_id=programme_id, cycle_id=cycle_id)
                continue
            for im in inbound:
                if not isinstance(im, InboundMessage):
                    continue
                if isinstance(adapter,ManualQueueAdapter) and isinstance(im.meta,dict) and "queue_id" in im.meta:
                    try:
                        row=self._persist_manual_reply(programme,cycle_id,name,im,cfg)
                    except Exception as exc:
                        self.store.event("manual.persist_failed",{"adapter":name,"error":type(exc).__name__},
                                         programme_id=programme_id,cycle_id=cycle_id)
                        continue
                elif isinstance(adapter,FileDropAdapter):
                    try:
                        row=self._persist_file_reply(adapter,programme,cycle_id,im,cfg)
                    except Exception as exc:
                        self.store.event("filedrop.persist_failed",{"adapter":name,"error":type(exc).__name__},
                                         programme_id=programme_id,cycle_id=cycle_id)
                        continue
                else:
                    if not self._reply_targets_programme(im,programme,cfg):
                        continue
                    row=self.store_inbound(programme_id,cycle_id,name,im.body,
                                           sender=im.sender,reply_to=im.reply_to,
                                           external_id=im.external_id)
                if row is not None:
                    out.append(row)
        return out

    def _persist_manual_reply(self, programme: dict[str,Any], cycle_id: str | None,
                              transport: str, im: InboundMessage, cfg: dict[str,Any]) -> dict[str,Any] | None:
        """One SQLite commit for exact manual queue receipt and inbound row."""
        queue_id=im.meta.get("queue_id");pid=programme["programme_id"]
        if type(queue_id) is not int:
            return None
        with self.store.tx() as c:
            queue=c.execute("SELECT * FROM queue WHERE queue_id=? AND adapter=? AND direction='inbound'",
                            (queue_id,transport)).fetchone()
            if queue is None or queue["status"]!="pending":
                return None
            expected=canonical_json({"external_id":im.external_id,"sender":im.sender,
                                     "body":im.body,"reply_to":im.reply_to})
            if (queue["payload_json"]!=expected or queue["idempotency_key"]!=im.external_id
                    or im.transport!=transport or im.raw_sha256!=sha256_hex(im.body)):
                self.store.update("queue","queue_id",queue_id,{"status":"held_conflict","detail":"manual receipt identity mismatch"})
                self.store.event("manual.receipt_conflict",{"queue_id":queue_id},programme_id=pid,cycle_id=cycle_id)
                return None
            current=self.current_cycle(pid)
            if not current or current["cycle_id"]!=cycle_id or not self._reply_targets_programme(im,programme,cfg):
                return None
            row=self.store_inbound(pid,cycle_id,transport,im.body,sender=im.sender,
                                   reply_to=im.reply_to,external_id=im.external_id)
            settled=c.execute("SELECT d.body_sha256 AS dedupe_sha,m.* FROM inbound_dedupe d "
                              "JOIN messages m ON m.message_id=d.message_row_id "
                              "WHERE d.transport=? AND d.external_id=?",(transport,im.external_id)).fetchone()
            exact=(settled is not None and settled["dedupe_sha"]==im.raw_sha256
                   and settled["body_sha256"]==im.raw_sha256 and settled["body_json"]==im.body
                   and settled["programme_id"]==pid and settled["cycle_id"]==cycle_id
                   and settled["parent_message_id"]==im.reply_to and settled["sender_id"]==im.sender
                   and settled["direction"]=="inbound" and settled["transport"]==transport)
            if not exact:
                self.store.update("queue","queue_id",queue_id,{"status":"held_conflict","detail":"inbound receipt conflict"})
                self.store.event("manual.receipt_conflict",{"queue_id":queue_id},programme_id=pid,cycle_id=cycle_id)
                return None
            self.store.update("queue","queue_id",queue_id,{"status":"delivered","updated_at":self.store.now()})
            self.store.event("manual.receipt_committed",{"queue_id":queue_id,"message_id":settled["message_id"]},
                             programme_id=pid,cycle_id=cycle_id)
            return row

    def _persist_file_reply(self, adapter: FileDropAdapter, programme: dict[str,Any],
                            cycle_id: str | None, im: InboundMessage, cfg: dict[str,Any]) -> dict[str,Any] | None:
        """Commit DB first, then write exact immutable local file receipt."""
        pid=programme["programme_id"]
        with self.store.tx() as c:
            current=self.current_cycle(pid)
            if (not current or current["cycle_id"]!=cycle_id or not adapter.still_matches(im)
                    or not self._reply_targets_programme(im,programme,cfg)):
                return None
            row=self.store_inbound(pid,cycle_id,adapter.name,im.body,sender=im.sender,
                                   reply_to=im.reply_to,external_id=im.external_id)
            settled=c.execute("SELECT d.body_sha256 AS dedupe_sha,m.* FROM inbound_dedupe d "
                              "JOIN messages m ON m.message_id=d.message_row_id "
                              "WHERE d.transport=? AND d.external_id=?",(adapter.name,im.external_id)).fetchone()
            if (settled is None or settled["programme_id"]!=pid or settled["cycle_id"]!=cycle_id
                    or settled["parent_message_id"]!=im.reply_to or settled["dedupe_sha"]!=im.raw_sha256
                    or not adapter._durable_match(self.store,im,settled["message_id"])):
                self.store.event("filedrop.receipt_conflict",{"adapter":adapter.name},programme_id=pid,cycle_id=cycle_id)
                return None
            mid=settled["message_id"]
        if not adapter.acknowledge_persisted(self.store,im,mid):
            self.store.event("filedrop.receipt_pending",{"adapter":adapter.name,"message_id":mid},
                             programme_id=pid,cycle_id=cycle_id)
        return row

    def _reply_targets_programme(self, im: InboundMessage, programme: dict[str, Any],
                                 cfg: dict[str, Any]) -> bool:
        """Reject explicit stale or conflicting routing metadata."""
        if not isinstance(im.meta, dict):
            return False
        pid = programme["programme_id"]
        if im.meta.get("programme_id") and im.meta["programme_id"] != pid:
            return False
        current = self.current_cycle(pid)
        if not current:
            return False
        target_cycle = im.meta.get("cycle_id")
        if target_cycle and target_cycle != current["cycle_id"]:
            return False
        if im.reply_to:
            parent = self.store.row("messages", "message_id", im.reply_to)
            return bool(parent and parent["programme_id"] == pid
                        and parent["cycle_id"] == current["cycle_id"]
                        and parent["direction"] == "outbound")
        if target_cycle:
            return True
        # Legacy untagged manual queue replies are only unambiguous if
        # exactly one programme is awaiting review in the local store.
        awaiting = self.store.rows("cycles", "status=?", (CYCLE_AWAITING_REVIEW,), limit=2)
        return bool(len(awaiting) == 1 and awaiting[0]["cycle_id"] == current["cycle_id"])

    # ------------------------------------------------------------------ cycles
    def current_cycle(self, programme_id: str) -> dict[str, Any] | None:
        rows = self.store.rows("cycles", "programme_id=? AND status NOT IN ('complete')",
                               (programme_id,), "seq DESC", 1)
        return rows[0] if rows else None

    def last_cycle(self, programme_id: str) -> dict[str, Any] | None:
        rows = self.store.rows("cycles", "programme_id=?", (programme_id,), "seq DESC", 1)
        return rows[0] if rows else None

    def start_cycle(self, programme_id: str) -> dict[str, Any]:
        with self.store.tx():
            cfg = self.get_config(programme_id)
            self.get_programme(programme_id)
            maximum = cfg["max_cycles"]
            if maximum and self._completed_cycle_count(programme_id) >= maximum:
                raise BridgeError("MAX_CYCLES")
            if self.current_cycle(programme_id):
                raise BridgeError("a cycle is already open for this programme")
            seq = int(self.store.get_setting(programme_id, "cycle_seq", 0)) + 1
            self.store.set_setting(programme_id, "cycle_seq", seq)
            cid = _uid("cyc-", programme_id, seq, n=12)
            self.store.insert("cycles", {
                "cycle_id": cid, "programme_id": programme_id, "seq": seq,
                "stage": STAGES[0], "status": CYCLE_ACTIVE,
                "started_at": self.store.now(), "finished_at": None,
                "report_message_id": None, "review_message_id": None,
                "checkpoint_id": None,
            })
            self.store.set_setting(programme_id, "review_attempts:" + cid, 0)
            self.store.event("cycle.started", {"seq": seq}, programme_id=programme_id, cycle_id=cid)
            return self.store.row("cycles", "cycle_id", cid)


    def _completed_cycle_count(self, programme_id: str) -> int:
        # The terminal rows are authoritative. The historical setting is a
        # derived display cache, never a ceiling-control input.
        with self.store.tx() as c:
            return int(c.execute(
                "SELECT COUNT(*) FROM cycles WHERE programme_id=? AND status=?",
                (programme_id, CYCLE_COMPLETE)).fetchone()[0])

    def advance_stage(self, cycle_id: str, stage: str, *, require_evidence: bool = True) -> dict[str, Any]:
        with self.store.tx():
            return self._advance_stage(cycle_id, stage, require_evidence=require_evidence)

    def _advance_stage(self, cycle_id: str, stage: str, *, require_evidence: bool = True) -> dict[str, Any]:
        cyc = self.store.row("cycles", "cycle_id", cycle_id)
        if not cyc:
            raise BridgeError("unknown cycle")
        if cyc["status"] == CYCLE_COMPLETE:
            raise BridgeError("completed cycle is immutable")
        cur_i = stage_index(cyc["stage"])
        new_i = stage_index(stage)
        if new_i < cur_i:
            raise ProtocolError(f"cannot move backwards from {cyc['stage']} to {stage}")
        # Forward jumps are allowed only when no skipped stage is an evidence
        # gate. (ADVANCE -> DISCOVER wrap is done by the engine directly, not
        # through this method.)
        skipped = STAGES[cur_i + 1:new_i + 1]
        blocked = [s for s in skipped if s in EVIDENCE_GATES]
        if blocked and require_evidence:
            raise ProtocolError(f"cannot skip evidence gate(s): {blocked}")
        if require_evidence:
            needed = EVIDENCE_GATES.get(stage, ())
            if needed and stage in ("COMMIT", "PUSH", "CHECKPOINT"):
                ev = self.store.get_setting(cyc["programme_id"], "gate:" + stage + ":" + cycle_id) or {}
                missing = [n for n in needed if not ev.get(n)]
                if missing:
                    raise ProtocolError(f"gate {stage} missing evidence: {missing}")
        self.store.update("cycles", "cycle_id", cycle_id, {"stage": stage})
        self.store.event("stage.entered", {"stage": stage}, programme_id=cyc["programme_id"],
                         cycle_id=cycle_id)
        return self.store.row("cycles", "cycle_id", cycle_id)

    # ------------------------------------------------------- reports & review
    def build_report(self, programme_id: str, cycle_id: str) -> dict[str, Any]:
        p = self.get_programme(programme_id)
        cyc = self.store.row("cycles", "cycle_id", cycle_id)
        if not cyc or cyc["programme_id"] != programme_id:
            raise BridgeError("report cycle belongs to another programme or is missing")
        tasks = self.store.rows("tasks", "cycle_id=? AND programme_id=?", (cycle_id,programme_id), "priority ASC, created_at ASC")
        ckpt = self.latest_checkpoint(programme_id)
        findings: list[str] = []
        blockers: list[str] = []
        next_actions: list[str] = []
        commits = []
        tests = {"passed": 0, "failed": 0, "unknown": 0}
        ci_status = "unknown"
        for t in tasks:
            detail = _loads(t.get("detail"), {})
            if t["status"] in (TASK_BLOCKED, TASK_RECONCILE):
                blockers.append(f"{t['task_id']}: {detail.get('blocker', 'blocked')}")
            if t["status"] == TASK_AWAITING_OWNER:
                blockers.append(f"{t['task_id']}: owner gate {t['owner_gate']}")
            if t["status"] in (TASK_PLANNED, TASK_RETRY):
                next_actions.append(f"execute {t['task_id']}: {t['title']}")
            if t.get("commit_sha"):
                commits.append({"task_id": t["task_id"], "sha": t["commit_sha"]})
            tr = detail.get("tests") or {}
            if tr.get("ok") is True:
                tests["passed"] += 1
            elif tr.get("ok") is False:
                tests["failed"] += 1
            else:
                tests["unknown"] += 1
            if t.get("ci_status"):
                ci_status = t["ci_status"]
        if any(t["status"] in (TASK_PLANNED, TASK_RETRY) for t in tasks) and not blockers:
            next_actions.append("continue implementation of remaining tasks")
        if not next_actions and tasks and not blockers:
            next_actions.append("review evidence and issue next instructions or approve completion")
        report = {
            "kind": "engineering_report",
            "programme_id": programme_id,
            "programme_name": p["name"],
            "project_id": p.get("project_id"),
            "repo_id": p.get("repo_id"),
            "cycle_id": cycle_id,
            "cycle_seq": cyc["seq"] if cyc else None,
            "stage": cyc["stage"] if cyc else None,
            "protocol": {"id": p["protocol_id"], "version": p["protocol_version"]},
            "executor_identity": self.get_config(programme_id)["executor"],
            "tasks": [{
                "task_id": t["task_id"], "title": t["title"], "op": t["op"],
                "status": t["status"], "attempt": t["attempt"],
                "requirement_ids": _loads(t["requirement_ids"], []),
                "commit_sha": t.get("commit_sha"), "ci_status": t.get("ci_status"),
                "evidence_sha256": t.get("evidence_sha256"),
            } for t in tasks],
            "tests": tests,
            "commits": commits,
            "ci_status": ci_status,
            "findings": findings,
            "blockers": blockers,
            "outstanding_blockers": blockers,
            "next_actions": next_actions,
            "expenditure": self.budget_status(programme_id),
            "checkpoint": ({"checkpoint_id": ckpt["checkpoint_id"], "sha256": ckpt["sha256"]}
                           if ckpt else None),
            # deterministic within a checkpoint so the same report content hashes
            # to the same message id (idempotent re-submission)
            "generated_at": (ckpt["created_at"] if ckpt else (cyc["started_at"] if cyc else 0.0)),
        }
        clean, risk = security.sanitize_report(report)
        clean["evidence_sha256"] = sha256_hex(canonical_json(report))
        clean["_meta"] = {**clean.get("_meta", {}), "risk": risk["risk"]}
        return clean

    def submit_report(self, programme_id: str, cycle_id: str,
                      report: dict[str, Any] | None = None) -> dict[str, Any]:
        with self.store.tx():
            cyc=self.store.row("cycles","cycle_id",cycle_id)
            if (not cyc or cyc["programme_id"]!=programme_id
                    or cyc["status"] not in (CYCLE_ACTIVE,CYCLE_AWAITING_REVIEW)):
                raise BridgeError("report requires the current active or awaiting-review programme cycle")
            current=self.current_cycle(programme_id)
            if not current or current["cycle_id"]!=cycle_id:
                raise BridgeError("report is not for the current programme cycle")
            if cyc["status"]==CYCLE_AWAITING_REVIEW and cyc["report_message_id"]:
                msg=self.store.row("messages","message_id",cyc["report_message_id"])
                if (not msg or msg["programme_id"]!=programme_id or msg["cycle_id"]!=cycle_id
                        or msg["kind"]!="engineering_report" or msg["direction"]!="outbound"):
                    raise BridgeError("invalid staged report identity")
                if report is not None and canonical_json(report)!=msg["body_json"]:
                    raise BridgeError("awaiting-review report cannot be replaced")
            else:
                report=self.build_report(programme_id,cycle_id) if report is None else report
                if (not isinstance(report,dict) or report.get("programme_id")!=programme_id
                        or report.get("cycle_id")!=cycle_id or report.get("kind")!="engineering_report"
                        or not isinstance(report.get("evidence_sha256"),str)
                        or len(report["evidence_sha256"])!=64
                        or any(ch not in "0123456789abcdef" for ch in report["evidence_sha256"])):
                    raise BridgeError("report identity or declared evidence digest invalid")
                key=f"report:{cycle_id}:{report['evidence_sha256'][:16]}"
                msg=self.send_message(
                    programme_id,cycle_id,kind="engineering_report",body=report,
                    sender_id=self.get_config(programme_id)["executor"],recipient_id="reviewer",
                    idempotency_key=key,transport="pending",
                    evidence_sha256=report.get("evidence_sha256"),
                    commit_sha=(report.get("commits") or [{}])[0].get("sha") if report.get("commits") else None,
                    ci_status=report.get("ci_status"),findings=report.get("findings"),
                    next_actions=report.get("next_actions"),
                    expenditure_gbp=float(self.budget_status(programme_id)["spent_gbp"]))
                self.store.update("cycles","cycle_id",cycle_id,{"report_message_id":msg["message_id"],
                                  "status":CYCLE_AWAITING_REVIEW,"stage":"ADVANCE"})
                self.store.event("report.staged",{"message_id":msg["message_id"]},
                                 programme_id=programme_id,cycle_id=cycle_id)
        # No transaction spans a callback. The exact cycle/report binding
        # exists durably before dispatch; a later review must not be regressed.
        if msg["status"]=="created":
            msg=self._deliver(programme_id,msg,require_independent=True)
        self.store.event("report.submitted",{"message_id":msg["message_id"],"status":msg["status"]},
                         programme_id=programme_id,cycle_id=cycle_id)
        self.checkpoint(programme_id,cycle_id)
        return msg

    def process_review(self, inbound_message_id: str) -> dict[str, Any]:
        """Commit review, tasks, cycle transition and checkpoint as one unit."""
        with self.store.tx():
            return self._process_review(inbound_message_id)

    def _process_review(self, inbound_message_id: str) -> dict[str, Any]:
        msg = self.store.row("messages", "message_id", inbound_message_id)
        if not msg:
            raise BridgeError("unknown message")
        if msg["direction"] != "inbound":
            raise BridgeError("not an inbound message")
        if msg["status"] not in ("received",):
            return {"message_id": inbound_message_id, "status": msg["status"],
                    "idempotent_replay": True}
        pid = msg["programme_id"]
        cycle_id = msg.get("cycle_id") or (self.current_cycle(pid) or {}).get("cycle_id")
        if not cycle_id:
            raise BridgeError("no cycle to attach review to")
        raw_text = msg["body_json"]

        # Verify persisted scope and report identity before parsing or
        # consuming retry attempts. Even malformed stale replies are inert.
        # --- binding: the review must answer the LATEST report of this cycle
        cyc_row = self.store.row("cycles", "cycle_id", cycle_id) or {}
        if cyc_row.get("programme_id") != pid:
            raise BridgeError("review cycle belongs to another programme or is missing")
        reports = self.store.rows(
            "messages",
            "programme_id=? AND cycle_id=? AND direction='outbound' AND kind IN ('engineering_report','clipboard_report','github_report','relay_report')",
            (pid, cycle_id), "created_at DESC, message_id DESC", 5)
        latest_report = reports[0] if reports else None
        bound_parent = msg.get("parent_message_id") or cyc_row.get("report_message_id") or ""
        if latest_report is None:
            return self._reject_stale_review(msg, cycle_id, bound_parent, "NO_REPORT")
        if bound_parent != latest_report["message_id"]:
            return self._reject_stale_review(msg, cycle_id, bound_parent, latest_report["message_id"])
        if not isinstance(raw_text, str) or sha256_hex(raw_text) != msg["body_sha256"]:
            return self._reject_review_integrity(msg, cycle_id, "INBOUND_DIGEST_MISMATCH")
        why = self._review_route_error(pid, msg, latest_report)
        if why:
            return self._reject_review_integrity(msg, cycle_id, why)
        # optional digest binding: if the review names a report digest it must match
        ext_digest = ""
        payload_obj, _ = security.extract_json_payload(raw_text)
        if isinstance(payload_obj, dict):
            ext_digest = str(payload_obj.get("report_sha256") or payload_obj.get("evidence_sha256") or "")
        if ext_digest and latest_report is not None and ext_digest != latest_report["body_sha256"] and ext_digest != latest_report.get("evidence_sha256"):
            return self._reject_stale_review(msg, cycle_id, "digest:" + ext_digest[:16],
                                             (latest_report.get("evidence_sha256") or latest_report["body_sha256"])[:16])
        # One accepted review per report. Concurrent distinct review IDs
        # must not replace an accepted decision or advance the same cycle twice.
        if bound_parent and self.store.rows(
                "messages", "programme_id=? AND cycle_id=? AND parent_message_id=? "
                "AND direction='inbound' AND status='accepted' AND message_id!=?",
                (pid, cycle_id, bound_parent, inbound_message_id), limit=1):
            self.store.update("messages", "message_id", inbound_message_id, {
                "status": "rejected_duplicate_review", "acceptance": "REPORT_ALREADY_REVIEWED",
                "updated_at": self.store.now()})
            self.store.event("review.rejected_duplicate", {"report": bound_parent},
                             programme_id=pid, cycle_id=cycle_id)
            return {"message_id": inbound_message_id, "status": "rejected_duplicate_review",
                    "reason": "REPORT_ALREADY_REVIEWED"}
        # A manually staged clipboard report can be reviewed while the
        # cycle is active. Completed, stopped or owner-held cycles cannot
        # be advanced by a late reply, including a malformed one.
        if (cyc_row["status"] != CYCLE_AWAITING_REVIEW and not
                (cyc_row["status"] == CYCLE_ACTIVE and latest_report["kind"] == "clipboard_report"
                 and latest_report["status"] in ("prepared_for_clipboard", "owner_pasted"))):
            return self._reject_stale_review(msg, cycle_id, bound_parent, "CYCLE_NOT_REVIEWABLE")
        if latest_report["status"] in ("dispatching", "blocked:DELIVERY_RECONCILIATION_REQUIRED"):
            return self._reject_for_gate(msg,cycle_id,"DELIVERY_RECONCILIATION_REQUIRED")
        validation = security.validate_any_review(raw_text, source=msg["transport"])
        if not validation.ok:
            return self._handle_invalid_review(msg, cycle_id, validation)
        norm = validation.normalized or {}
        verdict = norm["verdict"]
        # protocol version: an external review naming a version must name a registered one
        ext_ver = norm.get("external_protocol_version") or ""
        if ext_ver:
            known = self.store.rows("protocols", "protocol_id=? AND version=?", ("improved-development-loop", ext_ver), limit=1)
            if not known:
                self.store.update("messages", "message_id", inbound_message_id, {
                    "status": "rejected_protocol_mismatch", "acceptance": "PROTOCOL_VERSION_UNKNOWN:" + ext_ver[:40],
                    "updated_at": self.store.now()})
                self.store.event("review.protocol_mismatch", {"version": ext_ver},
                                 programme_id=pid, cycle_id=cycle_id)
                return {"message_id": inbound_message_id, "status": "rejected_protocol_mismatch",
                        "reason": "PROTOCOL_VERSION_UNKNOWN", "version": ext_ver}
        # Validate the entire review before creating even its first task.
        for ins in norm["instructions"]:
            gate = ins.get("owner_gate") or ""
            if gate and gate not in ("PAYMENT", "LEGAL_ACCEPTANCE", "LICENCE_PURCHASE",
                                     "PUBLIC_RELEASE", "VISIBILITY_CHANGE",
                                     "DESTRUCTIVE_DELETION", "CREDENTIAL_ACTION",
                                     "DANGEROUS_CONTROL", "MAJOR_ARCH_CONFLICT"):
                return self._reject_for_gate(msg, cycle_id, f"unknown owner_gate {gate!r}")
        # Check deterministic task intent before committing any new work.
        # Re-use of the same task key is an exact replay, not an edit.
        new_tasks=0
        for idx, ins in enumerate(norm["instructions"]):
            tid=_uid("tsk-",cycle_id,idx,ins["title"],n=16)
            existing=self.store.row("tasks","task_id",tid)
            if existing is None:
                new_tasks+=1
                continue
            expected={"programme_id":pid,"cycle_id":cycle_id,"op":ins["op"],
                      "title":ins["title"],"description":ins["description"],
                      "priority":ins["priority"],"owner_gate":ins.get("owner_gate") or ""}
            if (any(existing.get(k)!=v for k,v in expected.items())
                    or _loads(existing.get("requirement_ids"),None)!=ins["requirement_ids"]):
                return self._reject_review_integrity(msg,cycle_id,"TASK_INTENT_CONFLICT")
        if verdict=="approve" and new_tasks==0:
            why=self._completion_error(pid,cycle_id,latest_report)
            if why:
                return self._reject_review_integrity(msg,cycle_id,why)
        if bound_parent:
            self.store.update("messages", "message_id", inbound_message_id,
                              {"parent_message_id": bound_parent, "updated_at": self.store.now()})
        now = self.store.now()
        self.store.update("messages", "message_id", inbound_message_id, {
            "status": "accepted", "acceptance": "accepted",
            "findings_json": canonical_json(norm["findings"]),
            "next_actions_json": canonical_json([i["title"] for i in norm["instructions"]]),
            "updated_at": now,
        })
        self.store.event("review.bound", {"inbound": inbound_message_id,
                                          "report": bound_parent,
                                          "external_review_id": norm.get("external_review_id", ""),
                                          "external_decision": norm.get("external_decision", "")},
                         programme_id=pid, cycle_id=cycle_id)
        created: list[dict[str, Any]] = []
        for idx, ins in enumerate(norm["instructions"]):
            tid = _uid("tsk-", cycle_id, idx, ins["title"], n=16)
            if self.store.row("tasks", "task_id", tid):
                continue  # duplicate instruction -> same task, never re-registered
            gate = ins.get("owner_gate") or ""
            cfg = self.get_config(pid)
            self.store.insert("tasks", {
                "task_id": tid, "programme_id": pid,
                "project_id": msg.get("project_id"), "repo_id": msg.get("repo_id"),
                "cycle_id": cycle_id, "requirement_ids": canonical_json(ins["requirement_ids"]),
                "op": ins["op"], "title": ins["title"], "description": ins["description"],
                "priority": ins["priority"], "owner_gate": gate,
                "status": TASK_AWAITING_OWNER if gate else TASK_PLANNED,
                "attempt": 0, "max_attempts": int(cfg.get("max_attempts_per_task", 3)),
                "depends_on": "[]", "commit_sha": None, "ci_status": None,
                "evidence_sha256": None,
                "detail": canonical_json({"instruction_index": idx, "source_message_id":
                                          inbound_message_id}),
                "created_at": now, "updated_at": now,
            })
            created.append({"task_id": tid, "title": ins["title"], "op": ins["op"],
                            "owner_gate": gate})
        if verdict == "approve" and not created:
            status = CYCLE_COMPLETE
        elif verdict in ("approve", "revise") and created:
            status = CYCLE_ACTIVE          # tasks registered -> execution may proceed
        else:
            status = CYCLE_AWAITING_OWNER  # hold / reject / revise-with-nothing-to-do
        # A new bounded unit always re-enters the loop at DISCOVER (after ADVANCE);
        # when there is nothing to build the cycle sits at ADVANCE.
        stage_after = "DISCOVER" if (created and verdict in ("approve", "revise")) else "ADVANCE"
        self.store.update("cycles", "cycle_id", cycle_id, {
            "review_message_id": inbound_message_id, "status": status,
            "stage": stage_after})
        self.store.event("review.accepted",
                         {"verdict": verdict, "tasks_created": len(created),
                          "findings": len(norm["findings"])},
                         programme_id=pid, cycle_id=cycle_id)
        if status == CYCLE_COMPLETE:
            self.store.update("cycles", "cycle_id", cycle_id, {
                "finished_at": self.store.now()})
            self.store.set_setting(pid, "completed_cycles", self._completed_cycle_count(pid))
        self.checkpoint(pid, cycle_id)
        return {"message_id": inbound_message_id, "status": "accepted",
                "verdict": verdict, "tasks_created": created,
                "findings": norm["findings"], "cycle_status": status}

    def _completion_error(self, programme_id: str, cycle_id: str, report: dict[str, Any]) -> str:
        """Reject a local completion that is not supported by its exact task snapshot.

        This checks persisted consistency and enabled controls, not the truth
        of an injected hook's assertions or an independent reviewer's identity.
        """
        tasks=self.store.rows("tasks","cycle_id=?",(cycle_id,))
        cfg=self.get_config(programme_id); controls=cfg["controls"]
        raw=report.get("body_json")
        if not isinstance(raw,str):
            return "APPROVAL_REPORT_INVALID"
        if report.get("kind")=="clipboard_report":
            # Generated clipboard reports contain exactly one JSON block.
            # Explicit free-text no-work reviews remain manual handoffs.
            if not tasks:
                return ""
            blocks=re.findall(r"```json\s*(.*?)```",raw,re.DOTALL|re.IGNORECASE)
            if len(blocks)!=1:
                return "APPROVAL_REPORT_TASKS_MISSING"
            raw=blocks[0]
        body=_strict_local_object(raw)
        if (body is None or body.get("programme_id")!=programme_id or
                body.get("cycle_id")!=cycle_id or not isinstance(body.get("tasks"),list)):
            return "APPROVAL_REPORT_TASKS_MISSING"
        by_id={}
        for snapshot in body["tasks"]:
            if (not isinstance(snapshot,dict) or not isinstance(snapshot.get("task_id"),str)
                    or snapshot["task_id"] in by_id):
                return "APPROVAL_REPORT_TASKS_INVALID"
            by_id[snapshot["task_id"]]=snapshot
        if set(by_id)!={t["task_id"] for t in tasks}:
            return "APPROVAL_REPORT_TASK_MISMATCH"
        for task in tasks:
            if (task["programme_id"]!=programme_id or task.get("owner_gate") or
                    task["status"] not in (TASK_VERIFIED,TASK_DONE) or
                    (controls.get("auto_publish") and task["status"]!=TASK_DONE)):
                return "INCOMPLETE_TASK_OR_OWNER_GATE"
            snapshot=by_id[task["task_id"]]
            if any(snapshot.get(k)!=task.get(k) for k in
                   ("title","op","status","attempt","evidence_sha256","commit_sha","ci_status")):
                return "APPROVAL_REPORT_TASK_MISMATCH"
            if snapshot.get("requirement_ids")!=_loads(task.get("requirement_ids"),None):
                return "APPROVAL_REPORT_TASK_MISMATCH"
            detail=_strict_local_object(task.get("detail"))
            if detail is None:
                return "TASK_EVIDENCE_MISSING"
            evidence={"task_id":task["task_id"],"cycle_id":cycle_id,"op":task["op"],
                      "title":task["title"],"description":task["description"],"attempt":task["attempt"],
                      **{k:detail.get(k) for k in ("execute","tests","independent_review","security_scan")}}
            try:
                json.dumps(evidence,allow_nan=False,sort_keys=True)
                valid=sha256_hex(canonical_json(evidence))==task.get("evidence_sha256")
            except (ValueError,TypeError,RecursionError):
                valid=False
            if not valid:
                return "TASK_EVIDENCE_DIGEST_MISMATCH"
            execute=detail.get("execute")
            if not _local_success(execute) or execute.get("integrated",True) is not True:
                return "TASK_EXECUTION_EVIDENCE_INVALID"
            if controls.get("auto_test",True) and not _local_success(detail.get("tests")):
                return "TASK_TEST_EVIDENCE_INVALID"
            if controls.get("independent_review",True) and cfg.get("independence_required",True):
                review=detail.get("independent_review")
                if not _local_success(review):
                    return "TASK_REVIEW_EVIDENCE_INVALID"
                reviewer=review.get("reviewer")
                if (not isinstance(reviewer,str) or not reviewer.strip() or
                        reviewer.strip().casefold()==cfg["executor"].strip().casefold()):
                    return "TASK_REVIEW_EVIDENCE_INVALID"
            if controls.get("security_scan",True) and not _local_success(detail.get("security_scan")):
                return "TASK_SCAN_EVIDENCE_INVALID"
            if task["status"]==TASK_DONE:
                commit=task.get("commit_sha")
                if (not _local_success(detail.get("publish")) or not isinstance(commit,str) or
                        re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}",commit) is None or
                        (controls.get("post_merge_ci",True) and task.get("ci_status") not in ("success","passed"))):
                    return "TASK_PUBLICATION_EVIDENCE_INVALID"
        return ""

    def _review_route_error(self, programme_id: str, inbound: dict[str, Any],
                            report: dict[str, Any]) -> str:
        """Necessary local receipt/provenance checks, not reviewer authentication."""
        body=report.get("body_json")
        if not isinstance(body,str) or sha256_hex(body)!=report.get("body_sha256"):
            return "REPORT_DIGEST_MISMATCH"
        route=report.get("transport")
        if inbound.get("transport")!=route:
            return "REVIEW_TRANSPORT_MISMATCH"
        if (route=="clipboard" and report.get("kind")=="clipboard_report"
                and report.get("status") in ("prepared_for_clipboard","owner_pasted")):
            # Explicit owner-attended clipboard staging is the local manual
            # handoff boundary. It does not authenticate the reviewer.
            return ""
        cfg=self.get_config(programme_id)
        chain=cfg.get("reviewer_chain") or []
        permitted=(route in chain and (route==cfg.get("designated_reviewer")
                                     or cfg.get("independence_required") is False))
        dispatch=self.store.row("outbound_dispatch","message_id",report["message_id"])
        if (not permitted or report.get("status") not in ("queued_for_reviewer","delivered")
                or not isinstance(report.get("provider"),str) or not report["provider"]
                or not dispatch or dispatch["programme_id"]!=programme_id
                or dispatch["state"]!="settled" or dispatch["adapter"]!=route):
            return "REPORT_ROUTE_RECEIPT_MISSING_OR_UNAUTHORIZED"
        return ""

    def _reject_review_integrity(self, msg: dict[str, Any], cycle_id: str,
                                 reason: str) -> dict[str, Any]:
        # The next correctly bound reply may still be reviewed. The invalid
        # message must not mutate the cycle, owner gate, tasks or retry count.
        self.store.update("messages", "message_id", msg["message_id"], {
            "status":"rejected_review_integrity", "acceptance":reason,
            "updated_at":self.store.now()})
        self.store.event("review.rejected_integrity", {"reason":reason,"inbound":msg["message_id"]},
                         programme_id=msg["programme_id"],cycle_id=cycle_id)
        return {"message_id":msg["message_id"],"status":"rejected_review_integrity","reason":reason}

    def _reject_stale_review(self, msg: dict[str, Any], cycle_id: str,
                             got: str, expected: str) -> dict[str, Any]:
        self.store.update("messages", "message_id", msg["message_id"], {
            "status": "rejected_stale", "acceptance": "STALE_REVIEW",
            "updated_at": self.store.now()})
        self.store.event("review.rejected_stale",
                         {"inbound": msg["message_id"], "bound_to": got, "latest_report": expected},
                         programme_id=msg["programme_id"], cycle_id=cycle_id)
        return {"message_id": msg["message_id"], "status": "rejected_stale",
                "reason": "STALE_REVIEW", "bound_to": got, "latest_report": expected}

    def _reject_for_gate(self, msg: dict[str, Any], cycle_id: str, why: str) -> dict[str, Any]:
        self.store.update("messages", "message_id", msg["message_id"], {
            "status": "rejected", "acceptance": "rejected:" + why[:80],
            "updated_at": self.store.now()})
        self.store.update("cycles", "cycle_id", cycle_id, {"status": CYCLE_AWAITING_OWNER})
        self.store.event("review.rejected_gate", {"why": why},
                         programme_id=msg["programme_id"], cycle_id=cycle_id)
        self.checkpoint(msg["programme_id"], cycle_id)
        return {"message_id": msg["message_id"], "status": "rejected", "reason": why}

    def _handle_invalid_review(self, msg: dict[str, Any], cycle_id: str,
                               validation: security.ReviewValidation) -> dict[str, Any]:
        pid = msg["programme_id"]
        key = "review_attempts:" + cycle_id
        attempts = int(self.store.get_setting(pid, key, 0)) + 1
        self.store.set_setting(pid, key, attempts)
        high_risk = validation.risk.get("risk") == "high"
        if high_risk:
            status, why = "held_for_owner", "INJECTION_RISK_HIGH"
        elif attempts >= MAX_REVIEW_ATTEMPTS:
            status, why = "rejected_malformed", "MAX_REVIEW_ATTEMPTS_EXHAUSTED"
        else:
            status, why = "rejected_malformed", "MALFORMED_REVIEW"
        self.store.update("messages", "message_id", msg["message_id"], {
            "status": status, "acceptance": why,
            "findings_json": canonical_json(validation.errors),
            "updated_at": self.store.now()})
        cycle_status = CYCLE_AWAITING_OWNER if status in (
            "held_for_owner",) or attempts >= MAX_REVIEW_ATTEMPTS else CYCLE_AWAITING_REVIEW
        self.store.update("cycles", "cycle_id", cycle_id, {"status": cycle_status})
        self.store.event("review.rejected",
                         {"reason": why, "errors": validation.errors[:10],
                          "attempt": attempts, "risk": validation.risk.get("risk")},
                         programme_id=pid, cycle_id=cycle_id)
        self.checkpoint(pid, cycle_id)
        return {"message_id": msg["message_id"], "status": status, "reason": why,
                "errors": validation.errors, "attempt": attempts,
                "cycle_status": cycle_status}

    # ------------------------------------------------------------------ tasks
    def verify_task_acceptance(self, task_id, target, record, signature, *, trusted_keys):
        """Check a detached decision against current published evidence, without advancing state."""
        from .acceptance import verify_acceptance

        with self.store.tx():
            evidence = self._task_review_evidence(task_id, target)
            return verify_acceptance(target, evidence, record, signature, trusted_keys=trusted_keys)

    def _task_review_evidence(self, task_id, target):
        from .acceptance import ReviewError, ReviewTarget

        with self.store.tx():
            task = self.store.row("tasks", "task_id", task_id)
            if (type(target) is not ReviewTarget or not task or task["status"] != TASK_DONE
                    or task["ci_status"] not in ("success", "passed")
                    or task["commit_sha"] != target.commit):
                raise ReviewError("unqualified task or commit mismatch")
            programme = self.get_programme(task["programme_id"])
            ids = _loads(task["requirement_ids"], None)
            if (programme["repo_id"].lower() != target.repository
                    or programme["config"]["executor"].lower() != target.implementer
                    or not isinstance(ids, list) or target.requirement not in ids):
                raise ReviewError("task identity mismatch")
            detail = _strict_local_object(task["detail"])
            stages = ("execute", "tests", "independent_review", "security_scan")
            if not detail or any(not _local_success(detail.get(k))
                                 or detail[k].get("simulated", False) is not False
                                 for k in (*stages, "publish")):
                raise ReviewError("incomplete or simulated evidence")
            publication = detail["publish"]
            if (publication.get("commit_sha") != target.commit
                    or publication.get("ci_status") != task["ci_status"]
                    or detail["execute"].get("integrated", True) is not True):
                raise ReviewError("inconsistent publication")
            core = {k: task[k] for k in ("task_id", "cycle_id", "op", "title", "description", "attempt")}
            core.update({k: detail[k] for k in stages})
            evidence = canonical_json(core)
            if sha256_hex(evidence) != task["evidence_sha256"]:
                raise ReviewError("task evidence changed")
            return evidence.encode("utf-8")

    def eligible_tasks(self, cycle_id: str) -> list[dict[str, Any]]:
        rows = self.store.rows("tasks", "cycle_id=? AND status IN (?,?)",
                               (cycle_id, TASK_PLANNED, TASK_RETRY),
                               "priority ASC, created_at ASC", 100)
        out = []
        for t in rows:
            deps = _loads(t.get("depends_on"), [])
            if all((self.store.row("tasks", "task_id", d) or {}).get("status") == TASK_DONE
                   for d in deps):
                out.append(t)
        return out

    def _task_update(self, task_id: str, **changes: Any) -> dict[str, Any]:
        changes["updated_at"] = self.store.now()
        self.store.update("tasks", "task_id", task_id, changes)
        return self.store.row("tasks", "task_id", task_id)

    def _finish_attempt(self, task: dict[str, Any], **changes: Any) -> bool:
        changes["updated_at"] = self.store.now()
        assignments = ", ".join(f"{key}=?" for key in changes)
        with self.store.tx() as c:
            result = c.execute(f"UPDATE tasks SET {assignments} WHERE task_id=? AND status=? AND attempt=?",
                               (*changes.values(), task["task_id"], TASK_RUNNING, task["attempt"]))
            return result.rowcount == 1

    def _attempt_current(self, task: dict[str, Any]) -> bool:
        current = self.store.row("tasks", "task_id", task["task_id"]) or {}
        return current.get("status") == TASK_RUNNING and current.get("attempt") == task["attempt"]

    def _lost_attempt(self, task: dict[str, Any]) -> dict[str, Any]:
        current = self.store.row("tasks", "task_id", task["task_id"]) or {}
        return {"task_id": task["task_id"], "status": current.get("status", TASK_RECONCILE),
                "stopped": "ATTEMPT_FENCED"}

    def run_task(self, task_id: str, hooks: Any | None = None) -> dict[str, Any]:
        """Direct callers share the programme lock used by the cycle runner."""
        task = self.store.row("tasks", "task_id", task_id)
        if not task:
            raise BridgeError("unknown task")
        try:
            with self._programme_lock(task["programme_id"]):
                return self._run_task_locked(task_id, hooks)
        except LockHeld:
            current = self.store.row("tasks", "task_id", task_id) or task
            return {"task_id": task_id, "status": current["status"], "stopped": "LOCK_HELD"}

    def _run_task_locked(self, task_id: str, hooks: Any | None = None) -> dict[str, Any]:
        task = self.store.row("tasks", "task_id", task_id)
        if not task:
            raise BridgeError("unknown task")
        pid, cycle_id = task["programme_id"], task["cycle_id"]
        if task["status"] == TASK_AWAITING_OWNER or task.get("owner_gate"):
            self.store.event("task.owner_gate", {"task_id": task_id,
                                                 "gate": task.get("owner_gate")},
                             programme_id=pid, cycle_id=cycle_id)
            return {"task_id": task_id, "status": TASK_AWAITING_OWNER,
                    "owner_gate": task.get("owner_gate")}
        reason = self._stop_reason(pid)
        if reason:
            return {"task_id": task_id, "status": task["status"], "stopped": reason}
        if task["status"] not in (TASK_PLANNED, TASK_RETRY):
            return {"task_id": task_id, "status": task["status"], "not_dispatched": True}
        cfg = self.get_config(pid)
        if cfg.get("execution_mode") == "manual_approval" and self.store.get_setting(
                pid, "approved_task:" + task_id) is not True:
            return {"task_id": task_id, "status": task["status"], "stopped": "AWAITING_OWNER_APPROVAL"}
        if cfg.get("execution_mode") == "pause_stage":
            return {"task_id": task_id, "status": task["status"], "stopped": "PAUSED"}
        controls = cfg["controls"]
        attempt = int(task["attempt"]) + 1
        max_attempts = int(task["max_attempts"] or 3)
        with self.store.tx() as c:
            if c.execute("SELECT 1 FROM tasks WHERE programme_id=? AND task_id!=? AND status IN (?,?)",
                         (pid, task_id, TASK_RUNNING, TASK_RECONCILE)).fetchone():
                return {"task_id": task_id, "status": task["status"], "stopped": "RECONCILIATION_REQUIRED"}
            claimed = c.execute(
                "UPDATE tasks SET status=?,attempt=?,updated_at=? "
                "WHERE task_id=? AND status IN (?,?) AND attempt=?",
                (TASK_RUNNING, attempt, self.store.now(), task_id,
                 TASK_PLANNED, TASK_RETRY, attempt-1))
            if claimed.rowcount != 1:
                current = c.execute("SELECT status FROM tasks WHERE task_id=?", (task_id,)).fetchone()
                return {"task_id": task_id, "status": current[0], "not_dispatched": True}
        task = {**task, "attempt": attempt}
        cyc = self.store.row("cycles", "cycle_id", cycle_id)
        if cyc and stage_index(cyc["stage"]) > 0:
            # a new bounded attempt always restarts the loop at DISCOVER
            self.store.update("cycles", "cycle_id", cycle_id, {"stage": "DISCOVER"})
            self.store.event("stage.wrapped", {"from": cyc["stage"], "to": "DISCOVER"},
                             programme_id=pid, cycle_id=cycle_id)
        self.advance_stage(cycle_id, "BUILD", require_evidence=False)
        self.store.event("task.build", {"task_id": task_id, "attempt": attempt},
                         programme_id=pid, cycle_id=cycle_id)

        detail: dict[str, Any] = {"attempt": attempt}
        if controls.get("requires_isolation") is not False:
            from .isolated_wasm import IsolatedWasm
            if type(self._isolated_backend) is not IsolatedWasm:
                return self._block(task, "ISOLATION_UNAVAILABLE",
                                   "no trusted isolation backend configured")
            try:
                outcome = _validated_hook(self._isolated_backend.execute(task_id))
            except Exception as exc:
                return self._block(task, "ISOLATED_EXECUTION_FAILED", type(exc).__name__)
        else:
            if hooks is None or not hasattr(hooks, "execute"):
                return self._block(task, "NO_EXECUTOR_CONFIGURED",
                                   "no executor hook is configured; nothing was built or claimed")
            try:
                outcome = _validated_hook(hooks.execute(task))
            except Exception as e:
                outcome = {"ok": False, "error": f"executor fault: {type(e).__name__}"}
        if not self._attempt_current(task):
            return self._lost_attempt(task)
        detail["execute"] = _bounded(outcome)
        stopped=self._local_hook_control_change(task,cfg,detail)
        if stopped is not None:
            return stopped
        if outcome.get("ok") is not True:
            return self._retry_or_block(task, f"build failed: {outcome.get('error', 'not ok')}",
                                        detail, attempt, max_attempts)

        self.advance_stage(cycle_id, "INTEGRATE", require_evidence=False)
        # INTEGRATE is reported by the executor in outcome['integrated'] (default: same unit)
        if outcome.get("integrated",True) is not True:
            return self._retry_or_block(task, "integration failed", detail, attempt, max_attempts)

        self.advance_stage(cycle_id, "TEST", require_evidence=False)
        if controls.get("auto_test", True):
            if not hasattr(hooks, "verify"):
                return self._block(task, "NO_VERIFIER_CONFIGURED",
                                   "auto_test is on but no verify hook exists")
            try:
                tests = _validated_hook(hooks.verify(task, outcome))
            except Exception as e:
                tests = {"ok": False, "failures": [f"verifier fault: {type(e).__name__}"]}
            detail["tests"] = _bounded(tests)
            stopped=self._local_hook_control_change(task,cfg,detail)
            if stopped is not None:
                return stopped
            if tests.get("ok") is not True:
                # REFINE -> RETEST
                self.advance_stage(cycle_id, "REFINE", require_evidence=False)
                self.advance_stage(cycle_id, "RETEST", require_evidence=False)
                return self._retry_or_block(task, "tests failed: " +
                                            _failure_detail(tests.get("failures")),
                                            detail, attempt, max_attempts)
        else:
            detail["tests"] = {"ok": None, "skipped": "auto_test disabled by owner"}

        # DOUBLE_CHECK / VERIFY: independent review
        self.advance_stage(cycle_id, "DOUBLE_CHECK", require_evidence=False)
        if controls.get("independent_review", True) and cfg.get("independence_required", True):
            if not hasattr(hooks, "independent_review"):
                return self._block(task, "NO_INDEPENDENT_REVIEWER",
                                   "independent review is required and no reviewer hook exists")
            try:
                review = _validated_hook(hooks.independent_review(task, outcome))
            except Exception as e:
                review = {"ok": False, "findings": [f"reviewer fault: {type(e).__name__}"]}
            detail["independent_review"] = _bounded(review)
            stopped=self._local_hook_control_change(task,cfg,detail)
            if stopped is not None:
                return stopped
            if review.get("ok") is not True:
                return self._retry_or_block(task, "independent review rejected: " +
                                            _failure_detail(review.get("findings")),
                                            detail, attempt, max_attempts)
            reviewer = review.get("reviewer")
            if (not isinstance(reviewer,str) or not reviewer.strip() or
                    reviewer.strip().casefold()==cfg["executor"].strip().casefold()):
                return self._block(task, "REVIEWER_NOT_INDEPENDENT",
                                   "reviewer identity missing or equals executor identity")
        self.advance_stage(cycle_id, "VERIFY", require_evidence=False)

        # SECURITY_SCAN
        self.advance_stage(cycle_id, "SECURITY_SCAN", require_evidence=False)
        if controls.get("security_scan", True):
            if not hasattr(hooks, "security_scan"):
                return self._block(task, "NO_SECURITY_SCANNER",
                                   "security scan is enabled but no scan hook exists")
            try:
                scan = _validated_hook(hooks.security_scan(task, outcome))
            except Exception as e:
                scan = {"ok": False, "findings": [f"scanner fault: {type(e).__name__}"]}
            detail["security_scan"] = _bounded(scan)
            stopped=self._local_hook_control_change(task,cfg,detail)
            if stopped is not None:
                return stopped
            if scan.get("ok") is not True:
                return self._retry_or_block(task, "security scan failed: " +
                                            _failure_detail(scan.get("findings")),
                                            detail, attempt, max_attempts)

        evidence_core = {
            "task_id": task_id, "cycle_id": cycle_id,
            "op": task["op"], "title": task["title"], "description": task["description"],
            "attempt": attempt,
            "execute": detail.get("execute"), "tests": detail.get("tests"),
            "independent_review": detail.get("independent_review"),
            "security_scan": detail.get("security_scan"),
        }
        evidence_sha = sha256_hex(canonical_json(evidence_core))
        self.store.set_setting(pid, f"gate:COMMIT:{cycle_id}",
                               {"tests_passed": bool((detail.get("tests") or {}).get("ok")) or
                                not controls.get("auto_test", True)})

        # COMMIT / PUSH / VERIFY_CI
        commit_sha, ci_status, publish_detail = None, None, None
        if controls.get("auto_publish", False):
            if not hasattr(hooks, "publish"):
                return self._block(task, "NO_PUBLISHER_HOOK",
                                   "auto_publish enabled without a publish hook")
            if not self._attempt_current(task):
                return self._lost_attempt(task)
            self.advance_stage(cycle_id, "COMMIT", require_evidence=False)
            self.advance_stage(cycle_id, "PUSH", require_evidence=False)
            stopped=self._local_hook_control_change(task,cfg,detail)
            if stopped is not None:
                return stopped
            try:
                pub = _validated_hook(hooks.publish(task, outcome))
            except Exception as e:
                pub = {"ok": False, "error": f"publisher fault: {type(e).__name__}"}
            if not self._attempt_current(task):
                return self._lost_attempt(task)
            publish_detail = _bounded(pub)
            detail["publish"] = publish_detail
            if pub.get("ok") is not True:
                # A failed/invalid callback does not establish absence of a
                # publication. Only an explicitly declared no-dispatch result
                # without a commit may use the bounded retry path.
                if pub.get("effect_state")=="not_sent" and not pub.get("commit_sha"):
                    return self._retry_or_block(task,"publisher explicitly reports no dispatch",detail,attempt,max_attempts)
                return self._reconcile_local_task(task,detail,"PUBLICATION_OUTCOME_UNCERTAIN",
                                                  evidence_sha=evidence_sha,commit=pub.get("commit_sha"),
                                                  ci=pub.get("ci_status"))
            commit_sha = pub.get("commit_sha")
            ci_status = pub.get("ci_status") or "unknown"
            if (not isinstance(commit_sha,str) or
                    re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}",commit_sha) is None or
                    not isinstance(ci_status,str)):
                return self._reconcile_local_task(task,detail,"PUBLICATION_RECEIPT_INVALID",
                                                  evidence_sha=evidence_sha,commit=commit_sha,ci=ci_status)
            self.advance_stage(cycle_id, "VERIFY_CI", require_evidence=False)
            if controls.get("post_merge_ci", True) and ci_status not in ("success", "passed"):
                return self._reconcile_local_task(task,detail,"POST_PUBLICATION_CI_NOT_GREEN",
                                                  evidence_sha=evidence_sha,commit=commit_sha,ci=ci_status)
            final_status = TASK_DONE
        else:
            final_status = TASK_VERIFIED

        self.advance_stage(cycle_id, "CHECKPOINT", require_evidence=False)
        if not self._finish_attempt(task, status=final_status, evidence_sha256=evidence_sha,
                                    commit_sha=commit_sha, ci_status=ci_status, detail=canonical_json(detail)):
            return self._lost_attempt(task)
        self.checkpoint(pid, cycle_id)
        self.advance_stage(cycle_id, "ADVANCE", require_evidence=False)
        # reset stage to DISCOVER for the next unit
        self.store.update("cycles", "cycle_id", cycle_id, {"stage": "DISCOVER"})
        self.store.event("task.verified", {"task_id": task_id, "status": final_status,
                                           "evidence_sha256": evidence_sha},
                         programme_id=pid, cycle_id=cycle_id)
        return {"task_id": task_id, "status": final_status,
                "evidence_sha256": evidence_sha, "commit_sha": commit_sha,
                "ci_status": ci_status}

    def _local_hook_control_change(self, task: dict[str, Any], cfg: dict[str, Any],
                                   detail: dict[str, Any]) -> dict[str, Any] | None:
        if not self._attempt_current(task):
            return self._lost_attempt(task)
        reason=self._stop_reason(task["programme_id"])
        try:
            same=self.get_config(task["programme_id"])==cfg
        except (BridgeError,StoreError):
            same=False
        if reason or not same:
            return self._reconcile_local_task(task,detail,reason or "CONTROL_POLICY_CHANGED")
        return None

    def _reconcile_local_task(self, task: dict[str, Any], detail: dict[str, Any],
                              reason: str, *, evidence_sha=None, commit=None, ci=None) -> dict[str, Any]:
        """Hold a potentially side-effecting attempt; no automatic replay."""
        detail=dict(detail);detail["blocker"]=reason
        commit=commit if isinstance(commit,str) and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}",commit) else None
        ci=ci if isinstance(ci,str) and len(ci)<=80 else None
        with self.store.tx():
            if not self._finish_attempt(task,status=TASK_RECONCILE,
                                       evidence_sha256=evidence_sha,commit_sha=commit,ci_status=ci,
                                       detail=canonical_json(detail)):
                return self._lost_attempt(task)
            self.store.event("task.reconciliation_required",{"task_id":task["task_id"],"reason":reason},
                             programme_id=task["programme_id"],cycle_id=task["cycle_id"])
            self.checkpoint(task["programme_id"],task["cycle_id"])
        return {"task_id":task["task_id"],"status":TASK_RECONCILE,"stopped":"RECONCILIATION_REQUIRED",
                "reason":reason,"commit_sha":commit,"ci_status":ci}

    def _retry_or_block(self, task: dict[str, Any], reason: str, detail: dict[str, Any],
                        attempt: int, max_attempts: int) -> dict[str, Any]:
        detail["blocker"] = reason
        if attempt >= max_attempts:
            return self._block(task, "ATTEMPTS_EXHAUSTED", reason, detail)
        if not self._finish_attempt(task, status=TASK_RETRY, detail=canonical_json(detail)):
            return self._lost_attempt(task)
        self.store.event("task.retry", {"task_id": task["task_id"], "reason": reason,
                                        "attempt": attempt},
                         programme_id=task["programme_id"], cycle_id=task["cycle_id"])
        return {"task_id": task["task_id"], "status": TASK_RETRY, "reason": reason,
                "attempt": attempt}

    def _block(self, task: dict[str, Any], code: str, reason: str,
               detail: dict[str, Any] | None = None) -> dict[str, Any]:
        detail = dict(detail or {})
        detail["blocker"] = f"{code}: {reason}"[:500]
        if not self._finish_attempt(task, status=TASK_BLOCKED, detail=canonical_json(detail)):
            return self._lost_attempt(task)
        self.store.event("task.blocked", {"task_id": task["task_id"], "code": code,
                                          "reason": reason},
                         programme_id=task["programme_id"], cycle_id=task["cycle_id"])
        self.checkpoint(task["programme_id"], task["cycle_id"])
        return {"task_id": task["task_id"], "status": TASK_BLOCKED, "blocker": code,
                "reason": reason}

    def run_tasks(self, cycle_id: str, hooks: Any | None = None,
                  max_tasks: int = 20) -> list[dict[str, Any]]:
        cycle = self.store.row("cycles", "cycle_id", cycle_id)
        if not cycle:
            raise BridgeError("unknown cycle")
        try:
            with self._programme_lock(cycle["programme_id"]):
                return self._run_tasks_locked(cycle_id, hooks, max_tasks)
        except LockHeld:
            return [{"stopped": "LOCK_HELD"}]

    def _run_tasks_locked(self, cycle_id: str, hooks: Any | None = None,
                          max_tasks: int = 20) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for _ in range(max_tasks):
            eligible = self.eligible_tasks(cycle_id)
            if not eligible:
                break
            task = eligible[0]
            pid = task["programme_id"]
            reason = self._stop_reason(pid)
            if reason:
                results.append({"stopped": reason})
                break
            cfg = self.get_config(pid)
            if cfg.get("execution_mode") == "manual_approval" and self.store.get_setting(
                    pid, "approved_task:" + task["task_id"]) is not True:
                self.store.set_setting(pid, "owner_manual_approval", False)
                results.append({"task_id": task["task_id"], "stopped": "AWAITING_OWNER_APPROVAL"})
                break
            if cfg.get("execution_mode") == "pause_stage":
                self.pause(pid, "pause_stage execution mode")
                results.append({"task_id": task["task_id"], "stopped": "PAUSED"})
                break
            result = self._run_task_locked(task["task_id"], hooks)
            results.append(result)
            if result.get("stopped"):
                break
        return results

    # ------------------------------------------------------------ checkpoints
    def checkpoint(self, programme_id: str, cycle_id: str | None = None) -> dict[str, Any]:
        with self.store.tx():
            self.get_programme(programme_id)
            verified=self.verify_checkpoints(programme_id)
            if not verified['ok']:
                raise BridgeError('checkpoint chain failed verification')
            prev = self.latest_checkpoint(programme_id)
            seq = int(prev["seq"]) + 1 if prev else 1
            cyc = self.store.row("cycles", "cycle_id", cycle_id) if cycle_id else None
            if cycle_id and (not cyc or cyc["programme_id"]!=programme_id):
                raise BridgeError("checkpoint cycle scope mismatch")
            tasks = self.store.rows("tasks", "programme_id=? AND cycle_id=?",
                                    (programme_id, cycle_id), "created_at ASC,task_id ASC", 10001) if cycle_id else []
            if len(tasks)>10000:
                raise BridgeError("checkpoint task snapshot bound exceeded")
            msgs = self.store.rows("messages", "programme_id=?", (programme_id,),
                                   "created_at DESC", 20)
            created_at=self.store.now()
            state = {
                "checkpoint_schema":"bridge.checkpoint/v2",
                "programme_id": programme_id,
                "cycle_id": cycle_id,
                "cycle": {k: cyc[k] for k in ("cycle_id", "seq", "stage", "status",
                                              "report_message_id", "review_message_id")} if cyc else None,
                "tasks": [{"task_id": t["task_id"], "status": t["status"],
                           "attempt": t["attempt"], "evidence_sha256": t["evidence_sha256"],
                           "commit_sha": t["commit_sha"]} for t in tasks],
                "recent_messages": [{"message_id": m["message_id"], "direction": m["direction"],
                                     "kind": m["kind"], "status": m["status"],
                                     "body_sha256": m["body_sha256"]} for m in msgs],
                "expenditure": self.budget_status(programme_id),
                "config": self.get_config(programme_id),
                "protocol": self.get_programme(programme_id)["protocol_version"],
                "created_at": created_at,
            }
            state_json = canonical_json(state)
            digest = sha256_hex(state_json)
            ckpt_id = _uid("ckp-", programme_id, seq, digest, n=16)
            self.store.insert("checkpoints", {
                "checkpoint_id": ckpt_id, "programme_id": programme_id,
                "cycle_id": cycle_id, "seq": seq, "state_json": state_json,
                "sha256": digest, "prev_sha256": prev["sha256"] if prev else "",
                "created_at": created_at,
            })
            if cycle_id:
                self.store.update("cycles", "cycle_id", cycle_id, {"checkpoint_id": ckpt_id})
            self.store.event("checkpoint.created", {"checkpoint_id": ckpt_id, "seq": seq,
                                                    "sha256": digest},
                             programme_id=programme_id, cycle_id=cycle_id)
            return self.store.row("checkpoints", "checkpoint_id", ckpt_id)


    def latest_checkpoint(self, programme_id: str) -> dict[str, Any] | None:
        rows = self.store.rows("checkpoints", "programme_id=?", (programme_id,),
                               "seq DESC", 1)
        return rows[0] if rows else None

    def verify_checkpoints(self, programme_id: str) -> dict[str, Any]:
        with self.store.tx():
            rows=self.store.rows("checkpoints","programme_id=?",(programme_id,),"seq ASC",100001)
            prev_sha="";errors=[];legacy=0
            if len(rows)>100000:
                return {"ok":False,"count":len(rows),"errors":["checkpoint verification bound exceeded"],"head_sha256":""}
            for i,row in enumerate(rows,start=1):
                if row["seq"]!=i:errors.append(f"seq gap at {i}: {row['seq']}")
                try:
                    text=row["state_json"];digest=sha256_hex(text);state=json.loads(text)
                    if digest!=row["sha256"]:errors.append(f"state hash mismatch at seq {i}")
                    if not isinstance(state,dict) or state.get("programme_id")!=programme_id or state.get("cycle_id")!=row["cycle_id"]:
                        errors.append(f"state scope mismatch at seq {i}")
                    elif state.get("checkpoint_schema")=="bridge.checkpoint/v2":
                        if state.get("created_at")!=row["created_at"]:
                            errors.append(f"state timestamp mismatch at seq {i}")
                    elif "checkpoint_schema" in state:
                        errors.append(f"unknown checkpoint schema at seq {i}")
                    else:
                        legacy+=1  # historic row timestamp was not bound exactly
                    if row["checkpoint_id"]!=_uid("ckp-",programme_id,row["seq"],digest,n=16):
                        errors.append(f"checkpoint identity mismatch at seq {i}")
                except (ValueError,TypeError,UnicodeError,RecursionError):
                    errors.append(f"invalid checkpoint state at seq {i}")
                if row["prev_sha256"]!=prev_sha:errors.append(f"chain break at seq {i}")
                prev_sha=row["sha256"]
            return {"ok":not errors,"count":len(rows),"errors":errors,"head_sha256":prev_sha,
                    "legacy_timestamp_unbound":legacy}

    def recover(self, programme_id: str) -> dict[str, Any]:
        """Validate checkpoints and quarantine uncertain execution; never steal a live lease."""
        try:
            with self._programme_lock(programme_id):
                return self._recover_locked(programme_id)
        except LockHeld:
            return {"recovered": False, "reason": "LOCK_HELD"}

    def _recover_locked(self, programme_id: str) -> dict[str, Any]:
        with self.store.tx():
            report = self.verify_checkpoints(programme_id)
            if not report["ok"]:
                raise BridgeError("checkpoint chain failed verification: " +
                                  "; ".join(report["errors"][:3]))
            ckpt = self.latest_checkpoint(programme_id)
            if not ckpt:
                return {"recovered": False, "reason": "no checkpoint"}
            state = _loads(ckpt["state_json"], {})
            uncertain = []
            with self.store.tx() as c:
                # Recheck the current entry under the write lock. A running task may
                # have performed an external effect before its worker disappeared.
                for t in c.execute("SELECT * FROM tasks WHERE programme_id=? AND status=?",
                                   (programme_id, TASK_RUNNING)).fetchall():
                    detail = {**_loads(t["detail"], {}), "recovered": True,
                              "blocker": "EXECUTION_OUTCOME_UNCERTAIN",
                              "interrupted_attempt": t["attempt"]}
                    c.execute("UPDATE tasks SET status=?,detail=?,updated_at=? WHERE task_id=? AND status=?",
                              (TASK_RECONCILE, canonical_json(detail), self.store.now(),
                               t["task_id"], TASK_RUNNING))
                    uncertain.append(t["task_id"])
                # Do not regress an authoritative cycle to an older snapshot.
                # The snapshot is evidence, not a command to overwrite live state.
            self.store.set_setting(programme_id, "recovered_from", {
                "checkpoint_id": ckpt["checkpoint_id"], "sha256": ckpt["sha256"],
                "ts": self.store.now()})
            self.store.event("recovery.completed", {"checkpoint_id": ckpt["checkpoint_id"],
                                                    "reconciliation_required": uncertain},
                             programme_id=programme_id)
            if uncertain:
                self.checkpoint(programme_id, (self.current_cycle(programme_id) or {}).get("cycle_id"))
            return {"recovered": True, "checkpoint_id": ckpt["checkpoint_id"],
                    "checkpoint_seq": ckpt["seq"], "reset_tasks": [],
                    "reconciliation_required": uncertain,
                    "chain_verified": True, "state": state}


    # --------------------------------------------------------------- the loop
    def run_cycle(self, programme_id: str, hooks: Any | None = None,
                  max_steps: int = 30) -> dict[str, Any]:
        """Advance the programme as far as possible, then stop.

        Stops on: awaiting a reviewer reply, owner gate, pause, emergency stop,
        budget/provider block, or max_steps. Every stop is checkpointed.
        """
        log: list[dict[str, Any]] = []
        reason = self._stop_reason(programme_id)
        if reason:
            return {"programme_id": programme_id, "stopped": reason, "log": log}
        try:
            with self._programme_lock(programme_id):
                for _ in range(max_steps):
                    reason = self._stop_reason(programme_id)
                    if reason:
                        return {"programme_id": programme_id, "stopped": reason, "log": log}
                    if self.store.rows("outbound_dispatch", "programme_id=? AND state IN ('claimed','reserved','uncertain')",
                                       (programme_id,),limit=1):
                        return {"programme_id":programme_id,"stopped":"DELIVERY_RECONCILIATION_REQUIRED","log":log}
                    if self.store.rows("tasks", "programme_id=? AND status IN (?,?)",
                                       (programme_id, TASK_RUNNING, TASK_RECONCILE), limit=1):
                        return {"programme_id": programme_id, "stopped": "RECONCILIATION_REQUIRED", "log": log}
                    cfg = self.get_config(programme_id)
                    max_cycles = int(cfg.get("max_cycles") or 0)
                    cyc = self.current_cycle(programme_id)
                    if cyc is None:
                        done = self._completed_cycle_count(programme_id)
                        if max_cycles and done >= max_cycles:
                            return {"programme_id": programme_id, "stopped": "MAX_CYCLES",
                                    "log": log}
                        cyc = self.start_cycle(programme_id)
                        log.append({"cycle_started": cyc["cycle_id"], "seq": cyc["seq"]})
                    cycle_id = cyc["cycle_id"]
                    if cyc["status"] == CYCLE_ACTIVE and not self.store.rows(
                            "tasks", "cycle_id=?", (cycle_id,), limit=1) and not cyc["report_message_id"]:
                        msg = self.submit_report(programme_id, cycle_id)
                        log.append({"report_submitted": msg["message_id"],
                                    "status": msg["status"]})
                        if msg["status"].startswith("blocked:"):
                            return {"programme_id": programme_id,
                                    "stopped": msg["status"], "log": log}
                        continue
                    if cyc["status"] == CYCLE_AWAITING_REVIEW:
                        report=self.store.row("messages","message_id",cyc.get("report_message_id")) if cyc.get("report_message_id") else None
                        if report and report["status"]=="created":
                            report=self._deliver(programme_id,report,require_independent=True)
                        if report and report["status"].startswith("blocked:"):
                            return {"programme_id":programme_id,"stopped":report["status"],"log":log}
                        if report and report["status"]=="dispatching":
                            return {"programme_id":programme_id,"stopped":"DELIVERY_RECONCILIATION_REQUIRED","log":log}
                        replies = self.poll_replies(programme_id)
                        seen_ids = {r["message_id"] for r in replies}
                        # synchronous replies (API adapters) were persisted during
                        # delivery; pick up any inbound row not yet processed
                        for r in self.store.rows(
                                "messages",
                                "programme_id=? AND direction='inbound' AND status='received' "
                                "AND cycle_id=?", (programme_id, cycle_id), "created_at ASC", 50):
                            if r["message_id"] not in seen_ids:
                                replies.append(r)
                        processed = []
                        for r in replies:
                            if r.get("cycle_id") not in (cycle_id, None):
                                continue
                            processed.append(self.process_review(r["message_id"]))
                        log.append({"polls": len(replies), "processed": processed})
                        if not processed:
                            return {"programme_id": programme_id,
                                    "stopped": "AWAITING_REVIEW", "log": log}
                        cyc = self.store.row("cycles", "cycle_id", cycle_id)
                        if cyc["status"] == CYCLE_COMPLETE:
                            log.append({"cycle_complete": cycle_id})
                            continue
                    cyc = self.store.row("cycles", "cycle_id", cycle_id)
                    if cyc["status"] == CYCLE_AWAITING_OWNER:
                        return {"programme_id": programme_id,
                                "stopped": "AWAITING_OWNER", "log": log}
                    if cyc["status"] != CYCLE_AWAITING_REVIEW:
                        # tasks exist and remain eligible
                        results = self._run_tasks_locked(cycle_id, hooks)
                        log.append({"tasks": results})
                        if any(isinstance(r, dict) and r.get("stopped") for r in results):
                            return {"programme_id": programme_id,
                                    "stopped": next(r["stopped"] for r in results
                                                    if isinstance(r, dict) and r.get("stopped")),
                                    "log": log}
                        # after working, send the next engineering report
                        msg = self.submit_report(programme_id, cycle_id)
                        log.append({"report_submitted": msg["message_id"],
                                    "status": msg["status"]})
                        if msg["status"].startswith("blocked:"):
                            return {"programme_id": programme_id,
                                    "stopped": msg["status"], "log": log}
                        continue
                return {"programme_id": programme_id, "stopped": "MAX_STEPS", "log": log}
        except LockHeld as e:
            return {"programme_id": programme_id, "stopped": "LOCK_HELD",
                    "detail": str(e), "log": log}

    # ------------------------------------------------------------ inspection
    def status(self, programme_id: str) -> dict[str, Any]:
        p = self.get_programme(programme_id)
        cyc = self.current_cycle(programme_id) or self.last_cycle(programme_id)
        tasks = self.store.rows("tasks", "programme_id=?", (programme_id,),
                                "created_at ASC", 500)
        by_status: dict[str, int] = {}
        for t in tasks:
            by_status[t["status"]] = by_status.get(t["status"], 0) + 1
        total = len(tasks)
        done = by_status.get(TASK_DONE, 0) + by_status.get(TASK_VERIFIED, 0)
        return {
            "programme": {k: p[k] for k in ("programme_id", "name", "project_id",
                                            "repo_id", "protocol_id", "protocol_version")},
            "config": p["config"],
            "cycle": cyc,
            "tasks": {"total": total, "by_status": by_status,
                      "completion_pct": round(100.0 * done / total, 1) if total else 0.0},
            "expenditure": self.budget_status(programme_id),
            "checkpoints": self.verify_checkpoints(programme_id),
            "emergency_stop": self.store.get_setting(programme_id, "emergency_stop"),
            "paused": self.store.get_setting(programme_id, "paused"),
            "messages": self.store.rows("messages", "programme_id=?", (programme_id,),
                                        "created_at DESC", 30),
            "events": self.store.recent_events(programme_id, 30),
            "adapters": self.adapters.describe_all(),
            "browser_policy": dict(security.BROWSER_POLICY),
            "feature_level": FEATURE_LEVEL,
        }


def detail_note(receipt: AdapterReceipt) -> str:
    return f"{receipt.transport}:{receipt.provider}:{receipt.model}:{receipt.detail}"[:200]


def _strict_local_object(text: Any) -> dict[str, Any] | None:
    if not isinstance(text,str):
        return None
    def unique(pairs):
        obj={}
        for key,value in pairs:
            if key in obj:
                raise ValueError("duplicate field")
            obj[key]=value
        return obj
    def finite_token(raw):
        raise ValueError("nonfinite JSON")
    try:
        value=json.loads(text,object_pairs_hook=unique,parse_constant=finite_token)
        json.dumps(value,allow_nan=False)
        return value if isinstance(value,dict) else None
    except (TypeError,ValueError,RecursionError):
        return None


def _failure_detail(value: Any) -> str:
    """Keep malformed hook diagnostics on the normal task failure path."""
    if not isinstance(value, list) or not value:
        return "unspecified"
    return "; ".join(map(str, value))[:500]


def _validated_hook(value: Any) -> dict[str, Any]:
    """Require exact JSON-shaped, finite and bounded typed callback receipts."""
    if not isinstance(value,dict) or type(value.get("ok")) is not bool:
        return {"ok":False,"error":"invalid hook receipt"}
    try:
        encoded=json.dumps(value,allow_nan=False)
        if len(encoded)>65536:
            raise ValueError("hook result too large")
        pending=[value]
        while pending:
            obj=pending.pop()
            if isinstance(obj,dict):
                if not all(isinstance(key,str) for key in obj):
                    raise ValueError("nonstring key")
                pending.extend(obj.values())
            elif isinstance(obj,(list,tuple)):
                pending.extend(obj)
        return value
    except (TypeError,ValueError,RecursionError):
        return {"ok":False,"error":"invalid hook receipt"}


def _local_success(value: Any) -> bool:
    return isinstance(value,dict) and value.get("ok") is True


def _loads(text: Any, default: Any) -> Any:
    if text is None:
        return default
    if isinstance(text, (dict, list)):
        return text
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return default


def _safe_dump(value: Any, limit: int = 300) -> str:
    """JSON-serialize safely: cyclic or exotic structures become a marker."""
    try:
        return json.dumps(value, default=str, sort_keys=True)[:limit]
    except (ValueError, RecursionError, TypeError):
        return "<unserializable: cyclic or recursive structure>"


def _bounded(outcome: Any, limit: int = 2000) -> dict[str, Any]:
    """Keep a JSON-safe, size-bounded copy of a hook outcome."""
    if not isinstance(outcome, dict):
        return {"ok": False, "error": "hook returned non-object"}
    out: dict[str, Any] = {}
    for k, v in outcome.items():
        if isinstance(v, str):
            out[k] = security.redact(security.redact_secrets(v[:limit])[0])
        elif isinstance(v, (int, float, bool)) or v is None:
            out[k] = v
        elif isinstance(v, (list, tuple)):
            out[k] = security.redact_mapping(
                [security.redact(security.redact_secrets(str(x)[:300])[0]) for x in list(v)[:50]])
        elif isinstance(v, dict):
            # structured payloads: sensitive KEYS redacted (redact_mapping) and
            # string values scrubbed, before serialization into task detail
            mapped = security.redact_mapping(dict(list(v.items())[:50]))
            out[k] = {str(kk)[:60]: (security.redact(security.redact_secrets(vv[:300])[0])
                                     if isinstance(vv, str) else
                                     security.redact(_safe_dump(vv)))
                      for kk, vv in mapped.items()}
        else:
            out[k] = security.redact_secrets(str(v)[:limit])[0]
    return out
