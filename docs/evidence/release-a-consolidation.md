# Release A consolidation onto qualified main (b615cb4d)

- Base main: `b615cb4d61e55c1889bb5743bcc038054a5b59ba` (PR #7 engineering bridge + PR #8 engineering network v2 merged; CI 52271826096 success).
- Release A candidate source: PR #3 head `5b86db78e898e4dbe69cc09fcf964c018ed5a8e1` (branched from old main `fda42f3f`).
- PR #1 (M1C, `3277c036`) and PR #2 (M1D, `10d100a3`) content is included in PR #3 (verified: every M1C-modified file and every M1D-added file is present in PR #3 with identical content).
- Consolidation method: fresh branch from qualified main; overlay of every file PR #3 added (95) or modified (23) relative to `fda42f3f`, except the two files also modified on main:
  - `tests/test_cross_process_state.py`: PR #3 version plus main's lazy `persist_completed_records` import and cleanup-safe `_snapshot_all` child termination.
  - `tests/test_realtime.py`: PR #3 version plus main's Windows timer-resolution tolerance (non-negative latency with turn_ms >= model_ttft_ms) in the real-clock streaming test.
- No file on main outside those two tests was overwritten: file-content comparison confirmed zero collisions between PR #3 additions and main additions.
- No deletions.
