"""Aether Policy Bridge — Integrates aether-boot-logic policy engine with Agent Bridge.

This module provides the integration layer between the aether-boot-logic
policy engine (RBAC/ABAC) and the Agent Bridge's existing approval system.
"""
from __future__ import annotations

import json
import uuid
import time
from typing import Any, Optional, Dict, List, Set
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

# Import the aether-boot-logic policy types
# These would ideally come from a compiled Rust library via FFI
# For now we redefine the necessary types on the Python side

@dataclass
class PermissionId:
    """Unique permission identifier. Namespaced by service."""
    service: str
    action: str
    
    def __str__(self) -> str:
        return f"{self.service}:{self.action}"
    
    @classmethod
    def new(cls, service: str, action: str) -> "PermissionId":
        return cls(service=service, action=action)
    
    def __str__(self) -> str:
        return f"{self.service}:{self.action}"
    
    def __eq__(self, other):
        if not isinstance(other, PermissionId):
            return False
        return self.service == other.service and self.action == other.action
    
    def __hash__(self):
        return hash((self.service, self.action))


@dataclass
class RoleId:
    """Role identifier. Composed of permission sets."""
    value: str
    
    def __str__(self) -> str:
        return self.value


@dataclass
class Subject:
    """Subject (user, service, device) that can be granted permissions."""
    kind: str  # "identity", "service", "device", "anonymous"
    value: str
    
    @classmethod
    def identity(cls, identity_id: str) -> "Subject":
        return cls(kind="identity", value=identity_id)
    
    @classmethod
    def service(cls, service: str) -> "Subject":
        return cls(kind="service", value=service)
    
    @classmethod
    def device(cls, device: str) -> "Subject":
        return cls(kind="device", value=device)
    
    @classmethod
    def anonymous(cls) -> "Subject":
        return cls(kind="anonymous", value="")


@dataclass
class ResourceId:
    """Resource that can be accessed. Namespaced by service."""
    value: str


@dataclass
class Grant:
    """Permission grant: subject -> permission on resource."""
    subject: "Subject"
    permission: "PermissionId"
    resource: "ResourceId"
    conditions: list
    granted_by: str
    granted_at: int
    expires_at: Optional[int] = None


@dataclass
class RoleId:
    value: str


@dataclass
class Role:
    id: str
    name: str
    description: str
    permissions: set
    implied_roles: set


from dataclasses import dataclass, field
from typing import Any, Optional, Dict, List, Set, Optional
from datetime import datetime
import uuid
import time

# Decision enum
class Decision:
    ALLOW = "allow"
    DENY = "deny"
    NOT_APPLICABLE = "not_applicable"


@dataclass
class EvalContext:
    subject: "Subject"
    resource: str  # ResourceId
    action: "PermissionId"
    attributes: Dict[str, str] = field(default_factory=dict)
    timestamp: int = 0
    network_origin: Optional[str] = None
    device_trust: Optional[int] = None


@dataclass
class Grant:
    subject: "Subject"
    permission: "PermissionId"
    resource: str  # ResourceId
    conditions: list
    granted_by: str
    granted_at: int
    expires_at: Optional[int] = None


@dataclass
class Role:
    id: str
    name: str
    description: str
    permissions: Set[PermissionId]
    implied_roles: Set[str]


class Decision:
    ALLOW = "allow"
    DENY = "deny"
    NOT_APPLICABLE = "not_applicable"


@dataclass
class EvalContext:
    subject: "Subject"
    resource: str  # ResourceId
    action: "PermissionId"
    attributes: Dict[str, str] = field(default_factory=dict)
    timestamp: int = 0
    network_origin: Optional[str] = None
    device_trust: Optional[int] = None


# Import the aether-boot-logic policy engine
# In a real implementation, this would be an FFI call to the Rust library
# For now, we implement a compatible Python version

class PermissionId:
    def __init__(self, service: str, action: str):
        self.service = service
        self.action = action
    
    def __str__(self):
        return f"{self.service}:{self.action}"
    
    @classmethod
    def new(cls, service: str, action: str):
        return PermissionId(service, action)
    
    def __str__(self):
        return f"{self.service}:{self.action}"
    
    def __eq__(self, other):
        if not isinstance(other, PermissionId):
            return False
        return self.service == other.service and self.action == other.action
    
    def __hash__(self):
        return hash((self.service, self.action))


