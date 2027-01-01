"""Idempotent Mock ERP posting service with failure simulation and retry support.

This integration is STRICTLY SIMULATED — it does NOT connect to SAP, Oracle, or
NetSuite and NEVER initiates real supplier payments.
"""

from __future__ import annotations

import hashlib
import random
import uuid
from datetime import UTC, datetime

from pydantic import BaseModel
from sqlalchemy.orm import Session

from invoice_intel.core.config import AppSettings
from invoice_intel.core.exceptions import InvalidStatusTransitionError
from invoice_intel.core.schemas.intake import InvoiceStatus
from invoice_intel.repositories.invoice_repo import InvoiceRepository


class ERPPostRequest(BaseModel):
    idempotency_key: str | None = None
    simulate_failure: bool = False


class ERPPostResponse(BaseModel):
    invoice_id: uuid.UUID
    status: str
    erp_posting_status: str
    erp_posting_idempotency_key: str
    erp_reference_id: str | None = None
    erp_posted_at: datetime | None = None
    idempotent_replay: bool = False
    simulated: bool = True
    message: str


class MockERPService:
    """Transactional simulated ERP posting with strict approved-only & idempotency guards."""

    def __init__(self, *, session: Session, settings: AppSettings) -> None:
        self._session = session
        self._repo = InvoiceRepository(session)
        self._settings = settings

    def post_invoice(
        self,
        *,
        organization_code: str,
        invoice_id: uuid.UUID,
        actor_id: uuid.UUID | None = None,
        actor_label: str = "system",
        request: ERPPostRequest | None = None,
    ) -> ERPPostResponse:
        req = request or ERPPostRequest()
        org = self._repo.get_or_create_organization(
            organization_code,
            default_currency=self._settings.default_currency,
            validation_profile=self._settings.default_jurisdiction_profile,
        )
        invoice = self._repo.get_invoice_by_id(org.id, invoice_id)

        # Strict idempotent replay: an already-POSTED invoice returns the original reference.
        if invoice.status == InvoiceStatus.POSTED.value:
            self._repo.record_audit_event(
                organization_id=org.id,
                entity_type="INVOICE",
                entity_id=invoice.id,
                event_type="ERP_POST_SKIPPED_IDEMPOTENT",
                actor_type="USER" if actor_id else "SYSTEM",
                actor_id=actor_id,
                payload_json={
                    "idempotency_key": invoice.erp_posting_idempotency_key,
                    "erp_reference_id": invoice.erp_reference_id,
                    "actor_label": actor_label,
                    "simulated": True,
                },
            )
            self._session.commit()
            return ERPPostResponse(
                invoice_id=invoice.id,
                status=invoice.status,
                erp_posting_status=invoice.erp_posting_status or "POSTED",
                erp_posting_idempotency_key=invoice.erp_posting_idempotency_key or "",
                erp_reference_id=invoice.erp_reference_id,
                erp_posted_at=invoice.erp_posted_at,
                idempotent_replay=True,
                simulated=True,
                message="Invoice already posted to mock ERP; returning original reference (no duplicate posting).",
            )

        if invoice.status not in {InvoiceStatus.APPROVED.value, InvoiceStatus.POST_FAILED.value}:
            raise InvalidStatusTransitionError(
                f"Only APPROVED or POST_FAILED invoices can be posted to ERP (current: {invoice.status})."
            )

        # Preserve original idempotency key on retries!
        idem_key = invoice.erp_posting_idempotency_key or req.idempotency_key or (
            f"erp-{org.code}-{invoice.id}"
        )
        invoice.erp_posting_idempotency_key = idem_key
        invoice.erp_posting_status = "POSTING"
        self._repo.transition_status(
            organization_id=org.id,
            invoice_id=invoice.id,
            target_status=InvoiceStatus.POSTING_TO_ERP,
            reason=f"Initiated mock ERP posting (idempotency_key={idem_key}).",
            actor_type="USER" if actor_id else "SYSTEM",
            actor_id=actor_id,
        )
        self._session.commit()

        should_fail = req.simulate_failure or (
            self._settings.mock_erp_failure_rate > 0.0
            and random.random() < self._settings.mock_erp_failure_rate
        )
        if should_fail:
            invoice.erp_posting_status = "FAILED"
            self._repo.transition_status(
                organization_id=org.id,
                invoice_id=invoice.id,
                target_status=InvoiceStatus.POST_FAILED,
                reason="Simulated transient mock ERP posting failure; safe to retry with same key.",
                actor_type="USER" if actor_id else "SYSTEM",
                actor_id=actor_id,
            )
            self._repo.record_audit_event(
                organization_id=org.id,
                entity_type="INVOICE",
                entity_id=invoice.id,
                event_type="ERP_POST_FAILED",
                actor_type="USER" if actor_id else "SYSTEM",
                actor_id=actor_id,
                payload_json={
                    "idempotency_key": idem_key,
                    "actor_label": actor_label,
                    "simulated": True,
                },
            )
            self._session.commit()
            return ERPPostResponse(
                invoice_id=invoice.id,
                status=invoice.status,
                erp_posting_status="FAILED",
                erp_posting_idempotency_key=idem_key,
                simulated=True,
                message="Simulated mock ERP posting failure. Retry with the same idempotency key.",
            )

        ref_digest = hashlib.sha256(idem_key.encode("utf-8")).hexdigest()[:10].upper()
        erp_ref = f"MOCK-ERP-{ref_digest}"
        posted_at = datetime.now(UTC)
        invoice.erp_posting_status = "POSTED"
        invoice.erp_reference_id = erp_ref
        invoice.erp_posted_at = posted_at
        self._repo.transition_status(
            organization_id=org.id,
            invoice_id=invoice.id,
            target_status=InvoiceStatus.POSTED,
            reason=f"Posted to mock ERP as {erp_ref}.",
            actor_type="USER" if actor_id else "SYSTEM",
            actor_id=actor_id,
        )
        self._repo.record_audit_event(
            organization_id=org.id,
            entity_type="INVOICE",
            entity_id=invoice.id,
            event_type="ERP_POSTED",
            actor_type="USER" if actor_id else "SYSTEM",
            actor_id=actor_id,
            payload_json={
                "idempotency_key": idem_key,
                "erp_reference_id": erp_ref,
                "amount_due": str(invoice.amount_due),
                "currency": invoice.currency,
                "actor_label": actor_label,
                "simulated": True,
            },
        )
        self._session.commit()
        return ERPPostResponse(
            invoice_id=invoice.id,
            status=invoice.status,
            erp_posting_status="POSTED",
            erp_posting_idempotency_key=idem_key,
            erp_reference_id=erp_ref,
            erp_posted_at=posted_at,
            idempotent_replay=False,
            simulated=True,
            message=f"Invoice posted to simulated ERP (ref: {erp_ref}). No real payment initiated.",
        )
