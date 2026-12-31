# Review decisions and isolation requirements

## HAR-021 and HAR-038

A normal review hook can verify work within the engineering loop. Its reviewer
name cannot grant signed acceptance. The separate read-only method
`EngineeringBridge.verify_task_acceptance` checks a published task, its
requirement, repository, executor, successful CI receipt and evidence digest.
It refuses incomplete stages and explicit simulation flags.

An external authority must resolve the expected repository, commit and Git tree
from a trusted checkout, identify the implementer, select an independent
reviewer and issue a fresh 32-byte challenge. Use lowercase canonical account
IDs, lowercase owner/repository and lowercase hexadecimal Git SHA-1 IDs. Provide
the challenge as 64 hex characters. Use a current, authority-controlled map of
account IDs to raw 32-byte Ed25519 public keys. Never source keys or the expected
target from the submitted decision.

The reviewer inspects the evidence and signs the exact bytes returned by
`ReviewTarget.payload(evidence, "accept")` or the corresponding reject payload.
The v1 format is compact ASCII JSON with sorted keys and no trailing newline.
For a Bridge task the evidence is the UTF-8 encoding of the existing canonical
task evidence object, before publication. Its SHA-256 must equal the stored
task digest. The implementer and reviewer must have distinct identities and
keys. The optional Python cryptography package verifies detached signatures.

Pass the expected target, record bytes, raw 64-byte signature and active keys
to the task method. A successful check returns a stable receipt digest. It
does not update acceptance counts. Rechecking the same decision yields the
same digest.

## Local authority and durable decisions

The trusted host constructs `ReviewRegistry(bridge, owner_public_key)` in
`engineering_bridge.review_registry`. The first open pins the raw owner
public key in the Bridge database. Protect that database and its backups
against unauthorised writes and rollback. All registry tables are versioned
separately. Keep the owner and participant private keys outside Bridge.

1. Verify each participant's identity independently. Obtain the canonical bytes
   from `registry.enrolment(identity, role, public_key)`. The owner and the
   participant each sign those bytes externally. Pass the two detached
   signatures to `registry.enrol`, owner first. Roles are `reviewer` and
   `implementer`. The same identity cannot switch roles.
2. Resolve the expected repository, commit and tree independently. Call
   `registry.issue(task_id, repository=..., commit=..., tree=..., requirement=...,
   implementer=..., reviewer=...)`. Return the challenge, proposed acceptance
   payload and evidence bytes to the assigned reviewer through a trusted channel.
   The default lifetime is ten minutes. A reviewer who declines must not sign.
3. Call `registry.consume(nonce, signature)` to recheck current keys, publication
   and evidence and atomically store the signed decision. A second submission
   fails. Use `registry.current(receipt)` to revalidate before any use.
   Receipt counts are not counts of distinct requirements.
4. The trusted local administrator calls `registry.revoke(identity, public_key)`
   to retire a key. Replacement requires fresh enrolment under a new key.
   Revocation invalidates outstanding challenges and current reliance on old
   decisions while retaining their history.

This local mechanism does not independently resolve GitHub state, establish
human independence, protect against a restored older database or grant
portfolio acceptance. The low-level verifier remains stateless.

## HAR-030 isolated integer jobs

Use the programme control `requires_isolation=True`. The trusted host can supply
`EngineeringBridge(store, isolated_backend=IsolatedWasm(node_path, assignments))`.
Import `IsolatedWasm` and `Workload` from `engineering_bridge.isolated_wasm`.
Use an absolute path to a trusted Node installation and map task IDs to
`Workload(module_bytes, argument, expected_result)`. Only the host assigns
code. Approval, testing, review, security checks and publication remain separate
trusted controls. The isolated execution path never calls the local build hook.

The supported WebAssembly v1 subset has one exported `run(i32) -> i32` function
with no additional locals, no imports, no memory, no tables and a code section
of at most 127 bytes. The fixed Node driver receives bytecode on stdin and
returns a single integer. The child starts with only SystemRoot on Windows and an empty environment elsewhere, in a
temporary directory. The trusted host may set the keyword argument `timeout_s`
from 0.1 to 15 seconds (default 15). The subprocess timeout covers Node startup,
module loading and execution after process creation. Expiry blocks the task
without retry or fallback. Isolation relies on
WebAssembly and the trusted runtime. The Node heap flag is not a system-wide
memory limit. No general Python, shell or container isolation is provided.
Unassigned modules, failed runtime starts, traps and mismatches block the task.
Direct action and inbound review isolation requests remain refused. Existing
programmes default to ordinary execution.