class RoleId:
    def __init__(self, value: str):
        self.value = value
    
    def __str__(self):
        return self.value


class Subject:
    def __init__(self, kind: str, value: str):
        self.kind = kind
        self.value = value

    def __str__(self):
        return f"{self.kind}:{self.value}"

    def __eq__(self, other):
        if not isinstance(other, Subject):
            return False
        return self.kind == other.kind and self.value == other.value

    def __hash__(self):
        return hash((self.kind, self.value))

    @classmethod
    def identity(cls, identity_id: str):
        return cls(kind="identity", value=identity_id)

    @classmethod
    def service(cls, service: str):
        return cls(kind="service", value=service)

    @classmethod
    def device(cls, device: str):
        return cls(kind="device", value=device)

    @classmethod
    def anonymous(cls):
        return cls(kind="anonymous", value="")


@dataclass
class ResourceId:
    value: str


class Decision:
    ALLOW = "allow"
    DENY = "deny"
    NOT_APPLICABLE = "not_applicable"


@dataclass
class EvalContext:
    subject: "Subject"
    resource: str
    action: "PermissionId"
    attributes: dict = field(default_factory=dict)
    timestamp: int = 0
    network_origin: Optional[str] = None
    device_trust: Optional[int] = None


@dataclass
class Grant:
    subject: "Subject"
    permission: "PermissionId"
    resource: str
    conditions: list
    granted_by: str
    granted_at: int
    expires_at: Optional[int] = None


@dataclass
class Role:
    id: str
    name: str
    description: str
    permissions: set
    implied_roles: set


class Decision:
    ALLOW = "allow"
    DENY = "deny"
    NOT_APPLICABLE = "not_applicable"


class EvalContext:
    def __init__(self, subject: "Subject", resource: str, action: "PermissionId",
                 attributes: dict = None, timestamp: int = 0,
                 network_origin: str = None, device_trust: int = None):
        self.subject = subject
        self.resource = resource
        self.action = action
        self.attributes = {} if attributes is None else attributes
        self.timestamp = timestamp or int(time.time())
        self.network_origin = None
        self.device_trust = None


# Simple PolicyEngine implementation
class PolicyEngine:
    def __init__(self):
        self.grants = {}
        self.roles = {}
        self.subject_roles = {}
        self.default_decision = "deny"
    
    def add_grant(self, grant):
        subject_key = str(grant.subject)
        if subject_key not in self.grants:
            self.grants[subject_key] = []
        self.grants[subject_key].append(grant)
    
    def _normalize_path(self, path: str) -> str:
        """Normalize path to forward slashes for consistent matching."""
        return path.replace("\\", "/")

    def _canonical_resource(self, path) -> str:
        """Forward slashes + lexical `.`/`..` resolution (no FS access).

        The `scheme:drive:` leading segment (e.g. `workspace:C:`) is never
        popped, so `..` cannot escape above the grant root.
        """
        return canonical_resource(path)

    def evaluate(self, ctx) -> str:
        # Check explicit grants
        subject_key = str(ctx.subject)
        command = (ctx.action.service == "shell" and ctx.action.action == "execute")
        if command and any(seg in (".", "..") for seg in
                           str(ctx.resource).replace("\\", "/").split("/")):
            return "deny"
        if subject_key in self.grants:
            for grant in self.grants.get(subject_key, []):
                if grant.permission != ctx.action:
                    continue
                # Support prefix matching for resources ending with /**
                # grant.resource may be ResourceId or string
                grant_resource = grant.resource.value if hasattr(grant.resource, 'value') else grant.resource
                # Commands are opaque identities, not filesystem paths.
                # Collapsing their argv text can authorize a different command.
                grant_res = str(grant_resource) if command else self._canonical_resource(str(grant_resource))
                ctx_res = str(ctx.resource) if command else self._canonical_resource(ctx.resource)
                if grant_res.endswith("/**"):
                    prefix = grant_res[:-3]  # remove /**
                    # Boundary-aware: exact root or strictly beneath it.
                    # `workspace:C:/repo` must NOT match
                    # `workspace:C:/repo-other/f` or `../` escapes
                    # (escapes already collapsed by canonicalization).
                    if ctx_res == prefix or ctx_res.startswith(prefix + "/"):
                        return "allow"
                elif grant_res == ctx_res:
                    return "allow"

        return "deny"


