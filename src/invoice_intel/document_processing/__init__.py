"""Document understanding, layout preservation, and page-level provenance."""

from invoice_intel.document_processing.base import DocumentProcessor
from invoice_intel.document_processing.docling_processor import DoclingDocumentProcessor
from invoice_intel.document_processing.pypdfium2_processor import PyPDFium2Processor
from invoice_intel.document_processing.schemas import (
    DocumentProcessingResult,
    ExtractedTable,
    LayoutLine,
    PageArtifacts,
    ProcessingMetrics,
    TableCell,
    TextSpan,
)

__all__ = [
    "DoclingDocumentProcessor",
    "DocumentProcessingResult",
    "DocumentProcessor",
    "ExtractedTable",
    "LayoutLine",
    "PageArtifacts",
    "ProcessingMetrics",
    "PyPDFium2Processor",
    "TableCell",
    "TextSpan",
]
