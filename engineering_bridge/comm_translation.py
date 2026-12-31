"""Universal translation and loss-reporting engine (B23/B32 core slice).

Provides a registry of explicit converters. Each conversion returns a
ConversionResult containing a LOSS_REPORT over all required fields:
meaning, intent, context, precision, uncertainty, provenance, identity,
authority, security_classification, temporal_ordering, data_integrity.

- Lossless conversions mark all applicable fields "preserved".
- Lossy conversions must explicitly declare changed/unknown fields.
- Unknown/unsupported conversions are rejected (no silent best-effort).
- No code execution/eval; pure data transformations only.
Stdlib only.
"""
from __future__ import annotations

import base64
import binascii
import json
from dataclasses import dataclass
from typing import Any, Callable

LOSS_FIELDS = (
    "meaning", "intent", "context", "precision", "uncertainty", "provenance",
    "identity", "authority", "security_classification", "temporal_ordering",
    "data_integrity",
)
_STATUSES = frozenset({"preserved", "changed", "lost", "not_applicable"})
BALANCED_DIGITS = {-1: "T", 0: "0", 1: "1"}


class TranslationError(ValueError):
    pass


class UnsupportedTranslation(TranslationError):
    pass


def _loss(**overrides: str) -> dict[str, str]:
    report = {k: "preserved" for k in LOSS_FIELDS}
    for k, v in overrides.items():
        if k not in report:
            raise TranslationError("unknown loss field: " + k)
        if v not in _STATUSES:
            raise TranslationError("bad loss status: " + str(v)[:20])
        report[k] = v
    return report


@dataclass(frozen=True)
class ConversionResult:
    source: str
    target: str
    value: Any
    loss: dict[str, str]
    lossy: bool
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"source": self.source, "target": self.target, "value": self.value,
                "loss": dict(self.loss), "lossy": self.lossy, "notes": self.notes}


def _int_to_base(n: int, base: int, digits: str) -> str:
    if type(n) is not int or n < 0:
        raise TranslationError("integer must be a non-negative int")
    if not (2 <= base <= len(digits)):
        raise TranslationError("unsupported radix")
    if n == 0:
        return digits[0]
    out = []
    while n:
        n, r = divmod(n, base)
        out.append(digits[r])
    return "".join(reversed(out))


def _base_to_int(text: str, base: int, digits: str) -> int:
    if not isinstance(text, str) or not text:
        raise TranslationError("empty or non-string representation")
    index = {c: i for i, c in enumerate(digits)}
    n = 0
    for ch in text:
        if ch not in index:
            raise TranslationError("invalid digit in representation")
        n = n * base + index[ch]
    return n


def int_to_balanced_ternary(n: int) -> str:
    if type(n) is not int:
        raise TranslationError("int required")
    out = []
    while n:
        n, r = divmod(n, 3)
        if r == 2:
            r = -1
            n += 1
        out.append(BALANCED_DIGITS[r])
    return "".join(reversed(out)) or "0"


def balanced_ternary_to_int(text: str) -> int:
    if not isinstance(text, str) or not text:
        raise TranslationError("empty or non-string representation")
    vals = {"T": -1, "0": 0, "1": 1}
    n = 0
    for ch in text:
        if ch not in vals:
            raise TranslationError("invalid balanced ternary digit")
        n = n * 3 + vals[ch]
    return n


def int_to_unbalanced_ternary(n: int) -> str:
    return _int_to_base(n, 3, "012")


def unbalanced_ternary_to_int(text: str) -> int:
    return _base_to_int(text, 3, "012")


# --- converters: value-level (not tied to envelope fields) -------------------

def _to_text_from_bytes_factory(enc: str, encodefn: Callable[[bytes], str],
                                decodefn: Callable[[str], bytes]) -> tuple[
        Callable[[Any], Any], Callable[[Any], Any]]:
    def forward(value: Any) -> str:
        if isinstance(value, str):
            raw = value.encode("utf-8")
        elif isinstance(value, (bytes, bytearray)):
            raw = bytes(value)
        else:
            raise TranslationError("text or bytes required")
        return encodefn(raw)

    def backward(value: Any) -> str:
        if not isinstance(value, str):
            raise TranslationError("string required")
        try:
            return decodefn(value).decode("utf-8", "strict")
        except (binascii.Error, ValueError, UnicodeDecodeError) as e:
            raise TranslationError("invalid encoded text: " + str(e)[:60])
    return forward, backward


def _b64_dec(s: str) -> bytes:
    return base64.b64decode(s.encode("ascii"), validate=True)


def _b64_enc(b: bytes) -> str:
    return base64.b64encode(b).decode("ascii")


def _hex_dec(s: str) -> bytes:
    return bytes.fromhex(s)


def _hex_enc(b: bytes) -> str:
    return b.hex()


