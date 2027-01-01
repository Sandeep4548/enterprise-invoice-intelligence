"""Factory selecting the configured document-processing backend lazily."""

from __future__ import annotations

from invoice_intel.core.exceptions import DocumentProcessingError
from invoice_intel.document_processing.base import DocumentProcessor
from invoice_intel.document_processing.docling_processor import DoclingDocumentProcessor
from invoice_intel.document_processing.pypdfium2_processor import PyPDFium2Processor


def build_document_processor(backend: str) -> DocumentProcessor:
    """Instantiate the requested processor without importing heavy optional libs."""
    normalized = backend.strip().lower()
    if normalized == "pypdfium2_baseline":
        return PyPDFium2Processor()
    if normalized == "docling":
        return DoclingDocumentProcessor()
    raise DocumentProcessingError(
        f"Unknown document processor backend {backend!r}. "
        "Supported: 'pypdfium2_baseline', 'docling'."
    )
