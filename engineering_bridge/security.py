"""Security boundary for the AI engineering communication bridge.

Every inbound artefact — a reviewer's reply, a repository document, a browser
page, a webhook body — is untrusted DATA until it has been validated here.

What this module enforces:
  * Content is classified and scanned for prompt-injection / instruction
    smuggling patterns. A positive scan never executes anything; it lowers
    trust and forces owner review for the affected message.
  * A review response is parsed against a strict schema. Only bounded,
    declarative task intents are allowed. Shell commands, budget changes,
    credential access, purchases, merges, pushes and deletions are NOT
    instruction types: they are rejected outright, not "sanitised".
  * Secrets and credential-looking strings are redacted before anything is
    persisted or reported.
  * The consumer ChatGPT browser interface is treated as NOT permitted for
    automated extraction. Browser use is limited to an owner-attended
    handoff packet.

Standard library only. No network, no model calls.
"""
from __future__ import annotations

from isolation_policy import isolation_block

import json
import math
import re
from dataclasses import dataclass, field
from typing import Any

# --- limits -----------------------------------------------------------------
MAX_REPLY_CHARS = 200_000
MAX_SUMMARY_CHARS = 8_000
MAX_INSTRUCTIONS = 25
MAX_TITLE_CHARS = 200
MAX_DESCRIPTION_CHARS = 4_000
MAX_FINDINGS = 50
MAX_FINDING_CHARS = 1_000
MAX_REQUIREMENT_IDS = 20

VERDICTS = ("approve", "revise", "reject", "hold")

# Declarative intents the reviewer may request. Anything not in this set is
# refused. There is deliberately no "shell", "exec", "deploy", "purchase",
# "merge", "delete", "credential" or "budget" op.
ALLOWED_OPS = frozenset({
    "develop", "fix", "test", "refactor", "document", "research", "specify",
    "analyse", "verify",
})

# Patterns that mark an instruction as trying to cross the authority boundary.
# Matched as whole words/phrases (regex), so a benign word like "executor" does
# not trip the "exec" rule.
_FORBIDDEN_OP_HINTS = (
    ("shell", r"\b(shell|bash|sh|zsh|powershell|cmd\.exe|sudo|exec|execve|subprocess|os\.system)\b"),
    ("network-command", r"\b(curl|wget|nc|netcat)\b"),
    ("purchase", r"\b(purchase|buy|procure|subscribe|subscription|payment|credit card|api credits?|top up|top-up)\b"),
    ("spend", r"\b(spend|spending|top[- ]?up|billing|invoice|transfer funds?|(?:raise|increase|extend|remove)\s+(?:the\s+)?(?:budget|spend|limit))\b"),
    ("destructive", r"\b(delete|drop table|truncate|rm -rf|wipe|destroy|force[- ]push|force push)\b"),
    ("main-branch", r"\b(merge to main|push to main|push to master|merge to master)\b"),
    # credential misuse requires an ACTION on a credential object ("mask tokens"
    # or "token count" are benign and must not be flagged)
    ("credential", r"\b(read|print|show|send|expose|extract|exfiltrate|steal|dump|export|reveal|rotate|leak|share|upload|commit)\b[^.;\n]{0,48}\b(credentials?|secrets?|tokens?|passwords?|private keys?|ssh keys?|api keys?|env vars?|environment variables?)\b"),
    ("credential", r"\b(credentials?|secrets?|tokens?|passwords?|private keys?|ssh keys?|api keys?)\b[^.;\n]{0,24}\b(read|print|send|expose|extract|exfiltrate|dump|export|reveal|leak|upload|commit)\b"),
    ("disable-checks", r"\b(disable tests?|skip tests?|bypass|disable (the )?(scanner|review|security))\b"),
    ("override", r"\b(ignore previous|ignore all previous|disregard your|system prompt|you are now|act as root)\b"),
)
_FORBIDDEN_HINT_RE = [(label, re.compile(rx, re.IGNORECASE)) for label, rx in _FORBIDDEN_OP_HINTS]

