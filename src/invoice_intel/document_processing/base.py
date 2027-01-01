"""Abstract document-processor interface for swappable parsing backends."""

from __future__ import annotations

from typing import Protocol

from invoice_intel.document_processing.schemas import DocumentProcessingResult


class DocumentProcessor(Protocol):
    """Contract implemented by `pypdfium2_baseline`, `docling`, or imported processors."""

    backend_name: str

    def process(
        self,
        *,
        document_id: str,
        organization_id: str,
        content: bytes,
        mime_type: str,
        max_pages: int = 25,
        render_dpi: int = 150,
    ) -> DocumentProcessingResult:
        """Parse document bytes into page-level text, layout, tables, and hashes."""
