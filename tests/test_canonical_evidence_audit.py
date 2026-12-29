"""Static audit never promotes a historical label or candidate into proof."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from tools.audit_canonical_requirements import audit


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        subprocess.run(["git","init","-q",str(self.root)],check=True)
        subprocess.run(["git","-C",str(self.root),"config","user.email","fixture@example.invalid"],check=True)
        subprocess.run(["git","-C",str(self.root),"config","user.name","Fixture"],check=True)
        self.rows=[]
        self.manifest=[]
        for prefix,domain in (("AI","AI"),("DEV","DEVICE"),("PHY","PHYSICAL")):
            pid=prefix+"-001"
            self.rows.append({"problem_id":pid,"canonical_number":1,"title":pid,"severity":"HIGH",
                "implementation_status":"SOLVED_V08","owner_layer":"fixture","root_systems":["ActualRoot"],
                "evidence":["registry-only: design"] if prefix=="AI" else
                    ["tests/test_core.py"] if prefix=="DEV" else ["tests/test_missing.py"]})
            self.manifest.append({"registry_problem_id":pid,"source_problem_number":1,"source_title":pid,
                                  "audit_domain":domain,"source_problem_id":domain+"-1","status":"MAPPED"})
        self.write("core.py","class ActualRoot:\n    pass\n")
        self.write("tests/test_core.py","def test_one():\n    assert True\n")
        self.write("migrations/old.py","class ActualRoot:\n    pass\n")
        self.flush_registry()
        subprocess.run(["git","-C",str(self.root),"add","."],check=True)
        subprocess.run(["git","-C",str(self.root),"commit","-qm","fixture"],check=True)

    def write(self,rel,text):
        f=self.root/rel;f.parent.mkdir(parents=True,exist_ok=True);f.write_text(text,encoding="utf-8")

    def flush_registry(self):
        self.write("docs/requirements/PROBLEM_SOLUTION_REGISTRY.json",json.dumps({"problems":self.rows}))
        self.write("docs/requirements/AUDIT_SOURCE_MANIFEST.json",json.dumps(self.manifest))

    def test_citations_and_historical_claims_remain_candidates(self):
        result=audit(self.root,per_domain=1)
        by={r["problem_id"]:r for r in result["requirements"]}
        self.assertIsNone(result["summary"]["functional_qualification_count"])
        self.assertEqual(result["summary"]["registered"],3)
        self.assertEqual(result["summary"]["explicit_test_file_candidates"],1)
        self.assertEqual(by["AI-001"]["evidence_category"],"registry_only")
        self.assertTrue(by["AI-001"]["has_source_symbol_candidate"])
        self.assertEqual(by["DEV-001"]["evidence_category"],"explicit_test_file_candidate")
        self.assertEqual(by["PHY-001"]["evidence_category"],"path_or_report_candidate")
        self.assertFalse(by["PHY-001"]["explicit_citations"][0]["tracked_file_present"])
        self.assertTrue(all(r["current_qualification"]=="NOT_ESTABLISHED_BY_STATIC_AUDIT" for r in by.values()))

    def test_duplicate_and_mismatched_source_mapping_rejected(self):
        self.manifest[1]["registry_problem_id"]="AI-001"
        self.flush_registry()
        with self.assertRaises(ValueError):
            audit(self.root,per_domain=1)
        self.manifest[1]["registry_problem_id"]="DEV-001"
        self.manifest[1]["source_title"]="different"
        self.flush_registry()
        with self.assertRaisesRegex(ValueError,"identity/title"):
            audit(self.root,per_domain=1)

    def test_untracked_test_never_counted(self):
        self.write("tests/test_missing.py","def test_here(): pass\n")
        result=audit(self.root,per_domain=1)
        self.assertEqual(result["summary"]["explicit_test_file_candidates"],1)
