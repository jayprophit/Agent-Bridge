# Engineering communication network v2 (candidate)

## Design

The report, review, ACK and checkpoint are application messages with stable IDs, not git commits.
GitHub remains a private durable fallback and evidence source. A dedicated unmerged private PR can
carry short wake signals if the account's supported webhook is qualified. The independent relay
accepts outbound HTTPS from both Pi and an authorised reviewer. It neither calls an AI provider
nor executes an instruction. Pi's existing programme store, local reviewer validation, security,
independent evidence, owner gates, budget and emergency stop remain authoritative.

- Primary, when provisioned: Pi -> authenticated HTTPS relay <- authorised reviewer, in both
  directions. Both roles make an immediate check at startup, then check every 300 seconds by
  default, with bounded error backoff to 900 seconds. A host app may invoke a check immediately
  on a verified availability event. No claim is made that an iPad app runs in the background
  when iOS suspends it; the scheduler has to be tested on the actual device.
- Fallback: private GitHub labelled issues, event wake comments if a supported subscription actually
  registers, and the pre-existing hourly ChatGPT task. No repeated repository git push/pull is
  required for message transfer. Wake signals contain metadata only, never authority.
- Provider independence: an explicitly authorised OpenAI reviewer may use a supported subscription
  sign-in in an eligible client, or the separately billed API only with explicit budget approval.
  Existing free provider reviewer and owner-attended recovery remain separate, policy-gated paths.
  A model call is not the existing ChatGPT conversation; a remote relay does not wake a consumer
  chat session by itself.

## Direct relay

`python -m engineering_bridge.relay_server --database /private/path/relay.sqlite --programme <programme_id> --port 8765`

Generate **three independent** high-entropy credentials in the authorised host's secret manager:
`ENGINEERING_RELAY_EXECUTOR_TOKEN`, `ENGINEERING_RELAY_REVIEWER_TOKEN`,
`ENGINEERING_RELAY_OWNER_TOKEN`. Never place their values in git, reports, chat, or logs.
Each role has distinct read/write/ACK scope; only owner may cancel. Client uses
`RelayClient(base_url, programme_id, token_env=...)` with its own role credential.
Run the server behind an operator-provisioned HTTPS reverse proxy, restricted to the intended
clients, with request/rate/time quotas and protected, backed-up storage. The built-in server
is loopback-only (not a public TLS server). The store has an explicit 10,000-message capacity
and 400,000-byte request bound; monitor and plan verified archival before capacity is reached.
The status/checkpoint endpoint returns transport metadata, not independent engineering evidence.
Keep the relay disabled until TLS, authentication, backup and actual end-to-end reachability
are independently verified. No new hosting or API costs are authorised here.

The report envelope uses programme_id, cycle_id, message_id, stable idempotency_key, kind, body,
payload_sha256. The payload digest is SHA-256 of Python json.dumps(body, sort_keys=True) encoded
as UTF-8. The review additionally needs reply_to and report_sha256 equal to the report's
payload_sha256. If the report advertises protocol_version the review must match it. The server
retains acknowledged messages for replay detection and rejects stale parent, digest mismatch,
conflicting duplicate, a second distinct review for the same report and cross-role calls.
Review bodies must pass the existing review validation; local Pi verification remains mandatory.
Do not substitute transport digest for a local engineering evidence digest.

A `NetworkPoller` receives as executor (reviews) or reviewer (reports).
Its injected `persist_and_validate(item)` callback must perform local provenance, programme,
current-cycle, latest-parent and evidence checks, persist/process through the existing
authoritative engine (or publish a single deterministic, independently verified review), and
return True only after a durable terminal result. For an accepted review this includes durable
task registration and checkpoint; on crash or uncertainty reconcile the existing engine records
before returning True. Transport ACK occurs only after that confirmation. Stable IDs and the
same authoritative dedupe registry must span all transports; do not run two independent reviewers
for the same report or silently switch reviewer identity. A callback that returns False holds
the message without ACK. A local pause/emergency-stop callback must stop checks and ACKs.
The scheduler and callback must actually be installed in the Pi extension/app or authorised
reviewer host; no implicit background daemon is installed by this candidate.

## GitHub signal and recovery

`wake_signal.make_wake(message_id, issue, digest)` creates an exact metadata-only comment.
After successful report publication/readback, use the existing authorised Pi extension to comment
on the dedicated communications PR; do not edit, merge or close that PR. For qualification use
`make_probe(nonce)`, have Kai independently fetch the source comment and acknowledge the same
nonce, and have Pi fetch/verify the ACK and report the receipt. Do not count a manually generated
ACK as proof of unattended webhook delivery. A failed/uncertain signalling write is reconciled
via readback; do not endlessly retry. The GitHub issue queue and event delivery remain subject
to connector access and rate/availability limits. If a role loses access, fail closed, preserve
the report, and use an already authorised recovery route only.

## Qualification

Run `python -m unittest discover -s tests -p 'test_engineering*.py' -v`.
New tests use genuine SQLite transactions and loopback HTTP, synthetic review bodies, role
credentials generated only for tests, restart, concurrent review reservation, tamper/stale
rejection, cancellation, ACK after durable callback confirmation, polling bounds and signal grammar.
They do not contact a model, install Pi, qualify production TLS or register a ChatGPT webhook.
Three synthetic transport cycles do not equal independent live engineering cycles.
