"""Deterministic rule-based invoice extraction baseline with bbox-level evidence.

Operates strictly on M3 `DocumentProcessingResult` (`lines`, `tables`, `spans`)
and runs instantaneously on CPU with zero model downloads. Every extracted field
retains page number, bounding box, and source text snippet.
"""

from __future__ import annotations

import hashlib
import re
from datetime import date
from decimal import Decimal, InvalidOperation

from invoice_intel.core.schemas.evidence import EvidenceRef, ExtractionMethod, FieldEvidenceMap
from invoice_intel.core.schemas.invoice import (
    CanonicalInvoice,
    InvoiceLineItem,
    InvoiceType,
    MonetaryTotals,
    PartyAddress,
    PartyInfo,
    PaymentDetails,
    TaxBreakdownItem,
    TaxType,
)
from invoice_intel.document_processing.schemas import (
    DocumentProcessingResult,
    ExtractedTable,
    LayoutLine,
)
from invoice_intel.extraction.base import ExtractionOutput

_GSTIN_FIND_RE = re.compile(r"\b([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z])\b")
_ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_AMOUNT_RE = re.compile(r"([+-]?[0-9][0-9,]*(?:\.[0-9]+)?)")
_TAX_ROW_RE = re.compile(
    r"\b(CGST|SGST|IGST|UTGST|CESS|VAT)\s*\(([0-9]+(?:\.[0-9]+)?)%\)\s*:\s*(?:[A-Z]{3}\s*)?([+-]?[0-9][0-9,]*(?:\.[0-9]+)?)",
    re.IGNORECASE,
)
_INV_NUM_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?:Invoice\s*No|No)\s*:\s*([A-Za-z0-9/_-]+)", re.IGNORECASE),
    re.compile(r"(?:GST\s+INV|CR\s+NOTE)\s*\|\s*([A-Za-z0-9/_-]+)", re.IGNORECASE),
)
_DUE_DATE_RE = re.compile(r"DUE\s*:\s*(\d{4}-\d{2}-\d{2})", re.IGNORECASE)
_INV_DATE_RE = re.compile(r"(?:Invoice\s*Date|Date)\s*:\s*(\d{4}-\d{2}-\d{2})", re.IGNORECASE)
_PO_RE = re.compile(r"\bPO(?:\s+Ref)?\s*:\s*([A-Za-z0-9/_-]+)", re.IGNORECASE)
_POS_RE = re.compile(r"\bPOS\s*:\s*([0-9]{2})\b", re.IGNORECASE)
_RCM_RE = re.compile(r"\bRCM\s*:\s*(YES|NO)\b", re.IGNORECASE)
_BANK_RE = re.compile(
    r"Bank\s*:\s*([^|]+)\|\s*IFSC\s*:\s*([A-Z0-9]+)\s*\|\s*A/C\s*:\s*([X0-9-]+)",
    re.IGNORECASE,
)
_SELLER_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"Seller\s*:\s*(.+)$", re.IGNORECASE),
    re.compile(r"FROM\s*:\s*([^\[]+?)\s*\[", re.IGNORECASE),
    re.compile(r"(?:INVOICE|CREDIT\s+NOTE)\s*[•·-]\s*(.+)$", re.IGNORECASE),
)
_BUYER_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"Buyer\s*:\s*([^(]+?)\s*\(", re.IGNORECASE),
    re.compile(r"Bill\s+To\s*:\s*(.+)$", re.IGNORECASE),
    re.compile(r"TO\s*:\s*([^\[]+?)\s*\[", re.IGNORECASE),
)


def _to_decimal(text: str | None) -> Decimal | None:
    if text is None:
        return None
    cleaned = text.strip().replace(",", "")
    if not cleaned:
        return None
    try:
        val = Decimal(cleaned)
    except InvalidOperation:
        return None
    return val if val.is_finite() else None


def _line_ev(
    document_id: str,
    line: LayoutLine,
    model_version: str,
    method: ExtractionMethod = ExtractionMethod.RULE_BASED,
) -> EvidenceRef:
    return EvidenceRef(
        document_id=document_id,
        page_number=line.page_number,
        bbox=line.bbox,
        source_text=line.text,
        extraction_method=method,
        model_version=model_version,
    )


