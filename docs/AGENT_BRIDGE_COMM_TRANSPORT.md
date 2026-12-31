# Agent-Bridge ↔ Agent-Bridge-Comm transport (engineering payload v1, signed wire v2)

This opt-in adapter uses the Comm HTTPS API and the existing EngineeringBridge
SQLite authority store. It does not introduce another task store or give the
transport execution, budget, owner-approval or independent acceptance authority.

## Setup

Use a trusted HTTPS service origin. Provision separate scoped Comm agents with
`send/read/ack` and a trusted Comm service signing key. Use a secret manager or
environment variables to supply the bearer token and trusted key; never commit
credentials or use the shared legacy administrator token. Keep signing key
references current on rotation. Specify a private CA only for an intentionally
trusted server. No automatic credential discovery, fallback, redirect, or proxy.

```python
from engineering_bridge.comm_transport import CommClient, CommReviewTransport

# bridge is the existing EngineeringBridge instance, with a persistent store.
client = CommClient("https://your-comm-service.example", identity="pi",
                    token_env="COMM_PI_TOKEN", key_refs={"k0": "COMM_SIGNING_KEY"},
                    signature_version=2)
adapter = CommReviewTransport(bridge.store, programme_id, client, reviewer="kai")
bridge.adapters.register(adapter)
bridge.configure(programme_id, executor="pi",
                 designated_reviewer=adapter.name, reviewer_chain=[adapter.name])
# Existing bridge.run_cycle(...) sends reports and picks up persisted reviews.
# A host can also call adapter.poll_once() and inspect its receipt without execution.
```

Reports travel as `REPORT` acts with a signed payload containing
`schema=agent-bridge.engineering/v1`, `message_id`, `programme_id`, `cycle_id`,
`report_sha256`, and `body`. A reviewer uses its own scoped credential to
receive and verify the report. Responses are `RESPOND` acts with the same
schema, a distinct stable message ID, the exact cycle, `reply_to` (report ID),
`report_sha256` (report body digest), and a normal EngineeringBridge review
object in `body` that repeats `report_sha256`. Comm correlation is the
programme ID, and dedupe key is the signed payload's message ID.
The engineering payload schema remains v1. Signed **wire v2** is a separate
explicit configuration on both clients and requires the Comm schema-4
candidate (PR #61; pinned dependency below). It binds outer message identity,
expiry, version and signing key in the HMAC; an optional finite expiry is
supported. V2 clients reject downgraded or expired traffic and require the
service send receipt to confirm the version and expiry. Legacy v1 is still the
default for existing callers, but does not support signed expiry or fenced ACK;
use the explicit v2 configuration for the new integration.

The receiver independently checks the payload digest, HMAC, trusted key ID,
service revocation result, exact sender/recipient, and signed identity binding.
Then in the authoritative BridgeStore transaction it checks the programme,
designated adapter, existing cycle's current report ID/digest, review schema,
and inserts the inbound record and dedupe row atomically. Only a committed
exact record permits ACK. In v2 the ACK names the exact verified signature,
preventing acknowledgement of a replacement row between persistence and ACK.
A lost ACK can replay the identical durable record
after restart; a conflicting message is held. ACK is transport receipt only.

## Qualification and remaining boundaries

The integration test starts the real Comm service over loopback TLS, provisions
three separate synthetic scoped agents, and uses two actual SQLite database files.
It tests report and reply exchange, restart after a committed but unacknowledged
review, replay and local validation, wrong CA/credentials/sender/digest, message
ID transplant, storage failure, key revocation, conflicting replay, pause,
designation changes, signed expiry/downgrade, and an actual replacement-race
negative control. A three-cycle test completes report/review exchanges through
real TLS and two durable SQLite stores with synthetic reviewers. It does not
qualify three independent or real Pi/Kai engineering cycles.
Run against an explicitly pinned sibling Comm checkout:

```sh
AGENT_BRIDGE_COMM_CHECKOUT=/path/to/pinned/comm python -m unittest discover -s tests -p test_engineering_comm_transport.py -v
```

Without that checkout the real integration cases explicitly skip; the
configuration guard test still runs. This does not qualify actual Pi/Kai
service credentials, public deployment, production scheduling/availability,
large backlog pagination, physical devices, or execution-side-effect recovery.
The existing engine owns processing after receipt; transport ACK is not evidence
of completed review, independent acceptance, or task execution. The receiver
must not share a service signing key with an untrusted party; this is a trusted
service HMAC design, not end-to-end agent signatures.

Baseline Comm v2 commit: `e89d145a3b2210d8fb37a2885c363624609ec5a2` (PR #61 merged and post-merge verified; exact tree `e97b30fe601217d0d5675457a2098b88317e7f9d`). The previous tested Comm candidate had this same tree. No production dependency cutover until the current Bridge merge tree also qualifies.

## Bounded unattended polling (candidate v2 extension)

For Comm PR #62 and later compatible servers, explicitly configure
`signature_version=2, paged_inbox=True` on the polling client. This enables the
read-only `/api/inbox-page` endpoint. A deployment that still runs only the old
API should leave `paged_inbox=False`; opting into bounded mode without the
endpoint fails closed, without falling back to an unbounded response.

The service limits each response to 20 rows/1.5 MB and freezes a sweep highwater
so continuous new arrivals cannot postpone the next sweep indefinitely. The
adapter persists a cursor in the existing BridgeStore, scoped to service origin,
programme, executor identity and reviewer. An exact compare-and-swap with a
monotonic generation fences a slower concurrent poll, including when a sweep
wraps. Every completed page advances past held rows; at the end the cursor resets
to zero and those rows are revisited. Unreadable sequence markers are held
without acknowledgements. After crash or lost ACK, the existing exact
durability/dedupe/signature boundary still applies.

In bounded mode `held` counts attempted but unacknowledged rows in the page, not
the size of the unseen backlog. `more_pending` means more rows in that bounded
sweep; `MORE` means a successful page with further work. A malformed page or
malformed durable cursor is held/unavailable rather than guessed or advanced.

Cross-repository qualification covers 25 held rows before a valid review,
restart mid-sweep, new arrivals beyond fixed highwater, large Unicode pages,
unreadable markers, cursor corruption and stale compare-and-swap. All tested
messages are synthetic in disposable SQLite stores over loopback TLS.
This does not establish production operation or independent AI acceptance.

Pinned Comm paging candidate: `2370536b75f28bacc5e344c4e87ff8c3a8be47b3` (PR #62, tree `714aee361db129367dbb61898157fafb4780f49a`). The
paired Bridge change depends on both Bridge #21 and qualified Comm #62.
