import unittest

from engineering_bridge.comm_negotiation import (
    ChannelCandidate, NegotiationError, Requirements, negotiate,
)


def chan(**over):
    base = dict(name="queue", protocol="github-issue-queue", modalities=("text",),
                max_payload=10000, latency_ms=1000.0, bandwidth_bps=1000.0,
                energy_cost=1.0, privacy=0.6, reliability=0.9, interpretability=1.0,
                financial_cost=0.0, max_classification="internal", available=True)
    base.update(over)
    return ChannelCandidate(**base)


class TestNegotiation(unittest.TestCase):
    def test_selects_highest_scoring_feasible(self):
        cands = [chan(name="slow", latency_ms=9000.0),
                 chan(name="fast", latency_ms=50.0),
                 chan(name="private", privacy=0.99)]
        res = negotiate(cands, Requirements(modality="text", payload_bytes=100))
        self.assertIn(res["selected"]["name"], ("fast", "private"))
        self.assertEqual(len(res["ranked"]), 3)
        names = [r["name"] for r in res["ranked"]]
        self.assertIn("slow", names)

    def test_unavailable_and_unsupported_modality_rejected(self):
        cands = [chan(name="down", available=False),
                 chan(name="audio-only", modalities=("audio",)),
                 chan(name="ok")]
        res = negotiate(cands, Requirements(modality="text"))
        self.assertEqual(res["selected"]["name"], "ok")
        rej = {r["name"]: r["reasons"] for r in res["rejected"]}
        self.assertIn("unavailable", rej["down"])
        self.assertIn("modality_unsupported", rej["audio-only"])

    def test_classification_payload_privacy_latency_filters(self):
        res = negotiate(
            [chan(name="lowsec", max_classification="public"),
             chan(name="small", max_payload=10),
             chan(name="leaky", privacy=0.2),
             chan(name="lagger", latency_ms=5000.0),
             chan(name="winner", max_payload=5000, max_classification="restricted",
                  privacy=0.9, latency_ms=200.0)],
            Requirements(modality="text", payload_bytes=100,
                         classification="restricted", min_privacy=0.5,
                         max_latency_ms=1000.0),
        )
        rej = {r["name"]: r["reasons"] for r in res["rejected"]}
        self.assertIn("classification_not_supported", rej["lowsec"])
        self.assertIn("payload_too_large", rej["small"])
        self.assertIn("privacy_too_low", rej["leaky"])
        self.assertIn("latency_too_high", rej["lagger"])
        self.assertEqual(res["selected"]["name"], "winner")

    def test_fallback_is_second_best_feasible(self):
        res = negotiate([chan(name="a", latency_ms=1.0), chan(name="b", latency_ms=2.0),
                         chan(name="c", available=False)],
                        Requirements(modality="text"))
        self.assertEqual(res["selected"]["name"], "a")
        self.assertEqual(res["fallback"]["name"], "b")

    def test_no_feasible_candidate_returns_none(self):
        res = negotiate([chan(name="x", available=False)], Requirements(modality="text"))
        self.assertIsNone(res["selected"])
        self.assertIsNone(res["fallback"])

    def test_tie_breaks_by_name_deterministically(self):
        res = negotiate([chan(name="zeta"), chan(name="alpha")], Requirements(modality="text"))
        self.assertEqual(res["selected"]["name"], "alpha")

    def test_invalid_candidate_and_requirements_rejected(self):
        for over in ({"privacy": 2.0}, {"latency_ms": -1}, {"max_payload": 0},
                     {"max_classification": "top-secret"}, {"modalities": ()}):
            with self.assertRaises(NegotiationError):
                chan(**over).validate()
        with self.assertRaises(NegotiationError):
            negotiate([chan()], Requirements(modality="text", classification="secret", min_privacy=3.0))

    def test_duplicate_candidate_names_rejected(self):
        with self.assertRaises(NegotiationError):
            negotiate([chan(name="same"), chan(name="same")], Requirements(modality="text"))

    def test_invalid_weights_rejected(self):
        with self.assertRaises(NegotiationError):
            negotiate([chan()], Requirements(modality="text"), weights={"privacy": -1})
        with self.assertRaises(NegotiationError):
            negotiate([chan()], Requirements(modality="text"), weights={"unknown": 1})


if __name__ == "__main__":
    unittest.main()
