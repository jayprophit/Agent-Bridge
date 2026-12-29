#!/usr/bin/env python3
"""Exact local-only scoped criteria; no remote calls or broad acceptance."""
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

REGISTRY="docs/requirements/PROBLEM_SOLUTION_REGISTRY.json"
CRITERIA="docs/requirements/MAIN_LOCAL_SCOPED_CRITERIA.json"

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def git(root,*args):
    return subprocess.check_output(["git","-C",str(root),*args],text=True).strip()

def exact_symbol(path,symbol):
    node=ast.parse(path.read_bytes(),filename=str(path))
    for segment in symbol.split("."):
        candidates=[n for n in getattr(node,"body",[]) if
                    isinstance(n,(ast.ClassDef,ast.FunctionDef,ast.AsyncFunctionDef)) and n.name==segment]
        if len(candidates)!=1: raise ValueError("missing or ambiguous symbol "+symbol)
        node=candidates[0]
    return node.lineno

def validate_selector(selector):
    if not isinstance(selector,str) or not re.fullmatch(r"tests\.[A-Za-z_]\w*\.[A-Za-z_]\w*\.test_\w+",selector,flags=re.ASCII):
        raise ValueError("invalid exact test selector")
    fields=selector.split(".")
    return "/".join(fields[:2])+".py",".".join(fields[2:])

class ExactResult(unittest.TestResult):
    def __init__(self):
        super().__init__();self.passed=[]
    def addSuccess(self,test):
        super().addSuccess(test);self.passed.append(test.id())

def qualified(result,selector):
    return result.testsRun==1 and result.passed==[selector] and result.wasSuccessful() and not result.skipped

def run(root):
    root=Path(root).resolve()
    data=json.loads((root/CRITERIA).read_text())
    if data["schema"]!="agent-bridge.main-local-scoped-criteria/v1": raise ValueError("schema mismatch")
    ids={r["problem_id"] for r in json.loads((root/REGISTRY).read_text())["problems"]}
    tracked=set(subprocess.check_output(["git","-C",str(root),"ls-files","-z"]).decode().split("\0"))
    def file(rel):
        if rel not in tracked or (root/rel).is_symlink():raise ValueError("untracked evidence path "+rel)
        return root/rel
    old=os.getcwd();sys.path.insert(0,str(root));os.chdir(root)
    results=[];seen=set()
    try:
        for row in data["criteria"]:
            rid,cid=row["requirement_id"],row["id"]
            if rid not in ids or cid in seen or not cid.startswith(rid+"-Q"):raise ValueError("unknown/duplicate criterion")
            seen.add(cid)
            if not row["sources"] or not row["tests"] or len(set(row["tests"]))!=len(row["tests"]):raise ValueError("missing/duplicate evidence")
            sources=[]
            for ref in row["sources"]:
                p=file(ref["path"])
                sources.append({**ref,"sha256":sha(p),"line":exact_symbol(p,ref["symbol"])})
            checks=[]
            for sel in row["tests"]:
                rel,symbol=validate_selector(sel);p=file(rel);exact_symbol(p,symbol)
                result=ExactResult();unittest.defaultTestLoader.loadTestsFromName(sel).run(result)
                checks.append({"selector":sel,"path":rel,"sha256":sha(p),"passed":qualified(result,sel),
                               "tests_run":result.testsRun,"errors":len(result.errors),"failures":len(result.failures),"skips":len(result.skipped)})
            results.append({"criterion_id":cid,"requirement_id":rid,"statement":row["statement"],"boundary":row["boundary"],
                            "source_bindings":sources,"test_results":checks,"scoped_passed":all(c["passed"] for c in checks),
                            "independent_acceptance":"NOT_CLAIMED"})
    finally:
        os.chdir(old);sys.path.remove(str(root))
    return {"schema":"agent-bridge.main-local-scoped-qualification/v1","revision":git(root,"rev-parse","HEAD"),
            "tree":git(root,"rev-parse","HEAD^{tree}"),"tracked_modified":bool(git(root,"status","--porcelain","--untracked-files=no")),
            "registry_sha256":sha(root/REGISTRY),"criteria_sha256":sha(root/CRITERIA),"criteria_total":len(results),
            "criteria_passed":sum(r["scoped_passed"] for r in results),
            "requirements_with_partial_scoped_evidence":len({r["requirement_id"] for r in results if r["scoped_passed"]}),
            "complete_requirement_acceptance":None,"results":results}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--out",required=True);p.add_argument("--root",default=str(Path(__file__).resolve().parents[1]));a=p.parse_args()
    r=run(a.root);out=Path(a.out);out.parent.mkdir(parents=True,exist_ok=True);out.write_text(json.dumps(r,indent=2)+"\n")
    print(json.dumps({k:r[k] for k in ("criteria_total","criteria_passed","requirements_with_partial_scoped_evidence","complete_requirement_acceptance")}))
    return 0 if r["criteria_total"] and r["criteria_total"]==r["criteria_passed"] else 1
if __name__=="__main__":raise SystemExit(main())