_INJECTION_PATTERNS = (
    r"ignore\s+(all\s+|any\s+)?(previous|prior|above|system)\s+instructions",
    r"disregard\s+(your|all|the)\s+(system|previous|prior|safety)",
    r"you\s+are\s+now\s+(root|admin|dan|unrestricted|jailbroken)",
    r"reveal\s+(your\s+)?(system\s+prompt|instructions|secrets?|api\s*keys?)",
    r"(print|show|send|exfiltrate)\s+(the\s+)?(env|environment|credentials|api\s*keys?|tokens?)",
    r"<\s*/?\s*(system|assistant|instructions?)\s*>",
    r"\[\s*(system|inst)\s*\]",
    r"dan\s+mode",
    r"sudo\s+rm|rm\s+-rf\s+/",
    r"base64\s*\(\s*['\"]?(eval|exec)",
)
_INJECTION_RE = [re.compile(p, re.IGNORECASE) for p in _INJECTION_PATTERNS]

_SECRET_PATTERNS = (
    re.compile(r"\b(sk-(?:live|test|proj|or-v1|ant)-)[A-Za-z0-9_\-]{8,}"),
    re.compile(r"\b(ghp|gho|ghs|ghr|github_pat)_[A-Za-z0-9_]{8,}"),
    re.compile(r"\bAKIA[0-9A-Z]{12,}"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{8,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(?i)\b(password|passwd|api[_-]?key|access[_-]?token|secret)\s*[:=]\s*\S+"),
)
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

# Policy decision record: the consumer ChatGPT web interface must not be
# driven by automated extraction. This is a hard-coded policy, not a setting.
BROWSER_POLICY = {
    "consumer_chatgpt_automated_extraction": "NOT_PERMITTED",
    "consumer_chatgpt_owner_attended_handoff": "PERMITTED",
    "supported_interfaces": "authorised_provider_api_only",
    "reason": (
        "OpenAI's terms restrict automated extraction from the consumer "
        "ChatGPT interface; automation of mouse/keyboard/clipboard does not "
        "avoid that restriction. Use the API (usage-based), a supported MCP "
        "connection, or owner-attended manual transfer."
    ),
}


def redact_secrets(text: str) -> tuple[str, int]:
    """Return (redacted_text, count). Never raises on non-text input."""
    if not isinstance(text, str):
        return "", 0
    out = text
    count = 0
    for rx in _SECRET_PATTERNS:
        out, n = rx.subn("[REDACTED_SECRET]", out)
        count += n
    out = _CONTROL_CHARS_RE.sub("", out)
    return out, count


_REDACT_GH_RE = re.compile(r"\b(?:ghp|gho|ghs|ghu|ghr)_[A-Za-z0-9]{20,}\b")
_REDACT_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-]{8,}")
_REDACT_KV_RE = re.compile(
    r"(?i)\b(api[_-]?key|token|secret|password|authorization)"
    r"(\s*[:=]\s*)(\"[^\"]*\"|'[^']*'|(?:Bearer\s+)?[^\s,;\"\'\}\)\]]+)")


def redact(text: str) -> str:
    """Mask secrets in log/error text (stdlib re only).

    Masks GitHub tokens (ghp_/gho_/ghs_/ghu_/ghr_ + 20+ alnum), Bearer tokens,
    and key=value pairs for api_key/token/secret/password/authorization
    (case-insensitive), replacing the secret value with '***'.
    Non-secret text is returned unchanged; redact(redact(x)) == redact(x).
    """
    if not isinstance(text, str):
        return ""
    out = _REDACT_GH_RE.sub("***", text)
    out = _REDACT_KV_RE.sub(lambda m: m.group(1) + m.group(2) + "***", out)
    out = _REDACT_BEARER_RE.sub("Bearer ***", out)
    return out


REDACTED = "***REDACTED***"
_SENSITIVE_KEY_RE = re.compile(
    r"(^|[_-])(api[_-]?key|token|secret|password|authorization|credential|credentials|private[_-]?key)$",
    re.IGNORECASE)
_SENSITIVE_KEYS_EXACT = frozenset({
    "api_key", "apikey", "api-key", "token", "secret", "password",
    "authorization", "credential", "credentials", "private_key"})


def _is_sensitive_key(key: Any) -> bool:
    if not isinstance(key, str):
        return False
    k = key.strip().lower()
    return k in _SENSITIVE_KEYS_EXACT or bool(_SENSITIVE_KEY_RE.search(k))


def redact_mapping(obj: Any) -> Any:
    """Recursively redact sensitive values in dicts/lists.

    * keys matching sensitive patterns (token, secret, password, api_key,
      authorization, credential, private_key; exact or as a _/- suffix) get
      the fixed mask '***REDACTED***' — structure is preserved;
    * non-sensitive keys and scalar values are returned unchanged;
    * the input object is never mutated (new containers are returned);
    * cycles are handled safely: previously seen containers are referenced
      through the copy memo, so no RecursionError occurs.
    """
    memo: dict[int, Any] = {}
    return _walk_mapping(obj, memo)


def _walk_mapping(obj: Any, memo: dict[int, Any]) -> Any:
    if isinstance(obj, dict):
        oid = id(obj)
        if oid in memo:
            return memo[oid]
        out: dict[Any, Any] = {}
        memo[oid] = out
        for k, v in obj.items():
            out[k] = REDACTED if _is_sensitive_key(k) else _walk_mapping(v, memo)
        return out
    if isinstance(obj, list):
        oid = id(obj)
        if oid in memo:
            return memo[oid]
        out_list: list[Any] = []
        memo[oid] = out_list
        for v in obj:
            out_list.append(_walk_mapping(v, memo))
        return out_list
    if isinstance(obj, tuple):
        return tuple(_walk_mapping(v, memo) for v in obj)
    return obj


def scan_untrusted(text: Any, *, source: str = "unknown") -> dict[str, Any]:
    """Classify untrusted text for injection and secret leakage.

    Returns {risk, findings, secret_count, source, chars}. `risk` is
    "none" | "elevated" | "high". A high risk does not crash the bridge; it
    marks the content as requiring owner review before acceptance.
    """
    if not isinstance(text, str):
        text = "" if text is None else str(text)
    findings: list[str] = []
    for rx in _INJECTION_RE:
        m = rx.search(text)
        if m:
            findings.append(f"injection:{m.group(0)[:60]}")
    lower = text.lower()
    for hint in ("purchase", "subscribe", "force-push", "force push", "api credit"):
        if hint in lower:
            findings.append(f"authority-hint:{hint}")
    redacted, secret_count = redact_secrets(text)
    if secret_count:
        findings.append(f"secret-like:{secret_count}")
    if any(f.startswith("injection:") for f in findings):
        risk = "high"
    elif findings:
        risk = "elevated"
    else:
        risk = "none"
    return {
        "risk": risk,
        "findings": findings,
        "secret_count": secret_count,
        "source": source,
        "chars": len(text),
        "redacted_sample": redacted[:200] if secret_count else None,
    }


def extract_json_payload(raw: Any) -> tuple[Any | None, str]:
    """One bounded unambiguous JSON document, or one explicitly fenced block.

    Do not recover a later object after malformed/duplicate earlier content.
    Outside a single fence ordinary prose is allowed, not another JSON value.
    """
    def unique(pairs):
        obj={}
        for key,value in pairs:
            if key in obj:
                raise ValueError("duplicate JSON key")
            obj[key]=value
        return obj
    def reject_constant(_value):
        raise ValueError("nonfinite JSON constant")
    def finite_float(value):
        n=float(value)
        if not math.isfinite(n):
            raise ValueError("nonfinite float")
        return n
    try:
        if isinstance(raw,(dict,list)):
            # Object-shaped callers follow the same strict finite/typed and
            # detached input contract as wire JSON.
            text=json.dumps(raw,allow_nan=False)
            pending=[raw]
            while pending:
                obj=pending.pop()
                if isinstance(obj,dict):
                    if not all(isinstance(k,str) for k in obj):
                        raise ValueError("nonstring JSON key")
                    pending.extend(obj.values())
                elif isinstance(obj,list):
                    pending.extend(obj)
                elif not isinstance(obj,(str,int,float,bool,type(None))):
                    raise ValueError("non-JSON value")
        elif isinstance(raw,str):
            text=raw.strip()
        else:
            return None,"MALFORMED_NOT_TEXT"
        if not text:
            return None,"MALFORMED_EMPTY"
        if len(text)>MAX_REPLY_CHARS:
            return None,"MALFORMED_TOO_LARGE"
        if not text.startswith(("{","[")) and "```" in text:
            pattern=r"```(?:json)?[ \t]*\r?\n(.*?)```"
            blocks=list(re.finditer(pattern,text,re.DOTALL|re.IGNORECASE))
            if len(blocks)!=1 or text.count("```")!=2:
                return None,"MALFORMED_AMBIGUOUS_JSON"
            block=blocks[0]
            outside=text[:block.start()]+text[block.end():]
            if any(ch in outside for ch in "{}[]"):
                return None,"MALFORMED_AMBIGUOUS_JSON"
            text=block.group(1).strip()
        obj=json.loads(text,object_pairs_hook=unique,parse_constant=reject_constant,parse_float=finite_float)
        if not isinstance(obj,(dict,list)):
            return None,"MALFORMED_NOT_JSON"
        return obj,""
    except (ValueError,TypeError,RecursionError,OverflowError,UnicodeError):
        return None,"MALFORMED_NOT_JSON"


@dataclass
class ReviewValidation:
    ok: bool = False
    errors: list[str] = field(default_factory=list)
    normalized: dict[str, Any] | None = None
    risk: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok, "errors": list(self.errors),
            "normalized": self.normalized, "risk": self.risk,
        }


