#!/usr/bin/env python3
"""Read-only static traceability/evidence audit of Agent-Bridge's 450 audit IDs.

This is a navigation and gap report, not functional qualification. It never
promotes registry status or treats a found class/test file as an accepted
requirement. Only tracked files at the supplied Git worktree are considered.
"""
from __future__ import annotations

import argparse
import ast
import collections
import csv
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import subprocess

REGISTRY = "docs/requirements/PROBLEM_SOLUTION_REGISTRY.json"
MANIFEST = "docs/requirements/AUDIT_SOURCE_MANIFEST.json"
DOMAINS = {"AI", "DEV", "PHY"}
PATH_RE = re.compile(r"(?<![A-Za-z0-9_./-])(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+\.(?:py|md|json)(?![A-Za-z0-9_.-])")
REPORT_RE = re.compile(r"\bV[0-9]+_[A-Z0-9_]+\b")


def _git(root, *args):
    return subprocess.check_output(["git","-C",str(root),*args], text=True).strip()


def _hash(raw):
    return hashlib.sha256(raw).hexdigest()


def _read_json(root, rel):
    path=root/rel
    raw=path.read_bytes()
    return json.loads(raw),_hash(raw)


def _tracked(root):
    raw=subprocess.check_output(["git","-C",str(root),"ls-files","-z"])
    return {p.decode("utf-8",errors="strict") for p in raw.split(b"\0") if p}


def _scope(path):
    parts=PurePosixPath(path).parts
    if any(p in ("migrations","absorbed","vendor","third_party","samples","examples") for p in parts):
        return "historical_or_example"
    if any(p in ("tests","test") for p in parts) or path.startswith("test_"):
        return "test"
    if path.startswith(("tools/","ci/","scripts/","docs/")):
        return "tool_or_document"
    return "source"


def _index(root, tracked):
    symbols=collections.defaultdict(list)
    tests={}
    parse_failures=[]
    names=collections.defaultdict(list)
    for rel in sorted(tracked):
        names[PurePosixPath(rel).stem].append(rel)
        if not rel.endswith(".py"):
            continue
        path=root/rel
        if path.is_symlink() or not path.is_file():
            parse_failures.append({"path":rel,"reason":"missing_or_symlink"})
            continue
        try:
            raw=path.read_bytes()
            if len(raw)>2_000_000:
                raise ValueError("source exceeds audit bound")
            tree=ast.parse(raw,filename=rel)
        except (SyntaxError,OSError,ValueError) as e:
            parse_failures.append({"path":rel,"reason":type(e).__name__})
            continue
        scope=_scope(rel)
        test_count=0
        for node in ast.walk(tree):
            if isinstance(node,(ast.ClassDef,ast.FunctionDef,ast.AsyncFunctionDef)):
                symbols[node.name].append({"path":rel,"line":node.lineno,
                                           "kind":type(node).__name__,"scope":scope})
                if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)) and node.name.startswith("test_"):
                    test_count+=1
        if scope=="test" or test_count:
            tests[rel]=test_count
    return symbols,tests,names,parse_failures


