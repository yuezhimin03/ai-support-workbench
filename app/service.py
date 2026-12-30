"""Business logic for the support workbench.

Design rules enforced here (and covered by tests):
* Tenant isolation — every read/write is filtered by ``actor.tenant_id``;
  an id belonging to another tenant behaves as "not found", never leaks.
* RBAC — each method requires an explicit permission (see app/rbac.py).
* Ticket / conversation state machines — illegal transitions are rejected.
* Audit — every mutating operation appends an audit-log row.
"""

import json
import threading
import uuid
from datetime import datetime, timezone

from .ai_client import ai_client_from_env
from .bm25 import BM25Index, make_snippet
from .db import connect, init_schema
from .errors import (
    InvalidTransitionError,
    NotFoundError,
    UnauthorizedError,
    ValidationError,
)
from .rbac import Actor, require

TICKET_TRANSITIONS = {
    "open": {"in_progress", "resolved", "closed"},
    "in_progress": {"waiting_customer", "resolved", "closed"},
    "waiting_customer": {"in_progress", "resolved", "closed"},
    "resolved": {"closed", "in_progress"},   # in_progress == reopen
    "closed": set(),
}

CONVERSATION_STATUSES = (
    "open", "ai_handling", "human_queue", "human_handling", "resolved", "closed",
)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_ts(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _clean(value, field: str, max_len: int = 4000) -> str:
    text = str(value or "").strip()
    if not text:
        raise ValidationError(f"{field} is required")
    if len(text) > max_len:
        raise ValidationError(f"{field} is too long (max {max_len})")
    return text


class SupportService:
    def __init__(self, db_path: str = ":memory:", ai_client=None):
        self._conn = connect(db_path)
        self._lock = threading.RLock()
        init_schema(self._conn)
        self.ai_client = ai_client if ai_client is not None else ai_client_from_env()

    # -- plumbing ---------------------------------------------------------
    def _query(self, sql, params=()):
        with self._lock:
            return [dict(row) for row in self._conn.execute(sql, params).fetchall()]

    def _query_one(self, sql, params=()):
        rows = self._query(sql, params)
        return rows[0] if rows else None

    def _execute(self, sql, params=()):
        with self._lock:
            self._conn.execute(sql, params)
            self._conn.commit()

    def _audit(self, actor: Actor, action, entity_type, entity_id, detail=None):
        self._execute(
            "INSERT INTO audit_logs(tenant_id, actor_id, actor_role, action,"
            " entity_type, entity_id, detail, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (actor.tenant_id, actor.user_id, actor.role, action, entity_type,
             str(entity_id), json.dumps(detail or {}, ensure_ascii=False), _now()),
        )

    # -- tenants / users / auth -------------------------------------------
    def create_tenant(self, tenant_id: str, name: str) -> dict:
        tenant_id = _clean(tenant_id, "tenant_id", 64)
        name = _clean(name, "name", 128)
        self._execute("INSERT OR IGNORE INTO tenants(id, name) VALUES (?,?)",
                      (tenant_id, name))
        return {"id": tenant_id, "name": name}

    def create_user(self, tenant_id: str, user_id: str, name: str, role: str) -> dict:
        if not self._query_one("SELECT id FROM tenants WHERE id=?", (tenant_id,)):
            raise NotFoundError(f"tenant not found: {tenant_id}")
        Actor(tenant_id, user_id, role)  # validates role
        self._execute(
            "INSERT OR REPLACE INTO users(tenant_id, id, name, role) VALUES (?,?,?,?)",
            (tenant_id, user_id, _clean(name, "name", 128), role),
        )
        return {"tenant_id": tenant_id, "id": user_id, "name": name, "role": role}

    def authenticate(self, tenant_id: str, user_id: str, role: str) -> Actor:
        """Demo header auth: the (tenant, user, role) triple must match a
        seeded user exactly. Production would replace this with sessions/JWT."""
        if not tenant_id or not user_id or not role:
            raise UnauthorizedError("missing X-Tenant-Id / X-User-Id / X-Role headers")
        row = self._query_one(
            "SELECT * FROM users WHERE tenant_id=? AND id=?", (tenant_id, user_id))
        if row is None or row["role"] != role:
            raise UnauthorizedError("unknown user or role mismatch for tenant")
        return Actor(tenant_id=tenant_id, user_id=user_id, role=role)

    def list_demo_users(self) -> list:
        """Seeded users for the front-end role switcher (demo only)."""
        return self._query(
            "SELECT u.tenant_id, t.name AS tenant_name, u.id, u.name, u.role"
            " FROM users u JOIN tenants t ON t.id = u.tenant_id"
            " ORDER BY u.tenant_id, u.role, u.id")

    def has_tenants(self) -> bool:
        return bool(self._query_one("SELECT id FROM tenants LIMIT 1"))

    # -- conversations & messages ------------------------------------------
    def create_conversation(self, actor, customer_name, subject,
                            channel="web", created_at=None) -> dict:
        require(actor, "conversation:write")
        conv_id = _new_id("conv")
        ts = created_at or _now()
        self._execute(
            "INSERT INTO conversations(id, tenant_id, customer_name, subject,"
            " channel, status, created_at) VALUES (?,?,?,?,?,'open',?)",
            (conv_id, actor.tenant_id, _clean(customer_name, "customer_name", 128),
             _clean(subject, "subject", 256), _clean(channel, "channel", 32), ts),
        )
        self._audit(actor, "conversation.create", "conversation", conv_id)
        return self.get_conversation(actor, conv_id)

    def list_conversations(self, actor, status=None) -> list:
        require(actor, "conversation:read")
        sql = ("SELECT c.*, (SELECT COUNT(*) FROM messages m"
               " WHERE m.conversation_id=c.id AND m.tenant_id=c.tenant_id)"
               " AS message_count FROM conversations c WHERE c.tenant_id=?")
        params = [actor.tenant_id]
        if status:
            if status not in CONVERSATION_STATUSES:
                raise ValidationError(f"unknown conversation status: {status}")
            sql += " AND c.status=?"
            params.append(status)
        sql += " ORDER BY c.created_at DESC"
        return self._query(sql, params)

    def _get_conversation_row(self, actor, conversation_id) -> dict:
        row = self._query_one(
            "SELECT * FROM conversations WHERE id=? AND tenant_id=?",
            (conversation_id, actor.tenant_id))
        if row is None:
            # Cross-tenant ids are indistinguishable from missing ids.
            raise NotFoundError("conversation not found")
        return row

    def get_conversation(self, actor, conversation_id) -> dict:
        require(actor, "conversation:read")
        conv = self._get_conversation_row(actor, conversation_id)
        messages = self._query(
            "SELECT * FROM messages WHERE conversation_id=? AND tenant_id=?"
            " ORDER BY created_at, rowid",
            (conversation_id, actor.tenant_id))
        for msg in messages:
            msg["citations"] = json.loads(msg.get("citations") or "[]")
        rating = self._query_one(
            "SELECT score, comment, created_at FROM ratings"
            " WHERE tenant_id=? AND conversation_id=?",
            (actor.tenant_id, conversation_id))
        return {**conv, "messages": messages, "rating": rating}

    def add_message(self, actor, conversation_id, sender_type, body,
                    sender_id=None, citations=None, provider=None,
                    created_at=None) -> dict:
        require(actor, "conversation:write")
        if sender_type not in ("customer", "agent", "ai", "system"):
            raise ValidationError(f"unknown sender_type: {sender_type}")
        conv = self._get_conversation_row(actor, conversation_id)
        if conv["status"] in ("resolved", "closed") and sender_type != "system":
            raise InvalidTransitionError(
                f"cannot add messages to a {conv['status']} conversation")
        msg_id = _new_id("msg")
        ts = created_at or _now()
        self._execute(
            "INSERT INTO messages(id, tenant_id, conversation_id, sender_type,"
            " sender_id, body, citations, provider, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (msg_id, actor.tenant_id, conversation_id, sender_type,
             sender_id or actor.user_id, _clean(body, "body"),
             json.dumps(citations or [], ensure_ascii=False), provider, ts),
        )
        self._audit(actor, "message.create", "conversation", conversation_id,
                    {"sender_type": sender_type})
        return self._query_one("SELECT * FROM messages WHERE id=?", (msg_id,))

    # -- AI reply / handoff / claim / resolve / rating ---------------------
    def generate_ai_reply(self, actor, conversation_id, question=None,
                          created_at=None) -> dict:
        require(actor, "ai:generate")
        conv = self.get_conversation(actor, conversation_id)
        if conv["status"] in ("resolved", "closed"):
            raise InvalidTransitionError(
                f"cannot generate AI reply for a {conv['status']} conversation")
        if not question:
            customer_msgs = [m for m in conv["messages"]
                             if m["sender_type"] == "customer"]
            if not customer_msgs:
                raise ValidationError("no customer message to reply to")
            question = customer_msgs[-1]["body"]
        citations = self.search_kb(actor, question, top_k=3)
        result = self.ai_client.generate_reply(question, citations)
        message = self.add_message(
            actor, conversation_id, "ai", result["text"], sender_id="ai-assistant",
            citations=citations, provider=result["provider"],
            created_at=created_at)
        if conv["status"] == "open":
            self._execute(
                "UPDATE conversations SET status='ai_handling'"
                " WHERE id=? AND tenant_id=?", (conversation_id, actor.tenant_id))
        self._audit(actor, "ai.reply", "conversation", conversation_id,
                    {"provider": result["provider"], "model": result["model"],
                     "citation_count": len(citations)})
        message["citations"] = citations
        return {"message": message, "provider": result["provider"],
                "model": result["model"], "citations": citations}

    def handoff_to_human(self, actor, conversation_id, reason="",
                         created_at=None) -> dict:
        require(actor, "conversation:write")
        conv = self._get_conversation_row(actor, conversation_id)
        if conv["status"] in ("human_queue", "human_handling", "resolved", "closed"):
            raise InvalidTransitionError(
                f"cannot hand off a conversation in status {conv['status']}")
        self._execute(
            "UPDATE conversations SET status='human_queue', handoff_reason=?"
            " WHERE id=? AND tenant_id=?",
            (str(reason or "")[:256], conversation_id, actor.tenant_id))
        self.add_message(actor, conversation_id, "system",
                         "已转入人工队列，等待客服接入。", sender_id="system",
                         created_at=created_at)
        self._audit(actor, "conversation.handoff", "conversation", conversation_id,
                    {"reason": str(reason or "")[:256]})
        return self.get_conversation(actor, conversation_id)

    def claim_conversation(self, actor, conversation_id) -> dict:
        require(actor, "conversation:write")
        conv = self._get_conversation_row(actor, conversation_id)
        if conv["status"] not in ("human_queue", "open", "ai_handling"):
            raise InvalidTransitionError(
                f"cannot claim a conversation in status {conv['status']}")
        self._execute(
            "UPDATE conversations SET status='human_handling', assigned_to=?"
            " WHERE id=? AND tenant_id=?",
            (actor.user_id, conversation_id, actor.tenant_id))
        self._audit(actor, "conversation.claim", "conversation", conversation_id)
        return self.get_conversation(actor, conversation_id)

    def resolve_conversation(self, actor, conversation_id) -> dict:
        require(actor, "conversation:write")
        conv = self._get_conversation_row(actor, conversation_id)
        if conv["status"] in ("resolved", "closed"):
            raise InvalidTransitionError(
                f"conversation already {conv['status']}")
        self._execute(
            "UPDATE conversations SET status='resolved', resolved_at=?"
            " WHERE id=? AND tenant_id=?",
            (_now(), conversation_id, actor.tenant_id))
        self._audit(actor, "conversation.resolve", "conversation", conversation_id)
        return self.get_conversation(actor, conversation_id)

    def rate_conversation(self, actor, conversation_id, score, comment="") -> dict:
        require(actor, "conversation:write")
        self._get_conversation_row(actor, conversation_id)
        if isinstance(score, bool) or not isinstance(score, int) or not 1 <= score <= 5:
            raise ValidationError("score must be an integer between 1 and 5")
        self._execute(
            "INSERT INTO ratings(tenant_id, conversation_id, score, comment, created_at)"
            " VALUES (?,?,?,?,?) ON CONFLICT(tenant_id, conversation_id)"
            " DO UPDATE SET score=excluded.score, comment=excluded.comment,"
            " created_at=excluded.created_at",
            (actor.tenant_id, conversation_id, score,
             str(comment or "")[:512], _now()))
        self._audit(actor, "conversation.rate", "conversation", conversation_id,
                    {"score": score})
        return {"conversation_id": conversation_id, "score": score,
                "comment": str(comment or "")[:512]}

    # -- tickets ------------------------------------------------------------
    def create_ticket(self, actor, title, description="", priority="normal",
                      conversation_id=None, created_at=None) -> dict:
        require(actor, "ticket:write")
        if priority not in ("low", "normal", "high", "urgent"):
            raise ValidationError(f"unknown priority: {priority}")
        if conversation_id:
            self._get_conversation_row(actor, conversation_id)  # tenant check
        ticket_id = _new_id("tkt")
        ts = created_at or _now()
        self._execute(
            "INSERT INTO tickets(id, tenant_id, conversation_id, title, description,"
            " priority, status, assignee, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,'open',?,?,?)",
            (ticket_id, actor.tenant_id, conversation_id,
             _clean(title, "title", 256), str(description or "")[:4000],
             priority, actor.user_id, ts, ts),
        )
        self._audit(actor, "ticket.create", "ticket", ticket_id,
                    {"priority": priority})
        return self.get_ticket(actor, ticket_id)

    def list_tickets(self, actor, status=None) -> list:
        require(actor, "ticket:read")
        sql = "SELECT * FROM tickets WHERE tenant_id=?"
        params = [actor.tenant_id]
        if status:
            if status not in TICKET_TRANSITIONS:
                raise ValidationError(f"unknown ticket status: {status}")
            sql += " AND status=?"
            params.append(status)
        sql += " ORDER BY created_at DESC"
        return self._query(sql, params)

    def get_ticket(self, actor, ticket_id) -> dict:
        require(actor, "ticket:read")
        row = self._query_one(
            "SELECT * FROM tickets WHERE id=? AND tenant_id=?",
            (ticket_id, actor.tenant_id))
        if row is None:
            raise NotFoundError("ticket not found")
        row["allowed_transitions"] = sorted(TICKET_TRANSITIONS[row["status"]])
        return row

    def transition_ticket(self, actor, ticket_id, to_status) -> dict:
        require(actor, "ticket:write")
        ticket = self.get_ticket(actor, ticket_id)
        allowed = TICKET_TRANSITIONS[ticket["status"]]
        if to_status not in allowed:
            raise InvalidTransitionError(
                f"ticket cannot move {ticket['status']} -> {to_status};"
                f" allowed: {sorted(allowed) or 'none'}")
        resolved_at = _now() if to_status == "resolved" else ticket["resolved_at"]
        if to_status == "in_progress" and ticket["status"] == "resolved":
            resolved_at = None  # reopened
        self._execute(
            "UPDATE tickets SET status=?, updated_at=?, resolved_at=?"
            " WHERE id=? AND tenant_id=?",
            (to_status, _now(), resolved_at, ticket_id, actor.tenant_id))
        self._audit(actor, "ticket.transition", "ticket", ticket_id,
                    {"from": ticket["status"], "to": to_status})
        return self.get_ticket(actor, ticket_id)

    # -- knowledge base -----------------------------------------------------
    def create_kb_article(self, actor, title, content, tags="") -> dict:
        require(actor, "kb:write")
        article_id = _new_id("kb")
        ts = _now()
        self._execute(
            "INSERT INTO kb_articles(id, tenant_id, title, content, tags,"
            " created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
            (article_id, actor.tenant_id, _clean(title, "title", 256),
             _clean(content, "content", 20000), str(tags or "")[:256], ts, ts),
        )
        self._audit(actor, "kb.create", "kb_article", article_id)
        return self._query_one(
            "SELECT * FROM kb_articles WHERE id=? AND tenant_id=?",
            (article_id, actor.tenant_id))

    def list_kb_articles(self, actor) -> list:
        require(actor, "kb:read")
        return self._query(
            "SELECT * FROM kb_articles WHERE tenant_id=? ORDER BY created_at",
            (actor.tenant_id,))

    def search_kb(self, actor, query, top_k=3) -> list:
        require(actor, "kb:read")
        query = _clean(query, "query", 512)
        articles = self.list_kb_articles(actor)  # tenant-scoped by construction
        results = BM25Index(articles).search(query, top_k=max(1, min(int(top_k), 10)))
        return [{
            "article_id": item["document"]["id"],
            "title": item["document"]["title"],
            "snippet": make_snippet(item["document"]["content"], query),
            "score": item["score"],
            "citation": f"[{item['document']['id']}] {item['document']['title']}",
        } for item in results]

    # -- dashboard & audit --------------------------------------------------
    def dashboard(self, actor) -> dict:
        require(actor, "dashboard:read")
        tenant = actor.tenant_id
        conversations = self._query(
            "SELECT * FROM conversations WHERE tenant_id=?", (tenant,))
        messages = self._query(
            "SELECT * FROM messages WHERE tenant_id=? ORDER BY created_at, rowid",
            (tenant,))
        tickets = self._query("SELECT * FROM tickets WHERE tenant_id=?", (tenant,))
        ratings = self._query("SELECT * FROM ratings WHERE tenant_id=?", (tenant,))
        kb_count = self._query_one(
            "SELECT COUNT(*) AS n FROM kb_articles WHERE tenant_id=?", (tenant,))["n"]

        total = len(conversations)
        resolved = sum(1 for c in conversations if c["status"] in ("resolved", "closed"))
        handed_off = sum(1 for c in conversations
                         if c["status"] in ("human_queue", "human_handling")
                         or c["handoff_reason"])
        by_status = {s: 0 for s in CONVERSATION_STATUSES}
        for conv in conversations:
            by_status[conv["status"]] += 1
        ticket_by_status = {s: 0 for s in TICKET_TRANSITIONS}
        for ticket in tickets:
            ticket_by_status[ticket["status"]] += 1

        # Average first-response time: first customer msg -> first agent/ai msg.
        first_customer, first_reply = {}, {}
        for msg in messages:
            cid = msg["conversation_id"]
            if msg["sender_type"] == "customer" and cid not in first_customer:
                first_customer[cid] = msg["created_at"]
            if msg["sender_type"] in ("agent", "ai") and cid not in first_reply:
                first_reply[cid] = msg["created_at"]
        response_seconds = [
            (_parse_ts(first_reply[cid]) - _parse_ts(first_customer[cid])).total_seconds()
            for cid in first_customer
            if cid in first_reply and first_reply[cid] >= first_customer[cid]
        ]

        per_day = {}
        for conv in conversations:
            day = conv["created_at"][:10]
            per_day[day] = per_day.get(day, 0) + 1

        return {
            "tenant_id": tenant,
            "total_conversations": total,
            "resolved_conversations": resolved,
            "resolution_rate": round(resolved / total, 4) if total else 0.0,
            "handoff_count": handed_off,
            "handoff_rate": round(handed_off / total, 4) if total else 0.0,
            "total_messages": len(messages),
            "ai_messages": sum(1 for m in messages if m["sender_type"] == "ai"),
            "avg_first_response_seconds": (
                round(sum(response_seconds) / len(response_seconds), 2)
                if response_seconds else None),
            "rating_count": len(ratings),
            "avg_satisfaction": (
                round(sum(r["score"] for r in ratings) / len(ratings), 2)
                if ratings else None),
            "satisfaction_distribution": {
                str(score): sum(1 for r in ratings if r["score"] == score)
                for score in range(1, 6)},
            "conversations_by_status": by_status,
            "tickets_by_status": ticket_by_status,
            "open_tickets": sum(1 for t in tickets
                                if t["status"] not in ("resolved", "closed")),
            "kb_article_count": kb_count,
            "conversations_per_day": [
                {"date": day, "count": per_day[day]} for day in sorted(per_day)],
        }

    def list_audit_logs(self, actor, limit=100) -> list:
        require(actor, "audit:read")
        rows = self._query(
            "SELECT * FROM audit_logs WHERE tenant_id=?"
            " ORDER BY id DESC LIMIT ?",
            (actor.tenant_id, max(1, min(int(limit), 500))))
        for row in rows:
            row["detail"] = json.loads(row.get("detail") or "{}")
        return rows
