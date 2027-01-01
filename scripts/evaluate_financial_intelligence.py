"""Evaluate M6 financial intelligence (validation, dedup, ERP match, bank, risk) on synthetic splits."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from invoice_intel.core.schemas.invoice import CanonicalInvoice
from invoice_intel.datasets.schemas import (
    GoodsReceiptRecord,
    PurchaseOrderRecord,
    SyntheticSplitManifest,
    VendorRecord,
)
from invoice_intel.matching import (
    ExistingInvoiceFingerprint,
    MatchType,
    detect_duplicates,
    match_invoice_to_erp,
)
from invoice_intel.risk import assess_invoice_risk, verify_vendor_and_bank
from invoice_intel.validation import validate_invoice


def evaluate_split(dataset_root: Path, split: str) -> tuple[int, int, list[str]]:
    split_dir = dataset_root / split
    manifest = SyntheticSplitManifest.model_validate_json(
        (split_dir / "manifest.json").read_text(encoding="utf-8")
    )
    vendors = [
        VendorRecord.model_validate(v)
        for v in json.loads((split_dir / "erp" / "vendors.json").read_text(encoding="utf-8"))
    ]
    pos = [
        PurchaseOrderRecord.model_validate(p)
        for p in json.loads((split_dir / "erp" / "purchase_orders.json").read_text(encoding="utf-8"))
    ]
    grns = [
        GoodsReceiptRecord.model_validate(g)
        for g in json.loads((split_dir / "erp" / "goods_receipts.json").read_text(encoding="utf-8"))
    ]

    history: list[ExistingInvoiceFingerprint] = []
    passed = 0
    failures: list[str] = []

    for sample in manifest.samples:
        inv = CanonicalInvoice.model_validate_json(
            (dataset_root / sample.annotation_path).read_text(encoding="utf-8")
        )
        validation = validate_invoice(inv, reference_date=date(2027, 1, 1))
        cand = ExistingInvoiceFingerprint(
            invoice_id=sample.sample_id,
            source_file_sha256=sample.pdf_sha256,
            vendor_tax_id=inv.seller.tax_id,
            vendor_code=inv.seller.vendor_code,
            normalized_invoice_number=inv.normalize_invoice_number(),
            grand_total=inv.totals.grand_total,
            invoice_date=inv.invoice_date,
            currency=inv.currency,
            payment_status="POSTED" if sample.scenario.value == "NORMAL_INTRA_STATE" else "UNPAID",
        )
        dups = detect_duplicates(cand, history)
        vendor_check = verify_vendor_and_bank(inv, vendors)
        erp_match = match_invoice_to_erp(
            inv, pos, grns, vendors=vendors, match_type=MatchType.THREE_WAY
        )
        risk = assess_invoice_risk(
            validation=validation,
            duplicates=dups,
            erp_match=erp_match,
            vendor_check=vendor_check,
        )
        history.append(cand)

        expected = set(sample.expected_exception_codes)
        actual = set(risk.exception_codes)
        # Advisory TAX_003 is legitimate when document-level discounts/freight adjust taxable total.
        blocking_or_non_advisory = actual - {"TAX_003"} if sample.scenario.value == "DISCOUNT_AND_FREIGHT" else actual
        if expected.issubset(actual) and (
            bool(expected)
            or risk.risk_category.value == "LOW"
            or (sample.scenario.value == "DISCOUNT_AND_FREIGHT" and not blocking_or_non_advisory)
        ):
            passed += 1
        else:
            failures.append(
                f"{sample.sample_id} ({sample.scenario.value}): expected={sorted(expected)}, "
                f"actual={sorted(actual)}, risk={risk.risk_category.value}"
            )

    return passed, len(manifest.samples), failures


def main() -> int:
    root = Path("data/synthetic")
    exit_code = 0
    for split in ("dev", "golden_eval"):
        passed, total, failures = evaluate_split(root, split)
        print(f"{split.upper()}: {passed}/{total} scenarios matched expected exceptions & risk")
        for msg in failures:
            print(f"  MISS: {msg}")
            exit_code = 1
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
