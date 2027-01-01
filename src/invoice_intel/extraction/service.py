"""Extraction orchestration service bridging M3 artifacts to M5 DB persistence."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from invoice_intel.core.config import AppSettings
from invoice_intel.core.exceptions import DocumentProcessingError
from invoice_intel.core.schemas.intake import InvoiceStatus
from invoice_intel.document_processing.schemas import DocumentProcessingResult
from invoice_intel.extraction.base import ExtractionAdapter, ExtractionOutput
from invoice_intel.extraction.evaluator import REQUIRED_EVIDENCE_FIELDS
from invoice_intel.extraction.factory import build_extraction_adapter
from invoice_intel.repositories.invoice_repo import InvoiceRepository
from invoice_intel.repositories.models import (
    Invoice,
    InvoiceField,
    InvoiceLineItemRow,
    InvoiceTaxRow,
)
from invoice_intel.services.storage import DocumentStorage


class ExtractionService:
    """Runs structured extraction from persisted M3 JSON checkpoints with full evidence."""

    def __init__(
        self,
        *,
        session: Session,
        storage: DocumentStorage,
        settings: AppSettings,
        adapter: ExtractionAdapter | None = None,
    ) -> None:
        self._session = session
        self._repo = InvoiceRepository(session)
        self._storage = storage
        self._settings = settings
        self._adapter = adapter or build_extraction_adapter(settings.extraction_provider)

    def extract_invoice(
        self,
        *,
        organization_code: str,
        invoice_id: uuid.UUID,
    ) -> tuple[Invoice, ExtractionOutput, Decimal]:
        org = self._repo.get_or_create_organization(
            organization_code,
            default_currency=self._settings.default_currency,
            validation_profile=self._settings.default_jurisdiction_profile,
        )
        invoice = self._repo.get_invoice_by_id(org.id, invoice_id)
        pages = self._repo.list_invoice_pages(org.id, invoice.id)
        if not pages or not pages[0].extracted_text_key:
            raise DocumentProcessingError(
                "Invoice has not been processed yet; call POST /process before /extract."
            )

        doc_json = self._storage.read(pages[0].extracted_text_key).decode("utf-8")
        doc_result = DocumentProcessingResult.model_validate_json(doc_json)

        output = self._adapter.extract(
            doc_result,
            organization_id=org.code,
            jurisdiction_profile=org.validation_profile,
            default_currency=org.default_currency,
        )
        inv = output.invoice
        ev_coverage = inv.evidence_coverage(list(REQUIRED_EVIDENCE_FIELDS))

        mv = self._repo.upsert_model_version(
            name=output.adapter_name,
            version=output.adapter_version,
            provider=output.provider,
            task_type="EXTRACTION",
            license_name="internal-deterministic" if output.provider == "local_rule_engine" else None,
        )

        # Persist header values onto invoices row
        invoice.invoice_number = inv.invoice_number
        invoice.normalized_invoice_number = inv.normalize_invoice_number()
        invoice.invoice_type = inv.invoice_type.value
        invoice.invoice_date = inv.invoice_date
        invoice.due_date = inv.due_date
        invoice.currency = inv.currency
        invoice.subtotal_amount = inv.totals.taxable_total
        invoice.discount_amount = inv.totals.allowance_total
        invoice.charge_amount = inv.totals.charge_total
        invoice.tax_total_amount = inv.totals.tax_total
        invoice.rounding_amount = inv.totals.rounding_amount
        invoice.grand_total_amount = inv.totals.grand_total
        invoice.prepaid_amount = inv.totals.prepaid_amount
        invoice.amount_due = inv.totals.amount_due
        invoice.po_reference = inv.po_references[0] if inv.po_references else None
        invoice.is_reverse_charge = inv.is_reverse_charge

        scalar_values: dict[str, str | None] = {
            "invoice_type": inv.invoice_type.value,
            "invoice_number": inv.invoice_number,
            "invoice_date": inv.invoice_date.isoformat(),
            "due_date": inv.due_date.isoformat() if inv.due_date else None,
            "seller.legal_name": inv.seller.legal_name,
            "seller.tax_id": inv.seller.tax_id,
            "buyer.legal_name": inv.buyer.legal_name,
            "buyer.tax_id": inv.buyer.tax_id,
            "place_of_supply": inv.place_of_supply,
            "po_references": ",".join(inv.po_references) if inv.po_references else None,
            "totals.taxable_total": str(inv.totals.taxable_total),
            "totals.allowance_total": str(inv.totals.allowance_total),
            "totals.charge_total": str(inv.totals.charge_total),
            "totals.tax_total": str(inv.totals.tax_total),
            "totals.rounding_amount": str(inv.totals.rounding_amount),
            "totals.grand_total": str(inv.totals.grand_total),
            "totals.prepaid_amount": str(inv.totals.prepaid_amount),
            "totals.amount_due": str(inv.totals.amount_due),
            "payment.ifsc_or_bic": inv.payment.ifsc_or_bic if inv.payment else None,
            "payment.account_number_masked": (
                inv.payment.account_number_masked if inv.payment else None
            ),
        }

        field_rows: list[InvoiceField] = []
        for path, val in scalar_values.items():
            if val is None:
                continue
            ev_list = inv.evidence.get(path, [])
            ev = ev_list[0] if ev_list else None
            field_rows.append(
                InvoiceField(
                    organization_id=org.id,
                    invoice_id=invoice.id,
                    field_path=path,
                    raw_value=ev.source_text if ev else val,
                    normalized_value=val,
                    page_number=ev.page_number if ev else None,
                    bbox_json=ev.bbox.model_dump() if (ev and ev.bbox) else None,
                    source_text=ev.source_text if ev else None,
                    extraction_method=(
                        ev.extraction_method.value if ev else "DERIVED"
                    ),
                    confidence=(
                        Decimal(str(ev.confidence)) if (ev and ev.confidence is not None) else None
                    ),
                    xml_element_path=ev.xml_element_path if ev else None,
                )
            )

        line_rows: list[InvoiceLineItemRow] = []
        for idx, item in enumerate(inv.line_items):
            ev_list = inv.evidence.get(f"line_items[{idx}].description", [])
            ev_payload: dict[str, Any] | None = (
                ev_list[0].model_dump(mode="json") if ev_list else None
            )
            line_rows.append(
                InvoiceLineItemRow(
                    organization_id=org.id,
                    invoice_id=invoice.id,
                    line_number=item.line_number,
                    description=item.description,
                    hsn_sac_code=item.hsn_sac_code,
                    sku=item.item_code,
                    quantity=item.quantity,
                    unit_code=item.unit_code,
                    unit_price=item.unit_price,
                    discount_amount=item.discount_amount,
                    charge_amount=item.charge_amount,
                    taxable_amount=item.taxable_amount,
                    tax_rate=item.tax_rate_percent,
                    tax_amount=item.tax_amount,
                    line_total_amount=item.line_total_amount,
                    po_line_ref=item.po_line_reference,
                    evidence_json=ev_payload,
                )
            )

        tax_rows: list[InvoiceTaxRow] = []
        for idx, tax in enumerate(inv.tax_breakdown):
            ev_list = inv.evidence.get(f"tax_breakdown[{idx}].tax_amount", [])
            ev_payload = ev_list[0].model_dump(mode="json") if ev_list else None
            tax_rows.append(
                InvoiceTaxRow(
                    organization_id=org.id,
                    invoice_id=invoice.id,
                    tax_type=tax.tax_type.value,
                    tax_rate=tax.tax_rate_percent,
                    taxable_amount=tax.taxable_amount,
                    tax_amount=tax.tax_amount,
                    exemption_reason=tax.exemption_reason,
                    evidence_json=ev_payload,
                )
            )

        self._repo.replace_extracted_artifacts(
            organization_id=org.id,
            invoice_id=invoice.id,
            model_version_id=mv.id,
            fields=field_rows,
            line_items=line_rows,
            taxes=tax_rows,
        )
        self._repo.transition_status(
            organization_id=org.id,
            invoice_id=invoice.id,
            target_status=InvoiceStatus.VALIDATING,
            reason=f"Extracted via {output.adapter_name}:{output.adapter_version}",
        )
        self._repo.record_audit_event(
            organization_id=org.id,
            entity_type="INVOICE",
            entity_id=invoice.id,
            event_type="INVOICE_EXTRACTED",
            actor_type="SYSTEM",
            payload_json={
                "adapter": f"{output.adapter_name}:{output.adapter_version}",
                "field_count": len(field_rows),
                "line_count": len(line_rows),
                "tax_count": len(tax_rows),
                "evidence_coverage": str(round(ev_coverage, 4)),
                "warning_count": len(output.warnings),
            },
        )
        self._session.commit()
        self._session.refresh(invoice)
        return invoice, output, ev_coverage

    def get_extracted_artifacts(
        self, *, organization_code: str, invoice_id: uuid.UUID
    ) -> tuple[Invoice, list[InvoiceField], list[InvoiceLineItemRow], list[InvoiceTaxRow]]:
        org = self._repo.get_or_create_organization(
            organization_code,
            default_currency=self._settings.default_currency,
            validation_profile=self._settings.default_jurisdiction_profile,
        )
        invoice = self._repo.get_invoice_by_id(org.id, invoice_id)
        fields, lines, taxes = self._repo.get_extracted_artifacts(org.id, invoice.id)
        return invoice, fields, lines, taxes
