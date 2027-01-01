"""Service orchestrating document parsing, page persistence, and JSON checkpoints."""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from invoice_intel.core.config import AppSettings
from invoice_intel.core.exceptions import DocumentProcessingError
from invoice_intel.core.schemas.intake import InvoiceStatus
from invoice_intel.document_processing.base import DocumentProcessor
from invoice_intel.document_processing.factory import build_document_processor
from invoice_intel.document_processing.schemas import DocumentProcessingResult
from invoice_intel.repositories.invoice_repo import InvoiceRepository
from invoice_intel.repositories.models import InvoicePage
from invoice_intel.services.storage import DocumentStorage


class DocumentProcessingService:
    """Runs single-document parsing, persists `invoice_pages`, and saves JSON checkpoint."""

    def __init__(
        self,
        *,
        session: Session,
        storage: DocumentStorage,
        settings: AppSettings,
        processor: DocumentProcessor | None = None,
    ) -> None:
        self._session = session
        self._repo = InvoiceRepository(session)
        self._storage = storage
        self._settings = settings
        self._processor = processor or build_document_processor(settings.doc_processor_backend)

    def process_invoice(
        self,
        *,
        organization_code: str,
        invoice_id: uuid.UUID,
    ) -> DocumentProcessingResult:
        """Process one uploaded/retried invoice and persist page provenance metadata."""
        org = self._repo.get_or_create_organization(
            organization_code,
            default_currency=self._settings.default_currency,
            validation_profile=self._settings.default_jurisdiction_profile,
        )
        invoice = self._repo.get_invoice_by_id(org.id, invoice_id)

        self._repo.transition_status(
            organization_id=org.id,
            invoice_id=invoice.id,
            target_status=InvoiceStatus.PROCESSING_DOC,
            reason=f"Started processing with backend={self._processor.backend_name}",
        )
        self._session.commit()

        try:
            content = self._storage.read(invoice.storage_key)
            result = self._processor.process(
                document_id=str(invoice.id),
                organization_id=str(org.id),
                content=content,
                mime_type=invoice.mime_type,
                max_pages=self._settings.doc_max_pages,
                render_dpi=self._settings.doc_render_dpi,
            )
        except DocumentProcessingError as exc:
            self._repo.transition_status(
                organization_id=org.id,
                invoice_id=invoice.id,
                target_status=InvoiceStatus.FAILED_PROCESSING,
                reason=str(exc),
            )
            self._repo.record_audit_event(
                organization_id=org.id,
                entity_type="INVOICE",
                entity_id=invoice.id,
                event_type="DOCUMENT_PROCESSING_FAILED",
                actor_type="SYSTEM",
                payload_json={"backend": self._processor.backend_name, "error": str(exc)},
            )
            self._session.commit()
            raise

        artifact_key = self._storage.save(
            org_code=org.code,
            extension="json",
            content=result.model_dump_json().encode("utf-8"),
        )

        try:
            invoice.page_count = result.page_count
            self._repo.upsert_invoice_pages(
                organization_id=org.id,
                invoice_id=invoice.id,
                pages=result.pages,
                extracted_text_key=artifact_key,
            )
            self._repo.transition_status(
                organization_id=org.id,
                invoice_id=invoice.id,
                target_status=InvoiceStatus.EXTRACTING,
                reason="Document parsing completed; ready for structured extraction.",
            )
            self._repo.record_audit_event(
                organization_id=org.id,
                entity_type="INVOICE",
                entity_id=invoice.id,
                event_type="DOCUMENT_PROCESSED",
                actor_type="SYSTEM",
                payload_json={
                    "backend": result.metrics.backend,
                    "page_count": result.page_count,
                    "pages_with_text": result.metrics.pages_with_text,
                    "total_spans": result.total_spans,
                    "total_tables": result.total_tables,
                    "elapsed_ms": result.metrics.elapsed_ms,
                    "peak_rss_mb": result.metrics.peak_rss_mb,
                    "artifact_key": artifact_key,
                    "warning_count": len(result.warnings),
                },
            )
            self._session.commit()
        except Exception:
            self._session.rollback()
            self._storage.delete(artifact_key)
            raise

        return result

    def list_invoice_pages(
        self, *, organization_code: str, invoice_id: uuid.UUID
    ) -> list[InvoicePage]:
        org = self._repo.get_or_create_organization(
            organization_code,
            default_currency=self._settings.default_currency,
            validation_profile=self._settings.default_jurisdiction_profile,
        )
        # Ensures invoice exists within tenant scope (raises InvoiceNotFoundError otherwise).
        self._repo.get_invoice_by_id(org.id, invoice_id)
        return self._repo.list_invoice_pages(org.id, invoice_id)
