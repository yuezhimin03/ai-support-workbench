"use strict";
/* Vanilla JS front-end: no build step. Identity = demo header auth;
   switching the select re-scopes every request to that tenant/role. */

const state = { user: null, conversationId: null };
const $ = (sel) => document.querySelector(sel);

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

function toast(message) {
  const el = $("#toast");
  el.textContent = message || "";
  el.hidden = !message;
}

async function api(path, options = {}) {
  const headers = { "Content-Type": "application/json" };
  if (state.user) {
    headers["X-Tenant-Id"] = state.user.tenant_id;
    headers["X-User-Id"] = state.user.id;
    headers["X-Role"] = state.user.role;
  }
  const res = await fetch(path, { ...options, headers });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

const post = (path, body = {}) =>
  api(path, { method: "POST", body: JSON.stringify(body) });

async function guard(fn) {
  try { toast(""); await fn(); }
  catch (err) { toast(err.message); }
}

/* ---------- identity / tabs ---------- */
async function initUsers() {
  const users = await api("/api/demo/users");
  const select = $("#user-switcher");
  select.innerHTML = users.map((u, i) =>
    `<option value="${i}">${esc(u.tenant_name)} · ${esc(u.name)}（${esc(u.role)}）</option>`
  ).join("");
  state.user = users[1] || users[0]; // default: acme agent
  select.value = String(users.indexOf(state.user));
  select.onchange = () => guard(async () => {
    state.user = users[Number(select.value)];
    state.conversationId = null;
    await refreshAll();
  });
  const health = await api("/api/health");
  $("#ai-provider").textContent = `AI: ${health.ai_provider} (${health.ai_model})`;
}

$("#tabs").addEventListener("click", (event) => {
  const btn = event.target.closest("button[data-view]");
  if (!btn) return;
  document.querySelectorAll("#tabs button").forEach((b) => b.classList.toggle("active", b === btn));
  document.querySelectorAll(".view").forEach((v) =>
    v.classList.toggle("active", v.id === `view-${btn.dataset.view}`));
  guard(refreshAll);
});

/* ---------- conversations ---------- */
async function loadConversations() {
  const status = $("#conv-filter").value;
  const list = await api(`/api/conversations${status ? `?status=${status}` : ""}`);
  $("#conv-list").innerHTML = list.map((c) => `
    <li data-id="${esc(c.id)}" class="${c.id === state.conversationId ? "selected" : ""}">
      <strong>${esc(c.subject)}</strong>
      <div class="meta">${esc(c.customer_name)} · ${esc(c.status)} ·
        ${c.message_count} 条消息 · ${esc(c.created_at.slice(0, 10))}</div>
    </li>`).join("") || '<li class="meta">暂无会话</li>';
  document.querySelectorAll("#conv-list li[data-id]").forEach((li) => {
    li.onclick = () => guard(async () => {
      state.conversationId = li.dataset.id;
      await loadConversations();
      await loadChat();
    });
  });
}

const SENDER_LABEL = { customer: "客户", agent: "客服", ai: "AI 助手", system: "系统" };

async function loadChat() {
  if (!state.conversationId) {
    $("#chat-empty").hidden = false;
    $("#chat-main").hidden = true;
    return;
  }
  const conv = await api(`/api/conversations/${state.conversationId}`);
  $("#chat-empty").hidden = true;
  $("#chat-main").hidden = false;
  $("#chat-title").textContent = `${conv.subject}（${conv.customer_name}）`;
  $("#chat-status").textContent = conv.status +
    (conv.assigned_to ? ` · 接入: ${conv.assigned_to}` : "");
  $("#chat-messages").innerHTML = conv.messages.map((m) => `
    <div class="msg ${esc(m.sender_type)}">
      <div class="who">${esc(SENDER_LABEL[m.sender_type] || m.sender_type)}
        ${m.provider ? `· ${esc(m.provider)}` : ""} · ${esc(m.created_at.replace("T", " ").slice(0, 16))}</div>
      ${esc(m.body)}
      ${m.citations && m.citations.length ? `<div class="citations">引用：${
        m.citations.map((c, i) => `[${i + 1}] ${esc(c.title)}（score ${c.score}）`).join("；")
      }</div>` : ""}
    </div>`).join("");
  const box = $("#chat-messages");
  box.scrollTop = box.scrollHeight;
  renderRating(conv.rating ? conv.rating.score : 0);
}

function renderRating(score) {
  $("#rating-stars").innerHTML = [1, 2, 3, 4, 5].map((n) =>
    `<button type="button" data-score="${n}" class="${n <= score ? "on" : ""}"
       aria-label="${n} 分">★</button>`).join("");
  $("#rating-current").textContent = score ? `当前 ${score} 分` : "未评分";
  document.querySelectorAll("#rating-stars button").forEach((btn) => {
    btn.onclick = () => guard(async () => {
      await post(`/api/conversations/${state.conversationId}/rating`,
                 { score: Number(btn.dataset.score) });
      await loadChat();
    });
  });
}

$("#conv-filter").onchange = () => guard(loadConversations);
$("#conv-create").onsubmit = (e) => {
  e.preventDefault();
  guard(async () => {
    const data = Object.fromEntries(new FormData(e.target));
    const conv = await post("/api/conversations", data);
    state.conversationId = conv.id;
    e.target.reset();
    await loadConversations(); await loadChat();
  });
};
$("#msg-form").onsubmit = (e) => {
  e.preventDefault();
  guard(async () => {
    const data = Object.fromEntries(new FormData(e.target));
    await post(`/api/conversations/${state.conversationId}/messages`, data);
    e.target.body.value = "";
    await loadChat(); await loadConversations();
  });
};
$("#btn-ai").onclick = () => guard(async () => {
  await post(`/api/conversations/${state.conversationId}/ai-reply`);
  await loadChat(); await loadConversations();
});
$("#btn-handoff").onclick = () => guard(async () => {
  await post(`/api/conversations/${state.conversationId}/handoff`,
             { reason: "客服手动转人工（演示）" });
  await loadChat(); await loadConversations();
});
$("#btn-claim").onclick = () => guard(async () => {
  await post(`/api/conversations/${state.conversationId}/claim`);
  await loadChat(); await loadConversations();
});
$("#btn-resolve").onclick = () => guard(async () => {
  await post(`/api/conversations/${state.conversationId}/resolve`);
  await loadChat(); await loadConversations();
});

/* ---------- tickets ---------- */
async function loadTickets() {
  const tickets = await api("/api/tickets");
  $("#ticket-list").innerHTML = tickets.map((t) => `
    <div class="ticket">
      <strong>${esc(t.title)}</strong>
      <span class="badge">${esc(t.status)}</span>
      <span class="badge">${esc(t.priority)}</span>
      <p class="muted">${esc(t.description || "")}</p>
      <div class="actions">${t.allowed_transitions.map((next) =>
        `<button data-ticket="${esc(t.id)}" data-next="${esc(next)}">→ ${esc(next)}</button>`
      ).join("") || '<span class="muted">终态，无可用流转</span>'}</div>
    </div>`).join("") || '<p class="muted">暂无工单</p>';
  document.querySelectorAll("[data-ticket]").forEach((btn) => {
    btn.onclick = () => guard(async () => {
      await post(`/api/tickets/${btn.dataset.ticket}/transition`,
                 { to_status: btn.dataset.next });
      await loadTickets();
    });
  });
}
$("#ticket-create").onsubmit = (e) => {
  e.preventDefault();
  guard(async () => {
    await post("/api/tickets", Object.fromEntries(new FormData(e.target)));
    e.target.reset();
    await loadTickets();
  });
};

/* ---------- knowledge base ---------- */
async function loadKb() {
  const articles = await api("/api/kb");
  $("#kb-list").innerHTML = articles.map((a) => `
    <div class="kb-item"><strong>${esc(a.title)}</strong>
      <span class="badge">${esc(a.id)}</span>
      <p class="muted">${esc(a.content)}</p>
      <p class="muted">标签：${esc(a.tags || "-")}</p></div>`).join("")
    || '<p class="muted">暂无文章</p>';
}
$("#kb-search").onsubmit = (e) => {
  e.preventDefault();
  guard(async () => {
    const q = new FormData(e.target).get("q");
    const hits = await api(`/api/kb/search?q=${encodeURIComponent(q)}&top_k=5`);
    $("#kb-results").innerHTML = hits.map((h, i) => `
      <div class="hit"><strong>[${i + 1}] ${esc(h.title)}</strong>
        <span class="badge">BM25 ${h.score}</span>
        <p class="muted">${esc(h.snippet)}</p></div>`).join("")
      || '<p class="muted">无命中（可转人工）</p>';
  });
};
$("#kb-create").onsubmit = (e) => {
  e.preventDefault();
  guard(async () => {
    await post("/api/kb", Object.fromEntries(new FormData(e.target)));
    e.target.reset();
    await loadKb();
  });
};

/* ---------- dashboard / audit ---------- */
function bars(el, entries) {
  const max = Math.max(1, ...entries.map(([, v]) => v));
  el.innerHTML = entries.map(([label, value]) => `
    <div class="bar-row"><span>${esc(label)}</span>
      <div class="bar"><div style="width:${(value / max) * 100}%"></div></div>
      <span>${value}</span></div>`).join("");
}

async function loadDashboard() {
  const d = await api("/api/dashboard");
  const pct = (v) => `${(v * 100).toFixed(1)}%`;
  const cards = [
    ["会话总量", d.total_conversations],
    ["解决率", pct(d.resolution_rate)],
    ["转人工率", pct(d.handoff_rate)],
    ["平均满意度", d.avg_satisfaction ?? "暂无评分"],
    ["平均首响（秒）", d.avg_first_response_seconds ?? "暂无"],
    ["AI 消息数", d.ai_messages],
    ["未关闭工单", d.open_tickets],
    ["知识库文章", d.kb_article_count],
  ];
  $("#dashboard-cards").innerHTML = cards.map(([label, value]) => `
    <div class="card"><div class="value">${esc(value)}</div>
    <div class="label">${esc(label)}</div></div>`).join("");
  bars($("#chart-status"), Object.entries(d.conversations_by_status));
  bars($("#chart-days"), d.conversations_per_day.map((x) => [x.date, x.count]));
  bars($("#chart-rating"),
       Object.entries(d.satisfaction_distribution).map(([k, v]) => [`${k} 星`, v]));
}

async function loadAudit() {
  try {
    const rows = await api("/api/audit?limit=50");
    $("#audit-list").innerHTML = `<table><thead><tr>
      <th>时间</th><th>操作者</th><th>动作</th><th>对象</th><th>详情</th></tr></thead>
      <tbody>${rows.map((r) => `<tr>
        <td>${esc(r.created_at.replace("T", " "))}</td>
        <td>${esc(r.actor_id)}（${esc(r.actor_role)}）</td>
        <td>${esc(r.action)}</td>
        <td>${esc(r.entity_type)} / ${esc(r.entity_id)}</td>
        <td>${esc(JSON.stringify(r.detail))}</td></tr>`).join("")}</tbody></table>`;
  } catch (err) {
    $("#audit-list").innerHTML =
      `<p class="muted">当前角色无审计权限（${esc(err.message)}）。切换到 admin 查看。</p>`;
  }
}

async function refreshAll() {
  await loadConversations();
  await loadChat();
  await loadTickets();
  await loadKb();
  await loadDashboard();
  await loadAudit();
}

guard(async () => { await initUsers(); await refreshAll(); });
