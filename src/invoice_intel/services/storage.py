"""Tenant-isolated local document storage abstraction (MinIO-ready interface)."""

from __future__ import annotations

import os
import re
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

from invoice_intel.core.exceptions import StorageError

_ORG_SEGMENT_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


class DocumentStorage(Protocol):
    """Abstract storage backend allowing local disk now and object storage later."""

    def save(
        self,
        *,
        org_code: str,
        extension: str,
        content: bytes,
    ) -> str:
        """Persist bytes safely and return an opaque relative `storage_key`."""

    def read(self, storage_key: str) -> bytes:
        """Read bytes for a previously saved `storage_key`."""

    def delete(self, storage_key: str) -> None:
        """Delete a stored object if it exists."""


class LocalDocumentStorage:
    """Tenant-partitioned local filesystem store with atomic writes and traversal protection."""

    def __init__(self, root: Path) -> None:
        self._root = root.resolve()
        self._root.mkdir(parents=True, exist_ok=True)

    @property
    def root(self) -> Path:
        return self._root

    def _resolve_safe(self, storage_key: str) -> Path:
        if not storage_key or storage_key.startswith(("/", "\\")) or ".." in Path(storage_key).parts:
            raise StorageError("Invalid storage key.")
        candidate = (self._root / storage_key).resolve()
        if not candidate.is_relative_to(self._root):
            raise StorageError("Resolved storage path escapes configured storage root.")
        return candidate

    def save(self, *, org_code: str, extension: str, content: bytes) -> str:
        normalized_org = org_code.strip().lower()
        if not _ORG_SEGMENT_RE.match(normalized_org):
            raise StorageError(f"Invalid organization code for storage path: {org_code!r}.")

        clean_ext = extension.lower().lstrip(".")
        if not clean_ext.isalnum():
            raise StorageError(f"Invalid file extension for storage key: {extension!r}.")

        now = datetime.now(UTC)
        storage_key = f"{normalized_org}/{now.year:04d}/{now.month:02d}/{uuid.uuid4()}.{clean_ext}"
        dest = self._resolve_safe(storage_key)
        dest.parent.mkdir(parents=True, exist_ok=True)

        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                dir=dest.parent, prefix=".upload_", suffix=".tmp", delete=False
            ) as tmp_file:
                tmp_file.write(content)
                tmp_file.flush()
                os.fsync(tmp_file.fileno())
                tmp_path = Path(tmp_file.name)
            os.replace(tmp_path, dest)
        except OSError as exc:
            if tmp_path is not None and tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            raise StorageError(f"Failed to persist uploaded document: {exc}") from exc

        return storage_key

    def read(self, storage_key: str) -> bytes:
        path = self._resolve_safe(storage_key)
        if not path.is_file():
            raise StorageError("Stored document file is missing.")
        try:
            return path.read_bytes()
        except OSError as exc:
            raise StorageError(f"Failed to read stored document: {exc}") from exc

    def delete(self, storage_key: str) -> None:
        path = self._resolve_safe(storage_key)
        path.unlink(missing_ok=True)
