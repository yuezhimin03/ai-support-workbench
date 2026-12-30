"""Zero-dependency HTTP layer on ``http.server``.

Routing is a small explicit table; all business rules live in
``app/service.py`` so the optional FastAPI module shares the same core.
Demo auth uses X-Tenant-Id / X-User-Id / X-Role headers validated against
seeded users (see README limitations — production needs real sessions).
"""

import json
import mimetypes
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .errors import AppError, NotFoundError, ValidationError

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


def _routes(service):
    """(method, regex, handler) — handler(actor, match, query, body)."""
    return [
        ("GET", r"^/api/conversations$",
         lambda a, m, q, b: service.list_conversations(a, q.get("status"))),
        ("POST", r"^/api/conversations$",
         lambda a, m, q, b: service.create_conversation(
             a, b.get("customer_name"), b.get("subject"), b.get("channel", "web"))),
        ("GET", r"^/api/conversations/(?P<id>[\w-]+)$",
         lambda a, m, q, b: service.get_conversation(a, m["id"])),
        ("POST", r"^/api/conversations/(?P<id>[\w-]+)/messages$",
         lambda a, m, q, b: service.add_message(
             a, m["id"], b.get("sender_type", "agent"), b.get("body"))),
        ("POST", r"^/api/conversations/(?P<id>[\w-]+)/ai-reply$",
         lambda a, m, q, b: service.generate_ai_reply(a, m["id"], b.get("question"))),
        ("POST", r"^/api/conversations/(?P<id>[\w-]+)/handoff$",
         lambda a, m, q, b: service.handoff_to_human(a, m["id"], b.get("reason", ""))),
        ("POST", r"^/api/conversations/(?P<id>[\w-]+)/claim$",
         lambda a, m, q, b: service.claim_conversation(a, m["id"])),
        ("POST", r"^/api/conversations/(?P<id>[\w-]+)/resolve$",
         lambda a, m, q, b: service.resolve_conversation(a, m["id"])),
        ("POST", r"^/api/conversations/(?P<id>[\w-]+)/rating$",
         lambda a, m, q, b: service.rate_conversation(
             a, m["id"], b.get("score"), b.get("comment", ""))),
        ("GET", r"^/api/tickets$",
         lambda a, m, q, b: service.list_tickets(a, q.get("status"))),
        ("POST", r"^/api/tickets$",
         lambda a, m, q, b: service.create_ticket(
             a, b.get("title"), b.get("description", ""),
             b.get("priority", "normal"), b.get("conversation_id"))),
        ("GET", r"^/api/tickets/(?P<id>[\w-]+)$",
         lambda a, m, q, b: service.get_ticket(a, m["id"])),
        ("POST", r"^/api/tickets/(?P<id>[\w-]+)/transition$",
         lambda a, m, q, b: service.transition_ticket(a, m["id"], b.get("to_status"))),
        ("GET", r"^/api/kb$",
         lambda a, m, q, b: service.list_kb_articles(a)),
        ("POST", r"^/api/kb$",
         lambda a, m, q, b: service.create_kb_article(
             a, b.get("title"), b.get("content"), b.get("tags", ""))),
        ("GET", r"^/api/kb/search$",
         lambda a, m, q, b: service.search_kb(
             a, q.get("q", ""), int(q.get("top_k", 3)))),
        ("GET", r"^/api/dashboard$",
         lambda a, m, q, b: service.dashboard(a)),
        ("GET", r"^/api/audit$",
         lambda a, m, q, b: service.list_audit_logs(a, int(q.get("limit", 100)))),
    ]


def make_handler(service):
    routes = [(method, re.compile(pattern), handler)
              for method, pattern, handler in _routes(service)]

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):  # keep test/demo output clean
            pass

        # -- helpers ------------------------------------------------------
        def _send_json(self, payload, status=200):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_error(self, exc):
            if isinstance(exc, AppError):
                self._send_json({"error": str(exc), "code": exc.code}, exc.status)
            else:
                self._send_json({"error": "internal error", "code": "internal"}, 500)

        def _read_body(self):
            length = int(self.headers.get("Content-Length") or 0)
            if length == 0:
                return {}
            raw = self.rfile.read(length)
            try:
                data = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                raise ValidationError("request body must be valid JSON")
            if not isinstance(data, dict):
                raise ValidationError("request body must be a JSON object")
            return data

        def _actor(self):
            return service.authenticate(
                self.headers.get("X-Tenant-Id"),
                self.headers.get("X-User-Id"),
                self.headers.get("X-Role"),
            )

        def _serve_static(self, path):
            relative = "index.html" if path in ("/", "") else path.lstrip("/")
            if relative.startswith("static/"):
                relative = relative[len("static/"):]
            target = (STATIC_DIR / relative).resolve()
            if STATIC_DIR.resolve() not in target.parents and target != STATIC_DIR.resolve():
                raise NotFoundError("not found")
            if not target.is_file():
                raise NotFoundError("not found")
            data = target.read_bytes()
            content_type = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
            self.send_response(200)
            self.send_header("Content-Type", f"{content_type}; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        # -- dispatch -----------------------------------------------------
        def _dispatch(self, method):
            parsed = urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"
            query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
            try:
                if method == "GET" and path == "/api/health":
                    return self._send_json({
                        "status": "ok",
                        "ai_provider": service.ai_client.provider,
                        "ai_model": service.ai_client.model,
                    })
                if method == "GET" and path == "/api/demo/users":
                    # Demo-only: powers the role/tenant switcher in the UI.
                    return self._send_json(service.list_demo_users())
                if path.startswith("/api/"):
                    for route_method, pattern, handler in routes:
                        match = pattern.match(path)
                        if match and route_method == method:
                            body = self._read_body() if method == "POST" else {}
                            result = handler(self._actor(), match.groupdict(), query, body)
                            creates = path.count("/") == 2 or path.endswith("/messages")
                            status = 201 if method == "POST" and creates else 200
                            return self._send_json(result, status)
                    raise NotFoundError("route not found")
                if method == "GET":
                    return self._serve_static(path)
                raise NotFoundError("route not found")
            except Exception as exc:  # mapped to JSON; never leak internals
                self._send_error(exc)

        def do_GET(self):
            self._dispatch("GET")

        def do_POST(self):
            self._dispatch("POST")

    return Handler


def serve(service, host="127.0.0.1", port=8000):
    server = ThreadingHTTPServer((host, port), make_handler(service))
    print(f"AI Support Workbench listening on http://{host}:{port} "
          f"(AI provider: {service.ai_client.provider})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
