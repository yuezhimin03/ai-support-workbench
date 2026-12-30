"""Shared fixtures: two tenants, three roles, small fictional KB."""

from app.ai_client import MockAIClient
from app.rbac import Actor
from app.service import SupportService


def make_service():
    service = SupportService(":memory:", ai_client=MockAIClient())
    service.create_tenant("tenant_a", "租户A（虚构）")
    service.create_tenant("tenant_b", "租户B（虚构）")
    for tenant, user, role in [
        ("tenant_a", "admin_a", "admin"),
        ("tenant_a", "agent_a", "agent"),
        ("tenant_a", "viewer_a", "viewer"),
        ("tenant_b", "admin_b", "admin"),
        ("tenant_b", "agent_b", "agent"),
    ]:
        service.create_user(tenant, user, user, role)
    return service


ADMIN_A = Actor("tenant_a", "admin_a", "admin")
AGENT_A = Actor("tenant_a", "agent_a", "agent")
VIEWER_A = Actor("tenant_a", "viewer_a", "viewer")
ADMIN_B = Actor("tenant_b", "admin_b", "admin")
AGENT_B = Actor("tenant_b", "agent_b", "agent")


def seed_kb(service):
    service.create_kb_article(
        AGENT_A, "退款到账时间",
        "退款审核通过后原路退回，银行卡退款 3 到 5 个工作日到账。", "退款")
    service.create_kb_article(
        AGENT_A, "物流配送说明",
        "发货后生成物流单号，可在订单详情查看配送进度。", "物流")
    service.create_kb_article(
        AGENT_B, "课程退款规则",
        "开课前全额退款，开课后按未上课时比例退款。", "课程")
