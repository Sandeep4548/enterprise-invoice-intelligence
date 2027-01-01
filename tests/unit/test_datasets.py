"""Unit tests for Milestone 4 synthetic AP generator, leakage checks, and dataset CLI."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from invoice_intel.core.schemas.invoice import CanonicalInvoice
from invoice_intel.datasets import generate_all_splits, validate_dataset_splits
from invoice_intel.datasets.schemas import ScenarioType
from invoice_intel.document_processing.pypdfium2_processor import PyPDFium2Processor


def test_generates_disjoint_reproducible_splits_covering_all_scenarios(tmp_path: Path) -> None:
    root_a = tmp_path / "run_a"
    root_b = tmp_path / "run_b"

    dev_a, golden_a = generate_all_splits(output_root=root_a, dev_seed=111, golden_seed=222)
    dev_b, _ = generate_all_splits(output_root=root_b, dev_seed=111, golden_seed=222)

    assert dev_a.sample_count == len(ScenarioType)
    assert golden_a.sample_count == len(ScenarioType)
    assert {s.scenario for s in dev_a.samples} == set(ScenarioType)
    assert {s.vendor_code for s in dev_a.samples}.isdisjoint(
        {s.vendor_code for s in golden_a.samples}
    )
    assert set(dev_a.template_names).isdisjoint(set(golden_a.template_names))

    # Same seed produces identical invoice numbers & annotations
    ann_a = (root_a / dev_a.samples[0].annotation_path).read_text(encoding="utf-8")
    ann_b = (root_b / dev_b.samples[0].annotation_path).read_text(encoding="utf-8")
    assert ann_a == ann_b

    # Quality gate passes with zero leakage and expected validation outcomes
    report = validate_dataset_splits(root_a)
    assert report.passed is True, report.errors
    assert report.vendor_overlap == []
    assert report.template_overlap == []

    # Verify duplicate scenario pairs behave as intended
    exact_dup = next(s for s in dev_a.samples if s.scenario == ScenarioType.EXACT_DUPLICATE)
    norm_dup = next(s for s in dev_a.samples if s.scenario == ScenarioType.NORM_DUPLICATE)
    orig = next(s for s in dev_a.samples if s.sample_id == exact_dup.duplicate_of_sample_id)
    assert exact_dup.pdf_sha256 == orig.pdf_sha256
    assert norm_dup.pdf_sha256 != orig.pdf_sha256

    # Verify multipage PDF actually parses as >= 2 pages in M3 PyPDFium2Processor
    mp = next(s for s in dev_a.samples if s.scenario == ScenarioType.MULTIPAGE_TABLE)
    parsed = PyPDFium2Processor().process(
        document_id=mp.sample_id,
        organization_id="demo-org-in",
        content=(root_a / mp.pdf_path).read_bytes(),
        mime_type="application/pdf",
    )
    assert parsed.page_count >= 2

    # Verify annotation round-trips strictly into CanonicalInvoice
    inv = CanonicalInvoice.model_validate_json(ann_a)
    assert inv.currency == "INR"


def test_quality_check_catches_vendor_and_template_leakage(tmp_path: Path) -> None:
    dev, golden = generate_all_splits(output_root=tmp_path)
    # Inject vendor overlap into golden manifest
    leaked = golden.model_copy(
        update={
            "vendor_codes": [*golden.vendor_codes, dev.vendor_codes[0]],
            "template_names": [dev.template_names[0]],
        }
    )
    (tmp_path / "golden_eval" / "manifest.json").write_text(
        leaked.model_dump_json(indent=2), encoding="utf-8"
    )
    report = validate_dataset_splits(tmp_path)
    assert report.passed is False
    assert dev.vendor_codes[0] in report.vendor_overlap
    assert dev.template_names[0] in report.template_overlap


def test_download_datasets_script_dry_run_exits_zero() -> None:
    script_path = Path("scripts/download_datasets.py")
    spec = importlib.util.spec_from_file_location("download_datasets", script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    import sys

    sys.modules["download_datasets"] = mod
    spec.loader.exec_module(mod)
    assert mod.main(["--dataset", "fatura", "--dry-run"]) == 0
