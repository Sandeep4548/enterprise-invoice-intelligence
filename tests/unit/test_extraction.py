"""Unit tests for Milestone 5 extraction adapters, rule baseline, and evaluator."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from invoice_intel.core.exceptions import ConfigurationError, SchemaValidationError
from invoice_intel.core.schemas.invoice import CanonicalInvoice
from invoice_intel.datasets import generate_all_splits
from invoice_intel.datasets.schemas import ScenarioType
from invoice_intel.document_processing.pypdfium2_processor import PyPDFium2Processor
from invoice_intel.extraction import (
    CloudVLMImportAdapter,
    RuleBaselineExtractor,
    build_extraction_adapter,
)
from invoice_intel.extraction.evaluator import evaluate_extraction_pair, summarize_evaluation


def test_rule_baseline_extracts_fields_lines_and_bbox_evidence(tmp_path: Path) -> None:
    dev, golden = generate_all_splits(output_root=tmp_path, dev_seed=7, golden_seed=9)
    processor = PyPDFium2Processor()
    extractor = RuleBaselineExtractor()

    for sample in (
        next(s for s in dev.samples if s.scenario == ScenarioType.NORMAL_INTRA_STATE),
        next(s for s in golden.samples if s.scenario == ScenarioType.MULTIPAGE_TABLE),
    ):
        doc = processor.process(
            document_id=sample.sample_id,
            organization_id="demo-org-in",
            content=(tmp_path / sample.pdf_path).read_bytes(),
            mime_type="application/pdf",
            render_dpi=120,
        )
        output = extractor.extract(doc, organization_id="demo-org-in")
        truth = CanonicalInvoice.model_validate_json(
            (tmp_path / sample.annotation_path).read_text(encoding="utf-8")
        )
        ev = evaluate_extraction_pair(
            sample_id=sample.sample_id,
            predicted=output.invoice,
            ground_truth=truth,
        )
        assert ev.field_matches["invoice_number"] is True, ev.mismatches
        assert ev.field_matches["invoice_date"] is True, ev.mismatches
        assert ev.field_matches["seller.tax_id"] is True, ev.mismatches
        assert ev.field_matches["totals.grand_total"] is True, ev.mismatches
        assert ev.line_item_f1 >= 0.9, f"{sample.sample_id} F1={ev.line_item_f1}"
        assert ev.evidence_coverage == 1.0

    # Verify aggregate summary math
    summary = summarize_evaluation(split="smoke", adapter="rule_baseline:1.0.0", results=[ev])
    assert summary.sample_count == 1
    assert summary.mean_evidence_coverage == 1.0


def test_cloud_vlm_import_adapter_validates_strict_decimal_contract(tmp_path: Path) -> None:
    dev, _ = generate_all_splits(output_root=tmp_path, dev_seed=1, golden_seed=2)
    sample = dev.samples[0]
    doc = PyPDFium2Processor().process(
        document_id=sample.sample_id,
        organization_id="demo-org-in",
        content=(tmp_path / sample.pdf_path).read_bytes(),
        mime_type="application/pdf",
        render_dpi=120,
    )
    truth_dict = json.loads((tmp_path / sample.annotation_path).read_text(encoding="utf-8"))

    # Valid import works
    adapter = CloudVLMImportAdapter.from_json_text(json.dumps({sample.sample_id: truth_dict}))
    out = adapter.extract(doc, organization_id="demo-org-in")
    assert out.invoice.invoice_number == truth_dict["invoice_number"]

    # Rejects floating-point numbers from a sloppy VLM JSON output
    bad_dict = dict(truth_dict)
    bad_dict["totals"] = dict(truth_dict["totals"], grand_total=1234.56)
    bad_adapter = CloudVLMImportAdapter(predictions_by_doc_id={sample.sample_id: bad_dict})
    with pytest.raises(SchemaValidationError, match="CanonicalInvoice"):
        bad_adapter.extract(doc, organization_id="demo-org-in")

    # Rejects missing doc id
    with pytest.raises(SchemaValidationError, match="No cloud VLM prediction"):
        CloudVLMImportAdapter().extract(doc, organization_id="demo-org-in")


def test_extraction_factory_rejects_unknown_provider() -> None:
    assert isinstance(build_extraction_adapter("rule_baseline"), RuleBaselineExtractor)
    with pytest.raises(ConfigurationError):
        build_extraction_adapter("unknown_llm")
