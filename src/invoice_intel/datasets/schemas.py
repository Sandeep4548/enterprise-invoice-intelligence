"""Schemas for synthetic AP datasets and simulated ERP ground-truth records."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from invoice_intel.core.schemas.invoice import StrictDecimal


class ScenarioType(StrEnum):
    """Business scenarios covered by the synthetic India-first AP generator."""

    NORMAL_INTRA_STATE = "NORMAL_INTRA_STATE"
    NORMAL_INTER_STATE = "NORMAL_INTER_STATE"
    INCORRECT_TOTAL = "INCORRECT_TOTAL"
    GST_RATE_VARIATION = "GST_RATE_VARIATION"
    CREDIT_NOTE = "CREDIT_NOTE"
    EXACT_DUPLICATE = "EXACT_DUPLICATE"
    NORM_DUPLICATE = "NORM_DUPLICATE"
    PRICE_VARIANCE = "PRICE_VARIANCE"
    QTY_SHORTAGE = "QTY_SHORTAGE"
    MISSING_PO = "MISSING_PO"
    MISSING_GRN = "MISSING_GRN"
    PARTIAL_DELIVERY = "PARTIAL_DELIVERY"
    BANK_ACCOUNT_CHANGE = "BANK_ACCOUNT_CHANGE"
    DISCOUNT_AND_FREIGHT = "DISCOUNT_AND_FREIGHT"
    MULTIPAGE_TABLE = "MULTIPAGE_TABLE"
    REVERSE_CHARGE = "REVERSE_CHARGE"


class VendorBankRecord(BaseModel):
    """Verified masked bank account stored on the simulated Vendor Master."""

    model_config = ConfigDict(extra="forbid")

    bank_name: str
    account_holder_name: str
    ifsc_code: str
    account_number_masked: str
    account_number_last4: str = Field(min_length=4, max_length=4)
    account_fingerprint: str


class VendorRecord(BaseModel):
    """Simulated ERP vendor master record."""

    model_config = ConfigDict(extra="forbid")

    vendor_code: str
    legal_name: str
    tax_id: str
    state_code: str
    city: str
    country_code: str = "IN"
    is_verified: bool = True
    bank_account: VendorBankRecord


class PurchaseOrderLineRecord(BaseModel):
    """Simulated ERP PO line item."""

    model_config = ConfigDict(extra="forbid")

    line_number: int = Field(ge=1)
    item_code: str
    description: str
    hsn_sac_code: str
    ordered_qty: StrictDecimal
    unit_code: str = "NOS"
    unit_price: StrictDecimal
    tax_rate_percent: StrictDecimal
    line_total: StrictDecimal


class PurchaseOrderRecord(BaseModel):
    """Simulated ERP purchase order header + lines."""

    model_config = ConfigDict(extra="forbid")

    po_number: str
    vendor_code: str
    currency: str = "INR"
    issue_date: date
    status: str = "OPEN"
    lines: list[PurchaseOrderLineRecord]
    total_amount: StrictDecimal


class GoodsReceiptLineRecord(BaseModel):
    """Simulated ERP goods receipt line supporting partial/multiple deliveries."""

    model_config = ConfigDict(extra="forbid")

    po_line_number: int = Field(ge=1)
    received_qty: StrictDecimal
    accepted_qty: StrictDecimal
    rejected_qty: StrictDecimal = Decimal("0")


class GoodsReceiptRecord(BaseModel):
    """Simulated ERP GRN record."""

    model_config = ConfigDict(extra="forbid")

    grn_number: str
    po_number: str
    received_date: date
    warehouse_code: str = "WH-MUM-01"
    lines: list[GoodsReceiptLineRecord]


class DatasetSampleRecord(BaseModel):
    """Metadata linking one generated PDF to its ground-truth annotation & scenario."""

    model_config = ConfigDict(extra="forbid")

    sample_id: str
    split: str
    scenario: ScenarioType
    template_name: str
    vendor_code: str
    vendor_tax_id: str
    pdf_path: str
    annotation_path: str
    pdf_sha256: str
    page_count: int = Field(ge=1)
    po_number: str | None = None
    duplicate_of_sample_id: str | None = None
    expected_validation_valid: bool = True
    expected_exception_codes: list[str] = Field(default_factory=list)


class SyntheticSplitManifest(BaseModel):
    """Reproducibility manifest for one generated split (`dev` or `golden_eval`)."""

    model_config = ConfigDict(extra="forbid")

    split: str
    seed: int
    vendor_codes: list[str]
    template_names: list[str]
    sample_count: int
    samples: list[DatasetSampleRecord]
