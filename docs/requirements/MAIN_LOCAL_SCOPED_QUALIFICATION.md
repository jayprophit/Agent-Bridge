# Main local scoped qualification

Seven original canonical requirement IDs have bounded technical evidence
criteria, specified in [MAIN_LOCAL_SCOPED_CRITERIA.json](MAIN_LOCAL_SCOPED_CRITERIA.json).
The existing immutable 450-ID registry and historical dispositions remain
unchanged. This independent local-only package does not replace the broader
canonical inventory or the separate cross-repository pinned criteria in #19/#20.

The evidence runner checks the original ID, validates exact tracked Python
source symbols and unit-test selectors, captures source and test file hashes,
and requires one exact successful test receipt per selector. It rejects an
empty/skipped/mismatched selector. The local tests cover the review parser,
review/task deduplication, checkpoint recovery, synthetic adapter budget gate,
injection hold, owner/publish gate and software stop/pause. These are partial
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
