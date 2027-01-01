"""Provider-independent adapter for importing structured VLM/LLM outputs.

Designed for Kaggle / Google Colab Free notebook experiments: run an open-weight
VLM on a cloud GPU notebook, save validated JSON predictions to Drive/local disk,
and import them here strictly validated against `CanonicalInvoice` (`Decimal`-only).
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import ValidationError

from invoice_intel.core.exceptions import SchemaValidationError
from invoice_intel.core.schemas.invoice import CanonicalInvoice
from invoice_intel.document_processing.schemas import DocumentProcessingResult
from invoice_intel.extraction.base import ExtractionOutput


class CloudVLMImportAdapter:
    """Validates and adapts pre-computed VLM/LLM JSON extraction results."""

    name: str = "cloud_vlm_import"
    version: str = "1.0.0"
    provider: str = "cloud_notebook_vlm"

    def __init__(self, predictions_by_doc_id: dict[str, dict[str, Any]] | None = None) -> None:
        self._predictions = predictions_by_doc_id or {}

    @classmethod
    def from_json_text(cls, raw_json: str) -> CloudVLMImportAdapter:
        payload = json.loads(raw_json)
        if not isinstance(payload, dict):
            raise SchemaValidationError("VLM import JSON must map document_id -> invoice dict.")
        return cls(predictions_by_doc_id=payload)

    def extract(
        self,
        document: DocumentProcessingResult,
        *,
        organization_id: str,
        jurisdiction_profile: str = "IN-GST-v1",
        default_currency: str = "INR",
    ) -> ExtractionOutput:
        raw = self._predictions.get(document.document_id)
        if raw is None:
            raise SchemaValidationError(
                f"No cloud VLM prediction found for document_id={document.document_id!r}."
            )
        patched = dict(raw)
        patched.setdefault("organization_id", organization_id)
        patched.setdefault("document_id", document.document_id)
        patched.setdefault("jurisdiction_profile", jurisdiction_profile)
        patched.setdefault("currency", default_currency)
        try:
            invoice = CanonicalInvoice.model_validate(patched)
        except ValidationError as exc:
            raise SchemaValidationError(
                f"Cloud VLM output failed CanonicalInvoice validation: {exc}"
            ) from exc

        return ExtractionOutput(
            invoice=invoice,
            adapter_name=self.name,
            adapter_version=self.version,
            provider=self.provider,
            metadata={"imported_from_cache": True},
        )
