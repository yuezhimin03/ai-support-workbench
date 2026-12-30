import unittest

from app.errors import ForbiddenError, NotFoundError, UnauthorizedError
from app.rbac import PERMISSIONS, has_permission
from tests.helpers import ADMIN_A, AGENT_A, AGENT_B, VIEWER_A, make_service, seed_kb


class TenantIsolationTest(unittest.TestCase):
    def setUp(self):
        self.service = make_service()
        seed_kb(self.service)
        self.conv = self.service.create_conversation(AGENT_A, "客户甲", "退款咨询")
        self.service.add_message(AGENT_A, self.conv["id"], "customer", "退款多久到账？")
        self.ticket = self.service.create_ticket(AGENT_A, "跟进退款")

    def test_cross_tenant_conversation_is_not_found(self):
        with self.assertRaises(NotFoundError):
            self.service.get_conversation(AGENT_B, self.conv["id"])

    def test_conversation_lists_are_tenant_scoped(self):
        self.assertEqual(len(self.service.list_conversations(AGENT_A)), 1)
        self.assertEqual(self.service.list_conversations(AGENT_B), [])

    def test_cross_tenant_ticket_is_not_found(self):
        with self.assertRaises(NotFoundError):
            self.service.get_ticket(AGENT_B, self.ticket["id"])
        with self.assertRaises(NotFoundError):
            self.service.transition_ticket(AGENT_B, self.ticket["id"], "in_progress")

    def test_kb_search_never_leaks_other_tenant(self):
        hits_b = self.service.search_kb(AGENT_B, "退款到账")
        titles = [h["title"] for h in hits_b]
        self.assertNotIn("退款到账时间", titles)
        hits_a = self.service.search_kb(AGENT_A, "课程退款")
        self.assertNotIn("课程退款规则", [h["title"] for h in hits_a])

    def test_cross_tenant_writes_are_rejected(self):
        with self.assertRaises(NotFoundError):
            self.service.add_message(AGENT_B, self.conv["id"], "agent", "越权回复")
        with self.assertRaises(NotFoundError):
            self.service.rate_conversation(AGENT_B, self.conv["id"], 5)
        with self.assertRaises(NotFoundError):
            self.service.handoff_to_human(AGENT_B, self.conv["id"])
        with self.assertRaises(NotFoundError):
            self.service.generate_ai_reply(AGENT_B, self.conv["id"])

    def test_ticket_cannot_reference_other_tenant_conversation(self):
        with self.assertRaises(NotFoundError):
            self.service.create_ticket(
                AGENT_B, "跨租户工单", conversation_id=self.conv["id"])


class RbacTest(unittest.TestCase):
    def setUp(self):
        self.service = make_service()
        seed_kb(self.service)
        self.conv = self.service.create_conversation(AGENT_A, "客户甲", "咨询")
        self.service.add_message(AGENT_A, self.conv["id"], "customer", "退款多久到账？")

    def test_viewer_is_read_only(self):
        with self.assertRaises(ForbiddenError):
            self.service.create_conversation(VIEWER_A, "客户", "主题")
        with self.assertRaises(ForbiddenError):
            self.service.add_message(VIEWER_A, self.conv["id"], "agent", "回复")
        with self.assertRaises(ForbiddenError):
            self.service.create_ticket(VIEWER_A, "工单")
        with self.assertRaises(ForbiddenError):
            self.service.create_kb_article(VIEWER_A, "标题", "内容")

    def test_viewer_cannot_generate_ai_reply(self):
        with self.assertRaises(ForbiddenError):
            self.service.generate_ai_reply(VIEWER_A, self.conv["id"])

    def test_viewer_can_read(self):
        self.assertEqual(len(self.service.list_conversations(VIEWER_A)), 1)
        self.assertTrue(self.service.search_kb(VIEWER_A, "退款"))
        self.assertEqual(self.service.dashboard(VIEWER_A)["total_conversations"], 1)

    def test_audit_is_admin_only(self):
        with self.assertRaises(ForbiddenError):
            self.service.list_audit_logs(AGENT_A)
        with self.assertRaises(ForbiddenError):
            self.service.list_audit_logs(VIEWER_A)
        self.assertTrue(self.service.list_audit_logs(ADMIN_A))

    def test_permission_matrix_shape(self):
        self.assertTrue(has_permission("admin", "audit:read"))
        self.assertFalse(has_permission("agent", "audit:read"))
        self.assertFalse(has_permission("viewer", "conversation:write"))
        self.assertTrue(set(PERMISSIONS["viewer"]) < set(PERMISSIONS["agent"]))
        self.assertTrue(set(PERMISSIONS["agent"]) < set(PERMISSIONS["admin"]))

    def test_authenticate_requires_matching_triple(self):
        actor = self.service.authenticate("tenant_a", "agent_a", "agent")
        self.assertEqual(actor.role, "agent")
        with self.assertRaises(UnauthorizedError):  # role escalation attempt
            self.service.authenticate("tenant_a", "agent_a", "admin")
        with self.assertRaises(UnauthorizedError):  # user from another tenant
            self.service.authenticate("tenant_b", "agent_a", "agent")
        with self.assertRaises(UnauthorizedError):
            self.service.authenticate("", "", "")


if __name__ == "__main__":
    unittest.main()
