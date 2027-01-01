"""API and lifecycle schemas for invoice intake (Milestone 2)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class InvoiceStatus(StrEnum):
    """Explicit invoice processing lifecycle states."""

    UPLOADED = "UPLOADED"
    DUPLICATE_EXACT = "DUPLICATE_EXACT"
    PROCESSING_DOC = "PROCESSING_DOC"
    EXTRACTING = "EXTRACTING"
    FAILED_PROCESSING = "FAILED_PROCESSING"
    VALIDATING = "VALIDATING"
    MATCHING = "MATCHING"
    RISK_SCORING = "RISK_SCORING"
    IN_REVIEW = "IN_REVIEW"
    READY_FOR_APPROVAL = "READY_FOR_APPROVAL"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    POSTING_TO_ERP = "POSTING_TO_ERP"
    POST_FAILED = "POST_FAILED"
    POSTED = "POSTED"


# Allowed forward/retry transitions matching docs/architecture/ARCHITECTURE.md.
ALLOWED_STATUS_TRANSITIONS: dict[InvoiceStatus, frozenset[InvoiceStatus]] = {
    InvoiceStatus.UPLOADED: frozenset(
        {InvoiceStatus.DUPLICATE_EXACT, InvoiceStatus.PROCESSING_DOC}
    ),
    InvoiceStatus.DUPLICATE_EXACT: frozenset(
        {InvoiceStatus.IN_REVIEW, InvoiceStatus.REJECTED}
    ),
    InvoiceStatus.PROCESSING_DOC: frozenset(
        {InvoiceStatus.EXTRACTING, InvoiceStatus.FAILED_PROCESSING}
    ),
    InvoiceStatus.FAILED_PROCESSING: frozenset(
        {InvoiceStatus.PROCESSING_DOC, InvoiceStatus.IN_REVIEW}
    ),
    InvoiceStatus.EXTRACTING: frozenset(
        {InvoiceStatus.VALIDATING, InvoiceStatus.FAILED_PROCESSING}
    ),
    InvoiceStatus.VALIDATING: frozenset(
        {InvoiceStatus.MATCHING, InvoiceStatus.IN_REVIEW}
    ),
    InvoiceStatus.MATCHING: frozenset(
        {InvoiceStatus.RISK_SCORING, InvoiceStatus.IN_REVIEW}
    ),
    InvoiceStatus.RISK_SCORING: frozenset(
        {InvoiceStatus.IN_REVIEW, InvoiceStatus.READY_FOR_APPROVAL}
    ),
    InvoiceStatus.IN_REVIEW: frozenset(
        {InvoiceStatus.READY_FOR_APPROVAL, InvoiceStatus.REJECTED}
    ),
    InvoiceStatus.READY_FOR_APPROVAL: frozenset(
        {InvoiceStatus.APPROVED, InvoiceStatus.REJECTED, InvoiceStatus.IN_REVIEW}
    ),
    InvoiceStatus.APPROVED: frozenset({InvoiceStatus.POSTING_TO_ERP}),
    InvoiceStatus.POSTING_TO_ERP: frozenset(
        {InvoiceStatus.POSTED, InvoiceStatus.POST_FAILED}
    ),
    InvoiceStatus.POST_FAILED: frozenset(
        {InvoiceStatus.POSTING_TO_ERP, InvoiceStatus.IN_REVIEW}
    ),
    InvoiceStatus.POSTED: frozenset(),
    InvoiceStatus.REJECTED: frozenset(),
}


class AuditEventSummary(BaseModel):
    """Read-only summary of an immutable audit event."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    event_type: str
    actor_type: str
    payload_json: dict[str, Any]
    created_at: datetime


class InvoiceSummaryResponse(BaseModel):
    """Compact invoice metadata returned in lists and uploads."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    original_filename: str
    mime_type: str
    file_size_bytes: int
    source_file_sha256: str
    page_count: int | None = None
    invoice_number: str | None = None
    invoice_date: date | None = None
    currency: str
    grand_total_amount: Decimal | None = None
    status: InvoiceStatus
    jurisdiction_profile: str
    created_at: datetime
    updated_at: datetime


class InvoiceUploadResponse(BaseModel):
    """Response returned by the upload endpoint."""

    invoice: InvoiceSummaryResponse
    is_duplicate_upload: bool
    message: str


class InvoiceDetailResponse(InvoiceSummaryResponse):
    """Detailed invoice metadata including immutable audit trail."""

    storage_key: str
    audit_events: list[AuditEventSummary] = []


class InvoiceListResponse(BaseModel):
    """Paginated tenant-scoped invoice listing."""

    items: list[InvoiceSummaryResponse]
    total: int
    limit: int
    offset: int


class HealthResponse(BaseModel):
    """Service liveness and optional database readiness summary."""

    status: str
    app_name: str
    app_env: str
    database: str


class InvoicePageResponse(BaseModel):
    """Persisted metadata and perceptual hash for one invoice page."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    page_number: int
    width_px: int | None = None
    height_px: int | None = None
    has_embedded_text: bool
    perceptual_hash: str | None = None
    extracted_text_key: str | None = None


class DocumentProcessResponse(BaseModel):
    """Summary returned after running document processing on an invoice."""

    invoice_id: UUID
    status: InvoiceStatus
    backend: str
    page_count: int
    pages_with_text: int
    total_spans: int
    total_tables: int
    elapsed_ms: int
    peak_rss_mb: float
    warnings: list[str] = []
    pages: list[InvoicePageResponse] = []


class ExtractedFieldResponse(BaseModel):
    """Persisted field-level extracted value paired with bounding-box evidence."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    field_path: str
    raw_value: str | None = None
    normalized_value: str | None = None
    page_number: int | None = None
    bbox_json: dict[str, Any] | None = None
    source_text: str | None = None
    extraction_method: str
    confidence: Decimal | None = None
    is_reviewer_override: bool = False


class ExtractedLineItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    line_number: int
    description: str
    hsn_sac_code: str | None = None
    quantity: Decimal
    unit_price: Decimal
    taxable_amount: Decimal
    tax_rate: Decimal | None = None
    tax_amount: Decimal
    line_total_amount: Decimal
    evidence_json: dict[str, Any] | None = None


class ExtractedTaxResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    tax_type: str
    tax_rate: Decimal
    taxable_amount: Decimal
    tax_amount: Decimal
    evidence_json: dict[str, Any] | None = None


class ExtractionResponse(BaseModel):
    """Summary returned after structured extraction completes."""

    invoice_id: UUID
    status: InvoiceStatus
    adapter: str
    invoice_number: str | None = None
    invoice_date: date | None = None
    currency: str
    grand_total_amount: Decimal | None = None
    field_count: int
    line_count: int
    tax_count: int
    evidence_coverage: Decimal
    warnings: list[str] = []


class ExtractedDetailResponse(BaseModel):
    """Full tenant-scoped extracted fields, lines, and taxes with evidence."""

    invoice_id: UUID
    invoice_number: str | None = None
    status: InvoiceStatus
    fields: list[ExtractedFieldResponse]
    line_items: list[ExtractedLineItemResponse]
    taxes: list[ExtractedTaxResponse]
