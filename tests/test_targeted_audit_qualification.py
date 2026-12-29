"""Reject missing selectors, skips, and false qualification."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.qualify_targeted_audit import ExactResult, exact_test_status, exact_symbol, check_pins


class TargetedAuditTests(unittest.TestCase):
    def test_exact_pass_not_skip_fail_or_wrong_id(self):
        class Actual(unittest.TestCase):
            def test_pass(self): pass
            @unittest.skip("unavailable")
            def test_skip(self): pass
            def test_fail(self): self.fail("negative control")
        for method in ("test_pass","test_skip","test_fail"):
            case=Actual(method)
            result=ExactResult()
            case.run(result)
            expected="passed" if method=="test_pass" else "not_qualified"
            self.assertEqual(exact_test_status(result,case.id()),expected)
            self.assertEqual(exact_test_status(result,"different.selector"),"not_qualified")

    def test_missing_or_ambiguous_source_symbol_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"fixture.py"
            path.write_text("class Root:\n    def method(self): pass\n")
            self.assertEqual(exact_symbol(path,"Root.method"),2)
            with self.assertRaises(ValueError): exact_symbol(path,"Root.missing")
            path.write_text("class Root:\n    def method(self): pass\n    def method(self): pass\n")
            with self.assertRaises(ValueError): exact_symbol(path,"Root.method")

    def test_missing_integration_pin_fails_closed(self):
        with patch.dict("os.environ",{},clear=True):
            with self.assertRaisesRegex(ValueError,"checkout missing"):
                check_pins()
