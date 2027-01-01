"""Sensitive-field log and audit redaction helpers."""

from __future__ import annotations

from typing import Any

_SENSITIVE_KEY_TOKENS = (
    "password",
    "secret",
    "token",
    "api_key",
    "authorization",
    "account_number_raw",
    "account_number_encrypted",
    "iban",
)


def redact_sensitive_dict(payload: dict[str, Any]) -> dict[str, Any]:
    """Recursively mask sensitive keys before emitting structured logs or exports."""
    cleaned: dict[str, Any] = {}
    for key, value in payload.items():
        lower = key.lower()
        if any(tok in lower for tok in _SENSITIVE_KEY_TOKENS):
            cleaned[key] = "***REDACTED***"
        elif isinstance(value, dict):
            cleaned[key] = redact_sensitive_dict(value)
        elif isinstance(value, list):
            cleaned[key] = [
                redact_sensitive_dict(item) if isinstance(item, dict) else item
                for item in value
            ]
        else:
            cleaned[key] = value
    return cleaned
