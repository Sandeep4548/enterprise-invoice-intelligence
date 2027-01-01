"""Minimal stdlib HS256 JWT bearer token encoder/verifier (zero external crypto deps)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any

from invoice_intel.core.exceptions import InvoiceIntelError


class TokenError(InvoiceIntelError):
    """Raised when a bearer token is malformed, expired, or fails signature verification."""


# Ephemeral CSPRNG fallback for local/test runs when SECRET_KEY is unset or placeholder.
_EPHEMERAL_DEV_SECRET = secrets.token_hex(32)


def resolve_signing_secret(configured_secret: str | None) -> str:
    if configured_secret and "CHANGE_ME" not in configured_secret and len(configured_secret) >= 16:
        return configured_secret
    return _EPHEMERAL_DEV_SECRET


def _b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64u_decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


def create_access_token(
    *,
    subject: str,
    organization_code: str,
    email: str,
    role: str,
    secret: str,
    expires_minutes: int = 60,
) -> str:
    """Issue a signed HS256 JWT containing user ID, tenant code, email, and role."""
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": subject,
        "org_code": organization_code,
        "email": email,
        "role": role,
        "iat": now,
        "exp": now + (expires_minutes * 60),
    }
    signing_input = (
        f"{_b64u_encode(json.dumps(header, separators=(',', ':')).encode('utf-8'))}."
        f"{_b64u_encode(json.dumps(payload, separators=(',', ':')).encode('utf-8'))}"
    )
    sig = hmac.new(
        secret.encode("utf-8"), signing_input.encode("ascii"), hashlib.sha256
    ).digest()
    return f"{signing_input}.{_b64u_encode(sig)}"


def decode_access_token(token: str, *, secret: str) -> dict[str, Any]:
    """Verify signature & expiry and return JWT claims payload."""
    parts = token.split(".")
    if len(parts) != 3:
        raise TokenError("Malformed bearer token.")
    signing_input = f"{parts[0]}.{parts[1]}"
    try:
        actual_sig = _b64u_decode(parts[2])
        expected_sig = hmac.new(
            secret.encode("utf-8"), signing_input.encode("ascii"), hashlib.sha256
        ).digest()
        if not hmac.compare_digest(actual_sig, expected_sig):
            raise TokenError("Invalid token signature.")
        payload = json.loads(_b64u_decode(parts[1]).decode("utf-8"))
    except TokenError:
        raise
    except Exception as exc:
        raise TokenError("Failed to decode bearer token.") from exc

    exp = payload.get("exp")
    if not isinstance(exp, int) or int(time.time()) >= exp:
        raise TokenError("Bearer token has expired.")
    for required in ("sub", "org_code", "email", "role"):
        if not payload.get(required):
            raise TokenError(f"Bearer token missing required claim {required!r}.")
    return payload
