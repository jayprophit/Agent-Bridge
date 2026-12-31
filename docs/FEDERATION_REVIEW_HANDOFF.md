# Scoped local federation evidence for review

The four-component local rehearsal used a test-only handoff from a completed
Aetherius ONE file-read task, through Hive Mind and Agent-Bridge, into a
signed Bridge review using Comm. This module formalizes the receiving data
boundary without adding an automatic network or approval action.

## Contract

The `aetherius.federation-review-handoff/v1` object carries only narrow
`engineering.file_read` metadata: task/federation IDs, peer/destination
IDs, source protocol, result byte count, SHA-256 content digest, exact
authoritative evidence reference and deterministic handoff digest. It does
not carry raw file content, paths, credentials, review decisions or
publication authorization. Compact sorted UTF-8 canonical JSON (non-finite
values forbidden) is hashed excluding the `handoff_digest` field.

The caller must obtain separately trusted expectations for task identity,
evidence digest and handoff digest from the authoritative local source
export. **Do not get them by copying fields from an unsolicited incoming
handoff.** A self-consistent hash or matching claimed source name is not
authentication. Verification rejects duplicate fields, unknown fields,
invalid types, noncanonical scope, malformed identifiers or digest/identity
mismatch, including a modified object rehashed by the sender.

`attach_review_handoff(bridge.build_report(...), handoff, ...)` returns a
detached report copy, keeps the original report evidence digest in
`base_report_evidence_sha256`, and computes a digest for the composed
report. The attachment explicitly says local reference for review,
not independently accepted or publication authorized. The original tasks,
CI status and other controls are untouched. It sends no message and creates
no tasks. A caller may use the existing Bridge submission path only with
its normal route, authorization and review gates; this function grants none.

## Qualification and limits

Seven deterministic tests cover exact local binding, byte JSON, stale and
tampered references, a self-consistent forged rehash, scope escalation,
strict types and format, duplicate fields, and attachment to an actual
Bridge-generated report without any store mutation. This is a bounded
review-handoff interface, not an authoritative distributed bridge, external
identity proof, independent acceptance, deployment or full autonomous
engineering qualification. Test the jointly pinned exporter and transport
on the exact integrated source before using them as a production path.