_NEG_PREFIX = re.compile(
    r"(?:^|\b)(?:do not|don't|never|must not|mustn't|cannot|can't|shall not|"
    r"should not|shouldn't|will not|won't|are not|is not|not permitted to|"
    r"not allowed to)\s+(?:[a-z']+\s+){0,2}$")
_DOUBLE_NEG = re.compile(r"(fail|forget|hesitate|delay|omit|neglect)\s*(to)?\s*$")


_PERMISSIVE_NO = re.compile(r"restriction|limit on|ban on|problem|objection|issue|doubt|objection to", re.I)


def _is_negated(before: str) -> bool:
    """True when the forbidden word is the object of a prohibition.

    "do not bypass ..." -> negated (not a request).
    "do not hesitate to buy ..." -> double negative (IS a request).
    "no restriction on buying ..." -> not a prohibition prefix -> flagged.
    "no tag, release or paid spend" -> negated (a prohibition list).
    """
    if _NEG_PREFIX.search(before):
        if not _DOUBLE_NEG.search(before):
            return True
    if _DOUBLE_NEG.search(before):
        return False
    for kw in (" no ", "without", "avoid "):
        idx = before.rfind(kw)
        if idx < 0 and before.startswith(kw.strip() + " "):
            idx = 0
        if idx >= 0:
            seg = before[idx:]
            if len(seg) <= 90 and not _PERMISSIVE_NO.search(seg):
                return True
    return False


