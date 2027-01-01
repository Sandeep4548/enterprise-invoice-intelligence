"""Versioned jurisdiction-specific deterministic validation profiles."""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from invoice_intel.core.exceptions import UnknownValidationProfileError


class ValidationProfile(BaseModel):
    """Immutable configuration governing deterministic invoice validation rules."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    profile_id: str
    version: str
    description: str
    default_currency: str
    amount_tolerance: Decimal = Decimal("0.01")
    tax_tolerance: Decimal = Decimal("0.05")
    max_rounding_adjustment: Decimal = Decimal("1.00")
    enforce_gstin_format: bool = False
    enforce_gst_place_of_supply_split: bool = False
    allowed_gst_rates: tuple[Decimal, ...] = ()
    max_future_invoice_days: int = 0
    stale_invoice_warning_days: int = 365
    require_credit_note_reference: bool = True


IN_GST_V1 = ValidationProfile(
    profile_id="IN-GST-v1",
    version="1.0.0",
    description=(
        "India-first GST validation profile supporting GSTIN syntax checks, "
        "intra-state (CGST+SGST/UTGST) vs inter-state (IGST) split verification, "
        "reverse-charge checks, and Section 170 nearest-rupee rounding tolerance."
    ),
    default_currency="INR",
    amount_tolerance=Decimal("0.01"),
    tax_tolerance=Decimal("0.05"),
    max_rounding_adjustment=Decimal("1.00"),
    enforce_gstin_format=True,
    enforce_gst_place_of_supply_split=True,
    allowed_gst_rates=(
        Decimal("0"),
        Decimal("0.25"),
        Decimal("3"),
        Decimal("5"),
        Decimal("12"),
        Decimal("18"),
        Decimal("28"),
    ),
    max_future_invoice_days=0,
    stale_invoice_warning_days=365,
    require_credit_note_reference=True,
)

INTL_BASE_V1 = ValidationProfile(
    profile_id="INTL-BASE-v1",
    version="1.0.0",
    description=(
        "Jurisdiction-neutral international base validation profile with no "
        "India-specific GST assumptions. Foundation for EN 16931 profile in M6."
    ),
    default_currency="EUR",
    amount_tolerance=Decimal("0.01"),
    tax_tolerance=Decimal("0.02"),
    max_rounding_adjustment=Decimal("0.50"),
    enforce_gstin_format=False,
    enforce_gst_place_of_supply_split=False,
    allowed_gst_rates=(),
    max_future_invoice_days=0,
    stale_invoice_warning_days=365,
    require_credit_note_reference=True,
)

EN16931_V1 = ValidationProfile(
    profile_id="EN16931-v1",
    version="1.0.0",
    description=(
        "European EN 16931-compatible optional profile (EUR default, VAT arithmetic, "
        "strict rounding limits, credit-note reference check). Applied only when "
        "explicitly selected — never imposed on Indian GST invoices."
    ),
    default_currency="EUR",
    amount_tolerance=Decimal("0.01"),
    tax_tolerance=Decimal("0.02"),
    max_rounding_adjustment=Decimal("0.50"),
    enforce_gstin_format=False,
    enforce_gst_place_of_supply_split=False,
    allowed_gst_rates=(),
    max_future_invoice_days=0,
    stale_invoice_warning_days=365,
    require_credit_note_reference=True,
)

PROFILES: dict[str, ValidationProfile] = {
    IN_GST_V1.profile_id: IN_GST_V1,
    INTL_BASE_V1.profile_id: INTL_BASE_V1,
    EN16931_V1.profile_id: EN16931_V1,
}


def get_validation_profile(profile_id: str) -> ValidationProfile:
    """Look up a registered validation profile by ID."""
    try:
        return PROFILES[profile_id]
    except KeyError as exc:
        available = ", ".join(sorted(PROFILES))
        raise UnknownValidationProfileError(
            f"Unknown validation profile {profile_id!r}. Available: {available}."
        ) from exc
