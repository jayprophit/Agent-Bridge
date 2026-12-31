"""Local A1 file-read evidence attachment qualification, no external calls."""
import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from engineering_bridge.federation_handoff import (
    SCHEMA, SCOPE, HandoffError, attach_review_handoff, validate_review_handoff
)
from engineering_bridge.engine import EngineeringBridge
from engineering_bridge.store import BridgeStore


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def handoff(**changes):
    obj = {"schema":SCHEMA, "scope":SCOPE, "task_id":"TASK-fixture-1",
           "federation_task_id":"idem-1|engineering.file_read|"+"a"*16,
           "capability":"engineering.file_read","destination_node":"node-a",
           "destination_runtime":"Fixture","result_runtime":"Agent-Bridge",
           "result_protocol_version":"agent-bridge.v1",
           "evidence_digest":"sha256:"+"b"*64,"result_sha256":"c"*64,"result_bytes":3}
    obj.update(changes)
    obj["handoff_digest"]="sha256:"+digest(obj)
    return obj


def expected(obj):
    return {"expected_task_id":obj["task_id"],"expected_evidence_digest":obj["evidence_digest"],
            "expected_handoff_digest":obj["handoff_digest"]}


class FederationHandoffTests(unittest.TestCase):
    def test_exact_local_reference_detached_and_byte_json(self):
        value=handoff()
        validated=validate_review_handoff(json.dumps(value).encode(),**expected(value))
        self.assertEqual(validated,value)
        self.assertIsNot(validated,value)
        validated["result_bytes"]=99
        self.assertEqual(value["result_bytes"],3)

    def test_tampering_with_rehash_still_fails_separate_trusted_digest(self):
        good=handoff()
        changed=handoff(result_sha256="d"*64)
        # The attacker reproduced a self-consistent digest while retaining
        # the same source evidence reference. Trusted handoff hash matters.
        self.assertNotEqual(changed["handoff_digest"],good["handoff_digest"])
        with self.assertRaises(HandoffError):
            validate_review_handoff(changed,**expected(good))
        malformed=dict(good,result_bytes=4)
        with self.assertRaises(HandoffError):
            validate_review_handoff(malformed,**expected(good))

    def test_trusted_task_and_evidence_bindings_are_required(self):
        value=handoff()
        for mismatch in ({"expected_task_id":"TASK-other"},
                         {"expected_evidence_digest":"sha256:"+"0"*64},
                         {"expected_handoff_digest":"sha256:"+"0"*64}):
            args=expected(value);args.update(mismatch)
            with self.subTest(mismatch=mismatch),self.assertRaises(HandoffError):
                validate_review_handoff(value,**args)
        with self.assertRaises(TypeError):
            validate_review_handoff(value)

    def test_scope_cannot_be_promoted_even_with_self_consistent_hash(self):
        for change in ({"scope":"independently-accepted"},{"capability":"engineering.execute"},
                       {"schema":"unknown/v1"},{"result_runtime":"Other"},
                       {"result_protocol_version":"agent-bridge.v2"}):
            value=handoff(**change)
            with self.subTest(change=change),self.assertRaises(HandoffError):
                validate_review_handoff(value,**expected(value))

    def test_strict_ids_bytes_and_no_unknown_raw_fields(self):
        for change in ({"task_id":"outside"},{"destination_node":"../escape"},
                       {"destination_runtime":"name with spaces"},{"federation_task_id":"not-bound"},
                       {"result_bytes":True},{"result_bytes":-1},{"result_bytes":2**63},
                       {"result_sha256":"F"*64},{"raw_content":"secret-not-allowed"}):
            value=handoff(**change)
            with self.subTest(change=change),self.assertRaises(HandoffError):
                validate_review_handoff(value,**expected(value))

    def test_ambiguous_json_and_size_rejected(self):
        value=handoff(); opts=expected(value); text=json.dumps(value)
        for raw in (text[:-1]+',"result_bytes":3}', text.replace('"result_bytes": 3','"result_bytes": NaN'),
                    b"\xff", b"{" + b" "*5000 + b"}", "[]"):
            with self.subTest(raw=str(raw)[:40]),self.assertRaises(HandoffError):
                validate_review_handoff(raw,**opts)

    def test_real_bridge_report_attachment_preserves_tasks_and_no_authority(self):
        value=handoff()
        with tempfile.TemporaryDirectory() as td:
            store=BridgeStore(str(Path(td)/"bridge.sqlite"))
            try:
                bridge=EngineeringBridge(store)
                pid=bridge.create_programme("local evidence boundary")["programme_id"]
                cycle=bridge.start_cycle(pid)["cycle_id"]
                report=bridge.build_report(pid,cycle)
                snapshot=copy.deepcopy(report)
                attached=attach_review_handoff(report,value,**expected(value))
                self.assertEqual(report,snapshot)
                self.assertEqual(attached["base_report_evidence_sha256"],report["evidence_sha256"])
                self.assertEqual(attached["tasks"],report["tasks"])
                self.assertEqual(attached["ci_status"],report["ci_status"])
                binding=attached["federation_handoff"]
                self.assertFalse(binding["independently_accepted"])
                self.assertFalse(binding["publication_authorized"])
                self.assertEqual(binding["record"],value)
                claimed=attached.pop("evidence_sha256")
                self.assertEqual(claimed,digest(attached))
                self.assertEqual(store.rows("messages"),[])
                self.assertEqual(store.rows("tasks"),[])
                attached["evidence_sha256"]=claimed
                with self.assertRaises(HandoffError):
                    attach_review_handoff(attached,value,**expected(value))
            finally:
                store.close()

if __name__=="__main__":
    unittest.main()
