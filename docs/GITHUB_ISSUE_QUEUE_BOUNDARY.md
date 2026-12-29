# GitHub issue queue: bounded identity and failure handling

This is a legacy GitHub Issues transport, distinct from the authenticated
Agent-Bridge-Comm service. It may be useful for the Pi fallback, but GitHub issue
labels and body markers are **not** independent reviewer authentication. The
authoritative validation, review binding, policy, publication and budget gates
remain mandatory. No live GitHub issue mutation is needed to run these tests.

The previous fallback treated failed or malformed reads as an empty queue,
allowing a false no-op acknowledgment, duplicate report creation or a duplicate
control issue. It also searched only the first 100 issues and matched markers
anywhere in the body.

* Enumerate bounded pages (100 issues per page, at most 20), use only the
  configured API path, and fail closed on transport, invalid response,
  repeated issue number or incomplete scan. Do not follow redirect URLs.
* A strict leading identity marker must agree with the fenced JSON message
  ID. A retry searches open and closed history and compares the normalized
  JSON payload; conflicting or ambiguous identities are rejected.
* Label and close acknowledgments are bound to the exact issue number. A
  genuine failed label does not trigger a close. No-op means a completed
  open-issue scan found no matching active issue, not evidence of a new ACK.
* Transport diagnostics do not include raw exception strings or credentials.
  The adapter's existing list-returning poll method reports the separate
  last_poll_status, including UNAVAILABLE for an unsuccessful read.
* A per-client lock serializes mutation sequences within one process.
  Cross-host GitHub issue creation still lacks a transactional uniqueness
  guarantee, and a timeout after a remote mutation can require reconciliation.
  The signed Comm service is the preferred bounded online path.

## Qualification

Run the deterministic, offline REST contract tests and the real loopback
redirect test:
```sh
python -m unittest tests.test_engineering_github_queue_fail_closed -v
python -m unittest discover -s tests -p 'test_engineering*.py' -v
```

Do not claim live GitHub API connectivity, independent acceptance, distributed
exactly-once execution, or complete Agent Bridge/Comm qualification from these
tests.