def _add_ev(evidence: FieldEvidenceMap, field_path: str, ref: EvidenceRef) -> None:
    evidence.setdefault(field_path, []).append(ref)


def _find_labeled_amount(
    lines: list[LayoutLine],
    label_pattern: re.Pattern[str],
    *,
    document_id: str,
    model_version: str,
    field_path: str,
    evidence: FieldEvidenceMap,
) -> Decimal | None:
    for line in lines:
        match = label_pattern.search(line.text)
        if not match:
            continue
        amt = _to_decimal(match.group(1))
        if amt is not None:
            _add_ev(evidence, field_path, _line_ev(document_id, line, model_version))
            return amt
    return None


def _extract_lines_from_tables(
    *,
    tables: list[ExtractedTable],
    document_id: str,
    model_version: str,
    evidence: FieldEvidenceMap,
    warnings: list[str],
) -> list[InvoiceLineItem]:
    items: list[InvoiceLineItem] = []
    line_no = 1
    for table in tables:
        for row in table.rows:
            if len(row) < 5:
                continue
            texts = [cell.text.strip() for cell in row]
            first_lower = texts[0].lower()
            if first_lower in {"description", "item", "particulars"}:
                continue

            # Expected flexible 6-col layout: Description | HSN | Qty | Rate | Tax% | Taxable
            if len(texts) >= 6:
                desc, hsn, qty_s, rate_s, tax_s, taxable_s = texts[:6]
            else:
                desc, hsn, qty_s, rate_s, taxable_s = texts[:5]
                tax_s = ""

            qty = _to_decimal(qty_s)
            price = _to_decimal(rate_s)
            taxable = _to_decimal(taxable_s)
            if qty is None or price is None or taxable is None:
                continue

            tax_rate = _to_decimal(tax_s) if tax_s and tax_s != "-" else None
            if tax_rate is not None and not (Decimal("0") <= tax_rate <= Decimal("100")):
                tax_rate = None
            tax_amt = (
                (taxable * tax_rate / Decimal("100")).quantize(Decimal("0.01"))
                if tax_rate is not None
                else Decimal("0.00")
            )

            idx = line_no - 1
            row_ev = EvidenceRef(
                document_id=document_id,
                page_number=table.page_number,
                bbox=row[0].bbox,
                source_text=" | ".join(texts),
                extraction_method=ExtractionMethod.LAYOUT_TABLE,
                model_version=model_version,
            )
            _add_ev(evidence, f"line_items[{idx}].description", row_ev)
            _add_ev(
                evidence,
                f"line_items[{idx}].taxable_amount",
                row[-1].to_evidence_ref(
                    document_id=document_id,
                    page_number=table.page_number,
                    model_version=model_version,
                ),
            )
            items.append(
                InvoiceLineItem(
                    line_number=line_no,
                    description=desc,
                    hsn_sac_code=None if hsn == "-" else hsn,
                    quantity=qty,
                    unit_code="NOS",
                    unit_price=price,
                    taxable_amount=taxable,
                    tax_rate_percent=tax_rate,
                    tax_amount=tax_amt,
                    line_total_amount=taxable + tax_amt,
                )
            )
            line_no += 1

    if not items:
        warnings.append("No structured line items were recovered by rule_baseline.")
    return items


