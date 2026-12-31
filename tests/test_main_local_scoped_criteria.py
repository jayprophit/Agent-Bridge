import unittest
from tools.qualify_main_local_evidence import ExactResult, qualified, validate_selector

class TestQualification(unittest.TestCase):
    def test_selector_refuses_modules_classes_and_path_injection(self):
        for candidate in ("tests.foo", "tests.foo.Test", "tests.foo.Test.func", "../tests.foo.Test.test_x", "tests.foo.Test.test_x.extra"):
            with self.assertRaises(ValueError):validate_selector(candidate)
        self.assertEqual(validate_selector("tests.foo.Test.test_x"),("tests/foo.py","Test.test_x"))

    def test_exact_one_test_receipt_required(self):
        r=ExactResult()
        self.assertFalse(qualified(r,"tests.foo.Test.test_x"))
        r.testsRun=1;r.passed=["wrong"]
        self.assertFalse(qualified(r,"tests.foo.Test.test_x"))
        r.passed=["tests.foo.Test.test_x"]
        self.assertTrue(qualified(r,"tests.foo.Test.test_x"))
        r.testsRun=2
        self.assertFalse(qualified(r,"tests.foo.Test.test_x"))

if __name__=="__main__":unittest.main()
