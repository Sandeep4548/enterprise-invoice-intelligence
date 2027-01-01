"""Vendor master identity and supplier bank-account change detection."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from invoice_intel.core.schemas.invoice import CanonicalInvoice
from invoice_intel.datasets.schemas import VendorRecord


class VendorCheckResult(BaseModel):
    """Outcome of checking invoice seller & payout bank info against Vendor Master."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    vendor_found: bool
    matched_vendor_code: str | None = None
    bank_account_changed: bool = False
    exception_codes: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)


def verify_vendor_and_bank(
    invoice: CanonicalInvoice,
    vendors: list[VendorRecord],
) -> VendorCheckResult:
    """Detect unknown suppliers, tax ID mismatches, and unauthorized bank changes."""
    vendor: VendorRecord | None = None
    if invoice.seller.tax_id:
        tax = invoice.seller.tax_id.strip().upper()
        vendor = next((v for v in vendors if v.tax_id.upper() == tax), None)
    if vendor is None and invoice.seller.vendor_code:
        code = invoice.seller.vendor_code.strip().upper()
        vendor = next((v for v in vendors if v.vendor_code.upper() == code), None)

    if vendor is None:
        return VendorCheckResult(
            vendor_found=False,
            exception_codes=["UNKNOWN_VENDOR"],
            reasons=["Seller is not present in the verified Vendor Master."],
        )

    exceptions: list[str] = []
    reasons: list[str] = []

    if invoice.seller.tax_id and invoice.seller.tax_id.upper() != vendor.tax_id.upper():
        exceptions.append("VENDOR_TAX_ID_MISMATCH")
        reasons.append(
            f"Invoice GSTIN/Tax ID ({invoice.seller.tax_id}) differs from Vendor Master ({vendor.tax_id})."
        )

    bank_changed = False
    if invoice.payment is not None:
        master_bank = vendor.bank_account
        ifsc_diff = bool(
            invoice.payment.ifsc_or_bic
            and invoice.payment.ifsc_or_bic.strip().upper() != master_bank.ifsc_code.upper()
        )
        last4_diff = bool(
            invoice.payment.account_number_last4
            and invoice.payment.account_number_last4 != master_bank.account_number_last4
        )
        fp_diff = bool(
            invoice.payment.account_number_fingerprint
            and invoice.payment.account_number_fingerprint != master_bank.account_fingerprint
        )
        if ifsc_diff or last4_diff or fp_diff:
            bank_changed = True
            exceptions.append("BANK_ACCOUNT_CHANGED")
            reasons.append(
                f"Invoice bank details (IFSC={invoice.payment.ifsc_or_bic}, "
                f"last4={invoice.payment.account_number_last4}) differ from verified "
                f"Vendor Master ({master_bank.ifsc_code}, last4={master_bank.account_number_last4}). "
                "Mandatory dual/human authorization required."
            )

    return VendorCheckResult(
        vendor_found=True,
        matched_vendor_code=vendor.vendor_code,
        bank_account_changed=bank_changed,
        exception_codes=exceptions,
        reasons=reasons,
    )
