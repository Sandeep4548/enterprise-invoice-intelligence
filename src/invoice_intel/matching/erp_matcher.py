"""Explainable 2-way (PO) and 3-way (PO + GRN) ERP reconciliation engine.

Uses exact `Decimal` arithmetic with explicit tolerances and supports partial /
multiple deliveries (cumulative GRN aggregation), supplier & currency checks,
missing PO/GRN detection, and line-level variance explanations.
"""

from __future__ import annotations

from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from invoice_intel.core.schemas.invoice import CanonicalInvoice, InvoiceLineItem, InvoiceType
from invoice_intel.datasets.schemas import (
    GoodsReceiptRecord,
    PurchaseOrderLineRecord,
    PurchaseOrderRecord,
    VendorRecord,
)

_ZERO = Decimal("0")
_HUNDRED = Decimal("100")


class MatchType(StrEnum):
    TWO_WAY = "TWO_WAY"
    THREE_WAY = "THREE_WAY"


class MatchStatus(StrEnum):
    MATCHED = "MATCHED"
    MATCHED_WITH_TOLERANCE = "MATCHED_WITH_TOLERANCE"
    EXCEPTION = "EXCEPTION"
    MISSING_PO = "MISSING_PO"
    MISSING_GRN = "MISSING_GRN"


class MatchingTolerances(BaseModel):
    """Configurable variance tolerances for 2-way / 3-way reconciliation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    price_tolerance_percent: Decimal = Decimal("0.5")
    price_tolerance_abs: Decimal = Decimal("10.00")
    qty_tolerance_percent: Decimal = Decimal("0.0")
    qty_tolerance_abs: Decimal = Decimal("0.0")


class LineMatchOutcome(BaseModel):
    """Explainable matching result for one invoice line item."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    invoice_line_number: int
    po_line_number: int | None = None
    status: str
    exception_codes: list[str] = Field(default_factory=list)
    invoice_qty: Decimal
    po_qty: Decimal | None = None
    accepted_grn_qty: Decimal | None = None
    invoice_unit_price: Decimal
    po_unit_price: Decimal | None = None
    price_variance: Decimal | None = None
    qty_variance: Decimal | None = None
    explanation: str


