import unittest

from app.errors import InvalidTransitionError, ValidationError
from tests.helpers import AGENT_A, make_service, seed_kb


class TicketStateMachineTest(unittest.TestCase):
    def setUp(self):
        self.service = make_service()
        self.ticket = self.service.create_ticket(AGENT_A, "处理退款", priority="high")

    def test_happy_path_lifecycle(self):
        t = self.service.transition_ticket(AGENT_A, self.ticket["id"], "in_progress")
        self.assertEqual(t["status"], "in_progress")
        t = self.service.transition_ticket(AGENT_A, t["id"], "waiting_customer")
        t = self.service.transition_ticket(AGENT_A, t["id"], "in_progress")
        t = self.service.transition_ticket(AGENT_A, t["id"], "resolved")
        self.assertIsNotNone(t["resolved_at"])
        t = self.service.transition_ticket(AGENT_A, t["id"], "closed")
        self.assertEqual(t["allowed_transitions"], [])

    def test_illegal_transition_rejected(self):
        with self.assertRaises(InvalidTransitionError):
            self.service.transition_ticket(
                AGENT_A, self.ticket["id"], "waiting_customer")
        with self.assertRaises(InvalidTransitionError):
            self.service.transition_ticket(AGENT_A, self.ticket["id"], "open")

    def test_closed_is_terminal(self):
        self.service.transition_ticket(AGENT_A, self.ticket["id"], "closed")
        with self.assertRaises(InvalidTransitionError):
            self.service.transition_ticket(AGENT_A, self.ticket["id"], "in_progress")

    def test_reopen_clears_resolved_at(self):
        self.service.transition_ticket(AGENT_A, self.ticket["id"], "resolved")
        reopened = self.service.transition_ticket(
            AGENT_A, self.ticket["id"], "in_progress")
        self.assertIsNone(reopened["resolved_at"])

    def test_invalid_priority_and_title(self):
        with self.assertRaises(ValidationError):
            self.service.create_ticket(AGENT_A, "标题", priority="critical")
        with self.assertRaises(ValidationError):
            self.service.create_ticket(AGENT_A, "  ")


class ConversationFlowTest(unittest.TestCase):
    def setUp(self):
        self.service = make_service()
        seed_kb(self.service)
        self.conv = self.service.create_conversation(AGENT_A, "客户甲", "退款咨询")
        self.service.add_message(AGENT_A, self.conv["id"], "customer", "退款多久到账？")

    def test_handoff_then_claim(self):
        handed = self.service.handoff_to_human(AGENT_A, self.conv["id"], "需人工核查")
        self.assertEqual(handed["status"], "human_queue")
        self.assertEqual(handed["messages"][-1]["sender_type"], "system")
        claimed = self.service.claim_conversation(AGENT_A, self.conv["id"])
        self.assertEqual(claimed["status"], "human_handling")
        self.assertEqual(claimed["assigned_to"], "agent_a")

    def test_double_handoff_rejected(self):
        self.service.handoff_to_human(AGENT_A, self.conv["id"])
        with self.assertRaises(InvalidTransitionError):
            self.service.handoff_to_human(AGENT_A, self.conv["id"])

    def test_resolved_conversation_rejects_messages_and_ai(self):
        self.service.resolve_conversation(AGENT_A, self.conv["id"])
        with self.assertRaises(InvalidTransitionError):
            self.service.add_message(AGENT_A, self.conv["id"], "agent", "补充")
        with self.assertRaises(InvalidTransitionError):
            self.service.generate_ai_reply(AGENT_A, self.conv["id"])
        with self.assertRaises(InvalidTransitionError):
            self.service.resolve_conversation(AGENT_A, self.conv["id"])

    def test_rating_upsert_and_validation(self):
        self.service.rate_conversation(AGENT_A, self.conv["id"], 4)
        self.service.rate_conversation(AGENT_A, self.conv["id"], 5, "改评")
        conv = self.service.get_conversation(AGENT_A, self.conv["id"])
        self.assertEqual(conv["rating"]["score"], 5)
        for bad in (0, 6, 4.5, True, "5", None):
            with self.assertRaises(ValidationError):
                self.service.rate_conversation(AGENT_A, self.conv["id"], bad)

    def test_status_filter_and_validation(self):
        self.service.handoff_to_human(AGENT_A, self.conv["id"])
        queued = self.service.list_conversations(AGENT_A, status="human_queue")
        self.assertEqual([c["id"] for c in queued], [self.conv["id"]])
        with self.assertRaises(ValidationError):
            self.service.list_conversations(AGENT_A, status="unknown")


if __name__ == "__main__":
    unittest.main()
