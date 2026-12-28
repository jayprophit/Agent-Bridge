import copy
import json
import unittest

from engineering_bridge.comm_registry import (
    CommunicationRegistry, RegistryError, default_registry, REQUIRED_FIELDS,
    CATEGORIES, EVIDENCE_CLASSES, STATUSES,
)


class TestCommunicationRegistry(unittest.TestCase):
    def test_default_registry_valid(self):
        r = default_registry()
        for e in r.export()["entries"]:
            self.assertEqual(r.validate(e), [], e.get("id"))

    def test_seed_covers_major_expansion_categories(self):
        r = default_registry()
        for cat in ("historical_ai_language", "contemporary_protocol", "structured_format",
                    "machine_native", "experimental_future", "quantum", "biological_neural",
                    "modality", "topology", "timing", "security_cryptographic"):
            self.assertGreater(len(r.by_category(cat)), 0, cat)

    def test_required_fields_present(self):
        r = default_registry()
        e = r.get("lang.kqml")
        for f in REQUIRED_FIELDS:
            self.assertIn(f, e)

    def test_kqml_historical_deprecated_and_mcp_emerging(self):
        r = default_registry()
        self.assertEqual(r.get("lang.kqml")["evidence_class"], "historical")
        self.assertEqual(r.get("proto.mcp")["evidence_class"], "emerging")
        self.assertEqual(r.get("lang.kqml")["successor"], "lang.fipa-acl")

    def test_register_new_entry_and_reject_duplicate(self):
        r = default_registry()
        e = r.get("lang.kqml")
        e2 = copy.deepcopy(e)
        e2["id"] = "lang.test-new"
        e2["canonical_name"] = "Test Language"
        r.register(e2)
        self.assertEqual(r.get("lang.test-new")["canonical_name"], "Test Language")
        with self.assertRaises(RegistryError):
            r.register(e2)

    def test_reject_unknown_category_evidence_status(self):
        r = default_registry()
        base = r.get("lang.kqml")
        for field, value in (("category", "not_a_category"),
                             ("evidence_class", "probably_true"),
                             ("implementation_status", "totally_done")):
            bad = copy.deepcopy(base)
            bad["id"] = "x." + field
            bad[field] = value
            with self.assertRaises(RegistryError):
                r.register(bad)

    def test_reject_missing_field_and_bad_types(self):
        r = default_registry()
        bad = r.get("lang.kqml")
        bad["id"] = "x.missing"
        del bad["specification"]
        with self.assertRaises(RegistryError):
            r.register(bad)
        bad2 = r.get("lang.kqml")
        bad2["id"] = "x.badlist"
        bad2["aliases"] = "not-a-list"
        with self.assertRaises(RegistryError):
            r.register(bad2)
        bad3 = r.get("lang.kqml")
        bad3["id"] = "x.badbool"
        bad3["independent_verification"] = "yes"
        with self.assertRaises(RegistryError):
            r.register(bad3)

    def test_registered_is_not_implemented(self):
        """Honesty invariant: no seed entry claims implemented without code."""
        r = default_registry()
        for e in r.export()["entries"]:
            if e["implementation_status"] in ("implemented", "connected", "integrated",
                                              "deployed", "independently_verified",
                                              "functionally_accepted"):
                self.assertEqual(e["integration_status"], "not_integrated")
                self.assertFalse(e["independent_verification"])
                self.assertIn(e["id"], {
                    "proto.github-queue", "proto.github-api", "fmt.json",
                    "act.INFORM", "act.REQUEST", "act.REPORT", "act.REVIEW",
                    "act.ACKNOWLEDGE", "act.PROPOSE", "mod.text", "time.async",
                    "time.poll", "sec.hmac", "sec.sha256",
                })

    def test_export_deterministic_and_digest_stable(self):
        r1, r2 = default_registry(), default_registry()
        self.assertEqual(json.dumps(r1.export(), sort_keys=True),
                         json.dumps(r2.export(), sort_keys=True))
        self.assertEqual(r1.canonical_digest(), r2.canonical_digest())
        self.assertEqual(len(r1.canonical_digest()), 64)

    def test_returns_copies_not_mutable_state(self):
        r = default_registry()
        e = r.get("lang.kqml")
        e["canonical_name"] = "HACKED"
        self.assertNotEqual(r.get("lang.kqml")["canonical_name"], "HACKED")

    def test_b28_b35_items_registered_honestly(self):
        r = default_registry()
        for i in ("ai.dgn", "ai.emergent-language", "ai.latent-communication",
                  "ai.vector-symbolic", "ai.referential-game", "ai.codebook",
                  "ai.self-organising", "ai.memory-exchange", "ai.spike-to-spike",
                  "ai.light-to-light", "ai.gibberlink", "ai.ggwave", "ai.rial",
                  "ai.dial", "ai.commnet", "ai.tarmac", "ai.ic3net"):
            e = r.get(i)
            self.assertIsNotNone(e, i)
            self.assertNotIn(e["implementation_status"],
                             ("implemented", "integrated", "deployed", "independently_verified"))
            self.assertFalse(e["independent_verification"])

    def test_unverified_aliases_are_quarantined_not_technologies(self):
        r = default_registry()
        for i in ("ai.ava-alias", "ai.jubba-alias"):
            e = r.get(i)
            self.assertEqual(e["evidence_class"], "speculative")
            self.assertEqual(e["maturity"], "unverified")
            self.assertEqual(e["implementation_status"], "registered")

    def test_proposed_ecosystem_languages_are_theoretical_only(self):
        r = default_registry()
        for i in ("eco.aetherlang", "eco.genesis-neural", "eco.hivelang",
                  "eco.bridgelang", "eco.ergynth-business", "eco.mat-scientific",
                  "eco.ternarylang", "eco.quantumbridge", "eco.neurolink",
                  "eco.aion-universal"):
            e = r.get(i)
            self.assertIsNotNone(e, i)
            self.assertEqual(e["evidence_class"], "theoretical")
            self.assertEqual(e["maturity"], "proposed")
            self.assertEqual(e["implementation_status"], "registered")
            self.assertEqual(e["integration_status"], "not_integrated")

    def test_verified_primary_specifications_recorded(self):
        r = default_registry()
        expect = {
            "ai.gibberlink": "PennyroyalTea/gibberlink",
            "ai.ggwave": "ggerganov/ggwave",
            "ai.rial": "1605.06676",
            "ai.dial": "1605.06676",
            "ai.commnet": "1605.07736",
            "ai.tarmac": "1810.11187",
            "ai.dgn": "1810.09202",
            "ai.ic3net": "1812.09755",
            "proto.a2a": "a2a-protocol.org/latest/specification",
            "proto.mcp": "modelcontextprotocol.io/specification/latest",
        }
        for cid, needle in expect.items():
            e = r.get(cid)
            self.assertIn(needle, e["specification"], cid)
        self.assertIn("not FTO advice", r.get("ai.gibberlink")["security_considerations"])

    def test_sets_contain_every_entry_values(self):
        r = default_registry()
        for e in r.export()["entries"]:
            self.assertIn(e["category"], CATEGORIES)
            self.assertIn(e["evidence_class"], EVIDENCE_CLASSES)
            self.assertIn(e["implementation_status"], STATUSES)


if __name__ == "__main__":
    unittest.main()
