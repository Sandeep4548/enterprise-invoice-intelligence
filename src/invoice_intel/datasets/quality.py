"""Automated dataset quality, checksum, and leakage validation."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from invoice_intel.core.schemas.invoice import CanonicalInvoice
from invoice_intel.datasets.schemas import ScenarioType, SyntheticSplitManifest
from invoice_intel.validation import validate_invoice


@dataclass
class QualityReport:
    """Summary of dataset integrity and split-leakage checks."""

    passed: bool
    dev_sample_count: int
    golden_sample_count: int
    vendor_overlap: list[str] = field(default_factory=list)
    template_overlap: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_dataset_splits(
    output_root: Path,
    *,
    reference_date: date | None = None,
) -> QualityReport:
    """Validate `dev` and `golden_eval` manifests for zero leakage and accounting accuracy."""
    ref_date = reference_date or date(2027, 1, 1)
    dev_path = output_root / "dev" / "manifest.json"
    golden_path = output_root / "golden_eval" / "manifest.json"
    errors: list[str] = []

    if not dev_path.is_file() or not golden_path.is_file():
        return QualityReport(
            passed=False,
            dev_sample_count=0,
            golden_sample_count=0,
            errors=["Missing dev/manifest.json or golden_eval/manifest.json."],
        )

    dev = SyntheticSplitManifest.model_validate_json(dev_path.read_text(encoding="utf-8"))
    golden = SyntheticSplitManifest.model_validate_json(golden_path.read_text(encoding="utf-8"))

    vendor_overlap = sorted(
        (set(dev.vendor_codes) & set(golden.vendor_codes))
        | (
            {s.vendor_tax_id for s in dev.samples}
            & {s.vendor_tax_id for s in golden.samples}
        )
    )
    template_overlap = sorted(set(dev.template_names) & set(golden.template_names))

    if vendor_overlap:
        errors.append(f"Vendor leakage detected across splits: {vendor_overlap}")
    if template_overlap:
        errors.append(f"Template leakage detected across splits: {template_overlap}")

    for manifest in (dev, golden):
        for sample in manifest.samples:
            pdf_file = output_root / sample.pdf_path
            ann_file = output_root / sample.annotation_path
            if not pdf_file.is_file():
                errors.append(f"Missing PDF for {sample.sample_id}: {sample.pdf_path}")
                continue
            if _sha256_file(pdf_file) != sample.pdf_sha256:
                errors.append(f"SHA-256 mismatch for {sample.sample_id}: {sample.pdf_path}")
            if not ann_file.is_file():
                errors.append(f"Missing annotation for {sample.sample_id}")
                continue

            invoice = CanonicalInvoice.model_validate_json(ann_file.read_text(encoding="utf-8"))
            report = validate_invoice(invoice, reference_date=ref_date)

            if sample.expected_validation_valid and not report.is_valid:
                failed = [i.rule_code for i in report.failed_issues]
                errors.append(
                    f"Expected valid invoice for {sample.sample_id} ({sample.scenario.value}), "
                    f"but failed validation rules: {failed}"
                )
            if sample.scenario == ScenarioType.INCORRECT_TOTAL:
                failed = {i.rule_code for i in report.failed_issues}
                if "HDR_004" not in failed:
                    errors.append(
                        f"INCORRECT_TOTAL sample {sample.sample_id} did not trigger HDR_004."
                    )
            if sample.scenario == ScenarioType.MULTIPAGE_TABLE and sample.page_count < 2:
                errors.append(
                    f"MULTIPAGE_TABLE sample {sample.sample_id} must span >= 2 pages, got {sample.page_count}."
                )

    return QualityReport(
        passed=not errors,
        dev_sample_count=dev.sample_count,
        golden_sample_count=golden.sample_count,
        vendor_overlap=vendor_overlap,
        template_overlap=template_overlap,
        errors=errors,
    )
