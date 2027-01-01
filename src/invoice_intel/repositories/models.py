"""Core Milestone 2 ORM models (PostgreSQL 18 primary, portable types for tests).

Tables included in M2 (matching docs/architecture/INITIAL_DATABASE_DESIGN.md):
1. organizations
2. users
3. suppliers
4. invoices
5. invoice_pages
6. audit_events
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from invoice_intel.repositories.db import Base

_JSON_TYPE = JSON().with_variant(JSONB(), "postgresql")

_ALLOWED_ROLES_SQL = (
    "role IN ('AP_OPERATOR', 'REVIEWER', 'APPROVER', 'PROCUREMENT', 'AUDITOR', 'ADMIN')"
)
_ALLOWED_INVOICE_STATUSES_SQL = (
    "status IN ("
    "'UPLOADED', 'DUPLICATE_EXACT', 'PROCESSING_DOC', 'EXTRACTING', "
    "'FAILED_PROCESSING', 'VALIDATING', 'MATCHING', 'RISK_SCORING', "
    "'IN_REVIEW', 'READY_FOR_APPROVAL', 'APPROVED', 'REJECTED', "
    "'POSTING_TO_ERP', 'POST_FAILED', 'POSTED'"
    ")"
)
_ALLOWED_ACTOR_TYPES_SQL = "actor_type IN ('USER', 'SYSTEM')"


def _utcnow() -> datetime:
    return datetime.now(UTC)


class Organization(Base):
    """Tenant root entity enforcing data isolation across all tables."""

    __tablename__ = "organizations"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    default_country: Mapped[str] = mapped_column(String(2), nullable=False, default="IN")
    default_currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    validation_profile: Mapped[str] = mapped_column(
        String(64), nullable=False, default="IN-GST-v1"
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class User(Base):
    """Tenant-scoped platform user with role-based permissions."""

    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("organization_id", "email", name="uq_users_org_email"),
        CheckConstraint(_ALLOWED_ROLES_SQL, name="ck_users_role"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="AP_OPERATOR")
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class Supplier(Base):
    """Tenant-scoped vendor master record."""

    __tablename__ = "suppliers"
    __table_args__ = (
        UniqueConstraint("organization_id", "vendor_code", name="uq_suppliers_org_vendor_code"),
        Index("ix_suppliers_org_tax_id", "organization_id", "tax_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    vendor_code: Mapped[str] = mapped_column(String(64), nullable=False)
    legal_name: Mapped[str] = mapped_column(String(255), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(255), nullable=False)
    tax_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    country_code: Mapped[str] = mapped_column(String(2), nullable=False, default="IN")
    state_code: Mapped[str | None] = mapped_column(String(16), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="ACTIVE")
    is_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class Invoice(Base):
    """Canonical invoice header record, intake metadata, and lifecycle state."""

    __tablename__ = "invoices"
    __table_args__ = (
        CheckConstraint(_ALLOWED_INVOICE_STATUSES_SQL, name="ck_invoices_status"),
        CheckConstraint("file_size_bytes > 0", name="ck_invoices_file_size_positive"),
        Index("ix_invoices_org_sha256", "organization_id", "source_file_sha256"),
        Index("ix_invoices_org_status", "organization_id", "status"),
        Index(
            "ix_invoices_org_supplier_norm_num",
            "organization_id",
            "supplier_id",
            "normalized_invoice_number",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    supplier_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("suppliers.id", ondelete="SET NULL"), nullable=True
    )

    # Intake & file provenance
    source_file_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False, unique=True)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Canonical header fields (populated during extraction in M3/M5)
    invoice_number: Mapped[str | None] = mapped_column(String(128), nullable=True)
    normalized_invoice_number: Mapped[str | None] = mapped_column(String(128), nullable=True)
    invoice_type: Mapped[str] = mapped_column(String(32), nullable=False, default="TAX_INVOICE")
    jurisdiction_profile: Mapped[str] = mapped_column(
        String(64), nullable=False, default="IN-GST-v1"
    )
    invoice_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")

    subtotal_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    discount_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    charge_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    tax_total_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    rounding_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    grand_total_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    prepaid_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    amount_due: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)

    po_reference: Mapped[str | None] = mapped_column(String(128), nullable=True)
    related_invoice_number: Mapped[str | None] = mapped_column(String(128), nullable=True)
    irn: Mapped[str | None] = mapped_column(String(128), nullable=True)
    is_reverse_charge: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # Processing & posting lifecycle
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="UPLOADED")
    risk_level: Mapped[str | None] = mapped_column(String(32), nullable=True)
    erp_posting_idempotency_key: Mapped[str | None] = mapped_column(
        String(128), unique=True, nullable=True
    )
    erp_posting_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    erp_reference_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    erp_posted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    pages: Mapped[list[InvoicePage]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan"
    )


class InvoicePage(Base):
    """Per-page metadata, embedded-text flag, and perceptual hash."""

    __tablename__ = "invoice_pages"
    __table_args__ = (
        UniqueConstraint("invoice_id", "page_number", name="uq_invoice_pages_invoice_page"),
        CheckConstraint("page_number >= 1", name="ck_invoice_pages_positive_page"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False
    )
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    width_px: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height_px: Mapped[int | None] = mapped_column(Integer, nullable=True)
    has_embedded_text: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    perceptual_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    extracted_text_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    invoice: Mapped[Invoice] = relationship(back_populates="pages")


class AuditEvent(Base):
    """Append-only immutable audit log for state transitions and sensitive actions."""

    __tablename__ = "audit_events"
    __table_args__ = (
        CheckConstraint(_ALLOWED_ACTOR_TYPES_SQL, name="ck_audit_events_actor_type"),
        Index(
            "ix_audit_events_org_entity",
            "organization_id",
            "entity_type",
            "entity_id",
            "created_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_type: Mapped[str] = mapped_column(String(16), nullable=False, default="SYSTEM")
    actor_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    correlation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    payload_json: Mapped[dict[str, Any]] = mapped_column(_JSON_TYPE, nullable=False, default=dict)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class ModelVersion(Base):
    """Registered extraction, embedding, or reranker adapter/model version."""

    __tablename__ = "model_versions"
    __table_args__ = (UniqueConstraint("name", "version", name="uq_model_versions_name_ver"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    version: Mapped[str] = mapped_column(String(64), nullable=False)
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    task_type: Mapped[str] = mapped_column(String(64), nullable=False, default="EXTRACTION")
    license_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    config_json: Mapped[dict[str, Any]] = mapped_column(_JSON_TYPE, nullable=False, default=dict)
    eval_summary_json: Mapped[dict[str, Any]] = mapped_column(
        _JSON_TYPE, nullable=False, default=dict
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class InvoiceField(Base):
    """Field-level extracted invoice value paired with mandatory provenance evidence."""

    __tablename__ = "invoice_fields"
    __table_args__ = (Index("ix_invoice_fields_invoice_path", "invoice_id", "field_path"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False
    )
    model_version_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("model_versions.id", ondelete="SET NULL"), nullable=True
    )
    field_path: Mapped[str] = mapped_column(String(120), nullable=False)
    raw_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    normalized_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bbox_json: Mapped[dict[str, Any] | None] = mapped_column(_JSON_TYPE, nullable=True)
    source_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    extraction_method: Mapped[str] = mapped_column(String(32), nullable=False)
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4), nullable=True)
    xml_element_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_reviewer_override: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class InvoiceLineItemRow(Base):
    """Persisted structured invoice line item (`invoice_line_items`)."""

    __tablename__ = "invoice_line_items"
    __table_args__ = (
        UniqueConstraint("invoice_id", "line_number", name="uq_invoice_line_items_inv_line"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False
    )
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    hsn_sac_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    sku: Mapped[str | None] = mapped_column(String(64), nullable=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    unit_code: Mapped[str | None] = mapped_column(String(16), nullable=True)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    discount_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False, default=Decimal("0")
    )
    charge_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False, default=Decimal("0")
    )
    taxable_amount: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    tax_rate: Mapped[Decimal | None] = mapped_column(Numeric(7, 4), nullable=True)
    tax_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False, default=Decimal("0")
    )
    line_total_amount: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    po_line_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    evidence_json: Mapped[dict[str, Any] | None] = mapped_column(_JSON_TYPE, nullable=True)


class InvoiceTaxRow(Base):
    """Persisted tax summary row (`invoice_taxes`)."""

    __tablename__ = "invoice_taxes"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False
    )
    tax_type: Mapped[str] = mapped_column(String(32), nullable=False)
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(7, 4), nullable=False)
    taxable_amount: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    tax_amount: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    exemption_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    evidence_json: Mapped[dict[str, Any] | None] = mapped_column(_JSON_TYPE, nullable=True)


class SupplierBankAccount(Base):
    """Verified and pending payout bank accounts (never stores plaintext account numbers)."""

    __tablename__ = "supplier_bank_accounts"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING_REVIEW', 'ACTIVE', 'REJECTED', 'SUPERSEDED')",
            name="ck_supplier_bank_status",
        ),
        Index("ix_supplier_bank_org_supplier", "organization_id", "supplier_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    supplier_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("suppliers.id", ondelete="CASCADE"), nullable=False
    )
    account_holder_name: Mapped[str] = mapped_column(String(255), nullable=False)
    bank_name: Mapped[str] = mapped_column(String(255), nullable=False)
    ifsc_or_bic: Mapped[str] = mapped_column(String(32), nullable=False)
    account_number_masked: Mapped[str] = mapped_column(String(64), nullable=False)
    account_number_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING_REVIEW")
    verified_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class PurchaseOrder(Base):
    """Simulated ERP purchase order header (`purchase_orders`)."""

    __tablename__ = "purchase_orders"
    __table_args__ = (
        UniqueConstraint("organization_id", "po_number", name="uq_purchase_orders_org_num"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    supplier_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("suppliers.id", ondelete="RESTRICT"), nullable=False
    )
    po_number: Mapped[str] = mapped_column(String(128), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    issue_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="OPEN")
    total_amount: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class PurchaseOrderLine(Base):
    """Simulated ERP purchase order line item."""

    __tablename__ = "purchase_order_lines"
    __table_args__ = (
        UniqueConstraint("purchase_order_id", "line_number", name="uq_po_lines_po_line"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    purchase_order_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("purchase_orders.id", ondelete="CASCADE"), nullable=False
    )
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    item_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    hsn_sac_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    ordered_qty: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    unit_code: Mapped[str | None] = mapped_column(String(16), nullable=True)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    tax_rate: Mapped[Decimal | None] = mapped_column(Numeric(7, 4), nullable=True)
    line_total: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)


class GoodsReceipt(Base):
    """Simulated ERP GRN header (`goods_receipts`)."""

    __tablename__ = "goods_receipts"
    __table_args__ = (
        UniqueConstraint("organization_id", "grn_number", name="uq_grn_org_num"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    purchase_order_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("purchase_orders.id", ondelete="RESTRICT"), nullable=False
    )
    grn_number: Mapped[str] = mapped_column(String(128), nullable=False)
    received_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="POSTED")
    warehouse_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class GoodsReceiptLine(Base):
    """Simulated ERP GRN line item supporting partial/multiple deliveries."""

    __tablename__ = "goods_receipt_lines"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    goods_receipt_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("goods_receipts.id", ondelete="CASCADE"), nullable=False
    )
    po_line_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("purchase_order_lines.id", ondelete="RESTRICT"), nullable=False
    )
    received_qty: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    accepted_qty: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    rejected_qty: Mapped[Decimal] = mapped_column(
        Numeric(18, 6), nullable=False, default=Decimal("0")
    )


class ValidationResultRow(Base):
    """Persisted deterministic financial validation rule outcome."""

    __tablename__ = "validation_results"
    __table_args__ = (Index("ix_validation_results_inv_passed", "invoice_id", "passed"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False
    )
    profile_id: Mapped[str] = mapped_column(String(64), nullable=False)
    rule_code: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    passed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    expected_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    actual_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    difference_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    details_json: Mapped[dict[str, Any]] = mapped_column(_JSON_TYPE, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class DuplicateCandidateRow(Base):
    """Persisted duplicate candidate pairing & triggering signals."""

    __tablename__ = "duplicate_candidates"
    __table_args__ = (
        UniqueConstraint("invoice_id", "matched_invoice_id", name="uq_dup_cand_pair"),
        CheckConstraint(
            "classification IN ('EXACT_DUPLICATE', 'LIKELY_DUPLICATE', 'POSSIBLE_DUPLICATE')",
            name="ck_dup_cand_class",
        ),
        CheckConstraint(
            "resolution_status IN ('OPEN', 'CONFIRMED_DUPLICATE', 'DISMISSED')",
            name="ck_dup_cand_res",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False
    )
    matched_invoice_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False
    )
    classification: Mapped[str] = mapped_column(String(32), nullable=False)
    similarity_score: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)
    signals_json: Mapped[dict[str, Any]] = mapped_column(_JSON_TYPE, nullable=False, default=dict)
    resolution_status: Mapped[str] = mapped_column(String(32), nullable=False, default="OPEN")
    resolved_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class MatchResultRow(Base):
    """Persisted explainable 2-way / 3-way ERP reconciliation result."""

    __tablename__ = "match_results"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False
    )
    purchase_order_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("purchase_orders.id", ondelete="SET NULL"), nullable=True
    )
    match_type: Mapped[str] = mapped_column(String(16), nullable=False)
    overall_status: Mapped[str] = mapped_column(String(32), nullable=False)
    line_matches_json: Mapped[list[dict[str, Any]]] = mapped_column(
        _JSON_TYPE, nullable=False, default=list
    )
    exceptions_json: Mapped[list[str]] = mapped_column(_JSON_TYPE, nullable=False, default=list)
    tolerance_profile: Mapped[str] = mapped_column(
        String(64), nullable=False, default="default"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class Contract(Base):
    """Supplier procurement contract indexed for access-filtered RAG."""

    __tablename__ = "contracts"
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "contract_number", "version", name="uq_contracts_org_num_ver"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    supplier_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("suppliers.id", ondelete="RESTRICT"), nullable=False
    )
    contract_number: Mapped[str] = mapped_column(String(128), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    version: Mapped[str] = mapped_column(String(32), nullable=False, default="1.0")
    effective_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    payment_terms_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="ACTIVE")
    storage_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    access_scope: Mapped[str] = mapped_column(String(64), nullable=False, default="AP_INTERNAL")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class PolicyDocument(Base):
    """AP policy, tax guidance, SOP, or approved historical resolution."""

    __tablename__ = "policy_documents"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    doc_type: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    version: Mapped[str] = mapped_column(String(32), nullable=False, default="1.0")
    jurisdiction_code: Mapped[str | None] = mapped_column(String(16), nullable=True)
    effective_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="ACTIVE")
    storage_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    access_scope: Mapped[str] = mapped_column(String(64), nullable=False, default="AP_INTERNAL")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class DocumentEmbedding(Base):
    """Metadata linking RAG chunks to FAISS/dense vector IDs and ACL filters."""

    __tablename__ = "document_embeddings"
    __table_args__ = (
        Index("ix_doc_embeddings_org_source_active", "organization_id", "source_type", "is_active"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    supplier_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    page_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    section_heading: Mapped[str | None] = mapped_column(String(255), nullable=True)
    chunk_text: Mapped[str] = mapped_column(Text, nullable=False)
    embedding_model: Mapped[str] = mapped_column(String(128), nullable=False)
    faiss_vector_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    access_scope: Mapped[str] = mapped_column(String(64), nullable=False, default="AP_INTERNAL")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class ReviewCase(Base):
    """Human review and exception queue item for one invoice (`review_cases`)."""

    __tablename__ = "review_cases"
    __table_args__ = (
        CheckConstraint(
            "status IN ('OPEN', 'IN_REVIEW', 'ESCALATED', 'APPROVED', 'REJECTED')",
            name="ck_review_cases_status",
        ),
        Index("ix_review_cases_org_status", "organization_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False
    )
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    priority: Mapped[str] = mapped_column(String(16), nullable=False, default="NORMAL")
    risk_category: Mapped[str] = mapped_column(String(16), nullable=False, default="MEDIUM")
    exception_codes_json: Mapped[list[str]] = mapped_column(
        _JSON_TYPE, nullable=False, default=list
    )
    recommended_action: Mapped[str] = mapped_column(
        String(48), nullable=False, default="HUMAN_REVIEW"
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="OPEN")
    requires_dual_approval: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ApprovalEvent(Base):
    """Append-only human approval/rejection/escalation trail (`approval_events`)."""

    __tablename__ = "approval_events"
    __table_args__ = (
        CheckConstraint(
            "decision IN ('APPROVE', 'REJECT', 'ESCALATE', 'REQUEST_INFO', 'BANK_CHANGE_APPROVE')",
            name="ck_approval_events_decision",
        ),
        Index("ix_approval_events_invoice", "organization_id", "invoice_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    review_case_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("review_cases.id", ondelete="CASCADE"), nullable=False
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False
    )
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    actor_label: Mapped[str] = mapped_column(String(128), nullable=False)
    actor_role: Mapped[str] = mapped_column(String(32), nullable=False)
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
