"""Invoice intake orchestration service (validation, idempotency, storage, audit)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy.orm import Session

from invoice_intel.core.config import AppSettings
from invoice_intel.core.schemas.intake import InvoiceStatus
from invoice_intel.repositories.invoice_repo import InvoiceRepository
from invoice_intel.repositories.models import AuditEvent, Invoice
from invoice_intel.services.file_validation import validate_upload_bytes
from invoice_intel.services.storage import DocumentStorage


@dataclass(frozen=True, slots=True)
class IntakeResult:
    """Outcome of an invoice upload operation."""

    invoice: Invoice
    is_duplicate_upload: bool
    message: str


class InvoiceIntakeService:
    """Coordinates secure upload, SHA-256 idempotency, storage, and DB transactions."""

    def __init__(
        self,
        *,
        session: Session,
        storage: DocumentStorage,
        settings: AppSettings,
    ) -> None:
        self._session = session
        self._repo = InvoiceRepository(session)
        self._storage = storage
        self._settings = settings

    def ingest_upload(
        self,
        *,
        organization_code: str,
        filename: str | None,
        content: bytes,
    ) -> IntakeResult:
        """Validate and ingest a supplier invoice with tenant-scoped SHA-256 idempotency."""
        validated = validate_upload_bytes(
            filename=filename,
            content=content,
            max_size_mb=self._settings.max_upload_size_mb,
        )

        org = self._repo.get_or_create_organization(
            organization_code,
            default_currency=self._settings.default_currency,
            validation_profile=self._settings.default_jurisdiction_profile,
        )

        existing = self._repo.find_by_sha256(org.id, validated.sha256_hex)
        if existing is not None:
            self._repo.record_audit_event(
                organization_id=org.id,
                entity_type="INVOICE",
                entity_id=existing.id,
                event_type="DUPLICATE_UPLOAD_DETECTED",
                actor_type="SYSTEM",
                payload_json={
                    "sha256": validated.sha256_hex,
                    "original_filename": validated.sanitized_filename,
                    "size_bytes": validated.size_bytes,
                },
                notes="Upload matched an existing SHA-256 digest in the same organization.",
            )
            self._session.commit()
            return IntakeResult(
                invoice=existing,
                is_duplicate_upload=True,
                message=(
                    "Identical document already ingested for this organization "
                    "(idempotent SHA-256 match)."
                ),
            )

        storage_key = self._storage.save(
            org_code=org.code,
            extension=validated.extension,
            content=content,
        )
        try:
            invoice = Invoice(
                organization_id=org.id,
                source_file_sha256=validated.sha256_hex,
                storage_key=storage_key,
                original_filename=validated.sanitized_filename,
                mime_type=validated.mime_type,
                file_size_bytes=validated.size_bytes,
                currency=org.default_currency,
                jurisdiction_profile=org.validation_profile,
                status=InvoiceStatus.UPLOADED.value,
            )
            self._repo.create_invoice(invoice)
            self._repo.record_audit_event(
                organization_id=org.id,
                entity_type="INVOICE",
                entity_id=invoice.id,
                event_type="INVOICE_UPLOADED",
                actor_type="SYSTEM",
                payload_json={
                    "sha256": validated.sha256_hex,
                    "mime_type": validated.mime_type,
                    "size_bytes": validated.size_bytes,
                    "original_filename": validated.sanitized_filename,
                },
                notes="Invoice passed upload validation and was stored safely.",
            )
            self._session.commit()
        except Exception:
            self._session.rollback()
            # Prevent orphan blobs if database persistence fails.
            self._storage.delete(storage_key)
            raise

        self._session.refresh(invoice)
        return IntakeResult(
            invoice=invoice,
            is_duplicate_upload=False,
            message="Invoice uploaded and queued for processing.",
        )

    def get_invoice_with_audit(
        self, *, organization_code: str, invoice_id: uuid.UUID
    ) -> tuple[Invoice, list[AuditEvent]]:
        org = self._repo.get_or_create_organization(
            organization_code,
            default_currency=self._settings.default_currency,
            validation_profile=self._settings.default_jurisdiction_profile,
        )
        invoice = self._repo.get_invoice_by_id(org.id, invoice_id)
        events = self._repo.get_audit_events(org.id, "INVOICE", invoice.id)
        return invoice, events

    def list_invoices(
        self,
        *,
        organization_code: str,
        status: InvoiceStatus | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[Invoice], int]:
        org = self._repo.get_or_create_organization(
            organization_code,
            default_currency=self._settings.default_currency,
            validation_profile=self._settings.default_jurisdiction_profile,
        )
        return self._repo.list_invoices(org.id, status=status, limit=limit, offset=offset)

    def read_invoice_file(
        self, *, organization_code: str, invoice_id: uuid.UUID
    ) -> tuple[Invoice, bytes]:
        org = self._repo.get_or_create_organization(
            organization_code,
            default_currency=self._settings.default_currency,
            validation_profile=self._settings.default_jurisdiction_profile,
        )
        invoice = self._repo.get_invoice_by_id(org.id, invoice_id)
        content = self._storage.read(invoice.storage_key)
        return invoice, content
