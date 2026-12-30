"""Typed communicative acts with semantics, authority boundaries and transitions.

Implements section 12 of the Universal Intelligence Communication Expansion.

Key rules:
- Each act has a category, description, authority requirement and allowed
  follow-up acts.
- A message CLAIMING authority never grants authority. Permission checks use
  caller-supplied GRANTED permissions (from the trusted policy layer), not
  fields from the message.
- Validation is fail-closed: unknown acts, unknown or disallowed transitions,
  and missing grants are rejected.
"""
from __future__ import annotations

from typing import Any, Iterable

# name -> (category, description, required_permission or None, allowed_next)
# allowed_next is a conservative default transition relation between acts.
_SPEC: dict[str, tuple[str, str, str | None, tuple[str, ...]]] = {
    "INFORM": ("informative", "Convey information without requesting action.", None,
               ("ACKNOWLEDGE", "QUERY", "RESPOND", "CORRECT")),
    "REQUEST": ("directive", "Ask recipient to perform an action.", None,
                ("ACCEPT", "REJECT", "RESPOND", "DENY", "PROPOSE", "ACKNOWLEDGE")),
    "QUERY": ("interrogative", "Ask for information or clarification.", None,
              ("RESPOND", "INFORM", "REJECT", "ACKNOWLEDGE")),
    "RESPOND": ("informative", "Reply to a request or query.", None,
                ("ACKNOWLEDGE", "INFORM", "QUERY", "CORRECT", "TERMINATE")),
    "PROPOSE": ("negotiation", "Offer a plan, value or agreement.", None,
                ("ACCEPT", "REJECT", "AGREE", "DISAGREE", "NEGOTIATE", "CHALLENGE")),
    "ACCEPT": ("agreement", "Accept an offer or proposal.", None,
               ("ACKNOWLEDGE", "CONFIRM", "COMMIT", "TERMINATE")),
    "REJECT": ("agreement", "Reject an offer or proposal.", None,
               ("ACKNOWLEDGE", "NEGOTIATE", "TERMINATE")),
    "AGREE": ("agreement", "Indicate agreement.", None,
              ("CONFIRM", "COMMIT", "ACKNOWLEDGE", "TERMINATE")),
    "DISAGREE": ("agreement", "Indicate disagreement.", None,
                 ("NEGOTIATE", "CHALLENGE", "RESPOND", "ACKNOWLEDGE")),
    "CONFIRM": ("agreement", "Confirm a fact or arrangement.", None,
                ("ACKNOWLEDGE", "COMMIT", "TERMINATE")),
    "DISCONFIRM": ("agreement", "Withdraw or contradict a confirmation.", None,
                   ("ACKNOWLEDGE", "CORRECT", "RETRACT", "TERMINATE")),
    "SUBSCRIBE": ("pubsub", "Register interest in future messages.", None,
                  ("ACKNOWLEDGE", "NOTIFY", "UNSUBSCRIBE")),
    "UNSUBSCRIBE": ("pubsub", "Remove a previous subscription.", None, ("ACKNOWLEDGE",)),
    "NOTIFY": ("event", "Deliver an asynchronous notification.", None,
               ("ACKNOWLEDGE", "SUBSCRIBE", "UNSUBSCRIBE")),
    "BROADCAST": ("distribution", "Send one message to many recipients.", "broadcast",
                  ("ACKNOWLEDGE", "INFORM", "RESPOND")),
    "DELEGATE": ("delegation", "Transfer a task or responsibility.", "delegate",
                 ("ACCEPT", "REJECT", "ACKNOWLEDGE")),
    "INVITE": ("social", "Invite participation.", None,
               ("ACCEPT", "REJECT", "ACKNOWLEDGE")),
    "NEGOTIATE": ("negotiation", "Propose or explore terms.", None,
                  ("PROPOSE", "ACCEPT", "REJECT", "AGREE", "DISAGREE")),
    "COMMIT": ("commitment", "Bind oneself to an agreed action.", "commit",
               ("ACKNOWLEDGE", "CHECKPOINT", "TERMINATE")),
    "CANCEL": ("control", "Cancel a pending request or plan.", "cancel",
               ("ACKNOWLEDGE", "RECOVER", "TERMINATE")),
    "RETRACT": ("control", "Retract a previous statement or proposal.", None,
                ("ACKNOWLEDGE", "CORRECT")),
    "CORRECT": ("informative", "Amend previously sent information.", None,
                ("ACKNOWLEDGE", "CONFIRM", "RESPOND")),
    "CHALLENGE": ("verification", "Question a claim or request evidence.", None,
                  ("RESPOND", "VERIFY", "RETRACT", "ACKNOWLEDGE")),
    "VERIFY": ("verification", "Request or perform verification.", None,
               ("RESPOND", "APPROVE", "DENY", "ACKNOWLEDGE")),
    "APPROVE": ("governance", "Grant approval within an existing policy boundary.", "approve",
                ("ACKNOWLEDGE", "COMMIT", "TERMINATE")),
    "DENY": ("governance", "Refuse approval or access.", "deny",
             ("ACKNOWLEDGE", "ESCALATE", "TERMINATE")),
    "ESCALATE": ("governance", "Raise an issue to a higher authority.", None,
                 ("ACKNOWLEDGE", "RESPOND", "APPROVE", "DENY")),
    "WARN": ("alert", "Warn of a hazard or risk.", None,
             ("ACKNOWLEDGE", "RESPOND", "CANCEL")),
    "REPORT": ("informative", "Submit a structured report.", None,
               ("ACKNOWLEDGE", "CHALLENGE")),
    "ACKNOWLEDGE": ("acknowledgement", "Confirm receipt.", None,
                    ("INFORM", "RESPOND", "TERMINATE", "ACKNOWLEDGE")),
    "HANDOFF": ("delegation", "Transfer a conversation or task context.", "handoff",
                ("ACKNOWLEDGE", "ACCEPT", "RESPOND")),
    "DISCOVER": ("discovery", "Probe peer capabilities.", None,
                 ("ADVERTISE", "RESPOND", "ACKNOWLEDGE")),
    "ADVERTISE": ("discovery", "Announce capabilities or services.", None,
                  ("DISCOVER", "RESPOND", "NEGOTIATE")),
    "SYNCHRONISE": ("coordination", "Align state or progress.", None,
                    ("ACKNOWLEDGE", "RESPOND", "CHECKPOINT")),
    "LEARN": ("learning", "Request or provide learning signal.", None,
              ("ACKNOWLEDGE", "RESPOND", "TEACH")),
    "TEACH": ("learning", "Provide instruction or training data reference.", None,
              ("ACKNOWLEDGE", "LEARN", "QUERY")),
    "PREDICT": ("analytical", "Offer a prediction with uncertainty.", None,
                ("ACKNOWLEDGE", "CHALLENGE", "VERIFY")),
    "OBSERVE": ("sensing", "Report an observation or measurement.", None,
                ("ACKNOWLEDGE", "CHALLENGE", "QUERY")),
    "ACT": ("directive", "Trigger an authorised action.", "act",
            ("ACKNOWLEDGE", "RESPOND", "REPORT", "CHECKPOINT")),
    "CHECKPOINT": ("control", "Persist a resumable progress checkpoint.", None,
                   ("ACKNOWLEDGE", "RECOVER", "TERMINATE")),
    "RECOVER": ("control", "Resume work after interruption.", None,
                ("ACKNOWLEDGE", "RESPOND", "RECOVER")),
    "TERMINATE": ("control", "End a conversation or task.", None,
                  ("ACKNOWLEDGE", "RECOVER")),
}