# Global policy engine instance (P10-PA: single default-deny engine shared
# by every bridge-facing evaluation so grants persist across calls).
_policy_engine = None

def get_policy_engine():
    global _policy_engine
    if _policy_engine is None:
        _policy_engine = PolicyEngine()
    return _policy_engine


def reset_policy_engine():
    """Test/reset hook: drop all grants and restore default-deny."""
    global _policy_engine
    _policy_engine = PolicyEngine()
    return _policy_engine


# Shared action → capability mapping used by BOTH the bridge gate and the
# executor gate so they can never disagree (shell/test run commands;
# read-family actions are content reads; owner tools are explicit).
ACTION_CAPABILITY: dict[str, tuple[str, str]] = {
    "test": ("shell", "execute"),
    "shell": ("shell", "execute"),
    "read": ("filesystem", "read"),
    "list": ("filesystem", "list"),
    "search": ("filesystem", "read"),
    "exists": ("filesystem", "read"),
    "stat": ("filesystem", "read"),
    "diff": ("filesystem", "read"),
    "capabilities": ("filesystem", "read"),
    "status": ("filesystem", "read"),
    "browser": ("owner", "browser"),
    "net": ("owner", "net"),
    "proc": ("owner", "proc"),
    "git": ("owner", "git"),
}


def action_to_capability(action: str) -> "PermissionId":
    """Single canonical mapping from bridge action name to capability."""
    service, act = ACTION_CAPABILITY.get(action, ("filesystem", action))
    return PermissionId(service, act)


def workspace_subject(workspace_path: str, session_id: str = "") -> str:
    """Policy subject for a workspace, optionally bound to one session.

    Session binding isolates concurrent sessions sharing a workspace:
    grants issued for session A never authorize session B. Callers without
    an explicit session (direct Executor use, probes) get the legacy
    workspace-only subject and keep prior behavior.
    """
    from pathlib import Path
    import hashlib
    ws_str = str(Path(workspace_path).resolve())
    ws_hash = hashlib.sha256(ws_str.encode()).hexdigest()[:16]
    base = f"service:agent-bridge:workspace:{ws_hash}"
    return f"{base}:session:{session_id}" if session_id else base


# Characters that make a policy resource a pattern instead of one concrete
# target. The engine treats a trailing "/**" grant as a prefix grant, so a
# model-chosen path containing these characters must never be turned into a
# grant: approval of one effect can only ever authorize one effect.
GLOB_RESOURCE_CHARS = ("*", "?", "[", "]", "{", "}")


def canonical_resource(path: str) -> str:
    """Lexically canonical policy resource (forward slashes, no `.`/`..`).

    The ``scheme:drive:`` leading segment is never popped, so ``..`` cannot
    climb above the grant root.
    """
    parts: list[str] = []
    for seg in str(path).replace("\\", "/").split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            if parts and not parts[-1].endswith(":"):
                parts.pop()
            continue
        parts.append(seg)
    return "/".join(parts)


def command_policy_resource(workspace_path: str, command: str) -> str:
    """Exact command bytes under a canonical workspace namespace, never a path alias."""
    from pathlib import Path
    raw = str(command or "")
    if (not raw.strip() or raw.startswith(("workspace:", "/"))
            or (len(raw) > 1 and raw[1] == ":")
            or any(seg in (".", "..") for seg in raw.replace("\\", "/").split("/"))):
        return ""
    ws = canonical_resource(f"workspace:{Path(workspace_path).resolve()}")
    return f"{ws}/{raw}"