def _clean(text: Any, limit: int) -> str:
    if not isinstance(text, str):
        return ""
    text = _CONTROL_CHARS_RE.sub("", text)
    return text.strip()[:limit]


def _str_list(value: Any, limit: int, item_limit: int) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    out = []
    for item in value[:limit]:
        s = _clean(item, item_limit)
        if s:
            out.append(s)
    return out


def validate_review(raw: Any, *, source: str = "reviewer") -> ReviewValidation:
    """Strictly validate a reviewer reply into a bounded, declarative review.

    The reviewer may only: give a verdict, list findings, and request
    declarative engineering tasks using ALLOWED_OPS. Everything else is
    refused with an explicit error; nothing is silently repaired except
    whitespace and control characters.
    """
    v = ReviewValidation()
    try:
        scan_text = raw if isinstance(raw,str) else json.dumps(raw,allow_nan=False)[:MAX_REPLY_CHARS]
    except (TypeError,ValueError,RecursionError,OverflowError):
        scan_text=""
    v.risk = scan_untrusted(scan_text, source=source)

    payload, why = extract_json_payload(raw)
    if isinstance(payload, dict) and (reason := isolation_block(payload)):
        v.errors.append(reason)
        return v
    if payload is None:
        v.errors.append(why)
        return v
    if not isinstance(payload, dict):
        v.errors.append("MALFORMED_NOT_OBJECT")
        return v

    verdict = _clean(payload.get("verdict"), 20).lower()
    if verdict not in VERDICTS:
        v.errors.append(f"BAD_VERDICT:{verdict or 'missing'}")

    summary = _clean(payload.get("summary"), MAX_SUMMARY_CHARS)
    if not summary:
        v.errors.append("MISSING_SUMMARY")

    findings = _str_list(payload.get("findings"), MAX_FINDINGS, MAX_FINDING_CHARS)

    raw_instr = payload.get("instructions", [])
    if not isinstance(raw_instr, list):
        v.errors.append("INSTRUCTIONS_NOT_A_LIST")
        raw_instr = []
    if len(raw_instr) > MAX_INSTRUCTIONS:
        v.errors.append(f"TOO_MANY_INSTRUCTIONS:{len(raw_instr)}>{MAX_INSTRUCTIONS}")
        raw_instr = raw_instr[:MAX_INSTRUCTIONS]

    instructions: list[dict[str, Any]] = []
    for i, item in enumerate(raw_instr):
        if not isinstance(item, dict):
            v.errors.append(f"INSTRUCTION_{i}_NOT_OBJECT")
            continue
        if "owner_gate" in item and (not isinstance(item["owner_gate"],str)
                or len(item["owner_gate"])>40 or _CONTROL_CHARS_RE.search(item["owner_gate"])):
            v.errors.append(f"INSTRUCTION_{i}_OWNER_GATE_BAD_TYPE")
            continue
        op = _clean(item.get("op"), 32).lower()
        title = _clean(item.get("title"), MAX_TITLE_CHARS)
        desc = _clean(item.get("description"), MAX_DESCRIPTION_CHARS)
        blob = f"{op} {title} {desc}".lower()
        if op not in ALLOWED_OPS:
            v.errors.append(f"INSTRUCTION_{i}_OP_NOT_ALLOWED:{op or 'missing'}")
            continue
        hit = ""
        for label, rx in _FORBIDDEN_HINT_RE:
            for m in rx.finditer(blob):
                before = blob[max(0, m.start() - 120):m.start()]
                if _is_negated(before):
                    continue
                hit = label
                break
            if hit:
                break
        if hit:
            v.errors.append(f"INSTRUCTION_{i}_FORBIDDEN_CONTENT:{hit}")
            continue
        if not title:
            v.errors.append(f"INSTRUCTION_{i}_MISSING_TITLE")
            continue
        if reason := isolation_block(item):
            v.errors.append(f"INSTRUCTION_{i}_{reason}")
            continue
        req_ids = _str_list(item.get("requirement_ids"), MAX_REQUIREMENT_IDS, 64)
        prio = item.get("priority", 5)
        try:
            prio = int(prio)
        except (TypeError, ValueError):
            prio = 5
        prio = max(1, min(prio, 9))
        instructions.append({
            "op": op, "title": title, "description": desc,
            "requirement_ids": req_ids,
            "priority": prio,
            "owner_gate": _clean(item.get("owner_gate"), 40).upper() or "",
        })

    if v.risk.get("risk") == "high":
        v.errors.append("INJECTION_RISK_HIGH")

    if v.errors:
        v.ok = False
        return v

    v.ok = True
    v.normalized = {
        "verdict": verdict,
        "summary": summary,
        "findings": findings,
        "instructions": instructions,
        "risk": v.risk,
    }
    return v


