"""Fictional demo data — invented companies, people, and conversations.

Nothing here is real customer data or a production metric; it exists only so
the dashboard, search, and workflows can be demonstrated offline.
"""

from datetime import datetime, timedelta, timezone

from .rbac import Actor


def _ts(days_ago=0, minutes=0):
    moment = datetime.now(timezone.utc) - timedelta(days=days_ago, minutes=minutes)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


KB_ACME = [
    ("退款到账时间说明",
     "退款审核通过后，款项将原路退回支付账户。银行卡退款通常需要 3 到 5 个工作日到账，"
     "余额支付退款通常 24 小时内到账。若超过上述时间仍未收到，请提供订单号转人工核查。",
     "退款,到账"),
    ("物流配送与改地址",
     "订单发货后会生成物流单号，可在订单详情页查看配送进度。未发货订单可在订单详情页修改"
     "收货地址；已发货订单无法直接改地址，可联系快递网点协商转寄，可能产生额外费用。",
     "物流,配送,地址"),
    ("账号登录与密码找回",
     "忘记密码时可在登录页选择找回密码，通过注册时绑定的验证方式重置。连续输错密码 5 次"
     "账号将锁定 30 分钟。不要向任何人透露验证码，客服不会索要验证码。",
     "账号,登录,密码"),
    ("发票开具与修改",
     "订单完成后可在订单详情页申请电子发票，填写发票抬头与税号后 1 个工作日内开具。"
     "发票抬头填错可在开具后 30 天内申请红冲重开，纸质发票需寄回原件。",
     "发票,抬头,税号"),
    ("退换货政策",
     "签收后 7 天内可申请无理由退货，商品需保持完好且配件齐全。质量问题 15 天内可换货。"
     "退货运费由责任方承担，审核通过后按原支付方式退款。",
     "退货,换货"),
    ("会员积分规则",
     "消费 1 元积 1 分，积分可在结算时抵扣，100 积分抵 1 元。积分有效期为获得之日起"
     "12 个月，过期自动清零，退货订单的积分会相应扣回。",
     "会员,积分"),
]

KB_BETA = [
    ("课程退款规则（示例租户）",
     "开课前可全额退款；开课后 7 天内按未上课时比例退款。退款原路退回，到账时间以支付渠道为准。",
     "课程,退款"),
    ("直播回放查看方式（示例租户）",
     "课程结束后 24 小时内生成回放，可在我的课程中观看，回放保留 90 天。",
     "回放,课程"),
]


def seed_demo(service) -> bool:
    """Populate demo tenants/users/content once. Returns True if seeded."""
    if service.has_tenants():
        return False

    service.create_tenant("tenant_acme", "示例电商（虚构）")
    service.create_tenant("tenant_beta", "示例教育（虚构）")
    for tenant, user, name, role in [
        ("tenant_acme", "admin_li", "李管理员（虚构）", "admin"),
        ("tenant_acme", "agent_wang", "王客服（虚构）", "agent"),
        ("tenant_acme", "viewer_chen", "陈只读（虚构）", "viewer"),
        ("tenant_beta", "admin_zhao", "赵管理员（虚构）", "admin"),
        ("tenant_beta", "agent_sun", "孙客服（虚构）", "agent"),
    ]:
        service.create_user(tenant, user, name, role)

    acme_agent = Actor("tenant_acme", "agent_wang", "agent")
    acme_admin = Actor("tenant_acme", "admin_li", "admin")
    beta_agent = Actor("tenant_beta", "agent_sun", "agent")

    for title, content, tags in KB_ACME:
        service.create_kb_article(acme_agent, title, content, tags)
    for title, content, tags in KB_BETA:
        service.create_kb_article(beta_agent, title, content, tags)

    # Conversation 1: AI answered from KB, resolved, rated 5.
    c1 = service.create_conversation(
        acme_agent, "客户甲（虚构）", "退款多久到账", created_at=_ts(2, 120))
    service.add_message(acme_agent, c1["id"], "customer",
                        "你好，我申请的退款多久能到账？", created_at=_ts(2, 119))
    service.generate_ai_reply(acme_agent, c1["id"], created_at=_ts(2, 118))
    service.resolve_conversation(acme_agent, c1["id"])
    service.rate_conversation(acme_agent, c1["id"], 5, "答复清楚（虚构评价）")

    # Conversation 2: handed off to a human, in progress.
    c2 = service.create_conversation(
        acme_agent, "客户乙（虚构）", "包裹显示签收但没收到", created_at=_ts(1, 60))
    service.add_message(acme_agent, c2["id"], "customer",
                        "物流显示已签收，但我没有收到包裹，怎么办？",
                        created_at=_ts(1, 59))
    service.generate_ai_reply(acme_agent, c2["id"], created_at=_ts(1, 58))
    service.handoff_to_human(acme_agent, c2["id"], "签收异常需人工核查", created_at=_ts(1, 57))
    service.claim_conversation(acme_agent, c2["id"])
    service.add_message(acme_agent, c2["id"], "agent",
                        "您好，我已联系快递网点核查签收记录，今天内给您回复。",
                        created_at=_ts(1, 50))

    # Conversation 3: waiting in the human queue.
    c3 = service.create_conversation(
        acme_agent, "客户丙（虚构）", "发票抬头写错了", created_at=_ts(0, 30))
    service.add_message(acme_agent, c3["id"], "customer",
                        "发票抬头写错了，能重新开吗？", created_at=_ts(0, 29))
    service.generate_ai_reply(acme_agent, c3["id"], created_at=_ts(0, 28))
    service.handoff_to_human(acme_agent, c3["id"], "客户要求人工确认", created_at=_ts(0, 27))

    # Conversation 4: resolved + rated 4 (dashboard variety).
    c4 = service.create_conversation(
        acme_admin, "客户丁（虚构）", "积分怎么抵扣", created_at=_ts(3, 200))
    service.add_message(acme_admin, c4["id"], "customer",
                        "会员积分怎么抵扣现金？", created_at=_ts(3, 198))
    service.generate_ai_reply(acme_admin, c4["id"], created_at=_ts(3, 197))
    service.resolve_conversation(acme_admin, c4["id"])
    service.rate_conversation(acme_admin, c4["id"], 4, "基本满意（虚构评价）")

    # Tickets in several states.
    t1 = service.create_ticket(acme_agent, "核查签收异常包裹",
                               "客户乙反馈显示签收未收到，已联系网点。",
                               priority="high", conversation_id=c2["id"])
    service.transition_ticket(acme_agent, t1["id"], "in_progress")
    t2 = service.create_ticket(acme_agent, "发票红冲重开跟进",
                               "客户丙发票抬头错误，等待确认新抬头。",
                               priority="normal", conversation_id=c3["id"])
    service.transition_ticket(acme_agent, t2["id"], "in_progress")
    service.transition_ticket(acme_agent, t2["id"], "waiting_customer")
    service.create_ticket(acme_admin, "补充知识库：大促发货时效",
                          "大促期间发货时效说明待运营确认后入库。",
                          priority="low")

    # Second tenant content — proves isolation in the demo switcher.
    b1 = service.create_conversation(
        beta_agent, "学员甲（虚构）", "课程退款咨询", created_at=_ts(1, 90))
    service.add_message(beta_agent, b1["id"], "customer",
                        "开课后还能退款吗？", created_at=_ts(1, 89))
    service.generate_ai_reply(beta_agent, b1["id"], created_at=_ts(1, 88))
    return True
