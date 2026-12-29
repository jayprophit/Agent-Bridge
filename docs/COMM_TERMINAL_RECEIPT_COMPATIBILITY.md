# Comm send receipts: live delivery versus terminal idempotency

The transport is not independent engineering acceptance. Its authenticated
HTTP response can describe an existing message rather than a newly queued one.

On actual local TLS and SQLite, the prior client returned true for an exact
duplicate whose message had reached the dead-letter state. The paired proposed
Comm v7 service also returns a successful HTTP duplicate receipt for a retained
expired message; the old client incorrectly considered that delivery success.

The client now requires the exact ID, negotiated signature version, expiry,
boolean duplicate and retention markers, and a supported transport state.
A fresh receipt must be queued. An existing queued/delivering/delivered receipt
is valid only while a requested expiry is current. An exact acknowledged
duplicate (including a retained terminal identity) is a historical transport
receipt, not evidence of reviewer approval or a new invocation. Dead, expired,
unknown, malformed, contradictory and unacknowledged elapsed receipts fail
closed. Legacy v1 receipts without an explicit version remain supported.

New actual loopback and receipt-shape tests run with the current authorized
Comm v2-compatible server (canonical #61), and separately with the proposed
private retention v7 tree. These are local compatibility proofs. Fresh hosted
checks must use explicit canonical pins after separate owner-approved merges.
