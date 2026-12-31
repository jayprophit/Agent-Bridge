#!/usr/bin/env python3
"""Current-revision local evidence coverage, not programme completion."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path
import subprocess

from tools.audit_canonical_requirements import audit
from tools.qualify_main_local_evidence import CRITERIA, run

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_IDS = {f"{domain}-{n:03d}" for domain in ("AI", "DEV", "PHY") for n in range(1,151)}


def _git(root, *args):
    return subprocess.check_output(["git","-C",str(root),*args],text=True).strip()


def _identity(root):
    if _git(root,"status","--porcelain","--untracked-files=no"):
        raise ValueError("tracked worktree must be clean")
    return _git(root,"rev-parse","HEAD"),_git(root,"rev-parse","HEAD^{tree}")


def _merge(static, scoped, criteria, *, revision, tree, criteria_hash, expected_ids=EXPECTED_IDS):
    """Join current in-process results; never interpret historical labels as passes."""
    if (static.get("schema") != "agent-bridge.canonical-static-evidence-audit/v1"
            or scoped.get("schema") != "agent-bridge.main-local-scoped-qualification/v1"
            or static.get("git_revision") != revision or scoped.get("revision") != revision
            or scoped.get("tree") != tree
            or static.get("tracked_worktree_modified") is not False
            or scoped.get("tracked_modified") is not False
            or static.get("registry_sha256") != scoped.get("registry_sha256")
            or scoped.get("criteria_sha256") != criteria_hash
            or scoped.get("complete_requirement_acceptance") is not None):
        raise ValueError("inconsistent local evidence identity or acceptance boundary")
    entries=static["requirements"]
    ids=[r["problem_id"] for r in entries]
    if len(ids)!=len(set(ids)) or set(ids)!=set(expected_ids):
        raise ValueError("incomplete or duplicated original requirement registry")
    names={r["id"]:r for r in criteria}
    if len(names)!=len(criteria):
        raise ValueError("duplicate criterion definitions")
    results=scoped["results"]
    if len(results)!=len(names) or {r["criterion_id"] for r in results}!=set(names):
        raise ValueError("missing or duplicated criterion results")
    bindings={i:[] for i in ids}
    for result in results:
        criterion=names[result["criterion_id"]]
        rid=result["requirement_id"]
        if (rid not in bindings or rid!=criterion["requirement_id"]
                or result.get("statement")!=criterion["statement"]
                or result.get("boundary")!=criterion["boundary"]
                or result.get("independent_acceptance")!="NOT_CLAIMED"
                or type(result.get("scoped_passed")) is not bool):
            raise ValueError("criterion identity or scope mismatch")
        checks=result["test_results"]
        if ([r["selector"] for r in checks]!=criterion["tests"]
                or not checks or len({r["selector"] for r in checks})!=len(checks)
                or any(type(c.get("passed")) is not bool for c in checks)):
            raise ValueError("exact test selector evidence mismatch")
        pass_checks=all(c["passed"] is True and type(c["tests_run"]) is int and c["tests_run"]==1
                        and c["errors"]==c["failures"]==c["skips"]==0 for c in checks)
        if pass_checks != result["scoped_passed"]:
            raise ValueError("criterion pass inconsistent with exact test receipts")
        bindings[rid].append({"criterion_id":result["criterion_id"],"passed":pass_checks,
                              "test_receipts":len(checks)})
    rows=[]
    for r in sorted(entries,key=lambda row:row["problem_id"]):
        evidence=bindings[r["problem_id"]]
        passed=sum(c["passed"] for c in evidence)
        failed=len(evidence)-passed
        status=("PARTIAL_PASS_WITH_FAILED_CRITERIA" if passed and failed else
                "PARTIAL_LOCAL_SCOPED_EVIDENCE" if passed else
                "LOCAL_CRITERIA_FAILED" if failed else "NO_CURRENT_LOCAL_SCOPED_EVIDENCE")
        rows.append({"problem_id":r["problem_id"],"title":r["title"],
                     "historical_status":r["historical_implementation_status"],
                     "static_category":r["evidence_category"],
                     "source_symbol_candidate":r["has_source_symbol_candidate"],
                     "local_evidence_status":status,"criteria_passed":passed,"criteria_failed":failed,
                     "criteria":evidence,"complete_acceptance":"NOT_MEASURED"})
    def summarize(part):
        n=len(part)
        covered=sum(r["criteria_passed"]>0 for r in part)
        return {"registered_ids":n,"ids_with_passing_local_criteria":covered,
                "ids_without_passing_local_criteria":n-covered,
                "ids_with_failed_local_criteria":sum(r["criteria_failed"]>0 for r in part),
                "ids_without_any_local_criteria":sum(not r["criteria"] for r in part),
                "criteria_passed":sum(r["criteria_passed"] for r in part),
                "criteria_failed":sum(r["criteria_failed"] for r in part),
                "exact_test_receipts":sum(c["test_receipts"] for r in part for c in r["criteria"]),
                "local_scoped_evidence_coverage_percent":round(100*covered/n,2) if n else None,
                "complete_requirement_acceptance_count":None}
    summary=summarize(rows)
    if (summary["criteria_passed"]!=scoped["criteria_passed"]
            or len(results)!=scoped["criteria_total"]
            or summary["ids_with_passing_local_criteria"]!=scoped["requirements_with_partial_scoped_evidence"]):
        raise ValueError("inconsistent local evidence aggregate counts")
    return {"schema":"agent-bridge.current-local-evidence-coverage/v1","revision":revision,"tree":tree,
            "registry_sha256":static["registry_sha256"],"criteria_sha256":criteria_hash,
            "scope":"Current local test evidence only; not functional acceptance or whole-project progress.",
            "not_counted":["historical status","static symbol candidates","cross-repository qualification","independent acceptance"],
            "summary":summary,
            "domains":{p:summarize([r for r in rows if r["problem_id"].startswith(p+"-")])
                       for p in ("AI","DEV","PHY")},
            "requirements":rows}


def collect(root=ROOT):
    root=Path(root).resolve()
    identity=_identity(root)
    raw=(root/CRITERIA).read_bytes()
    criteria=json.loads(raw)["criteria"]
    static=audit(root)
    scoped=run(root)
    if _identity(root)!=identity:
        raise ValueError("tracked checkout changed during evidence collection")
    return _merge(static,scoped,criteria,revision=identity[0],tree=identity[1],
                  criteria_hash=hashlib.sha256(raw).hexdigest())


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",required=True,type=Path)
    parser.add_argument("--csv",type=Path)
    args=parser.parse_args()
    report=collect()
    args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    if args.csv:
        args.csv.parent.mkdir(parents=True,exist_ok=True)
        with args.csv.open("w",newline="",encoding="utf-8") as f:
            fields=["problem_id","title","historical_status","static_category","source_symbol_candidate",
                    "local_evidence_status","criteria_passed","criteria_failed","complete_acceptance"]
            writer=csv.DictWriter(f,fieldnames=fields,extrasaction="ignore");writer.writeheader()
            writer.writerows(report["requirements"])
    print(json.dumps(report["summary"],sort_keys=True))
    return 1 if report["summary"]["criteria_failed"] else 0

if __name__=="__main__":
    raise SystemExit(main())
