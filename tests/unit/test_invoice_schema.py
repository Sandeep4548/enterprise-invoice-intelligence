"""Unit tests for canonical invoice schema and strict Decimal enforcement."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from invoice_intel.core.schemas import (
    CanonicalInvoice,
    EvidenceRef,
    ExtractionMethod,
    MonetaryTotals,
    PartyInfo,
    PaymentDetails,
)


def _minimal_totals(**overrides: object) -> MonetaryTotals:
    base: dict[str, object] = {
        "line_extension_total": Decimal("100.00"),
        "taxable_total": Decimal("100.00"),
        "tax_total": Decimal("18.00"),
        "grand_total": Decimal("118.00"),
        "amount_due": Decimal("118.00"),
    }
    base.update(overrides)
    return MonetaryTotals(**base)


def test_rejects_float_for_monetary_fields() -> None:
    with pytest.raises(ValidationError, match="Floating-point"):
        _minimal_totals(grand_total=118.0)


def test_rejects_bool_and_nan_for_monetary_fields() -> None:
    with pytest.raises(ValidationError):
        _minimal_totals(tax_total=True)
    with pytest.raises(ValidationError):
        _minimal_totals(tax_total=Decimal("NaN"))
    with pytest.raises(ValidationError):
        _minimal_totals(tax_total="Infinity")


def test_accepts_comma_formatted_decimal_string_and_int() -> None:
    totals = _minimal_totals(
        line_extension_total="500,000.00",
        taxable_total=500000,
        tax_total="90,000.00",
        grand_total="590,000.00",
        amount_due="590,000.00",
    )
    assert totals.grand_total == Decimal("590000.00")
    assert totals.taxable_total == Decimal("500000")


def test_normalize_invoice_number_and_evidence_coverage() -> None:
    invoice = CanonicalInvoice(
        organization_id="org-demo",
        document_id="doc-100",
        invoice_number=" inv / 2026-0042 ",
        invoice_date=date(2026, 12, 1),
        currency="inr",
        seller=PartyInfo(legal_name="Acme Systems Pvt Ltd", tax_id="27aabca1234f1z5"),
        buyer=PartyInfo(legal_name="Globex India Ltd", tax_id="27aaacg5678m1z2"),
        payment=PaymentDetails(
            bank_name="HDFC Bank",
            account_number_masked="XXXX-XXXX-4321",
            account_number_last4="4321",
            ifsc_or_bic="HDFC0001234",
        ),
        totals=_minimal_totals(),
        evidence={
            "invoice_number": [
                EvidenceRef(
                    document_id="doc-100",
                    page_number=1,
                    source_text="INV/2026-0042",
                    extraction_method=ExtractionMethod.EMBEDDED_TEXT,
                )
            ]
        },
    )
    assert invoice.currency == "INR"
    assert invoice.seller.tax_id == "27AABCA1234F1Z5"
    assert invoice.normalize_invoice_number() == "INV20260042"
    assert invoice.evidence_coverage(["invoice_number", "totals.grand_total"]) == Decimal("0.5")


def test_extra_fields_are_forbidden_on_canonical_contract() -> None:
    with pytest.raises(ValidationError):
        PartyInfo(legal_name="Acme", unexpected_field="nope")  # type: ignore[call-arg]
