# ABC-2 communication security audit (Agent-Bridge main at db075b69)

Scope: `engineering_bridge/comm_envelope.py`, `comm_registry.py`, `lifecycle_ledger.py` (present on the tested main descendant). Method: executable-code inspection of the actual modules (not their docstrings' claims).

| Requirement | Actual enforcement found | Verdict |
|---|---|---|
| Authenticated sender identity | Module docstring states sender/recipient are CLAIMS; authentication lives outside. No verifier code in the module. | MISSING (in-module) |
| Cryptographic payload integrity | `canonical_bytes()` + `payload_digest()` (SHA-256 over canonical JSON) detect corruption; no MAC/signature over envelope or digest. | PARTIAL (integrity, not authenticity) |
| Signature verification / key lifecycle | `signature` is an allowed schema field; no verification, no key store, no rotation/revocation. | MISSING |
| Recipient / capability authorisation | None in these modules (validation checks schema fields only). | MISSING |
| Classification enforcement | `security_classification` validated as an enum; no storage/routing/delivery gate uses it. | MISSING (label only) |
| Replay / expiry | `expires_at` validated with clock tolerance (`EXPIRED`, `BAD_EXPIRES_AT`); replay protection is `replay_check(seen, env)` where `seen` is a caller-supplied dict — no durable nonce/sequence store, no atomic check-and-record. | PARTIAL |
| Durable message identity / correlation | message id + correlation/reply_to fields validated in schema. | SCHEMA ONLY |
| Atomic processing / durable acks | Not in these modules; must be supplied by durable store layer (transactional inbox/outbox) and tested. | MISSING |
| Duplicate / conflict handling | replay_check classifies by id/digest equality; conflicting duplicate handling depends on caller-provided state. | PARTIAL |
| Persistent lifecycle transitions | `lifecycle_ledger.py` validates claims/evidence maps passed in; no durable transactional store, locking or fsync. | PARTIAL / caller-owned |
| Restart / uncertain-operation recovery | Not implemented in these three modules. | MISSING |
| Secret redaction / prompt-injection isolation | Not present in these modules. | MISSING |
| Resource limits | Payload JSON-depth/size checks exist (`_is_json_safe`); no queue/retry/bounded-consumption enforcement here. | PARTIAL |

## Conclusion
PR #9/#11 communication schema and registry capability discovery are already on main (272+256+121 lines). They provide canonicalization, digest, expiry validation and duplicate classification, but **no cryptographic sender authentication, no authorisation, no classification access control, no durable replay store and no atomic durable acknowledgement**. A signature field and a classification label are schema only.

## Remediation work package (ABC-REMEDIATE)
1. New `engineering_bridge/comm_security.py`: Ed25519/HMAC-authenticated envelope (`alg`, `kid`, detached signature over canonical envelope + digest), key registry with rotation/revocation records, strict verify-before-parse and fail-closed unknown `kid`.
2. Durable atomic message store (SQLite, single transaction): insert-if-absent by message_id; reject conflicting duplicate digest; record nonce; acknowledge in same transaction as processing verdict; fsync/WAL; restart recovery reconciles pending states.
3. Authorisation layer: sender→recipient capability grants; classification ceilings per channel/storage; reject `restricted` for public transports (agent-bridge-comm issues are public).
4. Redaction filter for secrets and prompt-injection boundary: message content never becomes executable instruction; only typed work-package fields can be dispatched.
5. Adversarial regression tests for each item, executed on clean Linux/Windows runners via existing engineering_bridge qualification workflow.