def exact_policy_resource(workspace_path: str, resource: str, *, action: str = "") -> str:
    """The single concrete in-workspace policy resource for one effect.

    Returns "" when the request cannot be expressed as exactly one target
    inside the workspace: a glob/pattern, a traversal that leaves the
    workspace, or an empty reference. Callers must treat "" as "refuse to
    authorize", never as "authorize something close to this".
    """
    from pathlib import Path
    if action in ("shell", "test"):
        if any(ch in str(resource or "") for ch in GLOB_RESOURCE_CHARS):
            return ""  # one approval must never create a pattern grant
        return command_policy_resource(workspace_path, resource)
    raw = str(resource or "").replace("\\", "/").strip()
    if not raw or any(ch in raw for ch in GLOB_RESOURCE_CHARS):
        return ""
    # An absolute or already-namespaced reference is ambiguous once re-rooted
    # into the workspace, so it is refused rather than guessed. (Re-rooting
    # `C:/ws/../x` under the workspace would name a different string than the
    # sandbox resolves, which is exactly the ambiguity a grant must not have.)
    if (raw.startswith("workspace:") or raw.startswith("/")
            or (len(raw) > 1 and raw[1] == ":")):
        return ""
    ws = canonical_resource(f"workspace:{Path(workspace_path).resolve()}")
    candidate = canonical_resource(f"{ws}/{raw.lstrip('/')}")
    # Must land strictly inside this workspace. A request that canonically
    # escapes it (../..) is not something a workspace grant can name.
    if not candidate.startswith(f"{ws}/"):
        return ""
    return candidate


def issue_approved_action_grant(session_id: str, workspace_path: str,
                                action: str, resource: str,
                                granted_by: str = "") -> dict:
    """Authorize exactly one approved effect, and nothing else.

    An approval decision is a real authorization, so it has to reach the
    policy layer. This issues a single-capability, exact-resource,
    session-scoped grant that matches only the resource the human approved.
    The caller is expected to revoke it once the action has been dispatched
    (``revoke_approved_action_grant``), making the approval single-use.

    Refuses globs, workspace escapes and empty references, so approving one
    effect can never turn into a standing or broader grant.
    """
    engine = get_policy_engine()
    cap = action_to_capability(action)
    res = exact_policy_resource(workspace_path, resource, action=action)
    if not res:
        return {"ok": False, "granted": False, "capability": str(cap),
                "resource": res,
                "reason": "refused: effect is not one concrete in-workspace "
                          "resource (glob, pattern or escape)"}
    subject = workspace_subject(workspace_path, session_id)
    _, _, sub_value = subject.partition(":")
    engine.add_grant(Grant(subject=Subject(kind="service", value=sub_value),
                           permission=cap, resource=res, conditions=[],
                           granted_by=granted_by or "approved-action",
                           granted_at=0, expires_at=None))
    return {"ok": True, "granted": True, "capability": str(cap),
            "resource": res, "reason": "single-action grant for the approved effect"}


def revoke_approved_action_grant(session_id: str, workspace_path: str,
                                 action: str, resource: str) -> bool:
    """Remove a single-action grant after dispatch (single-use approvals)."""
    engine = get_policy_engine()
    cap = action_to_capability(action)
    res = exact_policy_resource(workspace_path, resource, action=action)
    if not res:
        return False
    subject = workspace_subject(workspace_path, session_id)
    _, _, sub_value = subject.partition(":")
    subj = Subject(kind="service", value=sub_value)
    before = len(engine.grants.get(str(subj), []))
    engine.grants[str(subj)] = [
        g for g in engine.grants.get(str(subj), [])
        if not (g.permission == cap and str(g.resource) == res)]
    return len(engine.grants[str(subj)]) < before


PRINCIPAL_KINDS = ("genesis", "worker", "owner")


@dataclass
class PrincipalContext:
    """Who an action is performed for. Validated input + audit context.

    A principal is NEVER authority: it grants no capability, approves
    nothing, and cannot widen a grant. Unknown/malformed principals and
    impersonation attempts fail closed at validation.
    """
    kind: str
    id: str
    on_behalf_of: str = ""

    def summary(self) -> str:
        base = f"{self.kind}:{self.id}"
        return f"{base} on behalf of {self.on_behalf_of}" if self.on_behalf_of else base


