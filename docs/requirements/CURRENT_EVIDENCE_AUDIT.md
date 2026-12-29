# Current canonical requirement evidence inventory

Run the static audit against a clean, pinned Git checkout:

```sh
python tools/audit_canonical_requirements.py --out evidence/canonical-audit.json --csv evidence/canonical-audit.csv
```

The audit checks all 450 immutable registry IDs against the source manifest
including domain, number and title; it rejects duplicate, omitted or mismatched
IDs. It indexes actual tracked Python class/function definitions (not merely
text matches), explicit evidence path citations, parsed test function counts,
and named historical report candidates. Historical/example and test sources
are distinguished from source-module candidates. Missing citations and
unreadable or unparseable source are reported.

A candidate is **not** proof of functional implementation, an executed test,
a requirement-to-test assertion mapping, cross-device qualification or
independent acceptance. The audit preserves every historical implementation
label but never upgrades it. Functional qualification count is deliberately
null until actual per-requirement acceptance evidence is bound. The 450 source
traceability inventory remains separate from the original 620 estate
requirements and other project denominators.

Baseline at Agent-Bridge main 00d87d193066c7dba6124d9fac93beb2167ad7a5:
450 unique mapped source IDs; 403 registry-only hints, 25 narrative-only,
9 path/report candidates, 13 explicit existing test-file candidates, and 47
items with at least one exact source-symbol candidate. Of 51 historical
SOLVED_V08 labels, four carry only registry design/strategy hints. None of these
counts are current functional acceptance. The generated per-ID JSON and CSV
are retained by the dedicated read-only CI workflow to drive targeted
verification and implementation.
