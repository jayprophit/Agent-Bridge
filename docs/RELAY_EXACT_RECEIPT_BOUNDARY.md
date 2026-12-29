# Exact relay receipt and bounded foreground poller

This is the existing optional relay route, not the separate Agent-Bridge
Comm service. No remote relay, external model, paid API or deployment is
used by these tests.

## Reproduced baseline defects

An injected local response allowed a persistence callback to mutate a
verified message ID and the worker then acknowledged that other ID.
RelayAdapter emitted a wrong-programme, wrong-digest review with a missing
ID (inventing one from its text). A mismatched submission receipt was
reported successful. RelayClient accepted duplicate JSON keys as successful
responses. The eight new regression methods against the old source failed
with 17 assertion failures and one error before the correction.

## Contract

* RelayClient admits only bounded strict JSON object responses, finite
  numbers, unique keys, actual 2xx HTTP success and valid HTTPS endpoint/
  timeout parameters. It binds report/review submission and ACK receipts
  to the actual requested ID; caller-supplied or malformed identities
  cannot become successful receipts. No transport exception or remote
  error text is echoed. Tokens must contain visible ASCII.
* RelayAdapter verifies programme, role, cycle, message ID, reply binding,
  payload digest, timestamp and size before emitting a detached review.
  Repeated batch IDs, invalid bodies, recognized credential patterns and
  mismatches are held or omitted. No truncated/redacted prefix is hashed
  as a replacement for the original review. No new ID is invented.
* NetworkPoller calls the existing durable callback with an exact detached
  envelope, retains the validated ID outside the callback, rejects mutation,
  and only counts acknowledgement when the response explicitly confirms
  that exact ID and a true boolean. A failed or uncertain response is not
  immediately replayed. The foreground stop event is checked before ACK;
  a zero-check run does no polling, and malformed stop-control state holds.
* The existing caller must still validate and durably deduplicate before
  returning true. Payload hashes and a scoped relay route do not themselves
  authenticate arbitrary compromised servers or confer reviewer authority.
  The regular engine still enforces task, review, owner and publication gates.

## Evidence scope

Eight regression methods use bounded injected synthetic responses and
existing actual disposable loopback protocol tests. The previous
in-memory relay fixture was made faithful to current server envelopes and
receipt shape. Scoped relevance to AI-022 (wrong parameters), AI-025 (failure
recovery), AI-030 (state drift), AI-094 (recognized secret leakage), AI-118
(identity binding) and AI-144 (cancellation). These are narrow engineering
controls, not completion of those canonical requirements or any independent
acceptance. All 450 permanent registry IDs are unchanged.
