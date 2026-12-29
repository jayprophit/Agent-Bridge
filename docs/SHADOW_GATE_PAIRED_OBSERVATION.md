# Private proposed same-source shadow comparison

The prior two native Windows shadow qualifications passed, but the prior
unfiltered full suites did not collect every node's explicit skip reason.
Runtime and matching total counts are not proof of equivalent outcomes. This
private patch extends the *optional* shadow workflow, not the required
unfiltered gate. No full gate or existing production workflow is replaced.

The pair uses the exact same Git revision/tree, unchanged original pytest test
selection and original 31 mutation definitions. The unfiltered reference
uses the existing `Ledger` without any selection or mutation override; both
original mutation loops run in their entirety with their existing optional
per-mutation evidence output enabled. The shadow side remains catalog
partitioned and uses the strict receipt verifier. Both side artifacts must
be accepted before comparison. A runtime fingerprint checks OS version,
architecture, Python version, lockfile hash and a sorted installed
distribution name/version digest (not installed binary attestation).
No credentials or environment variable values are recorded.

A comparison succeeds only if:

- exact source, tree, inventory/case catalog, runtime fingerprint and
  required reference/shadow job identities agree;
- all original ordinary node lifecycle reports are equal, including
  skip reasons and xfail fields, with no missing/extra nodes;
- each split mutation loop has the matching ordinary lifecycle reports and
  exact aggregate subtest reports of the unfiltered loop;
- all 31 original cases have valid mutation evidence with the same exact
  semantic proof fields (target, expected failures, actual failed nodes,
  compile, single anchor, return code, detection and no unexpected errors or
  skips); transient scratch paths and durations are not proof fields.

The result records one observed matched pair, not equivalence across future
code/tests, runners or installed binaries. The `replacement_gate` field is
always false. Existing required full CI stays unchanged. The extra reference
job may be run on the qualification PR or via an explicit manual
`pair_reference` request. It adds runtime deliberately for forensic proof;
not part of the intended fast path after a later separately qualified gate
decision.

Local positive and adverse controls use synthetic tiny receipts to prove
missing IDs, changed skip reasons, missing mutation receipts and wrong
runtime fingerprints are rejected. Actual native paired run is still
required; do not label this private patch a completed matched qualification.
