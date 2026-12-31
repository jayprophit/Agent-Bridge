import unittest

from engineering_bridge.comm_machine import direct_exchange, validate_tensor_message
from engineering_bridge.comm_negotiation import ChannelCandidate, Requirements, negotiate, NegotiationError
from engineering_bridge.comm_translation import convert, TranslationError


def candidate(name, latency, cost=0):
    return ChannelCandidate(name, "test", ("text",), 100, latency, 100, 1, .9, .9, 1, cost)


class ValidationTests(unittest.TestCase):
    def test_descriptor_requires_actual_boolean(self):
        d = dict(model_id="test", tokenizer_id="tok", representation_type="embeddings",
                 representation_version="1", dtype="float32", shape=[1], authorised=True)
        for value in ("false", 1, None, "true"):
            bad = dict(d, authorised=value)
            self.assertFalse(direct_exchange(bad, d)[0])
            self.assertFalse(direct_exchange(d, bad)[0])
            self.assertTrue(validate_tensor_message(dict(descriptor=bad, payload_digest="a"*64)))

    def test_budget_requires_finite_cost(self):
        for amount in (float("nan"), float("inf")):
            with self.assertRaises(NegotiationError):
                negotiate([candidate("a", 5, amount)], Requirements("text", max_cost=0))

    def test_limits_and_weights_are_finite_numbers(self):
        for value in (float("nan"), float("inf"), True):
            with self.assertRaises(NegotiationError):
                negotiate([], Requirements("text", max_cost=value))
            with self.assertRaises(NegotiationError):
                negotiate([], Requirements("text"), weights={"energy": value})

    def test_uncapped_latency_affects_ranking(self):
        options = [candidate("a-slow", 9000), candidate("z-fast", 50)]
        for order in (options, options[::-1]):
            result = negotiate(order, Requirements("text"))
            self.assertEqual(result["selected"]["name"], "z-fast")
            self.assertEqual(result["fallback"]["name"], "a-slow")

    def test_json_rejects_ambiguous_and_nonfinite_values(self):
        for value in ('{"a":{"x":1,"x":2}}', 'NaN', 'Infinity', '1e500'):
            with self.assertRaises(TranslationError):
                convert("canonical_json_text", "json", value)
        with self.assertRaises(TranslationError):
            convert("json", "canonical_json_text", [float("nan")])
