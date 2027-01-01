"""Deterministic financial verification engine using exact Decimal arithmetic.

This module is strictly pure Python (no database, API, or LLM dependencies).
LLMs must never be used to decide whether invoice arithmetic is valid.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal

from invoice_intel.core.schemas.invoice import CanonicalInvoice, InvoiceType, TaxType
from invoice_intel.core.schemas.validation import (
    ValidationIssue,
    ValidationReport,
    ValidationSeverity,
)
from invoice_intel.validation.profiles import ValidationProfile, get_validation_profile

_GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
_VALID_IN_STATE_CODES = frozenset(
    {f"{n:02d}" for n in range(1, 39)} | {"97", "99"}
)
_HUNDRED = Decimal("100")
_ZERO = Decimal("0")


def _fmt(value: Decimal) -> str:
    """Format Decimal cleanly without scientific notation."""
    normalized = value.normalize()
    text = format(normalized, "f")
    return "0" if text in {"-0", "-0.0"} else text


def _check_amount(
    *,
    issues: list[ValidationIssue],
    rule_code: str,
    severity: ValidationSeverity,
    field_path: str,
    expected: Decimal,
    actual: Decimal,
    tolerance: Decimal,
    ok_message: str,
    fail_message: str,
) -> None:
    diff = actual - expected
    passed = abs(diff) <= tolerance
    issues.append(
        ValidationIssue(
            rule_code=rule_code,
            severity=severity,
            passed=passed,
            field_path=field_path,
            expected_value=_fmt(expected),
            actual_value=_fmt(actual),
            difference_value=_fmt(diff),
            message=ok_message if passed else fail_message,
        )
    )


def _is_valid_gstin(gstin: str) -> bool:
    code = gstin.strip().upper()
    return bool(_GSTIN_RE.match(code)) and code[:2] in _VALID_IN_STATE_CODES


def _validate_currency(
    invoice: CanonicalInvoice, profile: ValidationProfile, issues: list[ValidationIssue]
) -> None:
    line_mismatches = [
        f"line_items[{idx}].currency={line.currency}"
        for idx, line in enumerate(invoice.line_items)
        if line.currency is not None and line.currency != invoice.currency
    ]
    issues.append(
        ValidationIssue(
            rule_code="CUR_001",
            severity=ValidationSeverity.ERROR,
            passed=not line_mismatches,
            field_path="currency",
            expected_value=invoice.currency,
            actual_value=", ".join(line_mismatches) if line_mismatches else invoice.currency,
            message=(
                "All line currencies match the invoice header currency."
                if not line_mismatches
                else f"Currency mismatch detected: {'; '.join(line_mismatches)}."
            ),
        )
    )
    if invoice.currency != profile.default_currency:
        issues.append(
            ValidationIssue(
                rule_code="CUR_002",
                severity=ValidationSeverity.INFO,
                passed=True,
                field_path="currency",
                expected_value=profile.default_currency,
                actual_value=invoice.currency,
                message=(
                    f"Foreign currency invoice ({invoice.currency}) processed under "
                    f"profile {profile.profile_id} (default {profile.default_currency})."
                ),
            )
        )


def _validate_dates(
    invoice: CanonicalInvoice,
    profile: ValidationProfile,
    reference_date: date,
    issues: list[ValidationIssue],
) -> None:
    if invoice.due_date is not None:
        passed = invoice.due_date >= invoice.invoice_date
        issues.append(
            ValidationIssue(
                rule_code="DATE_001",
                severity=ValidationSeverity.ERROR,
                passed=passed,
                field_path="due_date",
                expected_value=f">= {invoice.invoice_date.isoformat()}",
                actual_value=invoice.due_date.isoformat(),
                message=(
                    "Due date is on or after invoice date."
                    if passed
                    else "Due date precedes invoice date."
                ),
            )
        )

    latest_allowed = reference_date + timedelta(days=profile.max_future_invoice_days)
    not_future = invoice.invoice_date <= latest_allowed
    issues.append(
        ValidationIssue(
            rule_code="DATE_002",
            severity=ValidationSeverity.ERROR,
            passed=not_future,
            field_path="invoice_date",
            expected_value=f"<= {latest_allowed.isoformat()}",
            actual_value=invoice.invoice_date.isoformat(),
            message=(
                "Invoice date is not in the future."
                if not_future
                else "Invoice date is in the future beyond allowed limit."
            ),
        )
    )

    oldest_expected = reference_date - timedelta(days=profile.stale_invoice_warning_days)
    if invoice.invoice_date < oldest_expected:
        issues.append(
            ValidationIssue(
                rule_code="DATE_003",
                severity=ValidationSeverity.WARNING,
                passed=False,
                field_path="invoice_date",
                expected_value=f">= {oldest_expected.isoformat()}",
                actual_value=invoice.invoice_date.isoformat(),
                message=(
                    f"Invoice date is older than {profile.stale_invoice_warning_days} days; "
                    "verify period cutoff and tax credit eligibility."
                ),
            )
        )


def _validate_credit_note(
    invoice: CanonicalInvoice, profile: ValidationProfile, issues: list[ValidationIssue]
) -> None:
    if invoice.invoice_type != InvoiceType.CREDIT_NOTE:
        return

    if profile.require_credit_note_reference:
        has_ref = bool(invoice.credit_note_references)
        issues.append(
            ValidationIssue(
                rule_code="CN_001",
                severity=ValidationSeverity.ERROR,
                passed=has_ref,
                field_path="credit_note_references",
                expected_value=">= 1 reference",
                actual_value=str(len(invoice.credit_note_references)),
                message=(
                    "Credit note references at least one original invoice."
                    if has_ref
                    else "Credit note is missing reference to the original invoice."
                ),
            )
        )

    header_amounts = [
        invoice.totals.taxable_total,
        invoice.totals.grand_total,
        invoice.totals.amount_due,
    ]
    non_zero = [amt for amt in header_amounts if amt != _ZERO]
    has_pos = any(amt > _ZERO for amt in non_zero)
    has_neg = any(amt < _ZERO for amt in non_zero)
    consistent = not (has_pos and has_neg)
    issues.append(
        ValidationIssue(
            rule_code="CN_002",
            severity=ValidationSeverity.ERROR,
            passed=consistent,
            field_path="totals",
            expected_value="all negative or all positive credit-note magnitudes",
            actual_value=(
                f"taxable={_fmt(invoice.totals.taxable_total)}, "
                f"grand={_fmt(invoice.totals.grand_total)}, "
                f"due={_fmt(invoice.totals.amount_due)}"
            ),
            message=(
                "Credit note header signs are internally consistent."
                if consistent
                else "Credit note mixes positive and negative header amounts."
            ),
        )
    )


def _validate_line_items(
    invoice: CanonicalInvoice, profile: ValidationProfile, issues: list[ValidationIssue]
) -> None:
    seen_lines: set[int] = set()
    duplicates: list[int] = []
    for line in invoice.line_items:
        if line.line_number in seen_lines:
            duplicates.append(line.line_number)
        seen_lines.add(line.line_number)

    if invoice.line_items:
        issues.append(
            ValidationIssue(
                rule_code="LINE_000",
                severity=ValidationSeverity.ERROR,
                passed=not duplicates,
                field_path="line_items",
                expected_value="unique line_number values",
                actual_value=f"duplicates={duplicates}" if duplicates else "unique",
                message=(
                    "Line item numbers are unique."
                    if not duplicates
                    else f"Duplicate line numbers found: {duplicates}."
                ),
            )
        )

    for idx, line in enumerate(invoice.line_items):
        prefix = f"line_items[{idx}]"
        expected_taxable = (
            line.quantity * line.unit_price - line.discount_amount + line.charge_amount
        )
        _check_amount(
            issues=issues,
            rule_code="LINE_001",
            severity=ValidationSeverity.ERROR,
            field_path=f"{prefix}.taxable_amount",
            expected=expected_taxable,
            actual=line.taxable_amount,
            tolerance=profile.amount_tolerance,
            ok_message=f"Line {line.line_number} taxable amount matches qty * price - discount + charge.",
            fail_message=f"Line {line.line_number} taxable amount does not match qty * price - discount + charge.",
        )

        if line.tax_rate_percent is not None:
            expected_tax = (line.taxable_amount * line.tax_rate_percent) / _HUNDRED
            _check_amount(
                issues=issues,
                rule_code="LINE_002",
                severity=ValidationSeverity.ERROR,
                field_path=f"{prefix}.tax_amount",
                expected=expected_tax,
                actual=line.tax_amount,
                tolerance=profile.tax_tolerance,
                ok_message=f"Line {line.line_number} tax matches taxable amount * rate.",
                fail_message=f"Line {line.line_number} tax does not match taxable amount * rate.",
            )

        if line.tax_components:
            comp_sum = sum((c.tax_amount for c in line.tax_components), _ZERO)
            _check_amount(
                issues=issues,
                rule_code="LINE_003",
                severity=ValidationSeverity.ERROR,
                field_path=f"{prefix}.tax_components",
                expected=comp_sum,
                actual=line.tax_amount,
                tolerance=profile.tax_tolerance,
                ok_message=f"Line {line.line_number} tax components sum to line tax amount.",
                fail_message=f"Line {line.line_number} tax components do not sum to line tax amount.",
            )

        expected_line_total = (
            line.taxable_amount
            if invoice.is_reverse_charge and line.tax_amount == _ZERO
            else line.taxable_amount + line.tax_amount
        )
        _check_amount(
            issues=issues,
            rule_code="LINE_004",
            severity=ValidationSeverity.ERROR,
            field_path=f"{prefix}.line_total_amount",
            expected=expected_line_total,
            actual=line.line_total_amount,
            tolerance=profile.amount_tolerance,
            ok_message=f"Line {line.line_number} total matches taxable + tax.",
            fail_message=f"Line {line.line_number} total does not match expected line total.",
        )


def _validate_totals(
    invoice: CanonicalInvoice, profile: ValidationProfile, issues: list[ValidationIssue]
) -> None:
    totals = invoice.totals

    if invoice.line_items:
        sum_lines = sum((line.taxable_amount for line in invoice.line_items), _ZERO)
        _check_amount(
            issues=issues,
            rule_code="HDR_001",
            severity=ValidationSeverity.ERROR,
            field_path="totals.line_extension_total",
            expected=sum_lines,
            actual=totals.line_extension_total,
            tolerance=profile.amount_tolerance,
            ok_message="Header line extension total matches sum of line taxable amounts.",
            fail_message="Header line extension total does not match sum of line taxable amounts.",
        )

    if invoice.allowances_and_charges:
        sum_allowances = sum(
            (ac.amount for ac in invoice.allowances_and_charges if not ac.is_charge), _ZERO
        )
        sum_charges = sum(
            (ac.amount for ac in invoice.allowances_and_charges if ac.is_charge), _ZERO
        )
        _check_amount(
            issues=issues,
            rule_code="HDR_002A",
            severity=ValidationSeverity.ERROR,
            field_path="totals.allowance_total",
            expected=sum_allowances,
            actual=totals.allowance_total,
            tolerance=profile.amount_tolerance,
            ok_message="Header allowance total matches document-level allowances.",
            fail_message="Header allowance total does not match document-level allowances.",
        )
        _check_amount(
            issues=issues,
            rule_code="HDR_002B",
            severity=ValidationSeverity.ERROR,
            field_path="totals.charge_total",
            expected=sum_charges,
            actual=totals.charge_total,
            tolerance=profile.amount_tolerance,
            ok_message="Header charge total matches document-level charges.",
            fail_message="Header charge total does not match document-level charges.",
        )

    expected_taxable_total = (
        totals.line_extension_total - totals.allowance_total + totals.charge_total
    )
    _check_amount(
        issues=issues,
        rule_code="HDR_003",
        severity=ValidationSeverity.ERROR,
        field_path="totals.taxable_total",
        expected=expected_taxable_total,
        actual=totals.taxable_total,
        tolerance=profile.amount_tolerance,
        ok_message="Taxable total matches line extension - allowances + charges.",
        fail_message="Taxable total does not match line extension - allowances + charges.",
    )

    if invoice.tax_breakdown:
        breakdown_sum = sum((t.tax_amount for t in invoice.tax_breakdown), _ZERO)
        _check_amount(
            issues=issues,
            rule_code="TAX_001",
            severity=ValidationSeverity.ERROR,
            field_path="totals.tax_total",
            expected=breakdown_sum,
            actual=totals.tax_total,
            tolerance=profile.tax_tolerance,
            ok_message="Header tax total matches sum of tax breakdown rows.",
            fail_message="Header tax total does not match sum of tax breakdown rows.",
        )

    if invoice.line_items and invoice.tax_breakdown:
        line_tax_sum = sum((line.tax_amount for line in invoice.line_items), _ZERO)
        breakdown_sum = sum((t.tax_amount for t in invoice.tax_breakdown), _ZERO)
        _check_amount(
            issues=issues,
            rule_code="TAX_003",
            severity=ValidationSeverity.WARNING,
            field_path="tax_breakdown",
            expected=line_tax_sum,
            actual=breakdown_sum,
            tolerance=profile.tax_tolerance,
            ok_message="Tax breakdown total reconciles with sum of line-level taxes.",
            fail_message="Tax breakdown total differs from sum of line-level taxes (check document-level charges/rounding).",
        )

    # Reverse charge: supplier must not add GST payable by recipient into grand total.
    if invoice.is_reverse_charge:
        expected_grand = totals.taxable_total + totals.rounding_amount
        _check_amount(
            issues=issues,
            rule_code="TAX_002",
            severity=ValidationSeverity.ERROR,
            field_path="totals.grand_total",
            expected=expected_grand,
            actual=totals.grand_total,
            tolerance=profile.amount_tolerance,
            ok_message="Reverse-charge grand total excludes tax payable by recipient.",
            fail_message=(
                "Reverse-charge invoice grand total does not equal taxable_total + rounding_amount; "
                "supplier may have erroneously charged tax."
            ),
        )
    else:
        expected_grand = totals.taxable_total + totals.tax_total + totals.rounding_amount
        _check_amount(
            issues=issues,
            rule_code="HDR_004",
            severity=ValidationSeverity.ERROR,
            field_path="totals.grand_total",
            expected=expected_grand,
            actual=totals.grand_total,
            tolerance=profile.amount_tolerance,
            ok_message="Grand total matches taxable total + tax total + rounding adjustment.",
            fail_message="Grand total mismatch: claimed total differs from taxable + tax + rounding.",
        )

    rounding_ok = abs(totals.rounding_amount) <= profile.max_rounding_adjustment
    issues.append(
        ValidationIssue(
            rule_code="HDR_005",
            severity=ValidationSeverity.ERROR,
            passed=rounding_ok,
            field_path="totals.rounding_amount",
            expected_value=f"|rounding| <= {_fmt(profile.max_rounding_adjustment)}",
            actual_value=_fmt(totals.rounding_amount),
            difference_value=_fmt(
                _ZERO
                if rounding_ok
                else abs(totals.rounding_amount) - profile.max_rounding_adjustment
            ),
            message=(
                "Rounding adjustment is within profile limit."
                if rounding_ok
                else "Rounding adjustment exceeds maximum allowed by profile."
            ),
        )
    )

    if invoice.prepayments:
        prepaid_sum = sum((p.amount for p in invoice.prepayments), _ZERO)
        _check_amount(
            issues=issues,
            rule_code="HDR_006",
            severity=ValidationSeverity.ERROR,
            field_path="totals.prepaid_amount",
            expected=prepaid_sum,
            actual=totals.prepaid_amount,
            tolerance=profile.amount_tolerance,
            ok_message="Header prepaid amount matches sum of prepayment records.",
            fail_message="Header prepaid amount does not match sum of prepayment records.",
        )

    expected_due = totals.grand_total - totals.prepaid_amount
    _check_amount(
        issues=issues,
        rule_code="HDR_007",
        severity=ValidationSeverity.ERROR,
        field_path="totals.amount_due",
        expected=expected_due,
        actual=totals.amount_due,
        tolerance=profile.amount_tolerance,
        ok_message="Amount due matches grand total - prepaid amount.",
        fail_message="Amount due does not match grand total - prepaid amount.",
    )


def _validate_india_gst_profile(
    invoice: CanonicalInvoice, profile: ValidationProfile, issues: list[ValidationIssue]
) -> None:
    if profile.enforce_gstin_format:
        for role, party in (("seller", invoice.seller), ("buyer", invoice.buyer)):
            if not party.tax_id:
                issues.append(
                    ValidationIssue(
                        rule_code="IN_GST_001",
                        severity=ValidationSeverity.WARNING,
                        passed=False,
                        field_path=f"{role}.tax_id",
                        expected_value="15-character GSTIN",
                        actual_value="missing",
                        message=f"{role.capitalize()} GSTIN is missing.",
                    )
                )
            else:
                valid = _is_valid_gstin(party.tax_id)
                issues.append(
                    ValidationIssue(
                        rule_code="IN_GST_001",
                        severity=ValidationSeverity.ERROR,
                        passed=valid,
                        field_path=f"{role}.tax_id",
                        expected_value="valid 15-character GSTIN",
                        actual_value=party.tax_id,
                        message=(
                            f"{role.capitalize()} GSTIN format is valid."
                            if valid
                            else f"{role.capitalize()} GSTIN format or state code is invalid."
                        ),
                    )
                )

    if profile.allowed_gst_rates:
        allowed = set(profile.allowed_gst_rates)
        non_standard: list[str] = []
        for idx, line in enumerate(invoice.line_items):
            if line.tax_rate_percent is not None and line.tax_rate_percent not in allowed:
                non_standard.append(
                    f"line_items[{idx}].tax_rate_percent={_fmt(line.tax_rate_percent)}%"
                )
        if non_standard:
            issues.append(
                ValidationIssue(
                    rule_code="IN_GST_004",
                    severity=ValidationSeverity.WARNING,
                    passed=False,
                    field_path="line_items",
                    expected_value="standard GST slab rate",
                    actual_value=", ".join(non_standard),
                    message=(
                        f"Non-standard GST rate(s) detected: {', '.join(non_standard)}. "
                        "Verify against HSN/SAC notification."
                    ),
                )
            )

    if not profile.enforce_gst_place_of_supply_split or not invoice.tax_breakdown:
        return

    seller_state: str | None = None
    if invoice.seller.address and invoice.seller.address.state_code:
        seller_state = invoice.seller.address.state_code
    elif invoice.seller.tax_id and _is_valid_gstin(invoice.seller.tax_id):
        seller_state = invoice.seller.tax_id[:2]

    pos_state = invoice.place_of_supply
    if not seller_state or not pos_state:
        return

    present_types = {
        row.tax_type for row in invoice.tax_breakdown if row.tax_amount != _ZERO
    }
    if not present_types:
        return

    cgst = sum(
        (r.tax_amount for r in invoice.tax_breakdown if r.tax_type == TaxType.CGST), _ZERO
    )
    sgst_or_utgst = sum(
        (
            r.tax_amount
            for r in invoice.tax_breakdown
            if r.tax_type in (TaxType.SGST, TaxType.UTGST)
        ),
        _ZERO,
    )
    igst = sum(
        (r.tax_amount for r in invoice.tax_breakdown if r.tax_type == TaxType.IGST), _ZERO
    )

    is_intra_state = seller_state == pos_state
    if is_intra_state:
        split_ok = igst == _ZERO and (cgst != _ZERO or sgst_or_utgst != _ZERO)
        issues.append(
            ValidationIssue(
                rule_code="IN_GST_002",
                severity=ValidationSeverity.ERROR,
                passed=split_ok,
                field_path="tax_breakdown",
                expected_value="CGST + SGST/UTGST (no IGST)",
                actual_value=", ".join(sorted(t.value for t in present_types)),
                message=(
                    f"Intra-state supply ({seller_state} -> {pos_state}) uses valid CGST/SGST split."
                    if split_ok
                    else f"Intra-state supply ({seller_state} -> {pos_state}) should apply CGST+SGST/UTGST, not IGST."
                ),
            )
        )
        if cgst != _ZERO or sgst_or_utgst != _ZERO:
            _check_amount(
                issues=issues,
                rule_code="IN_GST_003",
                severity=ValidationSeverity.ERROR,
                field_path="tax_breakdown",
                expected=cgst,
                actual=sgst_or_utgst,
                tolerance=profile.tax_tolerance,
                ok_message="Intra-state CGST equals SGST/UTGST.",
                fail_message="Intra-state CGST does not equal SGST/UTGST.",
            )
    else:
        split_ok = cgst == _ZERO and sgst_or_utgst == _ZERO and igst != _ZERO
        issues.append(
            ValidationIssue(
                rule_code="IN_GST_002",
                severity=ValidationSeverity.ERROR,
                passed=split_ok,
                field_path="tax_breakdown",
                expected_value="IGST only (no CGST/SGST/UTGST)",
                actual_value=", ".join(sorted(t.value for t in present_types)),
                message=(
                    f"Inter-state supply ({seller_state} -> {pos_state}) correctly uses IGST."
                    if split_ok
                    else f"Inter-state supply ({seller_state} -> {pos_state}) should apply IGST, not CGST/SGST/UTGST."
                ),
            )
        )


def validate_invoice(
    invoice: CanonicalInvoice,
    profile: ValidationProfile | None = None,
    *,
    reference_date: date | None = None,
) -> ValidationReport:
    """Run deterministic financial and jurisdiction checks on a `CanonicalInvoice`.

    Args:
        invoice: Canonical invoice payload using `Decimal` amounts.
        profile: Explicit validation profile; defaults to `invoice.jurisdiction_profile`.
        reference_date: Date used for future/staleness checks (defaults to `date.today()`).

    Returns:
        Structured `ValidationReport` with rule-level expected/actual/diff values.
    """
    active_profile = profile or get_validation_profile(invoice.jurisdiction_profile)
    ref_date = reference_date or date.today()
    issues: list[ValidationIssue] = []

    _validate_currency(invoice, active_profile, issues)
    _validate_dates(invoice, active_profile, ref_date, issues)
    _validate_credit_note(invoice, active_profile, issues)
    _validate_line_items(invoice, active_profile, issues)
    _validate_totals(invoice, active_profile, issues)
    _validate_india_gst_profile(invoice, active_profile, issues)

    has_blocking_error = any(
        not issue.passed
        and issue.severity in (ValidationSeverity.ERROR, ValidationSeverity.CRITICAL)
        for issue in issues
    )

    return ValidationReport(
        invoice_number=invoice.invoice_number,
        document_id=invoice.document_id,
        profile_id=active_profile.profile_id,
        profile_version=active_profile.version,
        currency=invoice.currency,
        is_valid=not has_blocking_error,
        issues=issues,
    )