class ERPMatchResult(BaseModel):
    """Complete explainable PO/GRN match outcome."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    match_type: MatchType
    overall_status: MatchStatus
    po_number: str | None = None
    grn_numbers: list[str] = Field(default_factory=list)
    exception_codes: list[str] = Field(default_factory=list)
    line_matches: list[LineMatchOutcome] = Field(default_factory=list)
    summary: str


def _within_tolerance(
    diff: Decimal,
    baseline: Decimal,
    abs_tol: Decimal,
    pct_tol: Decimal,
) -> bool:
    abs_diff = abs(diff)
    if abs_diff <= abs_tol:
        return True
    if baseline == _ZERO:
        return False
    pct_diff = (abs_diff / abs(baseline)) * _HUNDRED
    return pct_diff <= pct_tol


def _find_po_line(
    inv_line: InvoiceLineItem,
    po_lines: list[PurchaseOrderLineRecord],
    used_po_lines: set[int],
) -> PurchaseOrderLineRecord | None:
    if inv_line.po_line_reference and inv_line.po_line_reference.isdigit():
        target = int(inv_line.po_line_reference)
        for pl in po_lines:
            if pl.line_number == target and pl.line_number not in used_po_lines:
                return pl
    if inv_line.item_code:
        for pl in po_lines:
            if pl.item_code == inv_line.item_code and pl.line_number not in used_po_lines:
                return pl
    if inv_line.hsn_sac_code:
        for pl in po_lines:
            if (
                pl.hsn_sac_code == inv_line.hsn_sac_code
                and pl.description.strip().lower() == inv_line.description.strip().lower()
                and pl.line_number not in used_po_lines
            ):
                return pl
    for pl in po_lines:
        if (
            pl.description.strip().lower() == inv_line.description.strip().lower()
            and pl.line_number not in used_po_lines
        ):
            return pl
    return None


def match_invoice_to_erp(
    invoice: CanonicalInvoice,
    purchase_orders: list[PurchaseOrderRecord],
    goods_receipts: list[GoodsReceiptRecord],
    *,
    vendors: list[VendorRecord] | None = None,
    match_type: MatchType = MatchType.THREE_WAY,
    tolerances: MatchingTolerances | None = None,
) -> ERPMatchResult:
    """Reconcile an invoice against POs and cumulative GRNs deterministically."""
    tol = tolerances or MatchingTolerances()
    exceptions: list[str] = []

    if invoice.invoice_type == InvoiceType.CREDIT_NOTE:
        return ERPMatchResult(
            match_type=match_type,
            overall_status=MatchStatus.MATCHED,
            po_number=invoice.po_references[0] if invoice.po_references else None,
            summary="Credit note bypasses PO/GRN overbilling checks; verify original invoice reference.",
        )

    if not invoice.po_references:
        return ERPMatchResult(
            match_type=match_type,
            overall_status=MatchStatus.MISSING_PO,
            exception_codes=["MISSING_PO"],
            summary="Invoice does not contain a Purchase Order reference.",
        )

    po_lookup = {po.po_number.upper(): po for po in purchase_orders}
    po_number = invoice.po_references[0].strip().upper()
    po = po_lookup.get(po_number)
    if po is None:
        return ERPMatchResult(
            match_type=match_type,
            overall_status=MatchStatus.MISSING_PO,
            po_number=po_number,
            exception_codes=["MISSING_PO"],
            summary=f"Purchase Order {po_number} was not found in mock ERP records.",
        )

    # Header-level supplier mismatch check
    if invoice.seller.vendor_code and invoice.seller.vendor_code.upper() != po.vendor_code.upper():
        exceptions.append("SUPPLIER_MISMATCH")
    elif vendors is not None and invoice.seller.tax_id:
        vendor_map = {v.vendor_code.upper(): v for v in vendors}
        po_vendor = vendor_map.get(po.vendor_code.upper())
        if po_vendor and po_vendor.tax_id.upper() != invoice.seller.tax_id.upper():
            exceptions.append("SUPPLIER_MISMATCH")

    # Header-level currency check
    if invoice.currency.upper() != po.currency.upper():
        exceptions.append("CURRENCY_MISMATCH")

    # Cumulative GRN aggregation per PO line number (supports partial/multiple deliveries)
    matching_grns = [g for g in goods_receipts if g.po_number.upper() == po.po_number.upper()]
    grn_numbers = [g.grn_number for g in matching_grns]
    cumulative_accepted: dict[int, Decimal] = {}
    for grn in matching_grns:
        for gl in grn.lines:
            cumulative_accepted[gl.po_line_number] = (
                cumulative_accepted.get(gl.po_line_number, _ZERO) + gl.accepted_qty
            )

    if match_type == MatchType.THREE_WAY and not matching_grns:
        exceptions.append("MISSING_GRN")
        return ERPMatchResult(
            match_type=match_type,
            overall_status=MatchStatus.MISSING_GRN,
            po_number=po.po_number,
            grn_numbers=[],
            exception_codes=exceptions,
            summary=f"PO {po.po_number} found, but no Goods Receipt Note (GRN) exists for 3-way matching.",
        )

    used_po_lines: set[int] = set()
    line_outcomes: list[LineMatchOutcome] = []
    any_tolerance_used = False

    for inv_line in invoice.line_items:
        pl = _find_po_line(inv_line, po.lines, used_po_lines)
        if pl is None:
            exceptions.append("UNMATCHED_INVOICE_LINE")
            line_outcomes.append(
                LineMatchOutcome(
                    invoice_line_number=inv_line.line_number,
                    status="EXCEPTION",
                    exception_codes=["UNMATCHED_INVOICE_LINE"],
                    invoice_qty=inv_line.quantity,
                    invoice_unit_price=inv_line.unit_price,
                    explanation=f"Line {inv_line.line_number} ({inv_line.description}) has no matching PO line.",
                )
            )
            continue

        used_po_lines.add(pl.line_number)
        line_exc: list[str] = []
        notes: list[str] = []

        price_var = inv_line.unit_price - pl.unit_price
        if price_var != _ZERO:
            if _within_tolerance(
                price_var, pl.unit_price, tol.price_tolerance_abs, tol.price_tolerance_percent
            ):
                any_tolerance_used = True
                notes.append(f"price within tolerance (diff={price_var})")
            else:
                line_exc.append("PO_PRICE_VARIANCE")
                notes.append(
                    f"price variance: invoiced {inv_line.unit_price} vs PO {pl.unit_price} (diff={price_var})"
                )

        accepted_qty: Decimal | None = None
        qty_var: Decimal | None = None
        if match_type == MatchType.THREE_WAY:
            accepted_qty = cumulative_accepted.get(pl.line_number, _ZERO)
            qty_var = inv_line.quantity - accepted_qty
            if qty_var > _ZERO and not _within_tolerance(
                qty_var, accepted_qty, tol.qty_tolerance_abs, tol.qty_tolerance_percent
            ):
                line_exc.append("GRN_QTY_SHORTAGE")
                notes.append(
                    f"billed qty {inv_line.quantity} exceeds cumulative accepted GRN qty {accepted_qty}"
                )
        else:
            qty_var = inv_line.quantity - pl.ordered_qty
            if qty_var > _ZERO and not _within_tolerance(
                qty_var, pl.ordered_qty, tol.qty_tolerance_abs, tol.qty_tolerance_percent
            ):
                line_exc.append("PO_QTY_VARIANCE")
                notes.append(f"billed qty {inv_line.quantity} exceeds PO qty {pl.ordered_qty}")

        exceptions.extend(line_exc)
        status_label = "EXCEPTION" if line_exc else ("MATCHED_WITH_TOLERANCE" if notes else "MATCHED")
        line_outcomes.append(
            LineMatchOutcome(
                invoice_line_number=inv_line.line_number,
                po_line_number=pl.line_number,
                status=status_label,
                exception_codes=line_exc,
                invoice_qty=inv_line.quantity,
                po_qty=pl.ordered_qty,
                accepted_grn_qty=accepted_qty,
                invoice_unit_price=inv_line.unit_price,
                po_unit_price=pl.unit_price,
                price_variance=price_var,
                qty_variance=qty_var,
                explanation="; ".join(notes) if notes else "Exact quantity and price match.",
            )
        )

    dedup_exc = list(dict.fromkeys(exceptions))
    if dedup_exc:
        overall = MatchStatus.EXCEPTION
        summary = f"Matched against {po.po_number} with exceptions: {', '.join(dedup_exc)}."
    elif any_tolerance_used:
        overall = MatchStatus.MATCHED_WITH_TOLERANCE
        summary = f"Matched against {po.po_number} within configured tolerances."
    else:
        overall = MatchStatus.MATCHED
        summary = (
            f"Exact {match_type.value} match against {po.po_number}"
            + (f" and GRN(s) {', '.join(grn_numbers)}." if grn_numbers else ".")
        )

    return ERPMatchResult(
        match_type=match_type,
        overall_status=overall,
        po_number=po.po_number,
        grn_numbers=grn_numbers,
        exception_codes=dedup_exc,
        line_matches=line_outcomes,
        summary=summary,
    )
