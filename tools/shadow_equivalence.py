"""Opt-in diagnostic same-source full/shadow evidence comparison.

This module never replaces a required gate. A successful comparison describes
one matched pair of observed executions only, not future-run equivalence.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import sys
import time

from tools import shadow_full_qualification as shadow

SCHEMA = "agent-bridge.shadow-equivalence/v1"
PROOF_FIELDS = (
    "mutation", "target", "targeted_tests", "anchor_match_count", "applied",
    "compiled", "returncode", "detected", "missing_expected_tests",
    "unexpected_errors_or_skips", "failed_tests",
)
KINDS = {"M1F": "M1F-actions-intake-mutations", "M1E": "M1E-approved-grant-mutations"}


def environment_identity():
    """Bound runtime identity without exporting environment variable values."""
    distributions = sorted(
        [(d.metadata.get("Name", "").lower(), d.version)
         for d in importlib.metadata.distributions()]
    )
    return {
        "platform": sys.platform,
        "platform_version": platform.version(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "lock_sha256": hashlib.sha256((shadow.ROOT/"requirements-lock.txt").read_bytes()).hexdigest(),
        "installed_distributions_digest": shadow.digest(distributions),
    }


def assert_environment(plan):
    shadow.require(plan.get("equivalence_environment") == environment_identity(),
                   "paired-run environment fingerprint mismatch")


def make_plan(out):
    shadow.make_plan(out)
    plan = shadow.read(out)
    plan.pop("digest")
    plan["equivalence_environment"] = environment_identity()
    plan["digest"] = shadow.digest(plan)
    shadow.write(out, plan)
    shadow.validate_plan(plan)


def run_shadow_shard(plan_path, shard, out):
    """Bind actual shard runtime identity before and after the legacy shadow runner."""
    plan = shadow.read(plan_path)
    shadow.validate_plan(plan)
    assert_environment(plan)
    shadow.run_shard(plan_path,shard,out)
    assert_environment(plan)
    meta_path=Path(out)/"shard.json"
    meta=shadow.read(meta_path)
    meta["equivalence_environment"]=environment_identity()
    shadow.write(meta_path,meta)


def validate_mutation_record(record, case):
    shadow.require(all(k in record for k in PROOF_FIELDS), "incomplete mutation proof fields")
    shadow.require(
        record["mutation"] == case["label"]
        and record["target"] == case["target"]
        and record["targeted_tests"] == case["expected"]
        and type(record["anchor_match_count"]) is int and record["anchor_match_count"] == 1
        and record["applied"] is True and record["compiled"] is True
        and type(record["returncode"]) is int and record["returncode"] == 1
        and record["detected"] is True
        and record["missing_expected_tests"] == []
        and record["unexpected_errors_or_skips"] == []
        and type(record["failed_tests"]) is list
        and len(record["failed_tests"]) == len(set(record["failed_tests"]))
        and all(any(n.rsplit("::", 1)[-1] == e for n in record["failed_tests"])
                for e in case["expected"]),
        "mutation proof does not meet original catalog",
    )
    return {k: record[k] for k in PROOF_FIELDS}


def catalog_records(raw_groups, catalog):
    mapped = {}
    for group, kind in KINDS.items():
        cases = [c for c in catalog if c["group"] == group]
        raw = raw_groups[group]
        shadow.require(raw.get("kind") == kind and cases and raw.get("targets") == cases[0]["targets"],
                       "unfiltered raw mutation group/target mismatch")
        records = raw.get("records")
        shadow.require(type(records) is list and len(records) == len(cases),
                       "unfiltered mutation proof count mismatch")
        for case, record in zip(cases, records):
            shadow.require(case["id"] not in mapped and type(record) is dict,
                           "duplicate or malformed unfiltered mutation proof")
            mapped[case["id"]] = validate_mutation_record(record, case)
    shadow.require(set(mapped) == {c["id"] for c in catalog}, "unfiltered mutation union mismatch")
    return mapped


def capture_monolithic(plan_path, out):
    """Run the unfiltered suite with observational receipts and all mutations."""
    plan = shadow.read(plan_path)
    shadow.validate_plan(plan)
    assert_environment(plan)
    directory = Path(out).resolve()
    directory.mkdir(parents=True, exist_ok=False)
    start = time.monotonic()
    shadow.clean_environment()
    for group in KINDS:
        os.environ[group+"_MUTATION_EVIDENCE"] = str(directory/(group+".json"))
    try:
        ledger = shadow.Ledger()
        code = shadow.pytest_run(["tests"], ledger)
    finally:
        for group in KINDS:
            os.environ.pop(group+"_MUTATION_EVIDENCE", None)
    shadow.require(ledger.collected == plan["collection"], "unfiltered collection differs from plan")
    shadow.require(ledger.mutations == plan["mutation_catalog"], "unfiltered catalog differs from plan")
    nodes = [x["node"] for x in plan["collection"]]
    reports = ledger.receipt(nodes, code)
    for node in shadow.MUTATION_NODES:
        shadow.validate_receipts({node: reports[node]}, [node], mutation=True)
    raw = {g: shadow.read(directory/(g+".json")) for g in KINDS}
    catalog_records(raw, plan["mutation_catalog"])
    shadow.validate_plan(plan)
    assert_environment(plan)
    meta = {"schema": SCHEMA, **shadow.revision(), "manifest_digest": plan["digest"],
            "environment": environment_identity(), "exit_code": code,
            "nodes": reports, "collection":ledger.collected,"mutation_catalog":ledger.mutations,
            "raw_sha256": {g:hashlib.sha256((directory/(g+".json")).read_bytes()).hexdigest()
                           for g in KINDS},
            "duration_s": round(time.monotonic()-start,3)}
    shadow.write(directory/"monolithic.json",meta)


def compare_phase_receipts(monolithic, shadow_nodes, shadow_mutations, plan):
    expected = [x["node"] for x in plan["collection"]]
    shadow.validate_receipts(monolithic, expected)
    ordinary = set(expected)-set(shadow.MUTATION_NODES)
    shadow.require(set(shadow_nodes) == ordinary, "paired ordinary union mismatch")
    shadow.validate_receipts(shadow_nodes, sorted(ordinary))
    mismatches = [n for n in sorted(ordinary) if monolithic[n] != shadow_nodes[n]]
    shadow.require(not mismatches, "ordinary lifecycle/skip-reason mismatch: " + str(mismatches[:10]))
    catalog = plan["mutation_catalog"]
    shadow.require(set(shadow_mutations) == {c["id"] for c in catalog},
                   "paired mutation outer union mismatch")
    for node in shadow.MUTATION_NODES:
        full = monolithic[node]
        shadow.validate_receipts({node: full}, [node], mutation=True)
        cases = [c for c in catalog if c["node"] == node]
        subreports = []
        for case in cases:
            outer = shadow_mutations[case["id"]]
            shadow.validate_receipts({node:outer}, [node], mutation=True)
            shadow.require([p for p in outer if not p["subtest"]]==[p for p in full if not p["subtest"]],
                           "paired mutation lifecycle mismatch")
            subreports.extend(p for p in outer if p["subtest"])
        shadow.require(subreports == [p for p in full if p["subtest"]],
                       "paired mutation subtest report mismatch")


def compare(plan_path, monolithic_path, shadow_path, out):
    plan = shadow.read(plan_path)
    shadow.validate_plan(plan)
    assert_environment(plan)
    directory = Path(monolithic_path)
    monolithic = shadow.read(directory/"monolithic.json")
    shadow.require(monolithic.get("schema")==SCHEMA and monolithic.get("exit_code")==0,
                   "missing successful unfiltered receipt")
    shadow.require(monolithic.get("manifest_digest")==plan["digest"]
                   and monolithic.get("environment")==plan["equivalence_environment"]
                   and all(monolithic.get(k)==v for k,v in shadow.revision().items())
                   and monolithic.get("collection")==plan["collection"]
                   and monolithic.get("mutation_catalog")==plan["mutation_catalog"],
                   "unfiltered manifest, source or environment mismatch")
    raw = {}
    for group in KINDS:
        raw_path = directory/(group+".json")
        shadow.require(hashlib.sha256(raw_path.read_bytes()).hexdigest()==monolithic["raw_sha256"][group],
                       "unfiltered raw mutation evidence digest mismatch")
        raw[group]=shadow.read(raw_path)
    full_proofs=catalog_records(raw,plan["mutation_catalog"])
    # Validate all shard proof files first, independently of the merged comparison.
    out=Path(out)
    shadow_result=out.with_suffix(".shadow.json")
    shadow.verify(plan_path,shadow_path,shadow_result)
    split_nodes={}
    split_proofs={}
    split_outer={}
    for shard in shadow.SHARDS:
        folder=Path(shadow_path)/shard
        assignment=plan["assignments"][shard]
        shadow.require(shadow.read(folder/"shard.json").get("equivalence_environment")
                       ==plan["equivalence_environment"],"shadow shard environment fingerprint mismatch")
        if assignment["nodes"]:
            split_nodes.update(shadow.read(folder/"nodes.json")["nodes"])
        for case in assignment["mutations"]:
            receipt=shadow.read(folder/(case["id"].replace(":","-")+".receipt.json"))
            split_proofs[case["id"]]=validate_mutation_record(receipt["record"],case)
            split_outer[case["id"]]=receipt["outer"][case["node"]]
    compare_phase_receipts(monolithic["nodes"],split_nodes,split_outer,plan)
    shadow.require(full_proofs==split_proofs,"paired mutation proof field mismatch")
    summary=shadow.read(shadow_result)
    shadow.write(out,{"schema":SCHEMA,**shadow.revision(),"manifest_digest":plan["digest"],
                      "environment":environment_identity(),"ordinary_receipts":len(split_nodes),
                      "mutation_receipts":len(split_proofs),"skip_reasons":summary["skip_reasons"],
                      "unfiltered_duration_s":monolithic["duration_s"],
                      "longest_shadow_shard_s":max(summary["shard_durations_s"].values()),
                      "matched_pair":True,"replacement_gate":False,
                      "scope":"Exact observed source/runtime pair, not future-run equivalence or required-gate replacement."})


def main():
    os.chdir(shadow.ROOT)
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=["plan","assert-environment","shard","full","compare"])
    parser.add_argument("--plan",type=Path)
    parser.add_argument("--monolithic",type=Path)
    parser.add_argument("--shadow",type=Path)
    parser.add_argument("--shard",choices=shadow.SHARDS)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    if args.mode=="plan":make_plan(args.out)
    elif args.mode=="assert-environment":assert_environment(shadow.read(args.plan))
    elif args.mode=="shard":run_shadow_shard(args.plan,args.shard,args.out)
    elif args.mode=="full":capture_monolithic(args.plan,args.out)
    else:compare(args.plan,args.monolithic,args.shadow,args.out)


if __name__=="__main__":
    main()
