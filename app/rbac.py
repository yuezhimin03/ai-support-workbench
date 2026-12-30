"""Role-based access control.

Three roles, one explicit permission matrix. Every service method declares the
permission it needs and calls :func:`require`; there is no implicit access.
"""

from dataclasses import dataclass

from .errors import ForbiddenError, ValidationError

ROLES = ("admin", "agent", "viewer")

# Permission matrix — the single source of truth, also rendered in the README.
PERMISSIONS = {
    "admin": {
        "conversation:read", "conversation:write",
        "ticket:read", "ticket:write",
        "kb:read", "kb:write",
        "ai:generate",
        "dashboard:read",
        "audit:read",
        "user:read",
    },
    "agent": {
        "conversation:read", "conversation:write",
        "ticket:read", "ticket:write",
        "kb:read", "kb:write",
        "ai:generate",
        "dashboard:read",
        "user:read",
    },
    "viewer": {
        "conversation:read",
        "ticket:read",
        "kb:read",
        "dashboard:read",
        "user:read",
    },
}


@dataclass(frozen=True)
class Actor:
    """An authenticated principal, always scoped to exactly one tenant."""

    tenant_id: str
    user_id: str
    role: str

    def __post_init__(self):
        if self.role not in PERMISSIONS:
            raise ValidationError(f"unknown role: {self.role!r}")
        if not self.tenant_id or not self.user_id:
            raise ValidationError("tenant_id and user_id are required")


def has_permission(role: str, permission: str) -> bool:
    return permission in PERMISSIONS.get(role, set())


def require(actor: Actor, permission: str) -> None:
    if not has_permission(actor.role, permission):
        raise ForbiddenError(
            f"role '{actor.role}' lacks permission '{permission}'"
        )