def _json_to_canonical_text(value: Any) -> str:
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as e:
        raise TranslationError("not JSON-serialisable: " + str(e)[:60])


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise TranslationError("duplicate JSON key")
        result[key] = value
    return result


def _canonical_text_to_json(value: Any) -> Any:
    if not isinstance(value, str):
        raise TranslationError("string required")
    try:
        parsed = json.loads(value, object_pairs_hook=_unique_json_object)
        # Reject NaN, Infinity and decimal exponents that overflow to infinity.
        _json_to_canonical_text(parsed)
        return parsed
    except ValueError as e:
        raise TranslationError("invalid JSON: " + str(e)[:60])


_CONVERTERS: dict[tuple[str, str], tuple[Callable[[Any], Any], dict[str, str], str]] = {}


def _register(src: str, dst: str, fn: Callable[[Any], Any],
              loss: dict[str, str] | None = None, notes: str = "") -> None:
    _CONVERTERS[(src, dst)] = (fn, loss or _loss(), notes)


def _init() -> None:
    b64_f, b64_b = _to_text_from_bytes_factory("base64", _b64_enc, _b64_dec)
    hex_f, hex_b = _to_text_from_bytes_factory("hex", _hex_enc, _hex_dec)
    _register("text", "base64", b64_f)
    _register("base64", "text", b64_b)
    _register("text", "hex", hex_f)
    _register("hex", "text", hex_b)
    _register("json", "canonical_json_text", _json_to_canonical_text,
              _loss(identity="changed", security_classification="not_applicable",
                    temporal_ordering="not_applicable"),
              "canonical JSON is deterministic; original key order not preserved")
    _register("canonical_json_text", "json", _canonical_text_to_json,
              _loss(identity="changed", security_classification="not_applicable",
                    temporal_ordering="not_applicable"),
              "key order and duplicate-key detection semantics of canonical form")
    # integer radix conversions (lossless for non-negative integers)
    for dst, fn in (
        ("binary", lambda v: _int_to_base(_require_int(v), 2, "01")),
        ("octal", lambda v: _int_to_base(_require_int(v), 8, "01234567")),
        ("hex_int", lambda v: _int_to_base(_require_int(v), 16, "0123456789abcdef")),
        ("decimal_text", lambda v: str(_require_int(v))),
        ("unbalanced_ternary", lambda v: int_to_unbalanced_ternary(_require_int(v))),
        ("balanced_ternary", lambda v: int_to_balanced_ternary(_require_int(v))),
    ):
        _register("int", dst, fn,
                  _loss(identity="not_applicable", security_classification="not_applicable",
                        temporal_ordering="not_applicable", uncertainty="not_applicable"),
                  "exact non-negative integer representation")
    _register("binary", "int", lambda v: _base_to_int(_require_str(v), 2, "01"),
              _loss(identity="not_applicable", security_classification="not_applicable",
                    temporal_ordering="not_applicable", uncertainty="not_applicable"))
    _register("octal", "int", lambda v: _base_to_int(_require_str(v), 8, "01234567"))
    _register("hex_int", "int", lambda v: _base_to_int(_require_str(v), 16, "0123456789abcdef"))
    def _dec_to_int(v: Any) -> int:
        s = _require_str(v)
        if not s.isdigit():
            raise TranslationError("invalid decimal integer")
        return int(s, 10)

    _register("decimal_text", "int", _dec_to_int)
    _register("unbalanced_ternary", "int", lambda v: unbalanced_ternary_to_int(_require_str(v)))
    _register("balanced_ternary", "int", lambda v: balanced_ternary_to_int(_require_str(v)))


def _require_int(v: Any) -> int:
    if type(v) is not int or v < 0:
        raise TranslationError("non-negative int required")
    return v


def _require_str(v: Any) -> str:
    if not isinstance(v, str):
        raise TranslationError("string required")
    return v


_init()


def supported_pairs() -> list[tuple[str, str]]:
    return sorted(_CONVERTERS)


def convert(source: str, target: str, value: Any) -> ConversionResult:
    key = (source, target)
    if key not in _CONVERTERS:
        raise UnsupportedTranslation(f"no registered converter: {source}->{target}")
    fn, loss, notes = _CONVERTERS[key]
    out = fn(value)
    lossy = any(loss[k] in ("changed", "lost") for k in LOSS_FIELDS)
    return ConversionResult(source, target, out, dict(loss), lossy, notes)


def register_converter(source: str, target: str, fn: Callable[[Any], Any],
                       loss: dict[str, str], notes: str = "") -> None:
    """Register an explicit converter. Callers MUST provide a full loss report."""
    if not callable(fn):
        raise TranslationError("converter must be callable")
    if not isinstance(loss, dict) or set(loss) != set(LOSS_FIELDS):
        raise TranslationError("full loss report required for all fields")
    for k, v in loss.items():
        if v not in _STATUSES:
            raise TranslationError("bad loss status for " + k)
    _register(source, target, fn, dict(loss), notes)
