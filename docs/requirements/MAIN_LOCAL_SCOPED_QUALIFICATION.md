# Main local scoped qualification

Sixty-five original canonical requirement IDs have bounded technical evidence
criteria, specified in [MAIN_LOCAL_SCOPED_CRITERIA.json](MAIN_LOCAL_SCOPED_CRITERIA.json).
The existing immutable 450-ID registry and historical dispositions remain
unchanged. This independent local-only package does not replace the broader
canonical inventory or the separate cross-repository pinned criteria in #19/#20.

The evidence runner checks the original ID, validates exact tracked Python
source symbols and unit-test selectors, captures source and test file hashes,
and requires one exact successful test receipt per selector. It rejects an
empty/skipped/mismatched selector. The local tests cover the review parser,
review/task deduplication, checkpoint recovery, synthetic adapter budget gate,
injection hold, owner/publish gate and software stop/pause. Nine additional
criteria cover uncertain local recovery, exact transport receipts, known review
protocol mapping, elapsed signed-time validation, authenticated local identity,
typed handoff digest binding, claim generation settlement, cooperative
cancellation and bounded relay responses. Another ten criteria cover durable
restart state, configured fallback, ordered stage gating, lifecycle prerequisite
checks, explicit independent-verification prerequisite, canonical protocol
registration, versioned owner provenance, local status display, cooperative
pause and typed adapter error receipts. These are partial
technical boundaries, not claims of general AI correctness, physical
actuation, actual expenditure or independent functional acceptance. The
acceptance denominator is not computed.

Run:
```sh
python -m unittest tests.test_main_local_scoped_criteria -v
python tools/qualify_main_local_evidence.py --out evidence/local.json
```

Hosted CI archives the exact source/test binding report. The distinct
cross-repository integration pin checks and post-merge native-platform
prerequisites are not waived by this local qualification.

## Read-only current local evidence coverage

Run `python -m tools.report_local_coverage --out evidence/current-local-coverage.json --csv evidence/current-local-coverage.csv` on a clean checkout. The utility runs the original static inventory and exact local selectors in-process and joins the results only for the same immutable registry, criteria digest, revision and tree. Every original ID remains visible. Counts and coverage percentages identify **IDs with passing local scoped criteria**, not the percentage of the programme completed. Static candidates, old implementation labels, cross-repository receipts and independent acceptance are deliberately not counted. Missing local evidence does not mean a capability is absent. A failed criterion is explicit and a dirty or inconsistent result is rejected. Full and external verification gates remain separate.

Thirteen additional device-domain criteria cover only explicitly synthetic or
mocked local policy/runtime boundaries: unavailable probes, platform/architecture
resolution, eligibility, compute labels and fallback, privacy/trust and recorded
node selection. No actual hardware, device-wide permissions, power savings or
cross-device production execution is inferred.

One additional device criterion binds the registry's detached node descriptors
and immutable ID to actual in-process identity/update tests. This is not
cryptographic device attestation.

Six additional AI/device criteria cover strict synthetic route capability selection,
locally recorded trust ranking, authoritative registry metadata, declared accelerator
backend match, fail-closed privacy and provider selection, and detached local-owner
trust. A route is not authorization, measured device capability or remote execution.

Two additional criteria and three strengthened existing criteria cover honest local
compute catalog selection: no fabricated defaults for an explicitly empty catalog,
remote eligibility only with explicit remote-ok, and no silent CPU substitution
for specialized simulator-only requests. No actual inference, disclosure, or
physical accelerator performance is claimed.

Four additional bounded criteria qualify the local callback receipt and legacy
in-memory transport: no placeholder completion, explicit uncertainty, exact task
identity, and no reopening of a settled or canceled fixture. The actual
authenticated remote adapter is separate; fixture settlement is SIMULATED.

Five new and three strengthened criteria cover preflight dependency graphs,
conservative declared path aliases, detached plans, finite resource catalog and
benchmark observations, and hard same-node RAM/VRAM/GPU requirements. No actual
resource reservation, measured hardware capability or filesystem lock is claimed.

Five added and five strengthened criteria qualify local durable outbound identity,
pre-dispatch declared cost reservation and accounting, unknown adapter effect
containment and programme-cycle report scope. Real provider billing, price
accuracy, authenticated multi-tenant access and independent acceptance remain
separate. Tests use synthetic adapters and a disposable subprocess.

Two additional and six strengthened criteria bind local checkpoint row identity,
sequence, v2 timestamp, cycle scope, atomic configuration and control audit,
finite local lease admission and configured independent route. Historical
checkpoint timestamps are explicitly unbound; local hash chains are not
independent or administrator-proof attestation.

One additional and four strengthened criteria cover local terminal cycle finality,
exact persisted review scope, stale queue-reply rejection, atomic stage audit,
and configured cycle-count limits independent of the old display cache.
This is a local synthetic loop ceiling, not provider or token-budget acceptance.

Four strengthened local criteria bind review route/settled dispatch and body digests,
restrict external clipboard identifiers to hashed receipt names, and preserve
atomic same-programme sent markers and exact prepared files. Owner-attended
clipboard review remains a local handoff, not external reviewer authentication.

Five strengthened local criteria cover exact completion task snapshots, instruction identity,
strict bounded hook receipts, unchanged local controls before dispatch, and explicit
reconciliation rather than automatic republishing after ambiguous or non-green results.
A generated clipboard report can support the exact local task snapshot; free-text
nonempty cycles cannot close. Synthetic test receipts do not prove independent review,
actual remote publication, or generalized atomic authorization across external callbacks.

Three strengthened local criteria cover unambiguous strict review JSON,
exact typed external owner-gate preservation and oversized task refusal,
and scanning surrounding prose rather than only a mapped payload. One
explicit fenced review with ordinary prose remains supported. No general
prompt-injection immunity or reviewer authentication is claimed.

Three strengthened local criteria cover exact manual queue identity and transaction
settlement, including a disposable subprocess interruption after inbound insert,
concurrent two-connection polling, and cross-programme filtering prior to the
200-row limit (SQLite JSON functions). Direct queue poll is non-destructive;
only engine persistence settles the exact manual queue record. No external
adapter delivery, disconnected-device or authenticated reviewer claim.

Four strengthened local criteria cover bounded regular-file snapshots, strict typed
outbox identity, and durable SQLite-before-file receipt markers without deleting
original inbox files. A direct peek does not acknowledge work. A forged marker
without its matching DB row is not completion. An actual disposable subprocess
exit after DB commit is recovered without creating a second inbound record.
These local filesystem/SQLite tests do not prove arbitrary mounted-device durability,
hostile-directory isolation, authenticated remote identity or exactly-once external effects.
