"""Unit tests for tenant-isolated local document storage."""

from __future__ import annotations

from pathlib import Path

import pytest

from invoice_intel.core.exceptions import StorageError
from invoice_intel.services.storage import LocalDocumentStorage


def test_save_read_delete_roundtrip(tmp_path: Path) -> None:
    store = LocalDocumentStorage(tmp_path / "storage")
    payload = b"%PDF-1.7 test content"
    key = store.save(org_code="demo-org-in", extension=".pdf", content=payload)

    assert key.startswith("demo-org-in/")
    assert key.endswith(".pdf")
    assert store.read(key) == payload

    store.delete(key)
    with pytest.raises(StorageError):
        store.read(key)


def test_blocks_path_traversal_and_invalid_org_code(tmp_path: Path) -> None:
    store = LocalDocumentStorage(tmp_path / "storage")
    with pytest.raises(StorageError):
        store.read("../secret.txt")
    with pytest.raises(StorageError):
        store.read("/etc/passwd")
    with pytest.raises(StorageError):
        store.save(org_code="../evil", extension=".pdf", content=b"%PDF-1.4")
