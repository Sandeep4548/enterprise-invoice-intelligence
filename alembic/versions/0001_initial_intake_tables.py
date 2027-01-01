"""Initial Milestone 2 intake tables (organizations, users, suppliers, invoices, invoice_pages, audit_events).

Revision ID: 0001_initial_intake
Revises: None
Create Date: 2027-01-01
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial_intake"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_JSON_TYPE = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "organizations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("default_country", sa.String(length=2), nullable=False, server_default="IN"),
        sa.Column("default_currency", sa.String(length=3), nullable=False, server_default="INR"),
        sa.Column(
            "validation_profile", sa.String(length=64), nullable=False, server_default="IN-GST-v1"
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code"),
    )

    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("full_name", sa.String(length=255), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False, server_default="AP_OPERATOR"),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "role IN ('AP_OPERATOR', 'REVIEWER', 'APPROVER', 'PROCUREMENT', 'AUDITOR', 'ADMIN')",
            name="ck_users_role",
        ),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "email", name="uq_users_org_email"),
    )

    op.create_table(
        "suppliers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("vendor_code", sa.String(length=64), nullable=False),
        sa.Column("legal_name", sa.String(length=255), nullable=False),
        sa.Column("normalized_name", sa.String(length=255), nullable=False),
        sa.Column("tax_id", sa.String(length=64), nullable=True),
        sa.Column("country_code", sa.String(length=2), nullable=False, server_default="IN"),
        sa.Column("state_code", sa.String(length=16), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="ACTIVE"),
        sa.Column("is_verified", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "vendor_code", name="uq_suppliers_org_vendor_code"),
    )
    op.create_index("ix_suppliers_org_tax_id", "suppliers", ["organization_id", "tax_id"])

    op.create_table(
        "invoices",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("supplier_id", sa.Uuid(), nullable=True),
        sa.Column("source_file_sha256", sa.String(length=64), nullable=False),
        sa.Column("storage_key", sa.String(length=512), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("mime_type", sa.String(length=128), nullable=False),
        sa.Column("file_size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column("invoice_number", sa.String(length=128), nullable=True),
        sa.Column("normalized_invoice_number", sa.String(length=128), nullable=True),
        sa.Column(
            "invoice_type", sa.String(length=32), nullable=False, server_default="TAX_INVOICE"
        ),
        sa.Column(
            "jurisdiction_profile", sa.String(length=64), nullable=False, server_default="IN-GST-v1"
        ),
        sa.Column("invoice_date", sa.Date(), nullable=True),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="INR"),
        sa.Column("subtotal_amount", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("discount_amount", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("charge_amount", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("tax_total_amount", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("rounding_amount", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("grand_total_amount", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("prepaid_amount", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("amount_due", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("po_reference", sa.String(length=128), nullable=True),
        sa.Column("related_invoice_number", sa.String(length=128), nullable=True),
        sa.Column("irn", sa.String(length=128), nullable=True),
        sa.Column("is_reverse_charge", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(length=50), nullable=False, server_default="UPLOADED"),
        sa.Column("risk_level", sa.String(length=32), nullable=True),
        sa.Column("erp_posting_idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("erp_posting_status", sa.String(length=32), nullable=True),
        sa.Column("erp_reference_id", sa.String(length=128), nullable=True),
        sa.Column("erp_posted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("file_size_bytes > 0", name="ck_invoices_file_size_positive"),
        sa.CheckConstraint(
            "status IN ("
            "'UPLOADED', 'DUPLICATE_EXACT', 'PROCESSING_DOC', 'EXTRACTING', "
            "'FAILED_PROCESSING', 'VALIDATING', 'MATCHING', 'RISK_SCORING', "
            "'IN_REVIEW', 'READY_FOR_APPROVAL', 'APPROVED', 'REJECTED', "
            "'POSTING_TO_ERP', 'POST_FAILED', 'POSTED'"
            ")",
            name="ck_invoices_status",
        ),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["supplier_id"], ["suppliers.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("erp_posting_idempotency_key"),
        sa.UniqueConstraint("storage_key"),
    )
    op.create_index("ix_invoices_org_sha256", "invoices", ["organization_id", "source_file_sha256"])
    op.create_index("ix_invoices_org_status", "invoices", ["organization_id", "status"])
    op.create_index(
        "ix_invoices_org_supplier_norm_num",
        "invoices",
        ["organization_id", "supplier_id", "normalized_invoice_number"],
    )

    op.create_table(
        "invoice_pages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("invoice_id", sa.Uuid(), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("width_px", sa.Integer(), nullable=True),
        sa.Column("height_px", sa.Integer(), nullable=True),
        sa.Column("has_embedded_text", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("perceptual_hash", sa.String(length=64), nullable=True),
        sa.Column("extracted_text_key", sa.String(length=512), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("page_number >= 1", name="ck_invoice_pages_positive_page"),
        sa.ForeignKeyConstraint(["invoice_id"], ["invoices.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("invoice_id", "page_number", name="uq_invoice_pages_invoice_page"),
    )

    op.create_table(
        "audit_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("entity_type", sa.String(length=64), nullable=False),
        sa.Column("entity_id", sa.Uuid(), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("actor_type", sa.String(length=16), nullable=False, server_default="SYSTEM"),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.Column("correlation_id", sa.String(length=64), nullable=True),
        sa.Column("payload_json", _JSON_TYPE, nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("actor_type IN ('USER', 'SYSTEM')", name="ck_audit_events_actor_type"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_audit_events_org_entity",
        "audit_events",
        ["organization_id", "entity_type", "entity_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_audit_events_org_entity", table_name="audit_events")
    op.drop_table("audit_events")
    op.drop_table("invoice_pages")
    op.drop_index("ix_invoices_org_supplier_norm_num", table_name="invoices")
    op.drop_index("ix_invoices_org_status", table_name="invoices")
    op.drop_index("ix_invoices_org_sha256", table_name="invoices")
    op.drop_table("invoices")
    op.drop_index("ix_suppliers_org_tax_id", table_name="suppliers")
    op.drop_table("suppliers")
    op.drop_table("users")
    op.drop_table("organizations")
