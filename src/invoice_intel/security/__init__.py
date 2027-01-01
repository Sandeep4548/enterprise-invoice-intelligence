"""Authentication, RBAC, password hashing, token signing, and log redaction."""

from invoice_intel.security.passwords import hash_password, verify_password
from invoice_intel.security.rbac import (
    ALL_ROLES,
    APPROVAL_ROLES,
    ERP_POST_ROLES,
    REVIEW_ROLES,
    AuthPrincipal,
    require_roles,
)
from invoice_intel.security.redaction import redact_sensitive_dict
from invoice_intel.security.tokens import (
    TokenError,
    create_access_token,
    decode_access_token,
)

__all__ = [
    "ALL_ROLES",
    "APPROVAL_ROLES",
    "AuthPrincipal",
    "ERP_POST_ROLES",
    "REVIEW_ROLES",
    "TokenError",
    "create_access_token",
    "decode_access_token",
    "hash_password",
    "redact_sensitive_dict",
    "require_roles",
    "verify_password",
]