def parse_principal(raw: Any) -> "PrincipalContext | None":
    """Parse untrusted principal input; None when absent. Never throws."""
    if raw is None:
        return None
    if isinstance(raw, PrincipalContext):
        return raw
    if not isinstance(raw, dict):
        return None
    kind = raw.get("kind", "")
    ident = raw.get("id", "")
    obo = raw.get("on_behalf_of", "")
    if not isinstance(kind, str) or not isinstance(ident, str):
        return None
    if not isinstance(obo, str):
        obo = ""
    return PrincipalContext(kind=kind.strip(), id=ident.strip(), on_behalf_of=obo.strip())


def validate_principal(principal: "PrincipalContext | None", genesis_id: str = "") -> list:
    """Validate a principal; returns error strings (empty = valid).

    Rules: known kind; non-empty id; a worker id must never equal the known
    Genesis id (impersonation); on_behalf_of must differ from the principal
    id (no collapsed owner/Genesis). Absent principal is valid (legacy path).
    """
    if principal is None:
        return []
    errors = []
    if principal.kind not in PRINCIPAL_KINDS:
        errors.append(f"unknown principal kind {principal.kind!r}")
    if not principal.id:
        errors.append("principal id is required")
    if genesis_id and principal.kind == "worker" and principal.id == genesis_id:
        errors.append("worker principal must not impersonate the Genesis identity")
    if principal.on_behalf_of and principal.on_behalf_of == principal.id:
        errors.append("on_behalf_of must differ from the principal id (owner and Genesis stay distinct)")
    return errors


