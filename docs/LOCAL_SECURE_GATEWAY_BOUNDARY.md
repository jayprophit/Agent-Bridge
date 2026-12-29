# Local SecureGateway claim and validation boundary

This is a bounded change to the local `engineering_bridge.comm_gateway`,
`comm_envelope` and `comm_security` APIs. It is not a deployment, a new
cryptographic protocol or a full qualification of Agent-Bridge-Comm's remote
HTTP service.

## Reproduced defects

* Signed envelopes with non-finite timestamps/uncertainty could reach the
  handler; malformed typed fields could raise a raw Python exception instead
  of a gateway rejection. The outer auth sender could be relabelled.
* Registering a replacement key could fail after prematurely retiring the
  current key. The lifecycle registry now returns a detached entry and locks
  local mutations, rejects reused key material including revoked IDs, and retires the old key at the rotation instant. It does not distribute keys or coordinate multiple
  registries.
* A restart recovery could move an in-flight message back to pending before
  its handler returned; a stale completion could acknowledge a later claim.
  Exceptions also caused automatic retries despite uncertain external effects.

The gateway validates finite typed JSON and content-addressed references
(`sha256:` plus 64 lowercase hex characters), with a two-MiB canonical body
bound, bounded JSON depth and controlled rejection codes. Expiry is rechecked
at the execution boundary using elapsed monotonic time anchored on gateway entry, including initial verification and claim delays, from the caller's
trusted clock. Invalid clock or skew (over 300 seconds) is rejected.
The verifier continues to authenticate with stdlib HMAC-SHA256; authentication
metadata must match the trusted identity. The transport parameter and keys are set by the trusted caller, not by an
incoming message. The gateway requires an explicit authorisation policy;
an empty transport ceiling denies all transports rather than selecting defaults.
Low-level signature-only verification is not gateway authorisation.

## Recovery and exact receipts

`SecureGateway.receive()` still performs the authenticated receive and
execution path. A successful handler settles the exact message digest and
monotonically increasing attempt. Legacy envelope-only `claim()` is retained
for compatibility but an acknowledgement without a receipt no longer changes
state. Direct callers should migrate to:

```python
receipt = store.claim_with_receipt(message_id, now=trusted_now)
if receipt is not None:
    # only trusted, separately authorized handler code; not arbitrary input
    # after the required authentication/expiry/authorization revalidation
    result = execute_authorized(receipt.envelope)
    store.acknowledge(receipt.message_id, now=trusted_now, result=result,
                      expected_attempt=receipt.attempt, expected_digest=receipt.digest)
```

For untrusted input use the full gateway, not the store's low-level methods.
The store is a trusted local persistence layer, not a source of authorization.

After restart `recover()` quarantines processing rows as `uncertain`; it does
not automatically requeue them. A handler exception likewise leaves its exact
attempt uncertain. The caller must reconcile the uncertain operation and
first establish that the prior worker is terminated or cannot start/resume,
AND actually verify no effect committed **outside this store** before using
the explicit trusted `retry_uncertain(..., expected_attempt=...,
expected_digest=..., prior_attempt_quiescent=True, no_effect_verified=True,
now=...)` control. It rejects wrong receipts, requires both explicit
assertions, and enforces the bounded attempt budget. Local assertions are
not proof by themselves; the caller must possess that independent
operational evidence. If either fact cannot be established, leave work uncertain.
No stale success/failure can settle a newer claim. A current-state SELECT is
not an external execution fence. A handler already dispatched or about to
start may still run after another connection quarantines its row. Never
requeue based on a momentary observation of no effects while an old worker
can resume. This does not claim exactly-once external side effects, cross-host
worker exclusion, or crash atomicity across external systems.

## Tests

New gateway regression tests run the actual local gateway against temporary
SQLite files and real HMAC authentication. Two independent connections
demonstrate recovery/claim interleaving and stale completion/failure. Controlled
monotonic clock tests demonstrate expiry after claim. Corrupt stored JSON
fails closed without poisoning future transactions. Original direct legacy
recovery tests now explicitly reconcile fixtures known to have no handler
effect, and retain the bounded retry/exhaustion and expired-message rejection
checks. No live GitHub issues, provider credentials, deployment, external
review, or claims of production/independent acceptance.
