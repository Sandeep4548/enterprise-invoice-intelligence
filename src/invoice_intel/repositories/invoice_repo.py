"""Tenant-scoped repository layer for invoices, organizations, and audit events."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from invoice_intel.core.exceptions import InvalidStatusTransitionError, InvoiceNotFoundError
from invoice_intel.core.schemas.intake import ALLOWED_STATUS_TRANSITIONS, InvoiceStatus
from invoice_intel.repositories.models import (
    AuditEvent,
    Invoice,
    InvoiceField,
    InvoiceLineItemRow,
    InvoicePage,
    InvoiceTaxRow,
    ModelVersion,
    Organization,
)


class InvoiceRepository:
    """Data-access operations enforcing `organization_id` tenant scoping."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_or_create_organization(
        self,
        code: str,
        *,
        name: str | None = None,
        default_currency: str = "INR",
        validation_profile: str = "IN-GST-v1",
    ) -> Organization:
        """Fetch an organization by code, creating a demo/default record if absent."""
        normalized_code = code.strip().lower()
        stmt = select(Organization).where(Organization.code == normalized_code)
        org = self._session.scalar(stmt)
        if org is not None:
            return org

        org = Organization(
            code=normalized_code,
            name=name or normalized_code,
            default_currency=default_currency,
            validation_profile=validation_profile,
        )
        self._session.add(org)
        self._session.flush()
        return org

    def find_by_sha256(self, organization_id: uuid.UUID, sha256_hex: str) -> Invoice | None:
        """Find the earliest invoice matching SHA-256 within a tenant."""
        stmt = (
            select(Invoice)
            .where(
                Invoice.organization_id == organization_id,
                Invoice.source_file_sha256 == sha256_hex,
            )
            .order_by(Invoice.created_at.asc())
            .limit(1)
        )
        return self._session.scalar(stmt)

    def create_invoice(self, invoice: Invoice) -> Invoice:
        """Persist a new invoice record and flush to assign server-side state."""
        self._session.add(invoice)
        self._session.flush()
        return invoice

    def get_invoice_by_id(
        self, organization_id: uuid.UUID, invoice_id: uuid.UUID
    ) -> Invoice:
        """Fetch a single invoice strictly scoped to `organization_id`."""
        stmt = select(Invoice).where(
            Invoice.organization_id == organization_id,
            Invoice.id == invoice_id,
        )
        invoice = self._session.scalar(stmt)
        if invoice is None:
            raise InvoiceNotFoundError(f"Invoice {invoice_id} was not found in this organization.")
        return invoice

    def list_invoices(
        self,
        organization_id: uuid.UUID,
        *,
        status: InvoiceStatus | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[Invoice], int]:
        """Return paginated tenant invoices and total matching count."""
        filters = [Invoice.organization_id == organization_id]
        if status is not None:
            filters.append(Invoice.status == status.value)

        total_stmt = select(func.count(Invoice.id)).where(*filters)
        total = int(self._session.scalar(total_stmt) or 0)

        items_stmt = (
            select(Invoice)
            .where(*filters)
            .order_by(Invoice.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        items = list(self._session.scalars(items_stmt).all())
        return items, total

    def record_audit_event(
        self,
        *,
        organization_id: uuid.UUID,
        entity_type: str,
        entity_id: uuid.UUID,
        event_type: str,
        actor_type: str = "SYSTEM",
        actor_id: uuid.UUID | None = None,
        correlation_id: str | None = None,
        payload_json: dict[str, Any] | None = None,
        notes: str | None = None,
    ) -> AuditEvent:
        """Append an immutable audit record inside the current DB transaction."""
        event = AuditEvent(
            organization_id=organization_id,
            entity_type=entity_type,
            entity_id=entity_id,
            event_type=event_type,
            actor_type=actor_type,
            actor_id=actor_id,
            correlation_id=correlation_id,
            payload_json=payload_json or {},
            notes=notes,
        )
        self._session.add(event)
        self._session.flush()
        return event

    def get_audit_events(
        self,
        organization_id: uuid.UUID,
        entity_type: str,
        entity_id: uuid.UUID,
    ) -> list[AuditEvent]:
        """Fetch chronological immutable audit history for a tenant entity."""
        stmt = (
            select(AuditEvent)
            .where(
                AuditEvent.organization_id == organization_id,
                AuditEvent.entity_type == entity_type,
                AuditEvent.entity_id == entity_id,
            )
            .order_by(AuditEvent.created_at.asc())
        )
        return list(self._session.scalars(stmt).all())

    def transition_status(
        self,
        *,
        organization_id: uuid.UUID,
        invoice_id: uuid.UUID,
        target_status: InvoiceStatus,
        reason: str | None = None,
        actor_type: str = "SYSTEM",
        actor_id: uuid.UUID | None = None,
    ) -> Invoice:
        """Validate and apply an invoice lifecycle state transition with audit logging."""
        invoice = self.get_invoice_by_id(organization_id, invoice_id)
        current = InvoiceStatus(invoice.status)
        allowed = ALLOWED_STATUS_TRANSITIONS.get(current, frozenset())
        if target_status not in allowed:
            raise InvalidStatusTransitionError(
                f"Cannot transition invoice from {current.value} to {target_status.value}."
            )
        invoice.status = target_status.value
        self.record_audit_event(
            organization_id=organization_id,
            entity_type="INVOICE",
            entity_id=invoice.id,
            event_type="STATUS_CHANGED",
            actor_type=actor_type,
            actor_id=actor_id,
            payload_json={
                "from_status": current.value,
                "to_status": target_status.value,
            },
            notes=reason,
        )
        self._session.flush()
        return invoice

    def upsert_invoice_pages(
        self,
        *,
        organization_id: uuid.UUID,
        invoice_id: uuid.UUID,
        pages: list[Any],
        extracted_text_key: str,
    ) -> list[InvoicePage]:
        """Persist or refresh page metadata rows for a processed invoice."""
        existing_rows = {
            row.page_number: row
            for row in self._session.scalars(
                select(InvoicePage).where(
                    InvoicePage.organization_id == organization_id,
                    InvoicePage.invoice_id == invoice_id,
                )
            ).all()
        }
        saved: list[InvoicePage] = []
        for page in pages:
            row = existing_rows.get(page.page_number)
            if row is None:
                row = InvoicePage(
                    organization_id=organization_id,
                    invoice_id=invoice_id,
                    page_number=page.page_number,
                    width_px=page.width_px,
                    height_px=page.height_px,
                    has_embedded_text=page.has_embedded_text,
                    perceptual_hash=page.perceptual_hash,
                    extracted_text_key=extracted_text_key,
                )
                self._session.add(row)
            else:
                row.width_px = page.width_px
                row.height_px = page.height_px
                row.has_embedded_text = page.has_embedded_text
                row.perceptual_hash = page.perceptual_hash
                row.extracted_text_key = extracted_text_key
            saved.append(row)
        self._session.flush()
        return saved

    def list_invoice_pages(
        self, organization_id: uuid.UUID, invoice_id: uuid.UUID
    ) -> list[InvoicePage]:
        """Return ordered persisted page records scoped to `organization_id`."""
        stmt = (
            select(InvoicePage)
            .where(
                InvoicePage.organization_id == organization_id,
                InvoicePage.invoice_id == invoice_id,
            )
            .order_by(InvoicePage.page_number.asc())
        )
        return list(self._session.scalars(stmt).all())

    def upsert_model_version(
        self,
        *,
        name: str,
        version: str,
        provider: str,
        task_type: str = "EXTRACTION",
        license_name: str | None = None,
    ) -> ModelVersion:
        stmt = select(ModelVersion).where(
            ModelVersion.name == name,
            ModelVersion.version == version,
        )
        existing = self._session.scalar(stmt)
        if existing is not None:
            return existing
        mv = ModelVersion(
            name=name,
            version=version,
            provider=provider,
            task_type=task_type,
            license_name=license_name,
        )
        self._session.add(mv)
        self._session.flush()
        return mv

    def replace_extracted_artifacts(
        self,
        *,
        organization_id: uuid.UUID,
        invoice_id: uuid.UUID,
        model_version_id: uuid.UUID,
        fields: list[InvoiceField],
        line_items: list[InvoiceLineItemRow],
        taxes: list[InvoiceTaxRow],
    ) -> None:
        """Replace extracted fields, line items, and taxes atomically within tenant scope."""
        self._session.execute(
            delete(InvoiceField).where(
                InvoiceField.organization_id == organization_id,
                InvoiceField.invoice_id == invoice_id,
                InvoiceField.is_reviewer_override.is_(False),
            )
        )
        self._session.execute(
            delete(InvoiceLineItemRow).where(
                InvoiceLineItemRow.organization_id == organization_id,
                InvoiceLineItemRow.invoice_id == invoice_id,
            )
        )
        self._session.execute(
            delete(InvoiceTaxRow).where(
                InvoiceTaxRow.organization_id == organization_id,
                InvoiceTaxRow.invoice_id == invoice_id,
            )
        )
        for row in fields:
            row.model_version_id = model_version_id
            self._session.add(row)
        self._session.add_all(line_items)
        self._session.add_all(taxes)
        self._session.flush()

    def get_extracted_artifacts(
        self, organization_id: uuid.UUID, invoice_id: uuid.UUID
    ) -> tuple[list[InvoiceField], list[InvoiceLineItemRow], list[InvoiceTaxRow]]:
        fields = list(
            self._session.scalars(
                select(InvoiceField)
                .where(
                    InvoiceField.organization_id == organization_id,
                    InvoiceField.invoice_id == invoice_id,
                )
                .order_by(InvoiceField.field_path.asc())
            ).all()
        )
        lines = list(
            self._session.scalars(
                select(InvoiceLineItemRow)
                .where(
                    InvoiceLineItemRow.organization_id == organization_id,
                    InvoiceLineItemRow.invoice_id == invoice_id,
                )
                .order_by(InvoiceLineItemRow.line_number.asc())
            ).all()
        )
        taxes = list(
            self._session.scalars(
                select(InvoiceTaxRow).where(
                    InvoiceTaxRow.organization_id == organization_id,
                    InvoiceTaxRow.invoice_id == invoice_id,
                )
            ).all()
        )
        return fields, lines, taxes
