"""Authoritative secure ingress for Agent-Bridge communication (Batch 2c).

Every message entering the bridge must pass this single gateway:

    Receive -> Validate (comm_envelope schema) -> Authenticate -> Authorize
    -> Enforce classification (verify_envelope) -> Persist (durable inbox)
    -> Claim -> Revalidate at execution -> Execute -> Acknowledge

No caller may invoke the durable store directly for untrusted input: the
gateway is the only path that composes schema validation with cryptographic
verification, authorisation, classification enforcement and the transactional
inbox.  Legacy envelopes without an authenticated ``auth`` block are rejected
fail-closed; legitimate local flows must be given an explicit trust policy and
signing key rather than bypassing the gateway.
"""
from __future__ import annotations

from . import comm_envelope, comm_security as cs


class GatewayError(cs.SecurityError):
    pass


class SecureGateway:
    def __init__(self, store: cs.DurableMessageStore, registry: cs.KeyRegistry,
                 authorisation: cs.AuthorisationPolicy, *, transport: str = "internal",
                 clock_skew: float = 30.0):
        if not isinstance(store, cs.DurableMessageStore):
            raise GatewayError("durable store required")
        self.store = store
        self.registry = registry
        self.authorisation = authorisation
        self.transport = transport
        self.clock_skew = float(clock_skew)

    def sign(self, envelope: dict, *, kid: str, now: float) -> dict:
        """Schema-validate then authenticate an outbound envelope."""
        errors = comm_envelope.validate_envelope(envelope, now=now)
        if errors:
            raise GatewayError("envelope schema invalid: " + "; ".join(errors))
        return cs.sign_envelope(envelope, kid=kid, registry=self.registry, now=now)

    def _verify(self, envelope: dict, *, now: float, transport: str | None = None):
        return cs.verify_envelope(envelope, self.registry, now=now, authorisation=self.authorisation,
                                  transport=transport or self.transport, clock_skew=self.clock_skew)

    def receive(self, envelope: dict, *, now: float, handler, transport: str | None = None) -> dict:
        """Process one inbound envelope through the full mandatory sequence."""
        if not isinstance(envelope, dict):
            raise GatewayError("envelope must be object")
        # 1. schema validation (structural, never grants authority).  The
        #    authentication block is validated by comm_security, not comm_envelope.
        body = {k: v for k, v in envelope.items() if k != "auth"}
        errors = comm_envelope.validate_envelope(body, now=now)
        if errors:
            raise GatewayError("envelope schema invalid: " + "; ".join(errors))
        # 2. cryptographic authentication + authorisation + classification.
        #    Executed before the durable store is touched, so unauthenticated
        #    input cannot create, reject or overwrite stored state.
        try:
            self._verify(envelope, now=now, transport=transport)
        except cs.SecurityError as exc:
            raise GatewayError(str(exc))
        # 3. durable inbox: accept -> claim -> revalidate -> execute -> ack
        ts = float(now)
        outcome = self.store.process(
            envelope,
            lambda e, now=None: self._verify(e, now=ts if now is None else now, transport=transport),
            handler, now=ts)
        return {"message_id": envelope.get("message_id"), "outcome": outcome}
