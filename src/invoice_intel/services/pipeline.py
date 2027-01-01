"""DB-backed Financial Intelligence Pipeline (P0 fix connecting M1, M5, M6, and M8).

Reconstructs `CanonicalInvoice` from persisted extracted tables, compares it
against live PostgreSQL `suppliers`, `supplier_bank_accounts`, `purchase_orders`,
`goods_receipts`, and prior tenant `invoices`, then persists:
- `validation_results`
- `duplicate_candidates`
- `match_results`
- `review_cases` (with real risk_category, exception_codes, requires_dual_approval)
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from invoice_intel.core.config import AppSettings
from invoice_intel.core.schemas.intake import InvoiceStatus
from invoice_intel.core.schemas.invoice import (
    CanonicalInvoice,
    InvoiceLineItem,
    InvoiceType,
    MonetaryTotals,
    PartyInfo,
    PaymentDetails,
    TaxBreakdownItem,
    TaxType,
)
from invoice_intel.datasets.schemas import (
    GoodsReceiptLineRecord,
    GoodsReceiptRecord,
    PurchaseOrderLineRecord,
    PurchaseOrderRecord,
    VendorBankRecord,
    VendorRecord,
)
from invoice_intel.matching import (
    ExistingInvoiceFingerprint,
    MatchType,
    detect_duplicates,
    match_invoice_to_erp,
)
from invoice_intel.repositories.invoice_repo import InvoiceRepository
from invoice_intel.repositories.models import (
    DuplicateCandidateRow,
    GoodsReceipt,
    GoodsReceiptLine,
    Invoice,
    InvoicePage,
    MatchResultRow,
    PurchaseOrder,
    PurchaseOrderLine,
    ReviewCase,
    Supplier,
    SupplierBankAccount,
    ValidationResultRow,
)
from invoice_intel.risk import RecommendedAction, assess_invoice_risk, verify_vendor_and_bank
from invoice_intel.validation import validate_invoice


class FinancialIntelligencePipeline:
    """Runs and persists deterministic validation, dedup, ERP match, vendor/bank & risk."""

    def __init__(self, *, session: Session, settings: AppSettings) -> None:
        self._session = session
        self._repo = InvoiceRepository(session)
        self._settings = settings

    def _load_vendor_records(self, org_id: uuid.UUID) -> list[VendorRecord]:
        suppliers = list(
            self._session.scalars(
                select(Supplier).where(Supplier.organization_id == org_id)
            ).all()
        )
        banks = list(
            self._session.scalars(
                select(SupplierBankAccount).where(
                    SupplierBankAccount.organization_id == org_id,
                    SupplierBankAccount.status == "ACTIVE",
                )
            ).all()
        )
        bank_by_supplier = {b.supplier_id: b for b in banks}
        records: list[VendorRecord] = []
        for s in suppliers:
            b = bank_by_supplier.get(s.id)
            if b is None:
                continue
            last4 = b.account_number_masked[-4:] if len(b.account_number_masked) >= 4 else "0000"
            records.append(
                VendorRecord(
                    vendor_code=s.vendor_code,
                    legal_name=s.legal_name,
                    tax_id=s.tax_id or "",
                    state_code=s.state_code or (s.tax_id[:2] if s.tax_id else "27"),
                    city="India",
                    country_code=s.country_code,
                    is_verified=s.is_verified,
                    bank_account=VendorBankRecord(
                        bank_name=b.bank_name,
                        account_holder_name=b.account_holder_name,
                        ifsc_code=b.ifsc_or_bic,
                        account_number_masked=b.account_number_masked,
                        account_number_last4=last4,
                        account_fingerprint=b.account_number_hash,
                    ),
                )
            )
        return records

    def _load_po_and_grn_records(
        self, org_id: uuid.UUID
    ) -> tuple[list[PurchaseOrderRecord], list[GoodsReceiptRecord], dict[str, uuid.UUID]]:
        suppliers = {
            s.id: s.vendor_code
            for s in self._session.scalars(
                select(Supplier).where(Supplier.organization_id == org_id)
            ).all()
        }
        pos = list(
            self._session.scalars(
                select(PurchaseOrder).where(PurchaseOrder.organization_id == org_id)
            ).all()
        )
        po_lines = list(
            self._session.scalars(
                select(PurchaseOrderLine).where(PurchaseOrderLine.organization_id == org_id)
            ).all()
        )
        po_line_num_by_id = {pl.id: pl.line_number for pl in po_lines}
        lines_by_po: dict[uuid.UUID, list[PurchaseOrderLineRecord]] = {}
        for pl in po_lines:
            lines_by_po.setdefault(pl.purchase_order_id, []).append(
                PurchaseOrderLineRecord(
                    line_number=pl.line_number,
                    item_code=pl.item_code or f"LINE-{pl.line_number}",
                    description=pl.description,
                    hsn_sac_code=pl.hsn_sac_code or "",
                    ordered_qty=pl.ordered_qty,
                    unit_code=pl.unit_code or "NOS",
                    unit_price=pl.unit_price,
                    tax_rate_percent=pl.tax_rate or Decimal("0"),
                    line_total=pl.line_total,
                )
            )

        po_records: list[PurchaseOrderRecord] = []
        po_id_by_num: dict[str, uuid.UUID] = {}
        po_num_by_id: dict[uuid.UUID, str] = {}
        for po in pos:
            po_id_by_num[po.po_number.upper()] = po.id
            po_num_by_id[po.id] = po.po_number
            po_records.append(
                PurchaseOrderRecord(
                    po_number=po.po_number,
                    vendor_code=suppliers.get(po.supplier_id, "UNKNOWN"),
                    currency=po.currency,
                    issue_date=po.issue_date,
                    status=po.status,
                    lines=lines_by_po.get(po.id, []),
                    total_amount=po.total_amount,
                )
            )

        grns = list(
            self._session.scalars(
                select(GoodsReceipt).where(GoodsReceipt.organization_id == org_id)
            ).all()
        )
        grn_lines = list(
            self._session.scalars(
                select(GoodsReceiptLine).where(GoodsReceiptLine.organization_id == org_id)
            ).all()
        )
        gl_by_grn: dict[uuid.UUID, list[GoodsReceiptLineRecord]] = {}
        for gl in grn_lines:
            gl_by_grn.setdefault(gl.goods_receipt_id, []).append(
                GoodsReceiptLineRecord(
                    po_line_number=po_line_num_by_id.get(gl.po_line_id, 1),
                    received_qty=gl.received_qty,
                    accepted_qty=gl.accepted_qty,
                    rejected_qty=gl.rejected_qty,
                )
            )

        grn_records = [
            GoodsReceiptRecord(
                grn_number=g.grn_number,
                po_number=po_num_by_id.get(g.purchase_order_id, ""),
                received_date=g.received_date,
                warehouse_code=g.warehouse_code or "WH-DEFAULT",
                lines=gl_by_grn.get(g.id, []),
            )
            for g in grns
        ]
        return po_records, grn_records, po_id_by_num

    def _reconstruct_canonical_invoice(
        self, org_id: uuid.UUID, org_code: str, invoice: Invoice
    ) -> CanonicalInvoice:
        fields, line_rows, tax_rows = self._repo.get_extracted_artifacts(org_id, invoice.id)
        fmap = {f.field_path: f.normalized_value for f in fields if f.normalized_value is not None}

        seller_tax = fmap.get("seller.tax_id")
        buyer_tax = fmap.get("buyer.tax_id")
        ifsc = fmap.get("payment.ifsc_or_bic")
        masked = fmap.get("payment.account_number_masked")
        payment: PaymentDetails | None = None
        if ifsc or masked:
            digits = "".join(ch for ch in (masked or "") if ch.isdigit())
            payment = PaymentDetails(
                ifsc_or_bic=ifsc,
                account_number_masked=masked,
                account_number_last4=digits[-4:] if len(digits) >= 4 else None,
            )

        line_items = [
            InvoiceLineItem(
                line_number=ln.line_number,
                description=ln.description,
                item_code=ln.sku,
                hsn_sac_code=ln.hsn_sac_code,
                quantity=ln.quantity,
                unit_code=ln.unit_code,
                unit_price=ln.unit_price,
                discount_amount=ln.discount_amount,
                charge_amount=ln.charge_amount,
                taxable_amount=ln.taxable_amount,
                tax_rate_percent=ln.tax_rate,
                tax_amount=ln.tax_amount,
                line_total_amount=ln.line_total_amount,
                po_line_reference=ln.po_line_ref,
            )
            for ln in line_rows
        ]
        sum_lines = sum((ln.taxable_amount for ln in line_items), Decimal("0"))
        taxes = [
            TaxBreakdownItem(
                tax_type=TaxType(t.tax_type) if t.tax_type in TaxType.__members__ else TaxType.OTHER,
                tax_rate_percent=t.tax_rate,
                taxable_amount=t.taxable_amount,
                tax_amount=t.tax_amount,
                exemption_reason=t.exemption_reason,
            )
            for t in tax_rows
        ]

        po_refs: list[str] = []
        if fmap.get("po_references"):
            po_refs = [p.strip() for p in fmap["po_references"].split(",") if p.strip()]
        elif invoice.po_reference:
            po_refs = [invoice.po_reference]

        return CanonicalInvoice(
            organization_id=org_code,
            document_id=str(invoice.id),
            jurisdiction_profile=invoice.jurisdiction_profile,
            invoice_number=fmap.get("invoice_number") or invoice.invoice_number or "UNKNOWN",
            invoice_type=(
                InvoiceType(invoice.invoice_type)
                if invoice.invoice_type in InvoiceType.__members__
                else InvoiceType.TAX_INVOICE
            ),
            invoice_date=invoice.invoice_date or date.today(),
            due_date=invoice.due_date,
            currency=invoice.currency,
            seller=PartyInfo(
                legal_name=fmap.get("seller.legal_name") or "Unknown Seller",
                tax_id=seller_tax,
            ),
            buyer=PartyInfo(
                legal_name=fmap.get("buyer.legal_name") or "Unknown Buyer",
                tax_id=buyer_tax,
            ),
            place_of_supply=fmap.get("place_of_supply"),
            is_reverse_charge=invoice.is_reverse_charge,
            po_references=po_refs,
            payment=payment,
            line_items=line_items,
            tax_breakdown=taxes,
            totals=MonetaryTotals(
                line_extension_total=sum_lines if line_items else (invoice.subtotal_amount or Decimal("0")),
                allowance_total=invoice.discount_amount or Decimal("0"),
                charge_total=invoice.charge_amount or Decimal("0"),
                taxable_total=invoice.subtotal_amount or Decimal("0"),
                tax_total=invoice.tax_total_amount or Decimal("0"),
                rounding_amount=invoice.rounding_amount or Decimal("0"),
                grand_total=invoice.grand_total_amount or Decimal("0"),
                prepaid_amount=invoice.prepaid_amount or Decimal("0"),
                amount_due=invoice.amount_due or Decimal("0"),
            ),
        )

    def _load_history_fingerprints(
        self, org_id: uuid.UUID, exclude_invoice_id: uuid.UUID
    ) -> list[ExistingInvoiceFingerprint]:
        others = list(
            self._session.scalars(
                select(Invoice).where(
                    Invoice.organization_id == org_id,
                    Invoice.id != exclude_invoice_id,
                )
            ).all()
        )
        pages_by_inv: dict[uuid.UUID, list[str]] = {}
        for p in self._session.scalars(
            select(InvoicePage).where(
                InvoicePage.organization_id == org_id,
                InvoicePage.invoice_id != exclude_invoice_id,
            )
        ).all():
            if p.perceptual_hash:
                pages_by_inv.setdefault(p.invoice_id, []).append(p.perceptual_hash)

        fps: list[ExistingInvoiceFingerprint] = []
        for o in others:
            fps.append(
                ExistingInvoiceFingerprint(
                    invoice_id=str(o.id),
                    source_file_sha256=o.source_file_sha256,
                    normalized_invoice_number=o.normalized_invoice_number or "",
                    grand_total=o.grand_total_amount or Decimal("0"),
                    invoice_date=o.invoice_date or date.today(),
                    currency=o.currency,
                    page_dhashes=pages_by_inv.get(o.id, []),
                    payment_status=o.status,
                )
            )
        return fps

    def analyze_invoice(
        self,
        *,
        organization_code: str,
        invoice_id: uuid.UUID,
        match_type: MatchType = MatchType.THREE_WAY,
    ) -> dict[str, Any]:
        org = self._repo.get_or_create_organization(
            organization_code,
            default_currency=self._settings.default_currency,
            validation_profile=self._settings.default_jurisdiction_profile,
        )
        invoice = self._repo.get_invoice_by_id(org.id, invoice_id)
        canonical = self._reconstruct_canonical_invoice(org.id, org.code, invoice)

        # 1. Deterministic financial validation
        validation = validate_invoice(canonical)

        # 2. Duplicate detection vs prior DB invoices
        cur_dhashes = [
            p.perceptual_hash
            for p in self._repo.list_invoice_pages(org.id, invoice.id)
            if p.perceptual_hash
        ]
        cand = ExistingInvoiceFingerprint(
            invoice_id=str(invoice.id),
            source_file_sha256=invoice.source_file_sha256,
            vendor_tax_id=canonical.seller.tax_id,
            normalized_invoice_number=canonical.normalize_invoice_number(),
            grand_total=canonical.totals.grand_total,
            invoice_date=canonical.invoice_date,
            currency=canonical.currency,
            page_dhashes=cur_dhashes,
            payment_status=invoice.status,
        )
        history = self._load_history_fingerprints(org.id, invoice.id)
        duplicates = detect_duplicates(cand, history)

        # 3. Vendor & bank-account verification + 2W/3W ERP matching
        vendors = self._load_vendor_records(org.id)
        vendor_check = verify_vendor_and_bank(canonical, vendors)
        pos, grns, po_id_by_num = self._load_po_and_grn_records(org.id)
        erp_match = match_invoice_to_erp(
            canonical,
            pos,
            grns,
            vendors=vendors or None,
            match_type=match_type,
        )

        # 4. Transparent risk decision
        risk = assess_invoice_risk(
            validation=validation,
            duplicates=duplicates,
            erp_match=erp_match,
            vendor_check=vendor_check,
        )

        # Persist validation_results, duplicate_candidates, match_results atomically
        self._session.execute(
            delete(ValidationResultRow).where(
                ValidationResultRow.organization_id == org.id,
                ValidationResultRow.invoice_id == invoice.id,
            )
        )
        for issue in validation.issues:
            self._session.add(
                ValidationResultRow(
                    organization_id=org.id,
                    invoice_id=invoice.id,
                    profile_id=validation.profile_id,
                    rule_code=issue.rule_code,
                    severity=issue.severity.value,
                    passed=issue.passed,
                    expected_value=issue.expected_value,
                    actual_value=issue.actual_value,
                    difference_value=issue.difference_value,
                    message=issue.message,
                )
            )

        self._session.execute(
            delete(DuplicateCandidateRow).where(
                DuplicateCandidateRow.organization_id == org.id,
                DuplicateCandidateRow.invoice_id == invoice.id,
            )
        )
        for dc in duplicates.candidates:
            self._session.add(
                DuplicateCandidateRow(
                    organization_id=org.id,
                    invoice_id=invoice.id,
                    matched_invoice_id=uuid.UUID(dc.matched_invoice_id),
                    classification=dc.classification.value,
                    similarity_score=dc.similarity_score,
                    signals_json={"signals": dc.signals, "payment_status": dc.matched_payment_status},
                )
            )

        self._session.execute(
            delete(MatchResultRow).where(
                MatchResultRow.organization_id == org.id,
                MatchResultRow.invoice_id == invoice.id,
            )
        )
        po_uuid = po_id_by_num.get(erp_match.po_number.upper()) if erp_match.po_number else None
        self._session.add(
            MatchResultRow(
                organization_id=org.id,
                invoice_id=invoice.id,
                purchase_order_id=po_uuid,
                match_type=erp_match.match_type.value,
                overall_status=erp_match.overall_status.value,
                line_matches_json=[lm.model_dump(mode="json") for lm in erp_match.line_matches],
                exceptions_json=erp_match.exception_codes,
                tolerance_profile="default",
            )
        )

        # Update invoice risk_level and create/refresh review_case with REAL exceptions!
        invoice.risk_level = risk.risk_category.value
        existing_case = self._session.scalar(
            select(ReviewCase)
            .where(
                ReviewCase.organization_id == org.id,
                ReviewCase.invoice_id == invoice.id,
            )
            .order_by(ReviewCase.opened_at.desc())
            .limit(1)
        )
        if existing_case is None:
            self._session.add(
                ReviewCase(
                    organization_id=org.id,
                    invoice_id=invoice.id,
                    priority="HIGH" if risk.risk_category.value in {"HIGH", "CRITICAL"} else "NORMAL",
                    risk_category=risk.risk_category.value,
                    exception_codes_json=risk.exception_codes,
                    recommended_action=risk.recommended_action.value,
                    status="OPEN",
                    requires_dual_approval=risk.requires_dual_approval,
                )
            )
        elif existing_case.status not in {"APPROVED", "REJECTED"}:
            existing_case.priority = (
                "HIGH" if risk.risk_category.value in {"HIGH", "CRITICAL"} else "NORMAL"
            )
            existing_case.risk_category = risk.risk_category.value
            existing_case.exception_codes_json = risk.exception_codes
            existing_case.recommended_action = risk.recommended_action.value
            existing_case.requires_dual_approval = (
                existing_case.requires_dual_approval or risk.requires_dual_approval
            )

        # Advance lifecycle cleanly without touching already-approved/rejected/posted invoices
        if invoice.status == InvoiceStatus.VALIDATING.value:
            self._repo.transition_status(
                organization_id=org.id,
                invoice_id=invoice.id,
                target_status=InvoiceStatus.MATCHING,
                reason="Deterministic validation complete; matching ERP & duplicates.",
            )
            self._repo.transition_status(
                organization_id=org.id,
                invoice_id=invoice.id,
                target_status=InvoiceStatus.RISK_SCORING,
                reason="ERP & duplicate checks complete; scoring risk.",
            )
            target = (
                InvoiceStatus.READY_FOR_APPROVAL
                if risk.recommended_action == RecommendedAction.AUTO_ROUTE_APPROVAL
                else InvoiceStatus.IN_REVIEW
            )
            self._repo.transition_status(
                organization_id=org.id,
                invoice_id=invoice.id,
                target_status=target,
                reason=f"Risk={risk.risk_category.value}, action={risk.recommended_action.value}.",
            )

        self._repo.record_audit_event(
            organization_id=org.id,
            entity_type="INVOICE",
            entity_id=invoice.id,
            event_type="INTELLIGENCE_ANALYZED",
            actor_type="SYSTEM",
            payload_json={
                "validation_valid": validation.is_valid,
                "error_count": validation.error_count,
                "duplicate_classification": duplicates.classification.value,
                "erp_match_status": erp_match.overall_status.value,
                "bank_account_changed": vendor_check.bank_account_changed,
                "risk_category": risk.risk_category.value,
                "rule_points": risk.rule_points,
                "exception_codes": risk.exception_codes,
                "requires_dual_approval": risk.requires_dual_approval,
            },
        )
        self._session.commit()

        return {
            "validation": validation.model_dump(mode="json"),
            "duplicates": duplicates.model_dump(mode="json"),
            "vendor_check": vendor_check.model_dump(mode="json"),
            "erp_match": erp_match.model_dump(mode="json"),
            "risk": risk.model_dump(mode="json"),
        }
