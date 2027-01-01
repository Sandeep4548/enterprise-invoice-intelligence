"""Unit tests for secure upload validation and filename sanitization."""

from __future__ import annotations

import hashlib

import pytest

from invoice_intel.core.exceptions import (
    EmptyFileError,
    FileTooLargeError,
    UnsupportedFileTypeError,
)
from invoice_intel.services.file_validation import (
    sanitize_filename,
    validate_upload_bytes,
)

PDF_BYTES = b"%PDF-1.7\n1 0 obj<<>>endobj\n%%EOF\n"
PNG_BYTES = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
JPEG_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01"
TIFF_BYTES = b"II*\x00\x08\x00\x00\x00"
WEBP_BYTES = b"RIFF\x18\x00\x00\x00WEBP"


def test_valid_pdf_and_image_signatures() -> None:
    for name, payload, expected_mime in [
        ("invoice.pdf", PDF_BYTES, "application/pdf"),
        ("scan.png", PNG_BYTES, "image/png"),
        ("photo.jpg", JPEG_BYTES, "image/jpeg"),
        ("fax.tiff", TIFF_BYTES, "image/tiff"),
        ("web.webp", WEBP_BYTES, "image/webp"),
    ]:
        result = validate_upload_bytes(filename=name, content=payload, max_size_mb=1)
        assert result.mime_type == expected_mime
        assert result.size_bytes == len(payload)
        assert result.sha256_hex == hashlib.sha256(payload).hexdigest()


def test_rejects_spoofed_extension_and_unknown_magic_bytes() -> None:
    with pytest.raises(UnsupportedFileTypeError, match="signature"):
        validate_upload_bytes(
            filename="invoice.pdf",
            content=b"<html>not actually a pdf</html>",
            max_size_mb=1,
        )

    with pytest.raises(UnsupportedFileTypeError, match="does not match"):
        validate_upload_bytes(
            filename="invoice.pdf",
            content=PNG_BYTES,
            max_size_mb=1,
        )


def test_rejects_disallowed_extension_empty_and_oversized() -> None:
    with pytest.raises(UnsupportedFileTypeError):
        validate_upload_bytes(filename="payload.exe", content=b"MZ\x90\x00", max_size_mb=1)
    with pytest.raises(EmptyFileError):
        validate_upload_bytes(filename="empty.pdf", content=b"", max_size_mb=1)
    with pytest.raises(FileTooLargeError):
        validate_upload_bytes(
            filename="huge.pdf",
            content=PDF_BYTES + (b"0" * (1024 * 1024)),
            max_size_mb=1,
        )


def test_sanitize_filename_removes_traversal_and_unsafe_chars() -> None:
    assert sanitize_filename("../../etc/passwd.pdf") == "passwd.pdf"
    assert sanitize_filename(r"C:\fakepath\inv #1 (copy).pdf") == "inv_1_copy_.pdf"
    assert sanitize_filename(None) == "unnamed_invoice"