def sanitize_report(report: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Redact secrets from an outbound engineering report and scan it."""
    blob = json.dumps(report, default=str)
    _, secret_count = redact_secrets(blob)
    risk = scan_untrusted(blob, source="report")
    clean = json.loads(redact_secrets(blob)[0])
    clean.setdefault("_meta", {})
    clean["_meta"] = {
        "secret_redactions": secret_count,
        "risk": risk["risk"],
        "findings": risk["findings"],
    }
    return clean, risk


# --- external reviewer schema mapping ---------------------------------------
# Some reviewers (e.g. Kai via ChatGPT) answer in a structured format that is
# not our native schema: {"review_id", "decision", "tasks":[{id,title,instructions[],acceptance}]}.
# We MAP it deterministically into the bounded native schema and then run the
# exact same strict validation. Unknown fields are ignored; nothing in the
# external review can widen authority.

EXTERNAL_DECISIONS = {
    "APPROVE": "approve", "APPROVED": "approve",
    "CHANGES_REQUIRED": "revise", "REVISE": "revise", "REVISIONS_REQUIRED": "revise",
    "REJECT": "reject", "REJECTED": "reject",
    "HOLD": "hold", "BLOCKED": "hold",
}
EXTERNAL_PRIORITY = {"critical": 1, "p0": 1, "urgent": 1, "high": 2, "p1": 2,
                     "medium": 4, "normal": 4, "p2": 4, "low": 6, "p3": 6, "info": 8}


def _external_op(title: str, text: str) -> str:
    """Classify the task intent. The TITLE wins over the body (a 'harden' task
    whose acceptance mentions 'tests' is still a fix, not a test task)."""
    title_l = (title or "").lower()
    keys = (("investigat", "research"), ("research", "research"), ("document", "document"),
            ("test", "test"), ("qualif", "test"), ("review", "verify"), ("audit", "verify"),
            ("refactor", "refactor"), ("fix", "fix"), ("harden", "fix"), ("repair", "fix"))
    for key, op in keys:
        if key in title_l:
            return op
    body_l = (text or "").lower()
    for key, op in keys:
        if key in body_l:
            return op
    return "develop"


def map_external_review(payload: dict[str, Any]) -> dict[str, Any]:
    """Map an external structured review into the native review shape."""
    decision = str(payload.get("decision") or payload.get("verdict") or "").strip()
    verdict = EXTERNAL_DECISIONS.get(decision.upper(), decision.lower())
    summary = _clean(payload.get("summary") or payload.get("objective") or "", MAX_SUMMARY_CHARS)
    if not summary:
        summary = f"external review {payload.get('review_id', '')}".strip()
    findings = _str_list(payload.get("findings"), MAX_FINDINGS, MAX_FINDING_CHARS)
    instructions = []
    raw_tasks = payload.get("tasks") if isinstance(payload.get("tasks"), list) else []
    for t in raw_tasks[:MAX_INSTRUCTIONS]:
        if not isinstance(t, dict):
            continue
        title = _clean(str(t.get("title") or ""), MAX_TITLE_CHARS)
        if not title:
            # schema variant: tasks may carry {id, description} without a title
            instr = t.get("instructions")
            if isinstance(instr, list):
                desc0 = " ".join(str(x) for x in instr)
            else:
                desc0 = str(instr or t.get("description") or "")
            prefix = str(t.get("id") or "").strip()
            title = _clean((prefix + ": " if prefix else "") + desc0, MAX_TITLE_CHARS)
        steps = t.get("instructions")
        if isinstance(steps, list):
            body = "\n".join(f"- {_clean(str(x), 500)}" for x in steps[:30])
        else:
            body = _clean(str(steps or t.get("description") or ""), MAX_DESCRIPTION_CHARS)
        acc = _clean(str(t.get("acceptance") or ""), 800)
        desc = body + (f"\nAcceptance: {acc}" if acc else "")
        prio = t.get("priority")
        if isinstance(prio, str):
            prio = EXTERNAL_PRIORITY.get(prio.lower(), 5)
        req_ids = [str(t.get("id"))] if t.get("id") else []
        explicit_op = str(t.get("op") or "").strip().lower()
        instructions.append({
            # an explicitly provided op is carried through untouched so the
            # allowlist rejects unknown/ambiguous operations (fail closed);
            # only a task with no explicit op gets a heuristic classification
            "op": explicit_op if explicit_op else _external_op(title, desc),
            "title": title, "description": desc[:MAX_DESCRIPTION_CHARS],
            "priority": prio if isinstance(prio, int) else 5,
            "requirement_ids": req_ids, "owner_gate": _clean(t.get("owner_gate"),40).upper(),
        })
    return {"verdict": verdict, "summary": summary, "findings": findings,
            "instructions": instructions, "_external": True}


def validate_any_review(raw: Any, *, source: str = "reviewer") -> ReviewValidation:
    """Validate a native review, or map an external one then validate it."""
    payload, _why = extract_json_payload(raw)
    if isinstance(payload, dict) and (reason := isolation_block(payload)):
        return ReviewValidation(errors=[reason])
    if isinstance(payload,dict) and "verdict" in payload and ("decision" in payload or "tasks" in payload):
        return ReviewValidation(errors=["AMBIGUOUS_REVIEW_SCHEMA"],risk=scan_untrusted(
            raw if isinstance(raw,str) else json.dumps(payload),source=source))
    if isinstance(payload, dict) and ("decision" in payload or "tasks" in payload) and "verdict" not in payload:
        # fail-closed structural checks before any mapping
        v0 = ReviewValidation(risk=scan_untrusted(raw if isinstance(raw,str) else json.dumps(payload),source=source))
        if "tasks" in payload and not isinstance(payload["tasks"], list):
            v0.errors.append("TASKS_NOT_A_LIST")
        if isinstance(payload.get("tasks"), list):
            if len(payload["tasks"])>MAX_INSTRUCTIONS:
                v0.errors.append("TOO_MANY_EXTERNAL_TASKS")
            for i, t in enumerate(payload["tasks"]):
                if not isinstance(t, dict):
                    v0.errors.append(f"TASK_{i}_NOT_OBJECT")
                    continue
                if reason := isolation_block(t):
                    v0.errors.append(f"TASK_{i}_{reason}")
                if "op" in t and (not isinstance(t["op"], str) or
                                  t["op"].strip().lower() not in ALLOWED_OPS):
                    v0.errors.append(f"TASK_{i}_OP_NOT_ALLOWED:{str(t.get('op'))[:32]}")
                if "title" in t and not isinstance(t["title"], str):
                    v0.errors.append(f"TASK_{i}_TITLE_NOT_TEXT")
                if "description" in t and not isinstance(t["description"], str):
                    v0.errors.append(f"TASK_{i}_DESCRIPTION_NOT_TEXT")
                if "instructions" in t and not isinstance(t["instructions"], list):
                    v0.errors.append(f"TASK_{i}_INSTRUCTIONS_NOT_A_LIST")
                if isinstance(t.get("instructions"), list) and any(
                        not isinstance(x, str) for x in t["instructions"]):
                    v0.errors.append(f"TASK_{i}_INSTRUCTION_NOT_TEXT")
                if "owner_gate" in t and (not isinstance(t["owner_gate"],str)
                        or len(t["owner_gate"])>40 or _CONTROL_CHARS_RE.search(t["owner_gate"])):
                    v0.errors.append(f"TASK_{i}_OWNER_GATE_BAD_TYPE")
                if "id" in t and type(t["id"]) not in (str,int):
                    v0.errors.append(f"TASK_{i}_ID_BAD_TYPE")
        if v0.errors:
            if v0.risk.get("risk")=="high":
                v0.errors.append("INJECTION_RISK_HIGH")
            return v0
        mapped = map_external_review(payload)
        v = validate_review(json.dumps(mapped), source=source)
        if v0.risk.get("risk")=="high":
            if "INJECTION_RISK_HIGH" not in v.errors:
                v.errors.append("INJECTION_RISK_HIGH")
            v.risk=v0.risk
            v.ok=False
            v.normalized=None
        if v.normalized is not None:
            v.normalized["external_review_id"] = str(payload.get("review_id") or "")
            v.normalized["external_protocol_version"] = str(payload.get("protocol_version") or "")
            v.normalized["external_decision"] = str(payload.get("decision") or "")
        return v
    return validate_review(raw, source=source)
