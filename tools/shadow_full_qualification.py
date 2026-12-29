"""Opt-in diagnostic shadow qualification; does not replace the full Windows gate."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

ROOT = Path(__file__).resolve().parent.parent
MUTATION_NODES = {
    "tests/test_actions_intake_mutations.py::MutationSensitivity::test_every_mutation_is_caught": "M1F",
    "tests/test_approved_grant_mutations.py::MutationSensitivity::test_every_mutation_is_caught": "M1E",
}
SHARDS = ["intake-a", "intake-b", "intake-c", "approval-and-slow", "ordinary"]
SCHEMA = "agent-bridge.shadow-full-qualification/v1"


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=True).encode()).hexdigest()


def revision():
    def git(*args):
        return subprocess.check_output(["git", "-C", str(ROOT), *args], text=True).strip()
    require(not git("status", "--porcelain", "--untracked-files=no"), "tracked worktree modified")
    return {"revision": git("rev-parse", "HEAD"), "tree": git("rev-parse", "HEAD^{tree}")}


def write(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, sort_keys=True, indent=2)+"\n", encoding="utf-8")


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def mutation_inventory(item):
    module = item.module
    group = MUTATION_NODES[item.nodeid]
    out = []
    for case in module.MUTATIONS:
        label, target, old, new, expected = case
        key = digest([group, label, target, old, new, expected, module.TARGETS])
        out.append({"id":group+":"+key, "node":item.nodeid, "group":group,
                    "label":label, "target":target, "expected":expected,
                    "targets":module.TARGETS})
    require(len({x["id"] for x in out}) == len(out), "duplicate mutation identity")
    require(len({x["label"] for x in out}) == len(out), "duplicate mutation label")
    return out


class Ledger:
    def __init__(self, selection=None, mutation=None):
        self.selection = selection
        self.mutation = mutation
        self.collected = []
        self.mutations = []
        self.reports = {}
        self.executed = []

    def pytest_collection_modifyitems(self, config, items):
        self.collected = [{"node":i.nodeid,"slow":i.get_closest_marker("slow") is not None}
                          for i in items]
        for item in items:
            if item.nodeid in MUTATION_NODES:
                self.mutations.extend(mutation_inventory(item))
                if self.mutation:
                    exact = [x for x in self.mutations if x == self.mutation]
                    require(len(exact) == 1, "mutation manifest mismatch")
                    selected = [m for m in item.module.MUTATIONS if m[0] == self.mutation["label"]]
                    require(len(selected) == 1, "mutation identity not unique")
                    item.module.MUTATIONS = selected
        if self.selection is not None:
            allowed = set(self.selection)
            require(len(allowed) == len(self.selection), "duplicate requested node")
            kept = [i for i in items if i.nodeid in allowed]
            dropped = [i for i in items if i.nodeid not in allowed]
            require({i.nodeid for i in kept} == allowed, "requested node absent")
            config.hook.pytest_deselected(items=dropped)
            items[:] = kept
        self.executed = [i.nodeid for i in items]

    def pytest_runtest_logreport(self, report):
        row = {"phase":report.when,"outcome":report.outcome,
               "subtest":type(report).__name__=="SubtestReport"}
        if report.skipped:
            row["reason"] = str(report.longrepr)
        if hasattr(report,"wasxfail"):
            row["wasxfail"] = str(report.wasxfail)
        self.reports.setdefault(report.nodeid, []).append(row)

    def receipt(self, selected, exit_code):
        require(self.executed == selected, "selection order mismatch")
        require(exit_code == 0, "pytest nonzero")
        validate_receipts(self.reports, selected)
        return self.reports


def validate_receipts(reports, selected, *, mutation=False):
    require(isinstance(reports, dict) and set(reports)==set(selected)
            and len(selected)==len(set(selected)), "executed receipt union mismatch")
    for node, phases in reports.items():
        require(isinstance(phases,list) and phases, "empty test receipt")
        require(all(isinstance(p,dict) and p.get("phase") in ("setup","call","teardown")
                    and type(p.get("subtest")) is bool
                    and p.get("outcome") in ("passed","skipped") for p in phases), "invalid test phase")
        normal = [p for p in phases if not p["subtest"]]
        lifecycle = [p["phase"] for p in normal]
        require(lifecycle in (["setup","call","teardown"],["setup","teardown"]),
                "missing, duplicate or out-of-order lifecycle phase")
        require(all(p.get("reason") for p in phases if p["outcome"]=="skipped"), "unexplained skip")
        if lifecycle==["setup","teardown"]:
            require(normal[0]["outcome"]=="skipped","test neither executed nor explicitly skipped")
        else:
            require(normal[0]["outcome"]=="passed","call recorded after skipped setup")
        if mutation:
            require(lifecycle==["setup","call","teardown"]
                    and all(p["outcome"]=="passed" for p in phases),"outer mutation test skipped or failed")
    return reports


def pytest_run(args, ledger):
    return int(pytest.main([*args,"-q","--no-header","-p","no:cacheprovider"],plugins=[ledger]))


def clean_environment():
    for key in ("M1F_MUTATION_FILTER","M1F_MUTATION_EVIDENCE","M1E_MUTATION_EVIDENCE","PYTEST_ADDOPTS"):
        os.environ.pop(key,None)


def make_plan(out):
    clean_environment()
    ledger = Ledger()
    code = pytest_run(["tests","--collect-only"],ledger)
    require(code==0,"collection failed")
    require(len(ledger.collected)==len({x["node"] for x in ledger.collected}),"duplicate collection")
    require(set(MUTATION_NODES) <= {x["node"] for x in ledger.collected},"mutation loops missing")
    require(len(ledger.mutations)==31 and sum(x["group"]=="M1F" for x in ledger.mutations)==23,
            "mutation catalog changed; review allocation")
    assignments = {name:{"nodes":[],"mutations":[]} for name in SHARDS}
    intake = [x for x in ledger.mutations if x["group"]=="M1F"]
    for shard, cases in zip(SHARDS[:3],(intake[:8],intake[8:16],intake[16:])):
        assignments[shard]["mutations"] = cases
    assignments[SHARDS[3]]["mutations"] = [x for x in ledger.mutations if x["group"]=="M1E"]
    for item in ledger.collected:
        if item["node"] not in MUTATION_NODES:
            assignments[SHARDS[3] if item["slow"] else SHARDS[4]]["nodes"].append(item["node"])
    plan={"schema":SCHEMA,**revision(),"collection":ledger.collected,
          "mutation_catalog":ledger.mutations,"assignments":assignments}
    plan["digest"] = digest(plan)
    write(out,plan)
    validate_plan(plan)
    print("shadow inventory",len(ledger.collected),"pytest nodes;",len(ledger.mutations),"mutation cases")


def validate_plan(plan):
    require(plan.get("schema")==SCHEMA and plan["digest"]==digest({k:v for k,v in plan.items() if k!="digest"}),
            "manifest digest mismatch")
    for k,v in revision().items():
        require(plan[k]==v,"manifest revision mismatch")
    require(set(plan["assignments"])==set(SHARDS),"invalid shard set")
    collected=[x["node"] for x in plan["collection"]]
    require(len(collected)==len(set(collected)) and set(MUTATION_NODES)<=set(collected),
            "duplicate or missing original collection node")
    catalog=plan["mutation_catalog"]
    require(len(catalog)==31 and len({x["id"] for x in catalog})==31
            and sum(x["group"]=="M1F" for x in catalog)==23
            and all(MUTATION_NODES.get(x["node"])==x["group"] and x["id"].startswith(x["group"]+":")
                    and x["label"] and x["target"] and x["expected"] and x["targets"] for x in catalog),
            "invalid original mutation catalog")
    nodes=[n for row in plan["assignments"].values() for n in row["nodes"]]
    cases=[m for row in plan["assignments"].values() for m in row["mutations"]]
    require(len(nodes)==len(set(nodes)) and set(nodes)=={x["node"] for x in plan["collection"]}-set(MUTATION_NODES),
            "ordinary collection union mismatch")
    require(len(cases)==31 and len({x["id"] for x in cases})==31
            and {digest(x) for x in cases}=={digest(x) for x in plan["mutation_catalog"]},
            "mutation collection union mismatch")


def run_nodes(plan, shard, out):
    clean_environment()
    selected=plan["assignments"][shard]["nodes"]
    ledger=Ledger(selection=selected)
    code=pytest_run(["tests"],ledger)
    require(ledger.collected==plan["collection"],"runner collection differs from coordinator")
    require(ledger.mutations==plan["mutation_catalog"],"runner mutation inventory differs")
    # Preserve test ordering from collected manifest.
    reports=ledger.receipt(selected,code)
    write(out,{"nodes":reports,"exit_code":code})


def validate_mutation_evidence_scope(raw, case):
    kinds={"M1F":"M1F-actions-intake-mutations","M1E":"M1E-approved-grant-mutations"}
    require(raw.get("kind")==kinds[case["group"]] and raw.get("targets")==case["targets"]
            and isinstance(raw.get("records"),list) and len(raw["records"])==1,"wrong mutation evidence scope")


def run_case(case, out):
    clean_environment()
    out=Path(out).resolve()
    evidence=out.with_suffix(".mutation.json")
    os.environ[case["group"]+"_MUTATION_EVIDENCE"]=str(evidence)
    ledger=Ledger(selection=[case["node"]],mutation=case)
    code=pytest_run([case["node"]],ledger)
    reports=ledger.receipt([case["node"]],code)
    validate_receipts(reports,[case["node"]],mutation=True)
    raw=read(evidence)
    validate_mutation_evidence_scope(raw,case)
    r=raw["records"][0]
    require(r["mutation"]==case["label"] and r["target"]==case["target"]
            and r["targeted_tests"]==case["expected"],"mutation record identity mismatch")
    require(r["anchor_match_count"]==1 and r["applied"] and r["compiled"]
            and r["returncode"]==1 and r["detected"] and not r["missing_expected_tests"]
            and not r["unexpected_errors_or_skips"],"mutation proof incomplete")
    require(all(any(n.rsplit("::",1)[-1]==e for n in r["failed_tests"]) for e in case["expected"]),
            "mutation required failures absent")
    write(out,{"case":case,"record":r,"evidence_sha256":hashlib.sha256(evidence.read_bytes()).hexdigest(),
               "outer":reports})


def run_shard(plan_path, shard, out):
    plan=read(plan_path)
    validate_plan(plan)
    assigned=plan["assignments"][shard]
    out=Path(out).resolve()
    out.mkdir(parents=True,exist_ok=True)
    start=time.monotonic()
    commands=[]
    if assigned["nodes"]:
        commands.append(["nodes","--plan",str(Path(plan_path).resolve()),"--shard",shard,
                         "--out",str(out/"nodes.json")])
    for case in assigned["mutations"]:
        cid=case["id"].replace(":","-")
        path=out/(cid+".case.json")
        write(path,case)
        commands.append(["case","--case",str(path),"--out",str(out/(cid+".receipt.json"))])
    for command in commands:
        subprocess.run([sys.executable,str(Path(__file__).resolve()),*command],cwd=ROOT,check=True)
    write(out/"shard.json",{"shard":shard,"manifest_digest":plan["digest"],**revision(),
                            "duration_s":round(time.monotonic()-start,3)})


def verify(plan_path, receipts, out):
    plan=read(plan_path)
    validate_plan(plan)
    found_nodes=set()
    found_cases=set()
    skips={}
    durations={}
    for shard in SHARDS:
        root=Path(receipts)/shard
        meta=read(root/"shard.json")
        require(meta["shard"]==shard and meta["manifest_digest"]==plan["digest"],"wrong shard receipt")
        require(all(meta[k]==v for k,v in revision().items()),"shard revision mismatch")
        durations[shard]=meta["duration_s"]
        assignment=plan["assignments"][shard]
        if assignment["nodes"]:
            receipt=read(root/"nodes.json")
            nodes=receipt["nodes"]
            require(receipt["exit_code"]==0,"ordinary node receipt mismatch")
            validate_receipts(nodes,assignment["nodes"])
            require(not found_nodes.intersection(nodes),"duplicate ordinary receipt")
            found_nodes.update(nodes)
            for node, phases in nodes.items():
                reasons=[p.get("reason") for p in phases if p["outcome"]=="skipped"]
                if reasons:
                    require(all(reasons),"unexplained skip")
                    skips[node]=reasons
        expected_files={"shard.json"} | ({"nodes.json"} if assignment["nodes"] else set())
        for case in assignment["mutations"]:
            cid=case["id"].replace(":","-")
            expected_files.update({cid+".case.json",cid+".receipt.json",cid+".receipt.mutation.json"})
            receipt=read(root/(cid+".receipt.json"))
            raw=(root/(cid+".receipt.mutation.json")).read_bytes()
            require(hashlib.sha256(raw).hexdigest()==receipt["evidence_sha256"],"mutation evidence digest mismatch")
            raw_evidence=json.loads(raw)
            validate_mutation_evidence_scope(raw_evidence,case)
            require(read(root/(cid+".case.json"))==case and receipt["case"]==case
                    and raw_evidence["records"]==[receipt["record"]],"mutation receipt identity mismatch")
            validate_receipts(receipt["outer"],[case["node"]],mutation=True)
            r=receipt["record"]
            require(r["mutation"]==case["label"] and r["target"]==case["target"]
                    and r["targeted_tests"]==case["expected"] and r["anchor_match_count"]==1
                    and r["applied"] and r["compiled"] and r["returncode"]==1 and r["detected"]
                    and not r["missing_expected_tests"] and not r["unexpected_errors_or_skips"]
                    and all(any(n.rsplit("::",1)[-1]==e for n in r["failed_tests"]) for e in case["expected"]),
                    "bad mutation receipt")
            require(case["id"] not in found_cases,"duplicate mutation receipt")
            found_cases.add(case["id"])
        require({p.name for p in root.iterdir()}==expected_files,"unexpected/missing shard receipt files")
    require(found_nodes=={x["node"] for x in plan["collection"]}-set(MUTATION_NODES),"final node coverage mismatch")
    require(found_cases=={x["id"] for x in plan["mutation_catalog"]},"final mutation coverage mismatch")
    write(out,{"schema":SCHEMA,**revision(),"manifest_digest":plan["digest"],"ordinary_receipts":len(found_nodes),
               "mutation_receipts":len(found_cases),"skip_reasons":skips,"shard_durations_s":durations,
               "shadow_complete":True,"replacement_gate":False,
               "skip_equivalence_to_unfiltered_gate":"NOT_CLAIMED; compare recorded individual reasons"})


def main():
    os.chdir(ROOT)
    p=argparse.ArgumentParser()
    p.add_argument("mode",choices=["plan","shard","nodes","case","verify"])
    p.add_argument("--plan",type=Path)
    p.add_argument("--shard",choices=SHARDS)
    p.add_argument("--case",type=Path)
    p.add_argument("--receipts",type=Path)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    if a.mode=="plan": make_plan(a.out)
    elif a.mode=="shard": run_shard(a.plan,a.shard,a.out)
    elif a.mode=="nodes": run_nodes(read(a.plan),a.shard,a.out)
    elif a.mode=="case": run_case(read(a.case),a.out)
    else: verify(a.plan,a.receipts,a.out)

if __name__=="__main__":
    main()