def issue_session_workspace_grants(
    session_id: str,
    workspace_path: str,
    approval_mode: str,
    owner_mode: bool = False
) -> None:
    """
    Issue workspace-scoped workspace grants at session start (P10-PA compatibility).

    Grants are scoped to the workspace, allowing any session operating in that
    workspace to have the appropriate permissions. The subject is the workspace
    itself (service:agent-bridge:workspace:<workspace_hash>).

    Approval mode mapping:
    - AUTO_SAFE: read/list/safe-write within workspace
    - OWNER_AUTO_APPROVE: full workspace access (owner pre-auth)
    - OWNER_FULL_ACCESS: full workspace + privileged paths (owner pre-auth)
    - ASK_ALL_WRITES / REQUIRE_APPROVAL: no pre-grants (approval gate handles)
    - READ_ONLY: read/list only
    """
    from pathlib import Path
    import hashlib
    engine = get_policy_engine()
    ws = Path(workspace_path).resolve()
    ws_str = str(ws)
    # Create a stable workspace identifier
    ws_hash = hashlib.sha256(ws_str.encode()).hexdigest()[:16]

    # Workspace-scoped resources
    ws_prefix = f"workspace:{ws_str}"

    # NOTE: AUTO_SAFE mirrors the approval system's in-workspace file-op
    # allowance (edit/patch/mkdir/move/copy/delete/restore are executor-level
    # mutations the approval gate already risk-assesses). Policy enforces
    # workspace scoping; approval still makes the per-action risk decision.
    # Principals are validated separately and never widen these grants.
    grants_config = {
        "AUTO_SAFE": [
            ("filesystem", "read", f"{ws_prefix}/**"),
            ("filesystem", "list", f"{ws_prefix}/**"),
            ("filesystem", "write", f"{ws_prefix}/**"),
            ("filesystem", "edit", f"{ws_prefix}/**"),
            ("filesystem", "patch", f"{ws_prefix}/**"),
            ("filesystem", "mkdir", f"{ws_prefix}/**"),
            ("filesystem", "move", f"{ws_prefix}/**"),
            ("filesystem", "copy", f"{ws_prefix}/**"),
            ("filesystem", "delete", f"{ws_prefix}/**"),
            ("filesystem", "restore", f"{ws_prefix}/**"),
            ("shell", "execute", f"{ws_prefix}/**"),
        ],
        "OWNER_AUTO_APPROVE": [
            ("filesystem", "read", f"{ws_prefix}/**"),
            ("filesystem", "list", f"{ws_prefix}/**"),
            ("filesystem", "write", f"{ws_prefix}/**"),
            ("filesystem", "delete", f"{ws_prefix}/**"),
            ("filesystem", "restore", f"{ws_prefix}/**"),
            ("filesystem", "edit", f"{ws_prefix}/**"),
            ("filesystem", "patch", f"{ws_prefix}/**"),
            ("filesystem", "mkdir", f"{ws_prefix}/**"),
            ("filesystem", "move", f"{ws_prefix}/**"),
            ("filesystem", "copy", f"{ws_prefix}/**"),
            ("shell", "execute", f"{ws_prefix}/**"),
            ("shell", "install", f"{ws_prefix}/**"),
            ("git", "commit", f"{ws_prefix}/**"),
            ("git", "push", f"{ws_prefix}/**"),
            ("owner", "browser", f"{ws_prefix}/**"),
            ("owner", "net", f"{ws_prefix}/**"),
            ("owner", "proc", f"{ws_prefix}/**"),
            ("owner", "git", f"{ws_prefix}/**"),
        ],
        "OWNER_FULL_ACCESS": [
            ("filesystem", "read", f"{ws_prefix}/**"),
            ("filesystem", "list", f"{ws_prefix}/**"),
            ("filesystem", "write", f"{ws_prefix}/**"),
            ("filesystem", "delete", f"{ws_prefix}/**"),
            ("filesystem", "restore", f"{ws_prefix}/**"),
            ("filesystem", "edit", f"{ws_prefix}/**"),
            ("filesystem", "patch", f"{ws_prefix}/**"),
            ("filesystem", "mkdir", f"{ws_prefix}/**"),
            ("filesystem", "move", f"{ws_prefix}/**"),
            ("filesystem", "copy", f"{ws_prefix}/**"),
            ("shell", "execute", f"{ws_prefix}/**"),
            ("shell", "install", f"{ws_prefix}/**"),
            ("git", "commit", f"{ws_prefix}/**"),
            ("git", "push", f"{ws_prefix}/**"),
            ("owner", "browser", f"{ws_prefix}/**"),
            ("owner", "net", f"{ws_prefix}/**"),
            ("owner", "proc", f"{ws_prefix}/**"),
            ("owner", "git", f"{ws_prefix}/**"),
            ("filesystem", "read", "workspace:C:/Windows/**"),
            ("filesystem", "write", "workspace:C:/Windows/**"),
        ],
        "READ_ONLY": [
            ("filesystem", "read", f"{ws_prefix}/**"),
            ("filesystem", "list", f"{ws_prefix}/**"),
        ],
        # Approval-driven modes: baseline reads only; the approval verdict
        # authorizes mutations (bridge gate skips policy for these modes).
        "ASK_ALL_WRITES": [
            ("filesystem", "read", f"{ws_prefix}/**"),
            ("filesystem", "list", f"{ws_prefix}/**"),
        ],
        "ASK_RISKY": [
            ("filesystem", "read", f"{ws_prefix}/**"),
            ("filesystem", "list", f"{ws_prefix}/**"),
        ],
        "REQUIRE_APPROVAL": [
            ("filesystem", "read", f"{ws_prefix}/**"),
            ("filesystem", "list", f"{ws_prefix}/**"),
        ],
    }

    # Select grants based on approval mode; owner_mode overrides
    if owner_mode:
        grants = grants_config["OWNER_FULL_ACCESS"]
    else:
        grants = grants_config.get(approval_mode, [])

    # Subject is session-bound: concurrent sessions sharing one workspace
    # never share grants. workspace_subject() falls back to workspace-only
    # when session_id is empty (direct/unmanaged use keeps prior behavior).
    full = workspace_subject(str(ws), session_id)
    _, _, sub_value = full.partition(":")
    subject = Subject(kind="service", value=sub_value)

    for service, action, resource in grants:
        # Normalize resource to forward slashes for consistent matching
        norm_resource = resource.replace("\\", "/")
        engine.add_grant(Grant(
            subject=subject,
            permission=PermissionId(service, action),
            resource=ResourceId(norm_resource),
            conditions=[],
            granted_by="bridge-workspace-authn",
            granted_at=0,
            expires_at=None,
        ))


def _parse_subject(subject: str) -> "Subject":
    if isinstance(subject, Subject):
        return subject
    if isinstance(subject, str) and ":" in subject:
        kind, _, value = subject.partition(":")
        if kind in ("identity", "service", "device", "anonymous"):
            return Subject(kind=kind, value=value)
    return Subject(kind="service", value=str(subject))


