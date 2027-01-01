"""Lazy-imported optional Docling adapter.

Docling is NOT imported at module load time and is NOT installed by default so
local 8 GB RAM setups stay fast and lean. Use Kaggle / Colab Free notebooks for
batch Docling benchmarks or install the optional extra explicitly:
    pip install -e ".[docling]"
"""

from __future__ import annotations

import importlib.util

from invoice_intel.core.exceptions import DocumentProcessingError
from invoice_intel.document_processing.schemas import DocumentProcessingResult


class DoclingDocumentProcessor:
    """Optional Docling backend implementing `DocumentProcessor` lazily."""

    backend_name: str = "docling"

    @staticmethod
    def is_available() -> bool:
        """Return True only when the optional `docling` package is installed."""
        return importlib.util.find_spec("docling") is not None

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
        if not self.is_available():
            raise DocumentProcessingError(
                "Optional backend 'docling' is not installed. "
                "Keep DOC_PROCESSOR_BACKEND=pypdfium2_baseline on 8 GB RAM systems, "
                "run Docling batches in Kaggle/Colab Free, or install with `pip install -e \".[docling]\"`."
            )
        raise DocumentProcessingError(
            "Docling runtime adapter is deferred until local memory benchmarking passes; "
            "use `pypdfium2_baseline` or import parsed JSON checkpoints from cloud notebooks."
        )
