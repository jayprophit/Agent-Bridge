"""Verify a detached reviewer decision against an independently supplied target."""
from dataclasses import dataclass
import hashlib
import json
import re


class ReviewError(ValueError):
    """No acceptance may be inferred from a failed verification."""


def _check(value, pattern, field):
    if type(value) is not str or not re.fullmatch(pattern, value):
        raise ReviewError("invalid " + field)


@dataclass(frozen=True)
class ReviewTarget:
    repository: str
    commit: str
    tree: str
    requirement: str
    implementer: str
    reviewer: str
    challenge: str

    def payload(self, evidence: bytes, decision: str) -> bytes:
        """Return the exact bytes for the external reviewer to sign."""
        _check(self.repository, r"[a-z0-9][a-z0-9-]{0,38}/[a-z0-9][a-z0-9._-]{0,99}", "repository")
        for name in ("commit", "tree"):
            _check(getattr(self, name), r"(?!0{40}$)[0-9a-f]{40}", name)
        _check(self.requirement, r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", "requirement")
        for identity in (self.implementer, self.reviewer):
            _check(identity, r"[a-z0-9][a-z0-9._@-]{0,127}", "canonical identity")
        if self.implementer == self.reviewer:
            raise ReviewError("self review")
        _check(self.challenge, r"(?!0{64}$)[0-9a-f]{64}", "challenge")
        _check(decision, "accept|reject", "decision")
        if type(evidence) is not bytes or not evidence:
            raise ReviewError("missing evidence")
        fields = dict(vars(self), schema="agent-bridge.review.v1", decision=decision,
                      evidence_sha256=hashlib.sha256(evidence).hexdigest())
        return json.dumps(fields, sort_keys=True, separators=(",", ":")).encode("ascii")


def verify_acceptance(target: ReviewTarget, evidence: bytes, record: bytes,
                      signature: bytes, *, trusted_keys: dict[str, bytes]) -> str:
    """Return a stable receipt ID only for a valid, currently trusted acceptance.

    The caller owns the expected target, active identity directory and challenge
    lifecycle. Neither candidate data nor the review supplies trust material.
    """
    if type(target) is not ReviewTarget or type(record) is not bytes or record != target.payload(evidence, "accept"):
        raise ReviewError("acceptance record mismatch")
    if type(signature) is not bytes or len(signature) != 64 or type(trusted_keys) is not dict:
        raise ReviewError("invalid signature or trust directory")
    keys = trusted_keys.copy()
    key = keys.get(target.reviewer)
    author_key = keys.get(target.implementer)
    if any(type(k) is not bytes or len(k) != 32 or not any(k) for k in (key, author_key)):
        raise ReviewError("identity not enrolled")
    if list(keys.values()).count(key) != 1:
        raise ReviewError("shared reviewer key")
    try:
        from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError as exc:
        raise ReviewError("review verification unavailable") from exc
    try:
        Ed25519PublicKey.from_public_bytes(key).verify(signature, record)
    except (InvalidSignature, ValueError, ImportError, UnsupportedAlgorithm) as exc:
        raise ReviewError("invalid reviewer signature") from exc
    return hashlib.sha256(record).hexdigest()
