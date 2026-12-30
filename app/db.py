"""SQLite persistence. Every business table carries ``tenant_id`` and every
query in the service layer filters on it — that column is the isolation
boundary, backed by composite indexes."""

import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS tenants (
    id   TEXT PRIMARY KEY,
    name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS users (
    tenant_id TEXT NOT NULL REFERENCES tenants(id),
    id        TEXT NOT NULL,
    name      TEXT NOT NULL,
    role      TEXT NOT NULL CHECK (role IN ('admin','agent','viewer')),
    PRIMARY KEY (tenant_id, id)
);
CREATE TABLE IF NOT EXISTS conversations (
    id            TEXT PRIMARY KEY,
    tenant_id     TEXT NOT NULL REFERENCES tenants(id),
    customer_name TEXT NOT NULL,
    subject       TEXT NOT NULL,
    channel       TEXT NOT NULL DEFAULT 'web',
    status        TEXT NOT NULL DEFAULT 'open'
                  CHECK (status IN ('open','ai_handling','human_queue',
                                    'human_handling','resolved','closed')),
    assigned_to   TEXT,
    handoff_reason TEXT,
    created_at    TEXT NOT NULL,
    resolved_at   TEXT
);
CREATE TABLE IF NOT EXISTS messages (
    id              TEXT PRIMARY KEY,
    tenant_id       TEXT NOT NULL,
    conversation_id TEXT NOT NULL REFERENCES conversations(id),
    sender_type     TEXT NOT NULL CHECK (sender_type IN ('customer','agent','ai','system')),
    sender_id       TEXT,
    body            TEXT NOT NULL,
    citations       TEXT NOT NULL DEFAULT '[]',
    provider        TEXT,
    created_at      TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tickets (
    id              TEXT PRIMARY KEY,
    tenant_id       TEXT NOT NULL,
    conversation_id TEXT,
    title           TEXT NOT NULL,
    description     TEXT NOT NULL DEFAULT '',
    priority        TEXT NOT NULL DEFAULT 'normal'
                    CHECK (priority IN ('low','normal','high','urgent')),
    status          TEXT NOT NULL DEFAULT 'open'
                    CHECK (status IN ('open','in_progress','waiting_customer',
                                      'resolved','closed')),
    assignee        TEXT,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    resolved_at     TEXT
);
CREATE TABLE IF NOT EXISTS kb_articles (
    id         TEXT PRIMARY KEY,
    tenant_id  TEXT NOT NULL,
    title      TEXT NOT NULL,
    content    TEXT NOT NULL,
    tags       TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ratings (
    tenant_id       TEXT NOT NULL,
    conversation_id TEXT NOT NULL,
    score           INTEGER NOT NULL CHECK (score BETWEEN 1 AND 5),
    comment         TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL,
    PRIMARY KEY (tenant_id, conversation_id)
);
CREATE TABLE IF NOT EXISTS audit_logs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id   TEXT NOT NULL,
    actor_id    TEXT NOT NULL,
    actor_role  TEXT NOT NULL,
    action      TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id   TEXT NOT NULL,
    detail      TEXT NOT NULL DEFAULT '{}',
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_conv_tenant ON conversations(tenant_id, status);
CREATE INDEX IF NOT EXISTS idx_msg_tenant_conv ON messages(tenant_id, conversation_id, created_at);
CREATE INDEX IF NOT EXISTS idx_ticket_tenant ON tickets(tenant_id, status);
CREATE INDEX IF NOT EXISTS idx_kb_tenant ON kb_articles(tenant_id);
CREATE INDEX IF NOT EXISTS idx_audit_tenant ON audit_logs(tenant_id, created_at);
"""


def connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.commit()
