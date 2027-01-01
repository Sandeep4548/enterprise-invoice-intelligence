"""Canonical, extensible invoice contract (India-first with EN 16931 optional fields).

All financial values use strict `Decimal` parsing that rejects Python `float`,
`bool`, `NaN`, and `Infinity` to eliminate IEEE-754 rounding defects.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator

from invoice_intel.core.schemas.evidence import FieldEvidenceMap

_NON_ALNUM_RE = re.compile(r"[^A-Z0-9]+")


def _parse_strict_decimal(value: Any) -> Decimal:
    """Parse exact numeric representations into finite `Decimal`, rejecting floats/bools."""
    if isinstance(value, bool):
        raise ValueError("Boolean values are not valid financial amounts.")
    if isinstance(value, float):
        raise ValueError(
            "Floating-point values are forbidden for financial amounts; pass Decimal, int, or str."
        )
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, int):
        result = Decimal(value)
    elif isinstance(value, str):
        cleaned = value.strip().replace(",", "")
        if not cleaned:
            raise ValueError("Empty string is not a valid Decimal amount.")
        try:
            result = Decimal(cleaned)
        except InvalidOperation as exc:
            raise ValueError(f"Invalid Decimal string: {value!r}") from exc
    else:
        raise ValueError(f"Unsupported type for financial amount: {type(value).__name__}")

    if not result.is_finite():
        raise ValueError("Financial amounts must be finite (NaN/Infinity forbidden).")
    return result


StrictDecimal = Annotated[Decimal, BeforeValidator(_parse_strict_decimal)]


def _normalize_iso_currency(value: str) -> str:
    code = value.strip().upper()
    if len(code) != 3 or not code.isalpha():
        raise ValueError(f"Currency must be a 3-letter ISO 4217 code, got {value!r}.")
    return code


class InvoiceType(StrEnum):
    """Canonical invoice document classifications."""

    TAX_INVOICE = "TAX_INVOICE"
    CREDIT_NOTE = "CREDIT_NOTE"
    DEBIT_NOTE = "DEBIT_NOTE"
    PROFORMA = "PROFORMA"
    SELF_INVOICE = "SELF_INVOICE"


class TaxType(StrEnum):
    """Supported tax component types (India GST + international extensibility)."""

    CGST = "CGST"
    SGST = "SGST"
    IGST = "IGST"
    UTGST = "UTGST"
    CESS = "CESS"
    VAT = "VAT"
    SALES_TAX = "SALES_TAX"
    OTHER = "OTHER"


class PartyAddress(BaseModel):
    """Postal address of a seller, buyer, or ship-to entity."""

    model_config = ConfigDict(extra="forbid")

    line1: str | None = None
    line2: str | None = None
    city: str | None = None
    state: str | None = None
    state_code: str | None = None
    postal_code: str | None = None
    country_code: str | None = Field(default=None, min_length=2, max_length=2)

    @field_validator("country_code")
    @classmethod
    def _upper_country(cls, value: str | None) -> str | None:
        return value.strip().upper() if value else None

    @field_validator("state_code")
    @classmethod
    def _strip_state_code(cls, value: str | None) -> str | None:
        return value.strip().upper() if value else None


class TaxRegistration(BaseModel):
    """Additional tax registration identifiers (PAN, VAT, TIN, etc.)."""

    model_config = ConfigDict(extra="forbid")

    scheme: str = Field(min_length=1, max_length=32)
    value: str = Field(min_length=1, max_length=64)

    @field_validator("scheme", "value")
    @classmethod
    def _normalize_id(cls, value: str) -> str:
        return value.strip().upper()


class PartyInfo(BaseModel):
    """Seller or buyer legal identity and tax registrations."""

    model_config = ConfigDict(extra="forbid")

    legal_name: str = Field(min_length=1)
    trade_name: str | None = None
    tax_id: str | None = None
    additional_tax_ids: list[TaxRegistration] = Field(default_factory=list)
    address: PartyAddress | None = None
    email: str | None = None
    phone: str | None = None
    vendor_code: str | None = None

    @field_validator("tax_id")
    @classmethod
    def _normalize_tax_id(cls, value: str | None) -> str | None:
        return value.strip().upper() if value else None


class PaymentDetails(BaseModel):
    """Masked payment & settlement details.

    Raw bank account numbers are intentionally excluded from the canonical
    representation to prevent accidental leakage into logs, prompts, or exports.
    """

    model_config = ConfigDict(extra="forbid")

    payment_terms: str | None = None
    payment_means_code: str | None = None  # Optional EN 16931 BT-81 code
    bank_name: str | None = None
    account_holder_name: str | None = None
    account_number_masked: str | None = None
    account_number_last4: str | None = Field(default=None, min_length=4, max_length=4)
    account_number_fingerprint: str | None = None
    ifsc_or_bic: str | None = None
    iban: str | None = None  # Optional EN 16931 field
    upi_id: str | None = None


class AllowanceOrCharge(BaseModel):
    """Document-level discount (allowance) or surcharge (e.g., freight, handling)."""

    model_config = ConfigDict(extra="forbid")

    is_charge: bool = False
    reason: str | None = None
    reason_code: str | None = None  # Optional EN 16931 UNTDID 5189/7161 code
    base_amount: StrictDecimal | None = None
    rate_percent: StrictDecimal | None = None
    amount: StrictDecimal
    tax_rate_percent: StrictDecimal | None = None


class TaxBreakdownItem(BaseModel):
    """Tax summary row broken down by component and rate."""

    model_config = ConfigDict(extra="forbid")

    tax_type: TaxType
    tax_rate_percent: StrictDecimal = Field(ge=Decimal("0"), le=Decimal("100"))
    taxable_amount: StrictDecimal
    tax_amount: StrictDecimal
    exemption_reason: str | None = None
    exemption_code: str | None = None  # Optional EN 16931 VATEX code


class InvoiceLineItem(BaseModel):
    """Canonical structured invoice line item."""

    model_config = ConfigDict(extra="forbid")

    line_number: int = Field(ge=1)
    description: str = Field(min_length=1)
    item_code: str | None = None
    hsn_sac_code: str | None = None  # India GST HSN/SAC
    quantity: StrictDecimal
    unit_code: str | None = None
    unit_price: StrictDecimal
    discount_amount: StrictDecimal = Decimal("0")
    charge_amount: StrictDecimal = Decimal("0")
    taxable_amount: StrictDecimal
    tax_rate_percent: StrictDecimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("100"))
    tax_amount: StrictDecimal = Decimal("0")
    line_total_amount: StrictDecimal
    currency: str | None = None
    po_number: str | None = None
    po_line_reference: str | None = None
    grn_reference: str | None = None
    tax_components: list[TaxBreakdownItem] = Field(default_factory=list)

    @field_validator("currency")
    @classmethod
    def _validate_line_currency(cls, value: str | None) -> str | None:
        return _normalize_iso_currency(value) if value is not None else None


class EInvoiceMetadata(BaseModel):
    """Optional India GST e-Invoice (IRP) metadata."""

    model_config = ConfigDict(extra="forbid")

    irn: str | None = None
    ack_number: str | None = None
    ack_date: date | None = None
    signed_qr_present: bool = False


class CreditNoteReference(BaseModel):
    """Link from a credit/debit note back to the original invoice."""

    model_config = ConfigDict(extra="forbid")

    referenced_invoice_number: str = Field(min_length=1)
    referenced_invoice_date: date | None = None
    reason: str | None = None


class PrepaymentInfo(BaseModel):
    """Advance/prepaid amount applied against an invoice total."""

    model_config = ConfigDict(extra="forbid")

    reference: str | None = None
    paid_date: date | None = None
    amount: StrictDecimal


class MonetaryTotals(BaseModel):
    """Header-level monetary summary aligned with India GST & EN 16931 BT-106..115."""

    model_config = ConfigDict(extra="forbid")

    line_extension_total: StrictDecimal
    allowance_total: StrictDecimal = Decimal("0")
    charge_total: StrictDecimal = Decimal("0")
    taxable_total: StrictDecimal
    tax_total: StrictDecimal
    rounding_amount: StrictDecimal = Decimal("0")
    grand_total: StrictDecimal
    prepaid_amount: StrictDecimal = Decimal("0")
    amount_due: StrictDecimal


class CanonicalInvoice(BaseModel):
    """Extensible canonical invoice contract shared across all platform services."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = "1.0.0"
    organization_id: str = Field(min_length=1)
    document_id: str = Field(min_length=1)
    jurisdiction_profile: str = "IN-GST-v1"

    invoice_number: str = Field(min_length=1)
    invoice_type: InvoiceType = InvoiceType.TAX_INVOICE
    invoice_date: date
    due_date: date | None = None
    currency: str = "INR"

    seller: PartyInfo
    buyer: PartyInfo

    place_of_supply: str | None = None
    is_reverse_charge: bool = False
    po_references: list[str] = Field(default_factory=list)
    credit_note_references: list[CreditNoteReference] = Field(default_factory=list)
    e_invoice: EInvoiceMetadata | None = None
    payment: PaymentDetails | None = None

    allowances_and_charges: list[AllowanceOrCharge] = Field(default_factory=list)
    line_items: list[InvoiceLineItem] = Field(default_factory=list)
    tax_breakdown: list[TaxBreakdownItem] = Field(default_factory=list)
    prepayments: list[PrepaymentInfo] = Field(default_factory=list)
    totals: MonetaryTotals

    # Field-level provenance keyed by dotted field path (e.g., "totals.grand_total").
    evidence: FieldEvidenceMap = Field(default_factory=dict)
    custom_fields: dict[str, str] = Field(default_factory=dict)

    @field_validator("currency")
    @classmethod
    def _validate_currency(cls, value: str) -> str:
        return _normalize_iso_currency(value)

    @field_validator("place_of_supply")
    @classmethod
    def _normalize_pos(cls, value: str | None) -> str | None:
        return value.strip().upper() if value else None

    def normalize_invoice_number(self) -> str:
        """Return uppercase alphanumeric-only form for duplicate comparisons."""
        return _NON_ALNUM_RE.sub("", self.invoice_number.strip().upper())

    def evidence_coverage(self, required_fields: list[str]) -> Decimal:
        """Compute exact fraction of `required_fields` backed by at least one EvidenceRef."""
        if not required_fields:
            return Decimal("1")
        covered = sum(1 for field in required_fields if self.evidence.get(field))
        return Decimal(covered) / Decimal(len(required_fields))
