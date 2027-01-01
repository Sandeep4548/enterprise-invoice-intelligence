"""Unit, integration, and migration tests for Milestone 6 Financial Intelligence."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from invoice_intel.api.main import create_app
from invoice_intel.core.schemas.invoice import CanonicalInvoice
from invoice_intel.datasets import generate_all_splits
from invoice_intel.datasets.schemas import (
    GoodsReceiptRecord,
    PurchaseOrderRecord,
    ScenarioType,
    VendorRecord,
)
from invoice_intel.matching import (
    DuplicateClassification,
    ExistingInvoiceFingerprint,
    MatchStatus,
    MatchType,
    detect_duplicates,
    match_invoice_to_erp,
)
from invoice_intel.risk import (
    RecommendedAction,
    RiskCategory,
    assess_invoice_risk,
    verify_vendor_and_bank,
)
from invoice_intel.validation import EN16931_V1, get_validation_profile, validate_invoice


def test_duplicate_detection_tiers_and_no_auto_reject() -> None:
    base = ExistingInvoiceFingerprint(
        invoice_id="inv-1",
        source_file_sha256="aaa111",
        vendor_tax_id="27AABCV1001F1Z5",
        normalized_invoice_number="DEVV0126270001",
        grand_total=Decimal("10000.00"),
        invoice_date=date(2026, 12, 1),
        page_dhashes=["a0b1c2d3e4f50011"],
        payment_status="POSTED",
    )

    exact = detect_duplicates(
        base.model_copy(update={"invoice_id": "inv-2"}), [base]
    )
    assert exact.classification == DuplicateClassification.EXACT_DUPLICATE
    assert exact.auto_reject is False
    assert any("POSTED" in w for w in exact.warnings)

    norm = detect_duplicates(
        base.model_copy(update={"invoice_id": "inv-3", "source_file_sha256": "bbb222"}),
        [base],
    )
    assert norm.classification == DuplicateClassification.LIKELY_DUPLICATE
    assert norm.auto_reject is False

    # Same amount + same vendor + within date window, different inv number
    possible = detect_duplicates(
        base.model_copy(
            update={
                "invoice_id": "inv-4",
                "source_file_sha256": "ccc333",
                "normalized_invoice_number": "DIFFERENT999",
                "page_dhashes": ["0000000000000000"],
            }
        ),
        [base],
    )
    assert possible.classification == DuplicateClassification.POSSIBLE_DUPLICATE
    assert possible.auto_reject is False

    # Distinct legitimate invoice
    distinct = detect_duplicates(
        base.model_copy(
            update={
                "invoice_id": "inv-5",
                "source_file_sha256": "ddd444",
                "normalized_invoice_number": "DEVV0126270099",
                "grand_total": Decimal("88888.00"),
                "page_dhashes": ["0000000000000000"],
            }
        ),
        [base],
    )
    assert distinct.classification == DuplicateClassification.NO_DUPLICATE_FOUND


def test_full_scenario_matrix_on_dev_and_golden_splits(tmp_path: Path) -> None:
    dev, golden = generate_all_splits(output_root=tmp_path, dev_seed=303, golden_seed=404)

    for manifest in (dev, golden):
        split_dir = tmp_path / manifest.split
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
        for sample in manifest.samples:
            inv = CanonicalInvoice.model_validate_json(
                (tmp_path / sample.annotation_path).read_text(encoding="utf-8")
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
            )
            dups = detect_duplicates(cand, history)
            vendor_check = verify_vendor_and_bank(inv, vendors)
            erp = match_invoice_to_erp(
                inv, pos, grns, vendors=vendors, match_type=MatchType.THREE_WAY
            )
            risk = assess_invoice_risk(
                validation=validation,
                duplicates=dups,
                erp_match=erp,
                vendor_check=vendor_check,
            )
            history.append(cand)

            expected = set(sample.expected_exception_codes)
            assert expected.issubset(set(risk.exception_codes)), (
                f"{sample.sample_id} ({sample.scenario}): expected {expected}, got {risk.exception_codes}"
            )

            if sample.scenario == ScenarioType.PARTIAL_DELIVERY:
                assert erp.overall_status == MatchStatus.MATCHED
                assert len(erp.grn_numbers) == 2
            if sample.scenario == ScenarioType.BANK_ACCOUNT_CHANGE:
                assert risk.risk_category == RiskCategory.CRITICAL
                assert risk.recommended_action == RecommendedAction.HOLD_SECURITY_REVIEW
                assert risk.requires_dual_approval is True
            if sample.scenario == ScenarioType.EXACT_DUPLICATE:
                assert risk.recommended_action == RecommendedAction.HOLD_DUPLICATE_REVIEW


def test_en16931_profile_registered_and_isolated() -> None:
    prof = get_validation_profile("EN16931-v1")
    assert prof == EN16931_V1
    assert prof.enforce_gstin_format is False
    assert prof.default_currency == "EUR"


def test_analyze_api_endpoint_and_alembic_0003_roundtrip(tmp_path: Path) -> None:
    dev, _ = generate_all_splits(output_root=tmp_path / "syn", dev_seed=77, golden_seed=88)
    syn_dir = tmp_path / "syn" / "dev"
    sample = next(s for s in dev.samples if s.scenario == ScenarioType.BANK_ACCOUNT_CHANGE)
    inv_json = json.loads((tmp_path / "syn" / sample.annotation_path).read_text(encoding="utf-8"))
    vendors = json.loads((syn_dir / "erp" / "vendors.json").read_text(encoding="utf-8"))
    pos = json.loads((syn_dir / "erp" / "purchase_orders.json").read_text(encoding="utf-8"))
    grns = json.loads((syn_dir / "erp" / "goods_receipts.json").read_text(encoding="utf-8"))

    client = TestClient(create_app())
    res = client.post(
        "/api/v1/intelligence/analyze",
        json={
            "invoice": inv_json,
            "vendors": vendors,
            "purchase_orders": pos,
            "goods_receipts": grns,
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["vendor_check"]["bank_account_changed"] is True
    assert body["risk"]["risk_category"] == "CRITICAL"
    assert body["risk"]["requires_dual_approval"] is True

    # Alembic 0001 -> 0002 -> 0003 -> 0002 -> 0003 roundtrip
    db_file = tmp_path / "alembic_m6.sqlite"
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_file}")
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0002_extraction_tables")
    command.upgrade(cfg, "head")
