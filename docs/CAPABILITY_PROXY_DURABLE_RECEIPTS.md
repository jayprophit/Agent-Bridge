# Capability proxy durable receipts

The existing Agent-Bridge proxy is a narrow authenticated, loopback-only
transport to a configured Ergynth capability service. It has no authority to
accept a task, claim independent verification, or decide whether an uncertain
external effect occurred.

## Request and receipt

Use `POST /v1/capability/engineering.<operation>` with the scoped bearer
credential, and a JSON object containing `payload` (an object), a stable
`idempotency_key`, and optional `task_id`, `agent_id`, `correlation_id`.
The capability and key select a global record; the record is bound to the
entire canonical upstream body and authenticated caller (credential-derived
HMAC, not the caller's claimed agent ID). A different caller or task/agent/body
cannot retrieve or replace the result. The claimed agent ID is attribution,
not authentication.

For recovery use `POST /v1/receipt/engineering.<operation>` with the same
credential and exact request identity. It is read-only with respect to the
upstream: it cannot send or re-execute the capability.

* 200 with `duplicate_suppressed=true`: exact recorded transport result.
  Inspect `ok`, structured result and evidence; transport success is not
  engineering acceptance.
* 409 `reconcile_required`: previous dispatch may have performed an effect
  before failing, timing out or being interrupted. Do not re-execute under
  a new key merely to bypass the hold.
* 409 `conflict`: identity does not match the established record.
* 404 `receipt_not_found`: no record in the current intact ledger. This
  is not a proof that an independent system did not perform an effect.

Every non-200 upstream outcome is conservatively uncertain. Historical
records missing the full caller/request binding are held rather than
silently reused. Credential rotation may require reconciliation; no
unverified migration grants access to the previous caller's result.

## Durability and qualification

All proxy instances must use the same canonical local state location and
filesystem supporting advisory file locking and atomic rename. The JSON
ledger, `.lock` sidecar and `.initialized` marker form a preserved unit.
Never delete them to recover service. Startup fails closed if an initialized
ledger is missing or corrupted. Atomic writes flush file contents, and on
POSIX flush the containing directory. A cross-process lock serializes
read/modify/write around dispatch reservations and result receipts without
holding the lock across network I/O. A lost/ambiguous upstream call remains
reserved; only a known pre-dispatch overload can release its reservation.
These are local-filesystem guarantees, not distributed exactly-once execution
or proof against an administrator deliberately replacing all state.

The qualification suite tests actual independent proxy processes, real HTTP
responses following a recorded file effect, restart, scoped caller isolation,
full request binding, missing/corrupt ledger, and read-only receipt behavior.
An opt-in integration test launches the actual pinned Ergynth capability
service and applies one bounded edit to a temporary workspace, verifies the
actual change and durable evidence receipt, and proves that repeated
receipt/read requests do not invoke the effect again.

Run with `ERGYNTH_CHECKOUT` pointing to a trusted pinned sibling checkout:

```sh
python -m unittest tests.test_capability_proxy tests.test_capability_proxy_ergynth -v
```

Actual production credentials, distributed file locking, and independent
reconciliation of an unknown upstream outcome remain separate qualifications.
