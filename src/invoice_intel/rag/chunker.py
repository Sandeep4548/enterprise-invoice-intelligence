"""Structure-aware chunking preserving document, version, page, and section metadata."""

from __future__ import annotations

import re
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

_HEADING_RE = re.compile(r"^(#{1,4})\s+(.+)$")
_PAGE_MARKER_RE = re.compile(r"^---\s*PAGE\s+(\d+)\s*---$", re.IGNORECASE)


class KnowledgeSourceType(StrEnum):
    CONTRACT = "CONTRACT"
    POLICY = "POLICY"
    TAX_GUIDANCE = "TAX_GUIDANCE"
    SOP = "SOP"
    HISTORICAL_RESOLUTION = "HISTORICAL_RESOLUTION"


class KnowledgeDocument(BaseModel):
    """Ingested governance document (contract, AP policy, tax guidance, SOP)."""

    model_config = ConfigDict(extra="forbid")

    document_id: str
    organization_id: str
    source_type: KnowledgeSourceType
    title: str
    version: str = "1.0"
    status: str = "ACTIVE"  # ACTIVE | SUPERSEDED | DRAFT | ARCHIVED
    supplier_id: str | None = None
    access_scope: str = "AP_INTERNAL"
    content: str


class DocumentChunk(BaseModel):
    """Single searchable chunk carrying pre-retrieval ACL & citation metadata."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    chunk_id: str
    document_id: str
    organization_id: str
    source_type: KnowledgeSourceType
    title: str
    version: str
    status: str
    supplier_id: str | None = None
    access_scope: str
    page_number: int = Field(default=1, ge=1)
    section_heading: str = "General"
    chunk_index: int = Field(ge=0)
    text: str


def chunk_document(
    doc: KnowledgeDocument,
    *,
    max_chars: int = 700,
) -> list[DocumentChunk]:
    """Split a document on headings/pages/paragraphs without breaking section context."""
    chunks: list[DocumentChunk] = []
    current_page = 1
    current_heading = "Overview"
    buffer: list[str] = []
    buffer_len = 0
    chunk_idx = 0

    def _flush() -> None:
        nonlocal chunk_idx, buffer_len
        text = "\n".join(buffer).strip()
        buffer.clear()
        buffer_len = 0
        if not text:
            return
        chunks.append(
            DocumentChunk(
                chunk_id=f"{doc.document_id}::v{doc.version}::c{chunk_idx}",
                document_id=doc.document_id,
                organization_id=doc.organization_id,
                source_type=doc.source_type,
                title=doc.title,
                version=doc.version,
                status=doc.status,
                supplier_id=doc.supplier_id,
                access_scope=doc.access_scope,
                page_number=current_page,
                section_heading=current_heading,
                chunk_index=chunk_idx,
                text=text,
            )
        )
        chunk_idx += 1

    for raw_line in doc.content.splitlines():
        line = raw_line.strip()
        if not line:
            if buffer and buffer_len >= max_chars // 2:
                _flush()
            continue

        page_match = _PAGE_MARKER_RE.match(line)
        if page_match:
            _flush()
            current_page = int(page_match.group(1))
            continue

        heading_match = _HEADING_RE.match(line)
        if heading_match:
            _flush()
            current_heading = heading_match.group(2).strip()
            continue

        if buffer and (buffer_len + len(line) + 1) > max_chars:
            _flush()
        buffer.append(line)
        buffer_len += len(line) + 1

    _flush()
    return chunks
