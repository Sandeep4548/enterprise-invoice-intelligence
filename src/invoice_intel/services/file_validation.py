"""Secure upload validation using extension allowlist and magic-byte inspection."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from invoice_intel.core.exceptions import (
    EmptyFileError,
    FileTooLargeError,
    UnsupportedFileTypeError,
)

_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
_ALLOWED_EXTENSIONS: dict[str, str] = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".webp": "image/webp",
}


@dataclass(frozen=True, slots=True)
class ValidatedUpload:
    """Verified metadata produced prior to persisting an uploaded invoice."""

    sanitized_filename: str
    extension: str
    mime_type: str
    size_bytes: int
    sha256_hex: str


def sanitize_filename(filename: str | None) -> str:
    """Strip directory traversal components and unsafe characters from a display filename."""
    if not filename:
        return "unnamed_invoice"
    base = Path(filename.replace("\\", "/")).name.strip()
    cleaned = _SAFE_FILENAME_RE.sub("_", base).strip("._")
    if not cleaned:
        return "unnamed_invoice"
    return cleaned[:200]


def compute_sha256(content: bytes) -> str:
    """Return lowercase hexadecimal SHA-256 digest for file bytes."""
    return hashlib.sha256(content).hexdigest()


def detect_mime_from_magic_bytes(header: bytes) -> tuple[str, str] | None:
    """Identify `(extension, mime_type)` strictly from leading file magic bytes."""
    if header.startswith(b"%PDF-"):
        return (".pdf", "application/pdf")
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return (".png", "image/png")
    if header.startswith(b"\xff\xd8\xff"):
        return (".jpg", "image/jpeg")
    if header.startswith((b"II*\x00", b"MM\x00*")):
        return (".tiff", "image/tiff")
    if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return (".webp", "image/webp")
    return None


def validate_upload_bytes(
    *,
    filename: str | None,
    content: bytes,
    max_size_mb: int,
) -> ValidatedUpload:
    """Validate uploaded bytes against emptiness, size ceiling, extension, and magic bytes.

    Never trusts the client-supplied `Content-Type` header alone.
    """
    size_bytes = len(content)
    if size_bytes == 0:
        raise EmptyFileError("Uploaded file is empty.")

    max_bytes = max_size_mb * 1024 * 1024
    if size_bytes > max_bytes:
        raise FileTooLargeError(
            f"Uploaded file ({size_bytes} bytes) exceeds limit of {max_size_mb} MB."
        )

    safe_name = sanitize_filename(filename)
    claimed_ext = Path(safe_name).suffix.lower()
    if claimed_ext not in _ALLOWED_EXTENSIONS:
        allowed = ", ".join(sorted(_ALLOWED_EXTENSIONS))
        raise UnsupportedFileTypeError(
            f"File extension {claimed_ext or '<none>'!r} is not allowed. Allowed: {allowed}."
        )

    detected = detect_mime_from_magic_bytes(content[:32])
    if detected is None:
        raise UnsupportedFileTypeError(
            "File content signature does not match any supported PDF or image format."
        )

    canonical_ext, detected_mime = detected
    expected_mime = _ALLOWED_EXTENSIONS[claimed_ext]
    if detected_mime != expected_mime:
        raise UnsupportedFileTypeError(
            f"File extension {claimed_ext!r} does not match detected content type {detected_mime!r}."
        )

    return ValidatedUpload(
        sanitized_filename=safe_name,
        extension=canonical_ext,
        mime_type=detected_mime,
        size_bytes=size_bytes,
        sha256_hex=compute_sha256(content),
    )
