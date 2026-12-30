"""Optional FastAPI front-end sharing the same service core.

The default runtime is the zero-dependency ``http.server`` app
(``python3 run.py``). If FastAPI is installed, this module exposes the same
operations with typed request models:

    pip install fastapi uvicorn
    uvicorn app.fastapi_app:app --port 8000
"""

import os

from .errors import AppError
from .seed import seed_demo
from .service import SupportService

try:
    from fastapi import FastAPI, Header, Request
    from fastapi.responses import JSONResponse
    from pydantic import BaseModel
except ImportError as exc:  # pragma: no cover - optional dependency
    raise ImportError(
        "FastAPI is optional; install fastapi+uvicorn or use `python3 run.py`"
    ) from exc


class ConversationIn(BaseModel):
    customer_name: str
    subject: str
    channel: str = "web"


class MessageIn(BaseModel):
    sender_type: str = "agent"
    body: str


class TicketIn(BaseModel):
    title: str
    description: str = ""
    priority: str = "normal"
    conversation_id: str | None = None


class TransitionIn(BaseModel):
    to_status: str


service = SupportService(os.environ.get("SUPPORT_DB_PATH", "support.db"))
seed_demo(service)
app = FastAPI(title="AI Support Workbench (personal project)")


@app.exception_handler(AppError)
async def app_error_handler(request: Request, exc: AppError):
    return JSONResponse(status_code=exc.status,
                        content={"error": str(exc), "code": exc.code})


def _actor(x_tenant_id: str = Header(...), x_user_id: str = Header(...),
           x_role: str = Header(...)):
    return service.authenticate(x_tenant_id, x_user_id, x_role)


@app.get("/api/health")
def health():
    return {"status": "ok", "ai_provider": service.ai_client.provider}


@app.get("/api/conversations")
def list_conversations(x_tenant_id: str = Header(...), x_user_id: str = Header(...),
                       x_role: str = Header(...)):
    return service.list_conversations(_actor(x_tenant_id, x_user_id, x_role))


@app.post("/api/conversations", status_code=201)
def create_conversation(payload: ConversationIn,
                        x_tenant_id: str = Header(...),
                        x_user_id: str = Header(...),
                        x_role: str = Header(...)):
    actor = _actor(x_tenant_id, x_user_id, x_role)
    return service.create_conversation(actor, payload.customer_name,
                                       payload.subject, payload.channel)


@app.post("/api/conversations/{conversation_id}/ai-reply")
def ai_reply(conversation_id: str, x_tenant_id: str = Header(...),
             x_user_id: str = Header(...), x_role: str = Header(...)):
    return service.generate_ai_reply(_actor(x_tenant_id, x_user_id, x_role),
                                     conversation_id)


@app.get("/api/dashboard")
def dashboard(x_tenant_id: str = Header(...), x_user_id: str = Header(...),
              x_role: str = Header(...)):
    return service.dashboard(_actor(x_tenant_id, x_user_id, x_role))
