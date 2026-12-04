"""Role-based access control (F7)."""

from __future__ import annotations

from .models import Role, ROLE_RANK


def has_permission(role: Role | None, required: Role) -> bool:
    if role is None:
        return False
    return ROLE_RANK.get(role, 0) >= ROLE_RANK.get(required, 0)


# Permission names mapped to minimum role.
PERMISSIONS: dict[str, Role] = {
    "tenant.read": Role.VIEWER,
    "research.create": Role.RESEARCHER,
    "research.read": Role.VIEWER,
    "research.delete": Role.RESEARCHER,
    "provider.configure": Role.ADMIN,
}


def check_permission(role: Role | None, permission: str) -> bool:
    required = PERMISSIONS.get(permission)
    if required is None:
        return False
    return has_permission(role, required)