class RuleBaselineExtractor:
    """Deterministic regex + table-geometry extraction baseline."""

    name: str = "rule_baseline"
    version: str = "1.0.0"
    provider: str = "local_rule_engine"

    def extract(
        self,
        document: DocumentProcessingResult,
        *,
        organization_id: str,
        jurisdiction_profile: str = "IN-GST-v1",
        default_currency: str = "INR",
    ) -> ExtractionOutput:
        model_version = f"{self.name}:{self.version}"
        warnings: list[str] = []
        evidence: FieldEvidenceMap = {}

        all_lines: list[LayoutLine] = []
        all_tables: list[ExtractedTable] = []
        for page in document.pages:
            all_lines.extend(page.lines)
            all_tables.extend(page.tables)

        full_text = document.full_text

        # Invoice type
        invoice_type = InvoiceType.TAX_INVOICE
        for line in all_lines[:6]:
            upper = line.text.upper()
            if "CREDIT NOTE" in upper or "CR NOTE" in upper:
                invoice_type = InvoiceType.CREDIT_NOTE
                _add_ev(evidence, "invoice_type", _line_ev(document.document_id, line, model_version))
                break
            if "TAX INVOICE" in upper or "GST INV" in upper or "INVOICE" in upper:
                _add_ev(evidence, "invoice_type", _line_ev(document.document_id, line, model_version))
                break

        # Invoice number
        invoice_number: str | None = None
        for line in all_lines[:15]:
            for pat in _INV_NUM_PATTERNS:
                m = pat.search(line.text)
                if m:
                    candidate = m.group(1).strip()
                    if candidate and candidate.upper() not in {"N/A", "NONE"}:
                        invoice_number = candidate
                        _add_ev(
                            evidence,
                            "invoice_number",
                            _line_ev(document.document_id, line, model_version),
                        )
                        break
            if invoice_number:
                break
        if not invoice_number:
            invoice_number = "UNKNOWN"
            warnings.append("Could not locate invoice_number.")

        # Dates
        invoice_date: date | None = None
        due_date: date | None = None
        for line in all_lines[:15]:
            if invoice_date is None:
                m = _INV_DATE_RE.search(line.text)
                if m:
                    invoice_date = date.fromisoformat(m.group(1))
                    _add_ev(
                        evidence,
                        "invoice_date",
                        _line_ev(document.document_id, line, model_version),
                    )
            if due_date is None:
                md = _DUE_DATE_RE.search(line.text)
                if md:
                    due_date = date.fromisoformat(md.group(1))
                    _add_ev(
                        evidence,
                        "due_date",
                        _line_ev(document.document_id, line, model_version),
                    )
        if invoice_date is None:
            m_any = _ISO_DATE_RE.search(full_text)
            if m_any:
                invoice_date = date.fromisoformat(m_any.group(1))
                warnings.append("Invoice date inferred from first ISO date in text.")
            else:
                invoice_date = date.today()
                warnings.append("Invoice date not found; defaulted to today.")

        # Seller & buyer names
        seller_name = "Unknown Seller"
        buyer_name = "Unknown Buyer"
        for line in all_lines[:12]:
            if seller_name == "Unknown Seller":
                for pat in _SELLER_PATTERNS:
                    ms = pat.search(line.text)
                    if ms:
                        seller_name = ms.group(1).strip()
                        _add_ev(
                            evidence,
                            "seller.legal_name",
                            _line_ev(document.document_id, line, model_version),
                        )
                        break
            if buyer_name == "Unknown Buyer":
                for pat in _BUYER_PATTERNS:
                    mb = pat.search(line.text)
                    if mb:
                        buyer_name = mb.group(1).strip()
                        _add_ev(
                            evidence,
                            "buyer.legal_name",
                            _line_ev(document.document_id, line, model_version),
                        )
                        break

        # GSTINs (first distinct = seller, second = buyer)
        gstin_hits: list[tuple[str, LayoutLine]] = []
        for line in all_lines[:15]:
            for m in _GSTIN_FIND_RE.finditer(line.text.upper()):
                gstin_hits.append((m.group(1), line))
        seller_gstin: str | None = None
        buyer_gstin: str | None = None
        if gstin_hits:
            seller_gstin, s_line = gstin_hits[0]
            _add_ev(evidence, "seller.tax_id", _line_ev(document.document_id, s_line, model_version))
            for code, b_line in gstin_hits[1:]:
                if code != seller_gstin:
                    buyer_gstin = code
                    _add_ev(
                        evidence, "buyer.tax_id", _line_ev(document.document_id, b_line, model_version)
                    )
                    break

        # PO reference, place of supply, reverse charge
        po_refs: list[str] = []
        place_of_supply: str | None = None
        is_reverse_charge = False
        for line in all_lines[:15]:
            if not po_refs:
                mp = _PO_RE.search(line.text)
                if mp:
                    val = mp.group(1).strip().upper()
                    if val not in {"N/A", "NONE", "NULL"}:
                        po_refs.append(val)
                        _add_ev(
                            evidence,
                            "po_references",
                            _line_ev(document.document_id, line, model_version),
                        )
            if place_of_supply is None:
                mpos = _POS_RE.search(line.text)
                if mpos:
                    place_of_supply = mpos.group(1)
                    _add_ev(
                        evidence,
                        "place_of_supply",
                        _line_ev(document.document_id, line, model_version),
                    )
            mrcm = _RCM_RE.search(line.text)
            if mrcm and mrcm.group(1).upper() == "YES":
                is_reverse_charge = True
                _add_ev(
                    evidence,
                    "is_reverse_charge",
                    _line_ev(document.document_id, line, model_version),
                )

        # Currency detection
        currency = default_currency
        if "EUR " in full_text and "INR " not in full_text:
            currency = "EUR"
        elif "USD " in full_text and "INR " not in full_text:
            currency = "USD"

        # Line items from recovered layout tables
        line_items = _extract_lines_from_tables(
            tables=all_tables,
            document_id=document.document_id,
            model_version=model_version,
            evidence=evidence,
            warnings=warnings,
        )

        # Tax breakdown rows
        tax_breakdown: list[TaxBreakdownItem] = []
        for line in all_lines:
            for mt in _TAX_ROW_RE.finditer(line.text):
                t_type = TaxType(mt.group(1).upper())
                rate = _to_decimal(mt.group(2)) or Decimal("0")
                amt = _to_decimal(mt.group(3)) or Decimal("0")
                t_idx = len(tax_breakdown)
                tax_breakdown.append(
                    TaxBreakdownItem(
                        tax_type=t_type,
                        tax_rate_percent=rate,
                        taxable_amount=Decimal("0"),
                        tax_amount=amt,
                    )
                )
                _add_ev(
                    evidence,
                    f"tax_breakdown[{t_idx}].tax_amount",
                    _line_ev(document.document_id, line, model_version),
                )

        # Totals (exact Decimal extraction)
        taxable_total = _find_labeled_amount(
            all_lines,
            re.compile(r"Taxable\s+Subtotal\s*:\s*(?:[A-Z]{3}\s*)?([+-]?[0-9][0-9,]*(?:\.[0-9]+)?)", re.IGNORECASE),
            document_id=document.document_id,
            model_version=model_version,
            field_path="totals.taxable_total",
            evidence=evidence,
        )
        allowance_total = _find_labeled_amount(
            all_lines,
            re.compile(r"Discount\s*:\s*-?\s*([0-9][0-9,]*(?:\.[0-9]+)?)", re.IGNORECASE),
            document_id=document.document_id,
            model_version=model_version,
            field_path="totals.allowance_total",
            evidence=evidence,
        ) or Decimal("0.00")
        charge_total = _find_labeled_amount(
            all_lines,
            re.compile(r"Freight/Charges\s*:\s*\+?\s*([0-9][0-9,]*(?:\.[0-9]+)?)", re.IGNORECASE),
            document_id=document.document_id,
            model_version=model_version,
            field_path="totals.charge_total",
            evidence=evidence,
        ) or Decimal("0.00")
        tax_total = _find_labeled_amount(
            all_lines,
            re.compile(r"Tax\s+Total\s*:\s*(?:[A-Z]{3}\s*)?([+-]?[0-9][0-9,]*(?:\.[0-9]+)?)", re.IGNORECASE),
            document_id=document.document_id,
            model_version=model_version,
            field_path="totals.tax_total",
            evidence=evidence,
        )
        rounding_amount = _find_labeled_amount(
            all_lines,
            re.compile(r"Rounding\s*:\s*([+-]?[0-9]+(?:\.[0-9]+)?)", re.IGNORECASE),
            document_id=document.document_id,
            model_version=model_version,
            field_path="totals.rounding_amount",
            evidence=evidence,
        ) or Decimal("0.00")
        grand_total = _find_labeled_amount(
            all_lines,
            re.compile(r"Grand\s+Total\s*:\s*(?:[A-Z]{3}\s*)?([+-]?[0-9][0-9,]*(?:\.[0-9]+)?)", re.IGNORECASE),
            document_id=document.document_id,
            model_version=model_version,
            field_path="totals.grand_total",
            evidence=evidence,
        )
        prepaid_amount = _find_labeled_amount(
            all_lines,
            re.compile(r"Prepaid\s*:\s*-?\s*([0-9][0-9,]*(?:\.[0-9]+)?)", re.IGNORECASE),
            document_id=document.document_id,
            model_version=model_version,
            field_path="totals.prepaid_amount",
            evidence=evidence,
        ) or Decimal("0.00")
        amount_due = _find_labeled_amount(
            all_lines,
            re.compile(r"Amount\s+Due\s*:\s*(?:[A-Z]{3}\s*)?([+-]?[0-9][0-9,]*(?:\.[0-9]+)?)", re.IGNORECASE),
            document_id=document.document_id,
            model_version=model_version,
            field_path="totals.amount_due",
            evidence=evidence,
        )

        # Derive missing summary components conservatively from extracted lines/taxes
        sum_lines = sum((item.taxable_amount for item in line_items), Decimal("0.00"))
        if taxable_total is None:
            taxable_total = sum_lines
            warnings.append("taxable_total derived from sum of extracted line items.")
        if tax_total is None:
            tax_total = sum((t.tax_amount for t in tax_breakdown), Decimal("0.00"))
            warnings.append("tax_total derived from sum of extracted tax breakdown rows.")
        if grand_total is None:
            grand_total = taxable_total + tax_total + rounding_amount
            warnings.append("grand_total missing in text; derived deterministically.")
        if amount_due is None:
            amount_due = grand_total - prepaid_amount

        # Bank / payment footer (masked only!)
        payment: PaymentDetails | None = None
        for line in reversed(all_lines[-10:]):
            mb = _BANK_RE.search(line.text)
            if mb:
                bank_name = mb.group(1).strip()
                ifsc = mb.group(2).strip().upper()
                masked = mb.group(3).strip().upper()
                last4 = re.sub(r"[^0-9]", "", masked)[-4:] or None
                fp = hashlib.sha256(f"{ifsc}:{masked}".encode()).hexdigest()[:24]
                payment = PaymentDetails(
                    bank_name=bank_name,
                    ifsc_or_bic=ifsc,
                    account_number_masked=masked,
                    account_number_last4=last4 if (last4 and len(last4) == 4) else None,
                    account_number_fingerprint=fp,
                )
                _add_ev(evidence, "payment.ifsc_or_bic", _line_ev(document.document_id, line, model_version))
                _add_ev(
                    evidence,
                    "payment.account_number_masked",
                    _line_ev(document.document_id, line, model_version),
                )
                break

        # Assign seller state code from GSTIN when available
        seller_state = seller_gstin[:2] if seller_gstin else None

        invoice = CanonicalInvoice(
            organization_id=organization_id,
            document_id=document.document_id,
            jurisdiction_profile=jurisdiction_profile,
            invoice_number=invoice_number,
            invoice_type=invoice_type,
            invoice_date=invoice_date,
            due_date=due_date,
            currency=currency,
            seller=PartyInfo(
                legal_name=seller_name,
                tax_id=seller_gstin,
                address=PartyAddress(state_code=seller_state, country_code="IN") if seller_state else None,
            ),
            buyer=PartyInfo(legal_name=buyer_name, tax_id=buyer_gstin),
            place_of_supply=place_of_supply,
            is_reverse_charge=is_reverse_charge,
            po_references=po_refs,
            payment=payment,
            line_items=line_items,
            tax_breakdown=tax_breakdown,
            totals=MonetaryTotals(
                line_extension_total=sum_lines if line_items else taxable_total,
                allowance_total=allowance_total,
                charge_total=charge_total,
                taxable_total=taxable_total,
                tax_total=tax_total,
                rounding_amount=rounding_amount,
                grand_total=grand_total,
                prepaid_amount=prepaid_amount,
                amount_due=amount_due,
            ),
            evidence=evidence,
        )
        return ExtractionOutput(
            invoice=invoice,
            adapter_name=self.name,
            adapter_version=self.version,
            provider=self.provider,
            warnings=warnings,
            metadata={"line_count": len(line_items), "table_count": len(all_tables)},
        )
