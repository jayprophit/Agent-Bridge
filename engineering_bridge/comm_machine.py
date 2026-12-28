"""Machine-native representation descriptors and compatibility checks (B18/B31).

Never assumes latent spaces, embeddings, tokenizers or tensors from different
models are interchangeable. Direct exchange requires identical model,
tokenizer, representation type/version, dtype, shape and alignment; any
cross-model path requires registration of an explicitly validated translator.

Only authorised representation kinds are accepted. "Private reasoning" /
hidden internal reasoning extraction kinds are rejected.
Stdlib only. JSON-safe descriptor metadata; no tensor execution.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

ALLOWED_REPRESENTATIONS = frozenset({
    "tokens", "token_ids", "token_distribution", "logits", "log_probabilities",
    "embeddings", "semantic_vectors", "latent", "hidden_states_authorised",
    "feature_map", "attention", "kv_cache", "activations", "tensor",
    "sparse_tensor", "dense_tensor", "discrete_codes", "vector_quantised",
    "codebook_ref", "gradients", "lora_update", "adapter_weights",
    "moe_routing", "vsa_hdc",
})
FORBIDDEN_REPRESENTATIONS = frozenset({
    "private_reasoning", "hidden_reasoning", "chain_of_thought_hidden",
    "proprietary_internal_state",
})
DTYPES = frozenset({
    "int8", "uint8", "int16", "uint16", "int32", "uint32", "int64",
    "float16", "bfloat16", "float32", "float64", "ternary", "binary",
})
ALIGNMENTS = frozenset({"tensor_aligned", "byte_aligned", "semantic_aligned", "unaligned"})


class MachineRepError(ValueError):
    pass


@dataclass(frozen=True)
class RepresentationDescriptor:
    model_id: str
    tokenizer_id: str
    representation_type: str
    representation_version: str
    dtype: str
    shape: tuple[int, ...]
    alignment: str = "unaligned"
    quantisation: str = "none"
    authorised: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    def validate(self) -> "RepresentationDescriptor":
        if self.representation_type in FORBIDDEN_REPRESENTATIONS:
            raise MachineRepError("forbidden representation (not authorised): " + self.representation_type)
        if self.representation_type not in ALLOWED_REPRESENTATIONS:
            raise MachineRepError("unknown representation type: " + str(self.representation_type)[:40])
        for name in ("model_id", "tokenizer_id", "representation_version"):
            v = getattr(self, name)
            if not isinstance(v, str) or not v.strip() or len(v) > 200:
                raise MachineRepError("invalid " + name)
        if self.dtype not in DTYPES:
            raise MachineRepError("unsupported dtype: " + str(self.dtype)[:40])
        if self.alignment not in ALIGNMENTS:
            raise MachineRepError("unsupported alignment: " + str(self.alignment)[:40])
        if not isinstance(self.shape, tuple) or not self.shape:
            raise MachineRepError("shape must be a non-empty tuple")
        if any(type(d) is not int or d <= 0 or d > 1_000_000_000 for d in self.shape):
            raise MachineRepError("shape dimensions must be positive ints")
        if len(self.shape) > 8:
            raise MachineRepError("shape rank too large")
        if not isinstance(self.quantisation, str) or len(self.quantisation) > 80:
            raise MachineRepError("invalid quantisation")
        if not isinstance(self.authorised, bool):
            raise MachineRepError("authorised must be bool")
        if not isinstance(self.metadata, dict):
            raise MachineRepError("metadata must be dict")
        return self

    def digest(self) -> str:
        self.validate()
        doc = self.canonical()
        return hashlib.sha256(json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    def canonical(self) -> dict[str, Any]:
        return {
            "model_id": self.model_id, "tokenizer_id": self.tokenizer_id,
            "representation_type": self.representation_type,
            "representation_version": self.representation_version,
            "dtype": self.dtype, "shape": list(self.shape),
            "alignment": self.alignment, "quantisation": self.quantisation,
            "authorised": self.authorised,
        }


def describe(model_id: str, tokenizer_id: str, representation_type: str,
             representation_version: str, dtype: str, shape: tuple[int, ...], *,
             alignment: str = "unaligned", quantisation: str = "none",
             authorised: bool = False) -> dict[str, Any]:
    d = RepresentationDescriptor(model_id, tokenizer_id, representation_type,
                                 representation_version, dtype, tuple(shape),
                                 alignment, quantisation, authorised)
    d.validate()
    return {"descriptor": d.canonical(), "digest": d.digest()}


def direct_exchange(src: dict[str, Any], dst: dict[str, Any]) -> tuple[bool, list[str]]:
    """Direct machine-native exchange check. Returns (compatible, reasons)."""
    reasons: list[str] = []
    a = RepresentationDescriptor(
        str(src.get("model_id", "")), str(src.get("tokenizer_id", "")),
        str(src.get("representation_type", "")), str(src.get("representation_version", "")),
        str(src.get("dtype", "")), tuple(src.get("shape", ()) or ()),
        str(src.get("alignment", "unaligned")), str(src.get("quantisation", "none")),
        bool(src.get("authorised", False)),
    )
    b = RepresentationDescriptor(
        str(dst.get("model_id", "")), str(dst.get("tokenizer_id", "")),
        str(dst.get("representation_type", "")), str(dst.get("representation_version", "")),
        str(dst.get("dtype", "")), tuple(dst.get("shape", ()) or ()),
        str(dst.get("alignment", "unaligned")), str(dst.get("quantisation", "none")),
        bool(dst.get("authorised", False)),
    )
    for label, d in (("source", a), ("target", b)):
        try:
            d.validate()
        except MachineRepError as e:
            reasons.append(f"{label}: {e}")
    if reasons:
        return False, reasons
    for k in ("model_id", "tokenizer_id", "representation_type", "representation_version",
              "dtype", "shape", "alignment", "quantisation"):
        if getattr(a, k) != getattr(b, k):
            reasons.append(f"mismatch:{k}")
    if not (a.authorised and b.authorised):
        reasons.append("not_authorised")
    if not reasons:
        return True, []
    reasons.append("requires_validated_translation_adapter")
    return False, reasons


def payload_digest(payload: Any) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False).encode("utf-8")).hexdigest()


def validate_tensor_message(message: dict[str, Any]) -> list[str]:
    """Validate a machine-native message envelope shape; returns error codes."""
    errs: list[str] = []
    if not isinstance(message, dict):
        return ["NOT_OBJECT"]
    desc = message.get("descriptor")
    if not isinstance(desc, dict):
        return ["MISSING_DESCRIPTOR"]
    try:
        RepresentationDescriptor(
            str(desc.get("model_id", "")), str(desc.get("tokenizer_id", "")),
            str(desc.get("representation_type", "")),
            str(desc.get("representation_version", "")),
            str(desc.get("dtype", "")), tuple(desc.get("shape", ()) or ()),
            str(desc.get("alignment", "unaligned")),
            str(desc.get("quantisation", "none")), bool(desc.get("authorised", False)),
        ).validate()
    except MachineRepError as e:
        errs.append("BAD_DESCRIPTOR:" + str(e)[:80])
    if "payload_digest" not in message:
        errs.append("MISSING_PAYLOAD_DIGEST")
    elif not (isinstance(message["payload_digest"], str)
              and len(message["payload_digest"]) == 64
              and all(c in "0123456789abcdef" for c in message["payload_digest"])):
        errs.append("BAD_PAYLOAD_DIGEST")
    if "payload" in message:
        try:
            if payload_digest(message["payload"]) != message.get("payload_digest"):
                errs.append("PAYLOAD_DIGEST_MISMATCH")
        except (TypeError, ValueError):
            errs.append("PAYLOAD_NOT_JSON_SAFE")
    return errs
