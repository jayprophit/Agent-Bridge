import unittest

from engineering_bridge.comm_acts import (
    ACTS, AUTHORITY_ACTS, TRANSITIONS, ActError, all_acts, authorize,
    describe, validate_transition, _spec_wellformed,
)


class TestCommunicativeActs(unittest.TestCase):
    def test_full_42_act_inventory_present(self):
        self.assertEqual(len(ACTS), 42)
        for act in ("INFORM", "REQUEST", "QUERY", "RESPOND", "PROPOSE", "ACCEPT",
                    "REJECT", "AGREE", "DISAGREE", "CONFIRM", "DISCONFIRM",
                    "SUBSCRIBE", "UNSUBSCRIBE", "NOTIFY", "BROADCAST", "DELEGATE",
                    "INVITE", "NEGOTIATE", "COMMIT", "CANCEL", "RETRACT", "CORRECT",
                    "CHALLENGE", "VERIFY", "APPROVE", "DENY", "ESCALATE", "WARN",
                    "REPORT", "ACKNOWLEDGE", "HANDOFF", "DISCOVER", "ADVERTISE",
                    "SYNCHRONISE", "LEARN", "TEACH", "PREDICT", "OBSERVE", "ACT",
                    "CHECKPOINT", "RECOVER", "TERMINATE"):
            self.assertIn(act, ACTS)

    def test_spec_wellformed_all_transitions_known(self):
        self.assertTrue(_spec_wellformed())
        for a, nxt in TRANSITIONS.items():
            self.assertTrue(nxt <= ACTS, a)

    def test_every_act_has_description_and_category(self):
        for d in all_acts():
            self.assertTrue(d["description"])
            self.assertTrue(d["category"])
            self.assertIsInstance(d["allowed_next"], list)

    def test_unknown_act_rejected(self):
        with self.assertRaises(ActError):
            describe("TELEPATHY")
        with self.assertRaises(ActError):
            validate_transition(None, "TELEPATHY")

    def test_valid_and_invalid_transitions(self):
        self.assertTrue(validate_transition(None, "REQUEST"))
        self.assertTrue(validate_transition("REQUEST", "ACCEPT"))
        self.assertTrue(validate_transition("REPORT", "CHALLENGE"))
        with self.assertRaises(ActError):
            validate_transition("TERMINATE", "INFORM")
        with self.assertRaises(ActError):
            validate_transition("REQUEST", "APPROVE")

    def test_authority_claim_is_never_trusted(self):
        # DENY requires the 'deny' grant even if the message claims authority.
        res = authorize("DENY", granted_permissions=[], claimed_authority="owner")
        self.assertFalse(res["allowed"])
        self.assertTrue(res["claim_ignored"])
        self.assertEqual(res["required"], "deny")

    def test_authority_granted_by_policy_allows(self):
        res = authorize("DENY", granted_permissions=["deny"], claimed_authority=None)
        self.assertTrue(res["allowed"])
        self.assertFalse(res["claim_ignored"])

    def test_no_permission_acts_always_allowed(self):
        res = authorize("INFORM", granted_permissions=[])
        self.assertTrue(res["allowed"])
        self.assertIsNone(res["required"])

    def test_authority_act_inventory(self):
        self.assertTrue({"BROADCAST", "DELEGATE", "COMMIT", "CANCEL", "APPROVE",
                         "DENY", "HANDOFF", "ACT"} <= AUTHORITY_ACTS)
        self.assertNotIn("INFORM", AUTHORITY_ACTS)


if __name__ == "__main__":
    unittest.main()
