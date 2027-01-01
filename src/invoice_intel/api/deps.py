"""FastAPI dependency providers for settings, storage, auth, and tenant context."""

from __future__ import annotations

import re
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from invoice_intel.core.config import AppSettings, get_settings
from invoice_intel.security import AuthPrincipal, TokenError, decode_access_token
from invoice_intel.security.tokens import resolve_signing_secret
from invoice_intel.services.storage import DocumentStorage, LocalDocumentStorage

_ORG_HEADER_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_BEARER_SCHEME = HTTPBearer(auto_error=False)


@lru_cache(maxsize=4)
def _build_local_storage(storage_root_str: str) -> LocalDocumentStorage:
    return LocalDocumentStorage(Path(storage_root_str))


def get_storage(
    settings: Annotated[AppSettings, Depends(get_settings)],
) -> DocumentStorage:
    """Return configured tenant-isolated document storage backend."""
    return _build_local_storage(str(settings.storage_root))


def get_optional_principal(
    settings: Annotated[AppSettings, Depends(get_settings)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_BEARER_SCHEME)] = None,
) -> AuthPrincipal | None:
    """Decode Bearer JWT if supplied; reject invalid/expired tokens with 401."""
    if credentials is None:
        return None
    secret = resolve_signing_secret(
        settings.secret_key.get_secret_value() if settings.secret_key else None
    )
    try:
        claims = decode_access_token(credentials.credentials, secret=secret)
    except TokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    return AuthPrincipal(
        user_id=uuid.UUID(claims["sub"]),
        organization_code=str(claims["org_code"]).strip().lower(),
        email=str(claims["email"]),
        role=str(claims["role"]).upper(),
    )


def require_principal(
    principal: Annotated[AuthPrincipal | None, Depends(get_optional_principal)],
) -> AuthPrincipal:
    """Strictly require a valid signed Bearer JWT (returns 401 otherwise)."""
    if principal is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Log in via POST /api/v1/auth/login.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return principal


def get_organization_code(
    settings: Annotated[AppSettings, Depends(get_settings)],
    principal: Annotated[AuthPrincipal | None, Depends(get_optional_principal)],
    x_organization_code: Annotated[str | None, Header(alias="X-Organization-Code")] = None,
) -> str:
    """Resolve active tenant strictly from JWT when authenticated; header only in dev mode."""
    if principal is not None:
        return principal.organization_code
    if settings.require_auth:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    code = (x_organization_code or settings.default_organization_code).strip().lower()
    if not _ORG_HEADER_RE.match(code):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid X-Organization-Code header format.",
        )
    return code
