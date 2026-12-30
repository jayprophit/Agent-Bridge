"""Descriptor snapshot and update consistency, no network or device actions."""
import concurrent.futures
import math
import threading
import unittest
from nodes.node_descriptor import NodeDescriptor,OWNER_NODE
from nodes.node_registry import NodeRegistry

class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.r=NodeRegistry()
        self.node=NodeDescriptor(node_id="fixture",display_name="Fixture",device_class="desktop",
                                 tools=["fixture.read"],models=["fixture-model"],online=True,trust_level=OWNER_NODE)
        self.r.register(self.node);self.r.set_local_node("fixture")

    def test_caller_owned_descriptor_and_lists_are_detached(self):
        self.node.node_id="different";self.node.tools.append("outside")
        self.node.display_name="changed"
        stored=self.r.get("fixture")
        self.assertEqual((self.r.ids(),stored.node_id,stored.display_name,stored.tools),
                         (["fixture"],"fixture","Fixture",["fixture.read"]))

    def test_all_query_results_are_detached(self):
        snapshots=[self.r.get("fixture"),self.r.get_local_node(),self.r.list_nodes()[0],
                   self.r.online_nodes()[0],self.r.trusted_nodes()[0],
                   self.r.find_by_capability("fixture.read")[0],
                   self.r.find_by_model("fixture-model")[0],self.r.find_by_device_class("desktop")[0],
                   self.r.search("fixture")[0]]
        for value in snapshots:
            value.node_id="different";value.tools.append("outside");value.online=False
        self.assertEqual(self.r.get("fixture").tools,["fixture.read"])
        self.assertTrue(self.r.get("fixture").online);self.assertEqual(self.r.ids(),["fixture"])

    def test_invalid_mixed_update_does_not_partially_modify_identity_or_payload(self):
        for change in ({"display_name":"bad","node_id":"other"},{"display_name":"bad","last_seen":0},
                       {"display_name":"bad","not_a_field":1},{"display_name":"bad","current_load":float("nan")}):
            with self.subTest(change=change),self.assertRaises(ValueError):self.r.update("fixture",change)
            self.assertEqual(self.r.get("fixture").display_name,"Fixture")
            self.assertEqual(self.r.get("fixture").node_id,"fixture")
        tools=["different"]
        snapshot=self.r.update("fixture",{"tools":tools,"display_name":"updated"})
        tools.append("outside");snapshot.tools.append("outside")
        self.assertEqual(self.r.get("fixture").tools,["different"])

    def test_display_name_is_not_registry_identity(self):
        self.r.register(NodeDescriptor(node_id="fixture-2",display_name="Fixture"))
        self.assertEqual(self.r.ids(),["fixture","fixture-2"])
        self.r.update("fixture",{"display_name":"Renamed"})
        self.assertEqual(self.r.ids(),["fixture","fixture-2"])
        self.assertEqual(self.r.get("fixture").display_name,"Renamed")
        self.assertEqual(self.r.get("fixture-2").display_name,"Fixture")

    def test_invalid_heartbeat_load_does_not_change_existing_status(self):
        self.r.mark_offline("fixture")
        for value in (True,float("nan"),float("inf"),10**1000,-1,1.1,"0.5"):
            with self.subTest(value=value),self.assertRaises(ValueError):self.r.update_heartbeat("fixture",value)
            self.assertFalse(self.r.get("fixture").online)
        self.r.update_heartbeat("fixture",0.5)
        self.assertEqual(self.r.get("fixture").current_load,0.5)
        self.assertTrue(self.r.get("fixture").online)

    def test_concurrent_batch_updates_never_expose_mixed_fields(self):
        gate=threading.Barrier(4)
        self.r.update("fixture",{"display_name":"0","tools":["0"]})
        def worker(i):
            gate.wait(timeout=3)
            for j in range(50):
                value=f"{i}-{j}"
                self.r.update("fixture",{"display_name":value,"tools":[value]})
                snap=self.r.get("fixture")
                self.assertEqual(snap.display_name,snap.tools[0])
            return True
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            self.assertTrue(all(pool.map(worker,range(4))))
        self.assertEqual(self.r.ids(),["fixture"])

if __name__=="__main__":
    unittest.main()
