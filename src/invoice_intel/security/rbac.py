"""Role-based access control (RBAC) primitives derived strictly from verified tokens."""

from __future__ import annotations

import uuid

from pydantic import BaseModel, ConfigDict

from invoice_intel.workflows.review import AuthorizationError

ALL_ROLES = frozenset({"AP_OPERATOR", "REVIEWER", "APPROVER", "PROCUREMENT", "AUDITOR", "ADMIN"})
UPLOAD_ROLES = frozenset({"AP_OPERATOR", "REVIEWER", "APPROVER", "ADMIN"})
REVIEW_ROLES = frozenset({"REVIEWER", "APPROVER", "ADMIN"})
APPROVAL_ROLES = frozenset({"APPROVER", "ADMIN"})
ERP_POST_ROLES = frozenset({"APPROVER", "ADMIN"})


class AuthPrincipal(BaseModel):
    """Authenticated caller identity extracted from a verified HS256 JWT."""

    model_config = ConfigDict(frozen=True)

    user_id: uuid.UUID
    organization_code: str
    email: str
    role: str


def require_roles(principal: AuthPrincipal, allowed: frozenset[str]) -> None:
    """Enforce backend RBAC authorization regardless of frontend UI state."""
    if principal.role.upper() not in allowed:
        raise AuthorizationError(
            f"Role {principal.role!r} is not permitted for this operation "
            f"(required: {', '.join(sorted(allowed))})."
        )