def evaluate_capability_request(
    subject: str,
    capability: str,
    resource: str,
    context: dict = None,
    principal: Any = None,
    genesis_id: str = "",
) -> dict:
    """
    Evaluate a capability request through the shared policy engine
    (P10-PA gate: default-deny; explicit grants allow).

    The optional principal is validated input + audit context ONLY: it can
    never grant, approve, or widen. Invalid principals fail closed.

    Returns: {"allowed": bool, "decision": str, "reason": str, "policy_id": str}
    """
    engine = get_policy_engine()

    parsed_principal = parse_principal(principal)
    if principal is not None and parsed_principal is None:
        return {
            "allowed": False,
            "decision": "deny",
            "reason": "denied: malformed principal context",
            "policy_id": str(uuid.uuid4()),
            "timestamp": int(time.time()),
        }
    principal_errors = validate_principal(parsed_principal, genesis_id)
    if principal_errors:
        return {
            "allowed": False,
            "decision": "deny",
            "reason": "denied: invalid principal (" + "; ".join(principal_errors) + ")",
            "policy_id": str(uuid.uuid4()),
            "timestamp": int(time.time()),
        }

    # Parse capability
    if ":" in capability:
        service, action = capability.split(":", 1)
    else:
        service, action = "unknown", capability

    attributes = (context or {}).get("attributes", {}) if isinstance(context, dict) else {}
    if isinstance(attributes, dict) and parsed_principal is not None:
        attributes = dict(attributes)
        attributes["principal_kind"] = parsed_principal.kind
        attributes["principal_id"] = parsed_principal.id
        if parsed_principal.on_behalf_of:
            attributes["principal_on_behalf_of"] = parsed_principal.on_behalf_of
    ctx = EvalContext(
        subject=_parse_subject(subject),
        resource=str(resource),
        action=PermissionId(service, action),
        attributes=attributes,
        timestamp=(context or {}).get("timestamp", 0) if isinstance(context, dict) else 0,
        network_origin=(context or {}).get("network_origin") if isinstance(context, dict) else None,
        device_trust=(context or {}).get("device_trust") if isinstance(context, dict) else None,
    )
    decision = engine.evaluate(ctx)
    allowed = (decision == "allow")
    principal_note = f" principal {parsed_principal.summary()}" if parsed_principal else ""
    return {
        "allowed": allowed,
        "decision": decision,
        "reason": ("grant matched" if allowed else f"denied by default-deny: no grant for {ctx.subject} {service}:{action} on {resource}") + principal_note,
        "policy_id": str(uuid.uuid4()),
        "timestamp": int(time.time()),
    }


def check_capability(subject: str, capability: str, resource: str, context: dict = None) -> dict:
    """Check if a subject has a capability on a resource."""
    return evaluate_capability_request(subject, capability, resource, context)


# Integration with Agent Bridge protocol
def create_policy_evaluation_result(
    action: dict,
    context: dict,
    decision: str,
    reason: str
) -> dict:
    """Create a standardized policy evaluation result for Agent Bridge."""
    return {
        "policy_decision": {
            "allowed": decision == "allow",
            "decision": decision,
            "reason": reason,
            "policy_id": str(uuid.uuid4()),
            "timestamp": int(time.time()),
        },
        "action": action,
        "context": context,
    }


__all__ = [
    "PermissionId",
    "RoleId",
    "Subject",
    "ResourceId",
    "Condition",
    "Grant",
    "Role",
    "Decision",
    "EvalContext",
    "PolicyEngine",
    "get_policy_engine",
    "reset_policy_engine",
    "evaluate_capability_request",
    "check_capability",
    "create_policy_evaluation_result",
    "ACTION_CAPABILITY",
    "action_to_capability",
    "workspace_subject",
    "canonical_resource",
    "exact_policy_resource",
    "issue_approved_action_grant",
    "revoke_approved_action_grant",
    "GLOB_RESOURCE_CHARS",
    "PRINCIPAL_KINDS",
    "PrincipalContext",
    "parse_principal",
    "validate_principal",
]