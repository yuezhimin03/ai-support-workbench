import json
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from app.seed import seed_demo
from app.server import make_handler
from app.service import SupportService
from tests.helpers import ADMIN_A, AGENT_A, AGENT_B, make_service, seed_kb


class DashboardTest(unittest.TestCase):
    def setUp(self):
        self.service = make_service()
        seed_kb(self.service)
        # Conv 1: customer at T, AI reply generated "now" is not controllable,
        # so first-response uses explicit timestamps on manual messages.
        c1 = self.service.create_conversation(
            AGENT_A, "客户甲", "退款", created_at="2026-01-01T10:00:00Z")
        self.service.add_message(AGENT_A, c1["id"], "customer", "退款多久到账？",
                                 created_at="2026-01-01T10:00:00Z")
        self.service.add_message(AGENT_A, c1["id"], "agent", "3 到 5 个工作日。",
                                 created_at="2026-01-01T10:02:00Z")  # +120s
        self.service.resolve_conversation(AGENT_A, c1["id"])
        self.service.rate_conversation(AGENT_A, c1["id"], 5)
        # Conv 2: handed off, unresolved, rated 3.
        c2 = self.service.create_conversation(
            AGENT_A, "客户乙", "物流", created_at="2026-01-02T09:00:00Z")
        self.service.add_message(AGENT_A, c2["id"], "customer", "包裹在哪？",
                                 created_at="2026-01-02T09:00:00Z")
        self.service.handoff_to_human(AGENT_A, c2["id"], "需人工")
        self.service.rate_conversation(AGENT_A, c2["id"], 3)
        self.service.create_ticket(AGENT_A, "跟进物流")

    def test_dashboard_aggregates(self):
        d = self.service.dashboard(AGENT_A)
        self.assertEqual(d["total_conversations"], 2)
        self.assertEqual(d["resolved_conversations"], 1)
        self.assertEqual(d["resolution_rate"], 0.5)
        self.assertEqual(d["handoff_count"], 1)
        self.assertEqual(d["handoff_rate"], 0.5)
        self.assertEqual(d["avg_satisfaction"], 4.0)
        self.assertEqual(d["satisfaction_distribution"]["5"], 1)
        self.assertEqual(d["satisfaction_distribution"]["3"], 1)
        self.assertEqual(d["avg_first_response_seconds"], 120.0)
        self.assertEqual(d["open_tickets"], 1)
        self.assertEqual(d["kb_article_count"], 2)
        self.assertEqual(
            d["conversations_per_day"],
            [{"date": "2026-01-01", "count": 1},
             {"date": "2026-01-02", "count": 1}])

    def test_dashboard_is_tenant_scoped(self):
        d = self.service.dashboard(AGENT_B)
        self.assertEqual(d["total_conversations"], 0)
        self.assertEqual(d["kb_article_count"], 1)
        self.assertIsNone(d["avg_satisfaction"])

    def test_audit_records_key_actions(self):
        actions = [row["action"] for row in self.service.list_audit_logs(ADMIN_A)]
        for expected in ("conversation.create", "message.create",
                         "conversation.handoff", "conversation.resolve",
                         "conversation.rate", "ticket.create", "kb.create"):
            self.assertIn(expected, actions)


class SeedTest(unittest.TestCase):
    def test_seed_demo_is_idempotent_and_multi_tenant(self):
        from app.ai_client import MockAIClient
        service = SupportService(":memory:", ai_client=MockAIClient())
        self.assertTrue(seed_demo(service))
        self.assertFalse(seed_demo(service))  # second call is a no-op
        users = service.list_demo_users()
        self.assertEqual({u["tenant_id"] for u in users},
                         {"tenant_acme", "tenant_beta"})
        self.assertEqual({u["role"] for u in users},
                         {"admin", "agent", "viewer"})


class HttpEndToEndTest(unittest.TestCase):
    """Full flow over a real socket: auth -> create -> AI reply -> dashboard."""

    @classmethod
    def setUpClass(cls):
        from app.ai_client import MockAIClient
        cls.service = SupportService(":memory:", ai_client=MockAIClient())
        seed_demo(cls.service)
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(cls.service))
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def _request(self, method, path, body=None, headers=None):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Content-Type": "application/json", **(headers or {})},
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode())

    AGENT = {"X-Tenant-Id": "tenant_acme", "X-User-Id": "agent_wang",
             "X-Role": "agent"}
    VIEWER = {"X-Tenant-Id": "tenant_acme", "X-User-Id": "viewer_chen",
              "X-Role": "viewer"}
    BETA = {"X-Tenant-Id": "tenant_beta", "X-User-Id": "agent_sun",
            "X-Role": "agent"}

    def test_full_support_flow(self):
        status, conv = self._request(
            "POST", "/api/conversations",
            {"customer_name": "客户戊（虚构）", "subject": "退款咨询"}, self.AGENT)
        self.assertEqual(status, 201)
        cid = conv["id"]
        status, _ = self._request(
            "POST", f"/api/conversations/{cid}/messages",
            {"sender_type": "customer", "body": "退款多久到账？"}, self.AGENT)
        self.assertEqual(status, 201)
        status, outcome = self._request(
            "POST", f"/api/conversations/{cid}/ai-reply", {}, self.AGENT)
        self.assertEqual(status, 200)
        self.assertEqual(outcome["provider"], "mock")
        self.assertTrue(outcome["citations"])
        status, handed = self._request(
            "POST", f"/api/conversations/{cid}/handoff",
            {"reason": "客户要求人工"}, self.AGENT)
        self.assertEqual(handed["status"], "human_queue")
        status, dashboard = self._request("GET", "/api/dashboard", headers=self.AGENT)
        self.assertEqual(status, 200)
        self.assertGreaterEqual(dashboard["total_conversations"], 5)
        # Cross-tenant read over HTTP is a 404, viewer write is a 403.
        status, _ = self._request(
            "GET", f"/api/conversations/{cid}", headers=self.BETA)
        self.assertEqual(status, 404)
        status, _ = self._request(
            "POST", "/api/tickets", {"title": "越权工单"}, self.VIEWER)
        self.assertEqual(status, 403)

    def test_auth_and_health_and_static(self):
        status, _ = self._request("GET", "/api/conversations")
        self.assertEqual(status, 401)
        status, health = self._request("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(health["ai_provider"], "mock")
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/")
        with urllib.request.urlopen(req, timeout=5) as resp:
            html = resp.read().decode()
        self.assertIn("AI 客服工作台", html)
        self.assertIn("user-switcher", html)


if __name__ == "__main__":
    unittest.main()
