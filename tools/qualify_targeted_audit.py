#!/usr/bin/env python3
"""Execute explicitly scoped canonical audit criteria; no automatic acceptance."""
from __future__ import annotations
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import unittest

REGISTRY = "docs/requirements/PROBLEM_SOLUTION_REGISTRY.json"
CRITERIA = "docs/requirements/TARGETED_CRITERIA.json"
PINS = {
    "AGENT_BRIDGE_COMM_CHECKOUT": ("sha1", "e89d145a3b2210d8fb37a2885c363624609ec5a2",
                                  "e97b30fe601217d0d5675457a2098b88317e7f9d"),
    "ERGYNTH_CHECKOUT": ("sha256", "747dc78c1af700017d273e68d977f0efe6d8aba0107a1d38dc8dba97d43e6297", None)
}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git(root,*args):
    return subprocess.check_output(["git","-C",str(root),*args],text=True).strip()


def check_pins():
    out={}
    for name,(fmt,commit,tree) in PINS.items():
        path=os.environ.get(name)
        if not path:
            raise ValueError("explicit pinned integration checkout missing: "+name)
        rev=git(path,"rev-parse","HEAD");actual_tree=git(path,"rev-parse","HEAD^{tree}")
        if git(path,"rev-parse","--show-object-format")!=fmt or (
                rev!=commit and not (tree and actual_tree==tree)):
            raise ValueError("integration checkout does not match pinned content: "+name)
        out[name]={"revision":rev,"tree":actual_tree,"expected_revision":commit}
    return out


def exact_symbol(path, symbol):
    node=ast.parse(path.read_bytes(),filename=str(path))
    for segment in symbol.split("."):
        candidates=[n for n in getattr(node,"body",[]) if isinstance(n,(ast.ClassDef,ast.FunctionDef,ast.AsyncFunctionDef)) and n.name==segment]
        if len(candidates)!=1:
            raise ValueError("missing or ambiguous declared symbol "+symbol+" in "+path.name)
        node=candidates[0]
    return node.lineno


def _tracked(root):
    return {p.decode() for p in subprocess.check_output(["git","-C",str(root),"ls-files","-z"]).split(b"\0") if p}


class ExactResult(unittest.TestResult):
    def __init__(self):
        super().__init__()
        self.passed=[]
    def addSuccess(self,test):
        super().addSuccess(test)
        self.passed.append(test.id())


def exact_test_status(result, selector):
    return ("passed" if result.testsRun==1 and result.passed==[selector]
            and result.wasSuccessful() and not result.skipped else "not_qualified")


def run(root, *, require_pins=True):
    root=Path(root).resolve()
    pins=check_pins() if require_pins else {}
    data=json.loads((root/CRITERIA).read_text())
    registry={x["problem_id"] for x in json.loads((root/REGISTRY).read_text())["problems"]}
    if data.get("schema")!="agent-bridge.targeted-technical-criteria/v1":
        raise ValueError("criteria schema mismatch")
    tracked=_tracked(root)
    seen=set()
    results=[]
    sys.path.insert(0,str(root))
    old=os.getcwd()
    os.chdir(root)
    try:
        for criterion in data["criteria"]:
            cid,rid=criterion["id"],criterion["requirement_id"]
            if cid in seen or rid not in registry or not cid.startswith(rid+"-Q"):
                raise ValueError("unknown/duplicate criterion ID "+cid)
            seen.add(cid)
            sources=[]
            for item in criterion["sources"]:
                rel=item["path"]
                if rel not in tracked or (root/rel).is_symlink():
                    raise ValueError("untracked source: "+rel)
                sources.append({"path":rel,"symbol":item["symbol"],"line":exact_symbol(root/rel,item["symbol"]),"sha256":sha(root/rel)})
            selectors=criterion["tests"]
            if not sources or not selectors or len(selectors)!=len(set(selectors)):
                raise ValueError("empty or duplicate evidence selector")
            checked=[]
            for selector in selectors:
                fields=selector.split(".")
                if len(fields)!=4 or fields[0]!="tests" or not fields[-1].startswith("test_") or not all(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*",f) for f in fields):
                    raise ValueError("invalid exact test selector "+selector)
                rel="/".join(fields[:2])+".py"
                if rel not in tracked or (root/rel).is_symlink():
                    raise ValueError("untracked test "+rel)
                exact_symbol(root/rel,".".join(fields[2:]))
                suite=unittest.defaultTestLoader.loadTestsFromName(selector)
                result=ExactResult()
                suite.run(result)
                status=exact_test_status(result, selector)
                checked.append({"selector":selector,"path":rel,"sha256":sha(root/rel),
                                "status":status,"tests_run":result.testsRun,"failures":len(result.failures),
                                "errors":len(result.errors),"skips":len(result.skipped)})
                print(selector,status,flush=True)
            results.append({"criterion_id":cid,"requirement_id":rid,"statement":criterion["statement"],
                            "boundary":criterion["boundary"],"source_bindings":sources,"test_results":checked,
                            "criterion_status":"passed" if all(t["status"]=="passed" for t in checked) else "not_qualified",
                            "requirement_status":"PARTIAL_SCOPED_EVIDENCE_ONLY",
                            "independent_acceptance":"NOT_CLAIMED"})
    finally:
        os.chdir(old)
        sys.path.remove(str(root))
    return {"schema":"agent-bridge.targeted-technical-qualification/v1",
            "revision":git(root,"rev-parse","HEAD"),"tree":git(root,"rev-parse","HEAD^{tree}"),
            "tracked_worktree_modified":bool(git(root,"status","--porcelain","--untracked-files=no")),
            "criteria_tracked":CRITERIA in tracked,
            "qualification_tool_tracked":"tools/qualify_targeted_audit.py" in tracked,
            "criteria_sha256":sha(root/CRITERIA),"registry_sha256":sha(root/REGISTRY),"integration_pins":pins,
            "criteria_total":len(results),"criteria_passed":sum(r["criterion_status"]=="passed" for r in results),
            "requirements_with_partial_scoped_evidence":len({r["requirement_id"] for r in results if r["criterion_status"]=="passed"}),
            "fully_accepted_requirements":None,"results":results}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",default=str(Path(__file__).resolve().parents[1]))
    p.add_argument("--out",required=True)
    a=p.parse_args()
    report=run(a.root)
    out=Path(a.out);out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,indent=2,sort_keys=True)+"\n")
    print(json.dumps({k:report[k] for k in ("criteria_total","criteria_passed","requirements_with_partial_scoped_evidence","fully_accepted_requirements")}))
    return 0 if report["criteria_total"] and report["criteria_total"]==report["criteria_passed"] else 1


if __name__=="__main__":
    raise SystemExit(main())
