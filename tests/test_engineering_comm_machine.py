import unittest

from engineering_bridge.comm_machine import (
    MachineRepError, RepresentationDescriptor, describe, direct_exchange,
    payload_digest, validate_tensor_message,
)


def desc(**over):
    base = dict(model_id="model-a", tokenizer_id="tok-a-v1", representation_type="embeddings",
                representation_version="1", dtype="float32", shape=(1, 8), alignment="tensor_aligned",
                quantisation="none", authorised=True)
    base.update(over)
    return base


class TestMachineRepresentation(unittest.TestCase):
    def test_describe_valid_and_digest_stable(self):
        a = describe("model-a", "tok-a-v1", "embeddings", "1", "float32", (2, 4),
                     alignment="tensor_aligned", authorised=True)
        b = describe("model-a", "tok-a-v1", "embeddings", "1", "float32", (2, 4),
                     alignment="tensor_aligned", authorised=True)
        self.assertEqual(a["digest"], b["digest"])
        self.assertEqual(len(a["digest"]), 64)

    def test_forbidden_private_reasoning_rejected(self):
        with self.assertRaises(MachineRepError):
            describe("m", "t", "private_reasoning", "1", "float32", (1,))

    def test_unknown_representation_and_bad_dtype_shape(self):
        with self.assertRaises(MachineRepError):
            describe("m", "t", "telepathy", "1", "float32", (1,))
        with self.assertRaises(MachineRepError):
            describe("m", "t", "tokens", "1", "complex128", (1,))
        with self.assertRaises(MachineRepError):
            describe("m", "t", "tokens", "1", "int32", (0,))
        with self.assertRaises(MachineRepError):
            describe("m", "t", "tokens", "1", "int32", ())

    def test_direct_exchange_same_authorised_succeeds(self):
        ok, reasons = direct_exchange(desc(), desc())
        self.assertTrue(ok)
        self.assertEqual(reasons, [])

    def test_cross_model_or_tokenizer_mismatch_rejected(self):
        ok, reasons = direct_exchange(desc(), desc(model_id="model-b"))
        self.assertFalse(ok)
        self.assertIn("mismatch:model_id", reasons)
        self.assertIn("requires_validated_translation_adapter", reasons)
        ok2, reasons2 = direct_exchange(desc(), desc(tokenizer_id="tok-b"))
        self.assertFalse(ok2)
        self.assertIn("mismatch:tokenizer_id", reasons2)

    def test_shape_dtype_alignment_mismatch_rejected(self):
        for over, key in (({"shape": (1, 4)}, "mismatch:shape"),
                          ({"dtype": "float16"}, "mismatch:dtype"),
                          ({"alignment": "byte_aligned"}, "mismatch:alignment")):
            ok, reasons = direct_exchange(desc(), desc(**over))
            self.assertFalse(ok)
            self.assertIn(key, reasons)

    def test_unauthorised_direct_exchange_rejected(self):
        ok, reasons = direct_exchange(desc(authorised=False), desc(authorised=False))
        self.assertFalse(ok)
        self.assertIn("not_authorised", reasons)

    def test_tensor_message_digest_validation(self):
        payload = {"values": [1.0, 2.0, 3.0, 4.0]}
        msg = {"descriptor": desc(), "payload": payload,
               "payload_digest": payload_digest(payload)}
        self.assertEqual(validate_tensor_message(msg), [])
        msg_bad = dict(msg, payload={"values": [1.0, 2.0, 3.0, 5.0]})
        self.assertIn("PAYLOAD_DIGEST_MISMATCH", validate_tensor_message(msg_bad))
        self.assertIn("MISSING_PAYLOAD_DIGEST", validate_tensor_message({"descriptor": desc()}))

    def test_tensor_message_rejects_missing_or_bad_descriptor(self):
        self.assertEqual(validate_tensor_message({}), ["MISSING_DESCRIPTOR"])
        bad = {"descriptor": desc(representation_type="private_reasoning"),
               "payload_digest": "a" * 64}
        errs = validate_tensor_message(bad)
        self.assertTrue(any(e.startswith("BAD_DESCRIPTOR") for e in errs))


if __name__ == "__main__":
    unittest.main()
