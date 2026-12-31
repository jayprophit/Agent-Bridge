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
same digest. The caller must enforce one-time consumption and revocation at
the point of recording acceptance. Directory enrolment, proof of distinct
human operators, independent CI lookup and durable acceptance storage remain
external. An untrusted local database cannot establish a genuine publication.

## HAR-030

Set the programme control `requires_isolation=True` before assigning any
untrusted work. Local hooks cannot supply process isolation, so the task is
blocked before execution. The review validators, action parser and direct
executor also refuse explicit isolation requirements or malformed boolean
flags. Existing programmes default to ordinary execution. The caller is
responsible for classifying workloads. A workspace path guard does not
isolate a process. No isolated runtime is claimed.
