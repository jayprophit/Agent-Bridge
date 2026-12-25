# MAT Matcalc <-> Genesis World integration evidence

Workflow `matcalc-genesis-integration.yml` starts an independent MAT Node service process
(`mat/scripts/matcalc_api.mjs`) authenticated with a per-run bearer token, then runs the
Agent Bridge Python client (`integrations/matcalc_client.py`) to request a calculated silicon
density. That returned property is applied as a body's mass in the Genesis deterministic
embodied-world simulation (`Genesis/genesis_model/embodied_world.py`), and the resulting
simulated sensor snapshot/digests are uploaded as evidence.

Calculated values and simulated sensors are not experimentally validated material data or
physical robotics measurements.