ACTS = frozenset(_SPEC)
AUTHORITY_ACTS = frozenset(a for a, v in _SPEC.items() if v[2])
TRANSITIONS: dict[str, frozenset[str]] = {
    a: frozenset(v[3]) for a, v in _SPEC.items()
}


class ActError(ValueError):
    pass


def describe(act: str) -> dict[str, Any]:
    if act not in _SPEC:
        raise ActError("unknown act: " + str(act)[:40])
    cat, desc, perm, nxt = _SPEC[act]
    return {"act": act, "category": cat, "description": desc,
            "requires_permission": perm, "allowed_next": list(nxt)}


def all_acts() -> list[dict[str, Any]]:
    return [describe(a) for a in sorted(_SPEC)]


def validate_transition(previous_act: str | None, next_act: str) -> bool:
    """Raise ActError on invalid transition; None means a fresh conversation."""
    if previous_act is None:
        if next_act in _SPEC:
            return True
        raise ActError("unknown act: " + str(next_act)[:40])
    if previous_act not in _SPEC:
        raise ActError("unknown previous act: " + str(previous_act)[:40])
    if next_act not in _SPEC:
        raise ActError("unknown act: " + str(next_act)[:40])
    if next_act not in TRANSITIONS[previous_act]:
        raise ActError(f"transition not allowed: {previous_act}->{next_act}")
    return True


def authorize(act: str, granted_permissions: Iterable[str],
              claimed_authority: Any = None) -> dict[str, Any]:
    """Check an act against GRANTED permissions only.

    claimed_authority is accepted for audit logging but NEVER trusted and
    never alters the decision.
    """
    if act not in _SPEC:
        raise ActError("unknown act: " + str(act)[:40])
    required = _SPEC[act][2]
    granted = {str(p) for p in (granted_permissions or ())}
    if required is None:
        return {"allowed": True, "required": None, "granted": sorted(granted),
                "claim_ignored": claimed_authority is not None}
    allowed = required in granted
    return {"allowed": allowed, "required": required, "granted": sorted(granted),
            "claim_ignored": claimed_authority is not None}


def _spec_wellformed() -> bool:
    return all(
        isinstance(v[0], str) and isinstance(v[1], str)
        and (v[2] is None or isinstance(v[2], str))
        and all(n in _SPEC for n in v[3])
        for v in _SPEC.values()
    )
