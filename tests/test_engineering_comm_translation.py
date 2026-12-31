import unittest

from engineering_bridge.comm_translation import (
    LOSS_FIELDS, TranslationError, UnsupportedTranslation, balanced_ternary_to_int,
    convert, int_to_balanced_ternary, register_converter, supported_pairs,
)


class TestTranslationEngine(unittest.TestCase):
    def test_loss_report_always_has_all_fields(self):
        r = convert("text", "base64", "hello")
        self.assertEqual(set(r.loss), set(LOSS_FIELDS))
        for v in r.loss.values():
            self.assertIn(v, ("preserved", "changed", "lost", "not_applicable"))

    def test_text_base64_roundtrip_lossless(self):
        for s in ("", "hello world", "héllo ✓", "line1\nline2"):
            a = convert("text", "base64", s)
            b = convert("base64", "text", a.value)
            self.assertEqual(b.value, s)
            self.assertFalse(a.lossy)

    def test_text_hex_roundtrip_lossless(self):
        a = convert("text", "hex", "agent")
        self.assertEqual(convert("hex", "text", a.value).value, "agent")
        self.assertTrue(all(v == "preserved" for v in a.loss.values()))

    def test_canonical_json_roundtrip_and_lossy_flag(self):
        doc = {"b": 1, "a": [True, None, "x"]}
        r = convert("json", "canonical_json_text", doc)
        self.assertEqual(r.value, '{"a":[true,null,"x"],"b":1}')
        self.assertTrue(r.lossy)  # key order / formatting identity changed explicitly
        back = convert("canonical_json_text", "json", r.value)
        self.assertEqual(back.value, doc)

    def test_invalid_encodings_rejected(self):
        for src, dst, val in (("base64", "text", "!!!notbase64"),
                              ("hex", "text", "zz"),
                              ("canonical_json_text", "json", "{bad")):
            with self.assertRaises(TranslationError):
                convert(src, dst, val)

    def test_integer_radices_and_ternary(self):
        r = convert("int", "binary", 10)
        self.assertEqual(r.value, "1010")
        self.assertEqual(convert("int", "hex_int", 255).value, "ff")
        self.assertEqual(convert("int", "octal", 8).value, "10")
        self.assertEqual(convert("int", "unbalanced_ternary", 5).value, "12")
        self.assertEqual(convert("int", "balanced_ternary", 5).value, "1TT")
        self.assertEqual(balanced_ternary_to_int("1TT"), 5)
        self.assertEqual(int_to_balanced_ternary(0), "0")
        self.assertEqual(convert("balanced_ternary", "int", "1TT").value, 5)
        self.assertEqual(convert("binary", "int", "1010").value, 10)
        self.assertEqual(convert("unbalanced_ternary", "int", "12").value, 5)

    def test_negative_int_and_bad_digits_rejected(self):
        with self.assertRaises(TranslationError):
            convert("int", "binary", -1)
        with self.assertRaises(TranslationError):
            convert("binary", "int", "102")
        with self.assertRaises(TranslationError):
            convert("balanced_ternary", "int", "12")
        with self.assertRaises(TranslationError):
            convert("decimal_text", "int", "10x")

    def test_unsupported_conversion_rejected(self):
        with self.assertRaises(UnsupportedTranslation):
            convert("text", "quantum_state", "hello")

    def test_supported_pairs_listed(self):
        pairs = supported_pairs()
        self.assertIn(("text", "base64"), pairs)
        self.assertIn(("int", "balanced_ternary"), pairs)

    def test_register_converter_requires_full_loss_report(self):
        bad = {k: "preserved" for k in LOSS_FIELDS if k != "meaning"}
        with self.assertRaises(TranslationError):
            register_converter("x", "y", lambda v: v, bad)
        full = {k: "preserved" for k in LOSS_FIELDS}
        register_converter("x_test", "y_test", lambda v: v, full, "test")
        self.assertEqual(convert("x_test", "y_test", 1).value, 1)
        with self.assertRaises(TranslationError):
            register_converter("a", "b", "not-callable", full)


if __name__ == "__main__":
    unittest.main()
