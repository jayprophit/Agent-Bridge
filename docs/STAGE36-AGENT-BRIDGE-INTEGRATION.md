# Stage 36 — Agent Bridge cross-repository contract + MAT/Genesis integration

Base canonical commit: `67f25ad9fc68426f3bdb93e11477757308e3a080`.

## Delivered

- `integrations/matcalc_client.py`: authenticated stdlib client for the MAT Matcalc HTTP API (bearer token, timeout, error sanitisation, evidence metadata checks).
- `integrations/matcalc_genesis_e2e.py`: real cross-project probe running a MAT Node service process, invoking a calculated silicon density through the Agent Bridge client, applying it as mass in Genesis `EmbodiedWorld`, stepping the deterministic simulation and emitting hash-bound evidence. Calculated/simulated classifications remain explicit.
- `integrations/repository_contract.py`: versioned (`aetherius.repository-contract/v1`) HMAC-signed request/response envelopes over real HTTP loopback, with timestamp window, nonce replay guard, body-size bounds, timeout and evidence digests. Supports authenticated cross-repository transport; it does not duplicate domain authority.
- Tests: `test_matcalc_client.py` (real local HTTP server), `test_repository_contract.py` (real HTTP signed transport, auth/unknown/handler failures, replay/tamper guards, timeout), and CI workflow `matcalc-genesis-integration.yml` that materialises pinned MAT/Genesis commits, executes real Node unit tests and real MAT service + Genesis world integration and uploads evidence.

## Limitations

The MAT/Genesis probe currently covers MAT + Agent Bridge + Genesis; wiring Aetherius OS and Aetherius ONE endpoints onto the signed repository contract remains integration work. No independent acceptance verdict is claimed.
