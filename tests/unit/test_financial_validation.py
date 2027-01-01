"""Unit tests for deterministic financial validation profiles and engine."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from invoice_intel.core.exceptions import UnknownValidationProfileError
from invoice_intel.core.schemas import (
    AllowanceOrCharge,
    CanonicalInvoice,
    CreditNoteReference,
    InvoiceLineItem,
    InvoiceType,
    MonetaryTotals,
    PartyAddress,
    PartyInfo,
    PrepaymentInfo,
    TaxBreakdownItem,
    TaxType,
)
from invoice_intel.validation import (
    INTL_BASE_V1,
    get_validation_profile,
    validate_invoice,
)

REF_DATE = date(2027, 1, 1)
SELLER_MH = PartyInfo(
    legal_name="Vertex Industrial Supplies Pvt Ltd",
    tax_id="27AABCV1234F1Z5",
    address=PartyAddress(state_code="27", country_code="IN"),
)
BUYER_MH = PartyInfo(
    legal_name="Horizon Manufacturing India Ltd",
    tax_id="27AAACH5678M1Z2",
    address=PartyAddress(state_code="27", country_code="IN"),
)
BUYER_KA = PartyInfo(
    legal_name="Horizon Tech Bengaluru Pvt Ltd",
    tax_id="29AAACH5678M1Z9",
    address=PartyAddress(state_code="29", country_code="IN"),
)


def _valid_intra_state_invoice(**overrides: object) -> CanonicalInvoice:
    data: dict[str, object] = {
        "organization_id": "org-demo-in",
        "document_id": "doc-valid-01",
        "jurisdiction_profile": "IN-GST-v1",
        "invoice_number": "VIS/2026-27/001",
        "invoice_date": date(2026, 12, 15),
        "due_date": date(2027, 1, 14),
        "currency": "INR",
        "seller": SELLER_MH,
        "buyer": BUYER_MH,
        "place_of_supply": "27",
        "line_items": [
            InvoiceLineItem(
                line_number=1,
                description="Industrial Valve Assembly",
                hsn_sac_code="8481",
                quantity=Decimal("10"),
                unit_code="NOS",
                unit_price=Decimal("50000.00"),
                taxable_amount=Decimal("500000.00"),
                tax_rate_percent=Decimal("18"),
                tax_amount=Decimal("90000.00"),
                line_total_amount=Decimal("590000.00"),
            )
        ],
        "tax_breakdown": [
            TaxBreakdownItem(
                tax_type=TaxType.CGST,
                tax_rate_percent=Decimal("9"),
                taxable_amount=Decimal("500000.00"),
                tax_amount=Decimal("45000.00"),
            ),
            TaxBreakdownItem(
                tax_type=TaxType.SGST,
                tax_rate_percent=Decimal("9"),
                taxable_amount=Decimal("500000.00"),
                tax_amount=Decimal("45000.00"),
            ),
        ],
        "totals": MonetaryTotals(
            line_extension_total=Decimal("500000.00"),
            taxable_total=Decimal("500000.00"),
            tax_total=Decimal("90000.00"),
            grand_total=Decimal("590000.00"),
            amount_due=Decimal("590000.00"),
        ),
    }
    data.update(overrides)
    return CanonicalInvoice(**data)


def test_valid_intra_state_india_gst_invoice_passes() -> None:
    report = validate_invoice(_valid_intra_state_invoice(), reference_date=REF_DATE)
    assert report.is_valid is True
    assert report.error_count == 0
    assert report.warning_count == 0


def test_problem_b_inflated_grand_total_is_caught() -> None:
    inv = _valid_intra_state_invoice(
        totals=MonetaryTotals(
            line_extension_total=Decimal("500000.00"),
            taxable_total=Decimal("500000.00"),
            tax_total=Decimal("90000.00"),
            grand_total=Decimal("650000.00"),  # Claimed total off by +60,000
            amount_due=Decimal("650000.00"),
        )
    )
    report = validate_invoice(inv, reference_date=REF_DATE)
    assert report.is_valid is False
    failed_codes = {i.rule_code: i for i in report.failed_issues}
    assert "HDR_004" in failed_codes
    assert failed_codes["HDR_004"].expected_value == "590000"
    assert failed_codes["HDR_004"].actual_value == "650000"
    assert failed_codes["HDR_004"].difference_value == "60000"


def test_discounts_freight_rounding_and_prepayments_pass() -> None:
    inv = _valid_intra_state_invoice(
        allowances_and_charges=[
            AllowanceOrCharge(is_charge=False, reason="Volume discount", amount=Decimal("10000.00")),
            AllowanceOrCharge(is_charge=True, reason="Freight", amount=Decimal("2500.00")),
        ],
        tax_breakdown=[
            TaxBreakdownItem(
                tax_type=TaxType.CGST,
                tax_rate_percent=Decimal("9"),
                taxable_amount=Decimal("492500.00"),
                tax_amount=Decimal("44325.00"),
            ),
            TaxBreakdownItem(
                tax_type=TaxType.SGST,
                tax_rate_percent=Decimal("9"),
                taxable_amount=Decimal("492500.00"),
                tax_amount=Decimal("44325.00"),
            ),
        ],
        prepayments=[PrepaymentInfo(reference="ADV-001", amount=Decimal("100000.00"))],
        totals=MonetaryTotals(
            line_extension_total=Decimal("500000.00"),
            allowance_total=Decimal("10000.00"),
            charge_total=Decimal("2500.00"),
            taxable_total=Decimal("492500.00"),
            tax_total=Decimal("88650.00"),
            rounding_amount=Decimal("0.40"),
            grand_total=Decimal("581150.40"),
            prepaid_amount=Decimal("100000.00"),
            amount_due=Decimal("481150.40"),
        ),
    )
    report = validate_invoice(inv, reference_date=REF_DATE)
    assert report.is_valid is True
    assert report.error_count == 0


def test_excessive_rounding_adjustment_is_rejected() -> None:
    inv = _valid_intra_state_invoice(
        totals=MonetaryTotals(
            line_extension_total=Decimal("500000.00"),
            taxable_total=Decimal("500000.00"),
            tax_total=Decimal("90000.00"),
            rounding_amount=Decimal("5.00"),
            grand_total=Decimal("590005.00"),
            amount_due=Decimal("590005.00"),
        )
    )
    report = validate_invoice(inv, reference_date=REF_DATE)
    assert report.is_valid is False
    assert any(i.rule_code == "HDR_005" for i in report.failed_issues)


def test_inter_state_wrong_tax_split_and_valid_igst() -> None:
    # Wrong: inter-state (27 -> 29) using CGST/SGST
    wrong = _valid_intra_state_invoice(buyer=BUYER_KA, place_of_supply="29")
    wrong_report = validate_invoice(wrong, reference_date=REF_DATE)
    assert wrong_report.is_valid is False
    assert any(i.rule_code == "IN_GST_002" for i in wrong_report.failed_issues)

    # Valid: inter-state (27 -> 29) using IGST
    valid = _valid_intra_state_invoice(
        buyer=BUYER_KA,
        place_of_supply="29",
        tax_breakdown=[
            TaxBreakdownItem(
                tax_type=TaxType.IGST,
                tax_rate_percent=Decimal("18"),
                taxable_amount=Decimal("500000.00"),
                tax_amount=Decimal("90000.00"),
            )
        ],
    )
    valid_report = validate_invoice(valid, reference_date=REF_DATE)
    assert valid_report.is_valid is True


def test_invalid_gstin_and_unequal_cgst_sgst_fail() -> None:
    inv = _valid_intra_state_invoice(
        seller=PartyInfo(
            legal_name="Bad GSTIN Vendor",
            tax_id="99BADGSTIN",
            address=PartyAddress(state_code="27"),
        ),
        tax_breakdown=[
            TaxBreakdownItem(
                tax_type=TaxType.CGST,
                tax_rate_percent=Decimal("9"),
                taxable_amount=Decimal("500000.00"),
                tax_amount=Decimal("40000.00"),
            ),
            TaxBreakdownItem(
                tax_type=TaxType.SGST,
                tax_rate_percent=Decimal("9"),
                taxable_amount=Decimal("500000.00"),
                tax_amount=Decimal("50000.00"),
            ),
        ],
    )
    report = validate_invoice(inv, reference_date=REF_DATE)
    codes = {i.rule_code for i in report.failed_issues}
    assert "IN_GST_001" in codes
    assert "IN_GST_003" in codes


def test_reverse_charge_excludes_tax_from_grand_total() -> None:
    rcm_valid = _valid_intra_state_invoice(
        is_reverse_charge=True,
        line_items=[
            InvoiceLineItem(
                line_number=1,
                description="Legal Consultancy (RCM)",
                hsn_sac_code="9982",
                quantity=Decimal("1"),
                unit_price=Decimal("100000.00"),
                taxable_amount=Decimal("100000.00"),
                tax_rate_percent=Decimal("0"),
                tax_amount=Decimal("0.00"),
                line_total_amount=Decimal("100000.00"),
            )
        ],
        tax_breakdown=[],
        totals=MonetaryTotals(
            line_extension_total=Decimal("100000.00"),
            taxable_total=Decimal("100000.00"),
            tax_total=Decimal("18000.00"),  # informational RCM tax liability
            grand_total=Decimal("100000.00"),  # excluded from supplier total
            amount_due=Decimal("100000.00"),
        ),
    )
    assert validate_invoice(rcm_valid, reference_date=REF_DATE).is_valid is True

    rcm_bad = rcm_valid.model_copy(
        update={
            "totals": rcm_valid.totals.model_copy(
                update={"grand_total": Decimal("118000.00"), "amount_due": Decimal("118000.00")}
            )
        }
    )
    rcm_bad_report = validate_invoice(rcm_bad, reference_date=REF_DATE)
    assert rcm_bad_report.is_valid is False
    assert any(i.rule_code == "TAX_002" for i in rcm_bad_report.failed_issues)


def test_credit_note_validation_missing_ref_and_mixed_signs() -> None:
    cn_missing_ref = _valid_intra_state_invoice(
        invoice_type=InvoiceType.CREDIT_NOTE,
        credit_note_references=[],
        line_items=[],
        tax_breakdown=[],
        totals=MonetaryTotals(
            line_extension_total=Decimal("-5000.00"),
            taxable_total=Decimal("-5000.00"),
            tax_total=Decimal("-900.00"),
            grand_total=Decimal("5900.00"),  # mixed sign!
            amount_due=Decimal("-5900.00"),
        ),
    )
    report = validate_invoice(cn_missing_ref, reference_date=REF_DATE)
    codes = {i.rule_code for i in report.failed_issues}
    assert "CN_001" in codes
    assert "CN_002" in codes

    cn_valid = cn_missing_ref.model_copy(
        update={
            "credit_note_references": [
                CreditNoteReference(referenced_invoice_number="VIS/2026-27/001")
            ],
            "totals": MonetaryTotals(
                line_extension_total=Decimal("-5000.00"),
                taxable_total=Decimal("-5000.00"),
                tax_total=Decimal("-900.00"),
                grand_total=Decimal("-5900.00"),
                amount_due=Decimal("-5900.00"),
            ),
        }
    )
    assert validate_invoice(cn_valid, reference_date=REF_DATE).is_valid is True


def test_date_and_line_currency_checks() -> None:
    inv = _valid_intra_state_invoice(
        invoice_date=date(2027, 1, 10),  # future relative to REF_DATE
        due_date=date(2027, 1, 5),  # before invoice_date
        line_items=[
            InvoiceLineItem(
                line_number=1,
                description="Widget",
                quantity=Decimal("2"),
                unit_price=Decimal("250000.00"),
                taxable_amount=Decimal("500000.00"),
                tax_rate_percent=Decimal("18"),
                tax_amount=Decimal("90000.00"),
                line_total_amount=Decimal("590000.00"),
                currency="USD",
            )
        ],
    )
    report = validate_invoice(inv, reference_date=REF_DATE)
    codes = {i.rule_code for i in report.failed_issues}
    assert "DATE_001" in codes
    assert "DATE_002" in codes
    assert "CUR_001" in codes


def test_international_profile_does_not_apply_india_gst_rules() -> None:
    eu_inv = CanonicalInvoice(
        organization_id="org-demo-eu",
        document_id="doc-eu-01",
        jurisdiction_profile="INTL-BASE-v1",
        invoice_number="DE-2026-0099",
        invoice_date=date(2026, 12, 20),
        due_date=date(2027, 1, 20),
        currency="EUR",
        seller=PartyInfo(legal_name="Muster GmbH", tax_id="DE123456789"),
        buyer=PartyInfo(legal_name="Client SAS", tax_id="FR12345678901"),
        tax_breakdown=[
            TaxBreakdownItem(
                tax_type=TaxType.VAT,
                tax_rate_percent=Decimal("19"),
                taxable_amount=Decimal("1000.00"),
                tax_amount=Decimal("190.00"),
            )
        ],
        totals=MonetaryTotals(
            line_extension_total=Decimal("1000.00"),
            taxable_total=Decimal("1000.00"),
            tax_total=Decimal("190.00"),
            grand_total=Decimal("1190.00"),
            amount_due=Decimal("1190.00"),
        ),
    )
    report = validate_invoice(eu_inv, profile=INTL_BASE_V1, reference_date=REF_DATE)
    assert report.is_valid is True
    assert not any(i.rule_code.startswith("IN_GST_") for i in report.issues)


def test_unknown_profile_raises() -> None:
    with pytest.raises(UnknownValidationProfileError):
        get_validation_profile("NON-EXISTENT-v99")
