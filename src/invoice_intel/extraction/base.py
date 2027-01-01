"""Provider-independent extraction adapter interface and output contract."""

from __future__ import annotations

from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field

from invoice_intel.core.schemas.invoice import CanonicalInvoice
from invoice_intel.document_processing.schemas import DocumentProcessingResult


class ExtractionOutput(BaseModel):
    """Structured output returned by any extraction adapter."""

    model_config = ConfigDict(extra="forbid")

    invoice: CanonicalInvoice
    adapter_name: str
    adapter_version: str
    provider: str
    warnings: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ExtractionAdapter(Protocol):
    """Provider-independent contract implemented by baselines, VLM imports, or LLMs."""

    name: str
    version: str
    provider: str

    def extract(
        self,
        document: DocumentProcessingResult,
        *,
        organization_id: str,
        jurisdiction_profile: str = "IN-GST-v1",
        default_currency: str = "INR",
    ) -> ExtractionOutput:
        """Extract a `CanonicalInvoice` with field-level `EvidenceRef`s from parsed pages."""
