# Task delegation (v0.7, bounded local contract)

`nodes.TaskDelegator` first makes a local route decision. It does not infer
execution from that decision. Local execution requires an explicitly supplied
caller-side callback returning an exact successful receipt with a result
reference; absent executors are UNAVAILABLE, malformed/exceptional receipts
are UNCERTAIN, and no retry is automatic. Callback receipts are never
independent acceptance or general tool authorization.

The legacy `NodeTransport` stores a detached in-memory fixture request. Its
admission is PENDING, not completed. Exact matching fixture completion is
SIMULATED, never genuine remote execution. Cancellation consumes the pending
fixture and fences any late result. Returned/history objects are detached.
The separately implemented authenticated `HttpNodeTransport` has its own
protocol and qualification; it is not silently substituted for this fixture
interface. No arbitrary remote or actual provider execution is implied.