def audit(root, *, per_domain=150):
    root=Path(root).resolve()
    registry,registry_hash=_read_json(root,REGISTRY)
    manifest,manifest_hash=_read_json(root,MANIFEST)
    entries=registry.get("problems")
    if not isinstance(entries,list) or not isinstance(manifest,list):
        raise ValueError("invalid canonical registry/manifest shape")
    ids=[r["problem_id"] for r in entries]
    input_ids=[r["registry_problem_id"] for r in manifest]
    expected={f"{prefix}-{n:03d}" for prefix in DOMAINS for n in range(1,per_domain+1)}
    if (len(ids)!=len(set(ids)) or len(input_ids)!=len(set(input_ids))
            or set(ids)!=expected or set(input_ids)!=expected):
        raise ValueError("canonical IDs missing, duplicated, unexpected or inconsistent with source manifest")
    manifest_by_id={r["registry_problem_id"]:r for r in manifest}
    domain_names={"AI":"AI","DEV":"DEVICE","PHY":"PHYSICAL"}
    for row in entries:
        pid=row["problem_id"]
        source=manifest_by_id[pid]
        if (source.get("status")!="MAPPED" or source.get("audit_domain")!=domain_names[pid.split("-")[0]]
                or source.get("source_problem_number")!=int(pid.split("-")[1])
                or row.get("canonical_number")!=int(pid.split("-")[1])
                or source.get("source_title")!=row.get("title")):
            raise ValueError("source mapping identity/title/domain mismatch: "+pid)
    tracked=_tracked(root)
    symbols,tests,names,parse_failures=_index(root,tracked)
    rows=[]
    for record in sorted(entries,key=lambda x:x["problem_id"]):
        pid=record["problem_id"]
        roots=record.get("root_systems",[])
        hints=record.get("evidence",[])
        if not isinstance(roots,list) or not isinstance(hints,list):
            raise ValueError("malformed root systems/evidence: "+pid)
        text="\n".join(str(x) for x in hints)
        registry_only=bool(hints) and all("registry-only:" in str(x).lower() for x in hints)
        citations=[]
        for rel in sorted(set(PATH_RE.findall(text))):
            relpath=PurePosixPath(rel)
            valid=not relpath.is_absolute() and ".." not in relpath.parts
            exists=valid and rel in tracked and (root/rel).is_file() and not (root/rel).is_symlink()
            citations.append({"path":rel,"tracked_file_present":bool(exists),
                              "scope":_scope(rel),"test_functions_found":tests.get(rel,0) if exists else 0})
        reports=[]
        for name in sorted(set(REPORT_RE.findall(text))):
            reports.append({"name":name,"tracked_matches":sorted(names.get(name,[]))})
        root_matches={name:symbols.get(name,[]) for name in roots}
        source_candidates=any(m["scope"]=="source" for matches in root_matches.values() for m in matches)
        cited_tests=any(c["tracked_file_present"] and c["scope"]=="test" and c["test_functions_found"] for c in citations)
        if registry_only:
            category="registry_only"
        elif cited_tests:
            category="explicit_test_file_candidate"
        elif citations or reports:
            category="path_or_report_candidate"
        elif hints:
            category="narrative_hint_only"
        else:
            category="no_evidence_hint"
        rows.append({"problem_id":pid,"title":record.get("title"),"severity":record.get("severity"),
                     "historical_implementation_status":record.get("implementation_status"),
                     "owner_layer":record.get("owner_layer"),"source_problem_id":manifest_by_id[pid].get("source_problem_id"),
                     "evidence_category":category,"historical_evidence_hints":hints,
                     "root_symbol_candidates":root_matches,"has_source_symbol_candidate":source_candidates,
                     "explicit_citations":citations,"report_name_candidates":reports,
                     "has_explicit_test_file_candidate":cited_tests,
                     "current_qualification":"NOT_ESTABLISHED_BY_STATIC_AUDIT"})
    def summarize(part):
        return {"registered":len(part),"historical_status":dict(collections.Counter(r["historical_implementation_status"] for r in part)),
                "evidence_categories":dict(collections.Counter(r["evidence_category"] for r in part)),
                "source_symbol_candidates":sum(r["has_source_symbol_candidate"] for r in part),
                "explicit_test_file_candidates":sum(r["has_explicit_test_file_candidate"] for r in part),
                "historical_solved_registry_only":sum(r["historical_implementation_status"]=="SOLVED_V08"
                                                       and r["evidence_category"]=="registry_only" for r in part)}
    summary=summarize(rows)
    summary["domains"]={p:summarize([r for r in rows if r["problem_id"].startswith(p+"-")]) for p in sorted(DOMAINS)}
    summary["source_manifest_mapped"]=len(rows)
    summary["functional_qualification_count"]=None
    summary["note"]="No current requirement-level functional acceptance denominator is inferred from static evidence."
    return {"schema":"agent-bridge.canonical-static-evidence-audit/v1",
            "git_revision":_git(root,"rev-parse","HEAD"),"tracked_worktree_modified":bool(_git(root,"status","--porcelain","--untracked-files=no")),
            "registry_sha256":registry_hash,"source_manifest_sha256":manifest_hash,
            "summary":summary,"parse_failures":parse_failures,"requirements":rows}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",default=str(Path(__file__).resolve().parents[1]))
    parser.add_argument("--out",required=True)
    parser.add_argument("--csv")
    args=parser.parse_args()
    result=audit(args.root)
    out=Path(args.out);out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(result,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    if args.csv:
        path=Path(args.csv);path.parent.mkdir(parents=True,exist_ok=True)
        fields=["problem_id","title","severity","owner_layer","historical_implementation_status",
                "evidence_category","has_source_symbol_candidate","has_explicit_test_file_candidate",
                "current_qualification"]
        with path.open("w",encoding="utf-8",newline="") as f:
            writer=csv.DictWriter(f,fieldnames=fields,extrasaction="ignore")
            writer.writeheader();writer.writerows(result["requirements"])
    print(json.dumps(result["summary"],indent=2,sort_keys=True))


if __name__=="__main__":
    main()
