"""Cross-project integration probe: Genesis World -> Agent Bridge -> MAT calculation.

Uses a real MAT HTTP service process and the Agent Bridge Matcalc client. The returned
material density becomes the mass of a body in the Genesis deterministic embodied world.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
import time
import importlib.util

HERE = os.path.dirname(os.path.abspath(__file__))
BRIDGE_ROOT = os.path.dirname(HERE)
sys.path.insert(0, BRIDGE_ROOT)
from integrations.matcalc_client import MatcalcClient  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--token", required=True)
    ap.add_argument("--genesis-root", required=True)
    ap.add_argument("--out", default="mat-genesis-evidence.json")
    args = ap.parse_args()
    world_path = os.path.join(os.path.abspath(args.genesis_root), "genesis_model", "embodied_world.py")
    if not os.path.isfile(world_path):
        raise SystemExit("Genesis embodied_world.py not found")
    spec = importlib.util.spec_from_file_location("genesis_embodied_world", world_path)
    world_mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = world_mod
    spec.loader.exec_module(world_mod)
    EmbodiedWorld = world_mod.EmbodiedWorld

    client = MatcalcClient(args.url, args.token)
    caps = client.capabilities()
    if "cubic_density" not in caps.get("calculations", []):
        raise SystemExit("MAT capabilities missing cubic_density")
    mat_response = client.calculate(
        "cubic_density",
        {"molarMassGPerMol": 28.0855, "latticeAPm": 543.1, "formulaUnits": 8},
        request_id="integration-silicon-density-0001",
    )
    result = mat_response["result"]
    if result.get("evidenceClass") != "calculated" or result.get("experimentalValidation") is not False:
        raise SystemExit("MAT result evidence metadata invalid")
    density = result.get("densityKgM3")
    if not isinstance(density, (int, float)) or not (2300 < density < 2360):
        raise SystemExit("unexpected silicon density: %r" % (density,))
    radius = 0.10  # metres
    volume = (4.0 / 3.0) * math.pi * radius ** 3
    mass_kg = density * volume
    world = EmbodiedWorld(10.0, 10.0, dt=0.05)
    world.add_body("silicon-probe", mass_kg, radius, (2.0, 2.0), max_force_n=0.001)
    world.add_obstacle("target", (4.0, 2.0), 0.25)
    world.step({"silicon-probe": (0.0005, 0.0)})
    sensors = world.read_sensors(max_range_m=5.0)
    probe = sensors["bodies"]["silicon-probe"]
    evidence = {
        "schema": "aetherius.mat-genesis-integration/v1",
        "workflow": "genesis.world->agent_bridge.matcalc_client->mat.matcalc_api",
        "recorded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "mat_request_id": mat_response.get("request_id"),
        "mat_api_version": mat_response.get("api_version"),
        "mat_calculation": "cubic_density",
        "material_model": "diamond-cubic silicon calculated from lattice parameter",
        "density_kg_m3": density,
        "genesis_world_body": {"body_id": "silicon-probe", "radius_m": radius,
                               "volume_m3": volume, "mass_kg": mass_kg},
        "genesis_world_tick": world.tick,
        "genesis_world_sensor_provenance": sensors["provenance"],
        "genesis_world_forward_range_m": probe["range_forward_m"],
        "genesis_world_snapshot_digest": world.snapshot()["digest_sha256"],
        "limitations": ["Calculated values only; not experimentally validated.",
                        "Genesis World sensor readings are simulated, not physical measurements."],
    }
    raw = json.dumps(evidence, sort_keys=True, separators=(",", ":")).encode("utf-8")
    evidence["evidence_digest_sha256"] = hashlib.sha256(raw).hexdigest()
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(evidence, f, indent=2, sort_keys=True)
    print("PASS matcalc_genesis_e2e", evidence["evidence_digest_sha256"])


if __name__ == "__main__":
    main()
