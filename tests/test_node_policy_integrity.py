"""Synthetic route policy and trust snapshot regression tests."""
import unittest
from nodes.node_descriptor import NodeDescriptor
from nodes.node_registry import NodeRegistry
from nodes.node_router import NodeRouter, TaskRequirements
from nodes.trust_registry import TrustRegistry

class NodePolicyIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.registry = NodeRegistry()
        self.trust = TrustRegistry("local")
        self.router = NodeRouter(self.registry, self.trust, "local")
        self.peer = NodeDescriptor(node_id="peer", online=True, trust_level="OWNER_NODE",
                                   tools=["filesystem.read"], current_load=0.1)
        self.registry.register(self.peer)
        self.trust.pair_node("peer", "TRUSTED_NODE")
    def req(self, **kwargs):
        return TaskRequirements(**({"privacy_policy":"REMOTE_ALLOWED",
                                    "data_locality":"can_delegate"} | kwargs))
    def assert_denied(self, req):
        self.assertIsNone(self.router.route("x", req).selected_node_id)
        self.assertEqual(self.router.preview_route("x", req), [])
    def test_unknown_policy_or_locality_fail_closed(self):
        for req in (self.req(privacy_policy="unknown"), self.req(data_locality="typo"),
                    self.req(privacy_policy="SPECIFIC_PROVIDER")):
            with self.subTest(req=req):
                self.assert_denied(req)
    def test_limited_peer_not_eligible_for_remote_send(self):
        self.trust.downgrade_trust("peer")
        self.assert_denied(self.req())
    def test_no_implicit_tool_prefix_elevation(self):
        self.assert_denied(self.req(required_tools=["filesystem.read.secret"]))
    def test_required_audio_and_network_not_ignored(self):
        for req in (self.req(requires_audio=True), self.req(network_required=True)):
            self.assert_denied(req)
        self.registry.update("peer", {"input_capabilities":["audio_input"], "network_available":True})
        self.assertEqual(self.router.route("x", self.req(requires_audio=True, network_required=True)).selected_node_id,"peer")
    def test_prefilter_cannot_substitute_unregistered_or_forged_capabilities(self):
        fake=NodeDescriptor(node_id="peer",online=True,tools=["code.execute"])
        req=self.req(required_tools=["code.execute"])
        self.assertIsNone(self.router.route("x",req,available_nodes=[fake]).selected_node_id)
        self.trust.pair_node("not-registered","TRUSTED_NODE")
        fake.node_id="not-registered"
        self.assertIsNone(self.router.route("x",req,available_nodes=[fake]).selected_node_id)
        req=self.req(required_tools=["filesystem.read"])
        self.assertEqual(self.router.route("x",req,available_nodes=[self.peer]).selected_node_id,"peer")
    def test_provider_policy_requires_explicit_matching_allowlist_and_declaration(self):
        self.registry.update("peer", {"providers":["p1"]})
        self.assert_denied(self.req(privacy_policy="SPECIFIC_PROVIDER", preferred_node_id="peer",
                                    required_provider_id="p1"))
        self.assert_denied(self.req(privacy_policy="SPECIFIC_PROVIDER", required_provider_id="p2",
                                    allowed_provider_ids=["p2"]))
        req=self.req(privacy_policy="SPECIFIC_PROVIDER", required_provider_id="p1",
                     allowed_provider_ids=["p1"])
        self.assertEqual(self.router.route("x",req).selected_node_id,"peer")
    def test_explicit_family_and_required_model_agent_ide_backend(self):
        self.registry.update("peer", {"models":["m1"],"agents":["a1"],"ides":["i1"],
                                      "capabilities":["cuda"]})
        for req in (self.req(required_tool_families=["file"]),
                    self.req(required_model_capabilities=["m1","m2"]),
                    self.req(required_agent_capabilities=["a2"]),
                    self.req(required_ide_capabilities=["i2"]),
                    self.req(accelerator_preference="metal"),
                    self.req(accelerator_preference="typo")):
            self.assert_denied(req)
        req=self.req(required_tool_families=["filesystem"], required_model_capabilities=["m1"],
                     required_agent_capabilities=["a1"], required_ide_capabilities=["i1"],
                     accelerator_preference="cuda")
        self.assertEqual(self.router.route("x", req).selected_node_id,"peer")
    def test_local_owner_refresh_remains_owner_and_revocation_snapshot_detached(self):
        local=self.trust.pair_node("local","LIMITED_NODE")
        self.assertEqual(local.trust_level,"OWNER_NODE")
        self.assertEqual(self.trust.to_dict()["records"]["local"]["trust_level"],"OWNER_NODE")
        result=self.trust.downgrade_trust("peer")
        result.trust_level="TRUSTED_NODE"
        self.assertEqual(self.trust.get_trust_level("peer"),"LIMITED_NODE")
        self.assertEqual(self.trust.get_trusted_nodes("typo"),[])
    def test_unknown_minimum_trust_cannot_admit_peer(self):
        self.trust.unpair_node("peer")
        req=self.req()
        req.min_trust_level="typo"
        self.assert_denied(req)
    def test_claimed_descriptor_trust_not_used_for_ranking_or_reason(self):
        self.trust.pair_node("peer2","TRUSTED_NODE")
        self.registry.register(NodeDescriptor(node_id="peer2",online=True,current_load=0,trust_level="TRUSTED_NODE"))
        result=self.router.route("x",self.req())
        self.assertEqual(result.selected_node_id,"peer2")
        self.assertNotIn("OWNER_NODE",result.reasoning)
    def test_pair_and_read_snapshots_do_not_grant_trust(self):
        grants=["read"]
        record=self.trust.pair_node("peer","LIMITED_NODE",grants)
        grants.append("write")
        record.trust_level="OWNER_NODE"
        self.trust.get_all_records()[-1].trust_level="OWNER_NODE"
        self.assertEqual(self.trust.get_trust_level("peer"),"LIMITED_NODE")
        self.assertEqual(self.trust.to_dict()["records"]["peer"]["capabilities_verified"],["read"])
        self.assert_denied(self.req())
    def test_invalid_minimum_and_remote_owner_are_denied(self):
        self.assertFalse(self.trust.is_trusted("missing","typo"))
        with self.assertRaises(ValueError):
            self.trust.pair_node("peer","OWNER_NODE")

if __name__ == "__main__":
    unittest.main()
