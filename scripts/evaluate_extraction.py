"""Reproducible CLI evaluation of extraction adapters on dev and golden_eval splits."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from invoice_intel.core.schemas.invoice import CanonicalInvoice
from invoice_intel.datasets.schemas import SyntheticSplitManifest
from invoice_intel.document_processing.pypdfium2_processor import PyPDFium2Processor
from invoice_intel.extraction.evaluator import evaluate_extraction_pair, summarize_evaluation
from invoice_intel.extraction.factory import build_extraction_adapter


def evaluate_split(
    *,
    dataset_root: Path,
    split: str,
    provider: str,
) -> dict[str, object]:
    manifest_path = dataset_root / split / "manifest.json"
    manifest = SyntheticSplitManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
    processor = PyPDFium2Processor()
    adapter = build_extraction_adapter(provider)

    results = []
    for sample in manifest.samples:
        pdf_bytes = (dataset_root / sample.pdf_path).read_bytes()
        doc = processor.process(
            document_id=sample.sample_id,
            organization_id="demo-org-in",
            content=pdf_bytes,
            mime_type="application/pdf",
            render_dpi=120,
        )
        output = adapter.extract(
            doc,
            organization_id="demo-org-in",
            jurisdiction_profile="IN-GST-v1",
            default_currency="INR",
        )
        truth = CanonicalInvoice.model_validate_json(
            (dataset_root / sample.annotation_path).read_text(encoding="utf-8")
        )
        results.append(
            evaluate_extraction_pair(
                sample_id=sample.sample_id,
                predicted=output.invoice,
                ground_truth=truth,
            )
        )

    report = summarize_evaluation(
        split=split,
        adapter=f"{adapter.name}:{adapter.version}",
        results=results,
    )
    return report.model_dump()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate invoice extraction accuracy.")
    parser.add_argument("--dataset-root", type=Path, default=Path("data/synthetic"))
    parser.add_argument("--provider", default="rule_baseline")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("docs/evaluation/m5_rule_baseline_eval.json"),
    )
    args = parser.parse_args(argv)

    summary = {
        "dev": evaluate_split(dataset_root=args.dataset_root, split="dev", provider=args.provider),
        "golden_eval": evaluate_split(
            dataset_root=args.dataset_root, split="golden_eval", provider=args.provider
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    for split_name in ("dev", "golden_eval"):
        data = summary[split_name]
        print(f"\n=== {split_name.upper()} ({data['adapter']}, n={data['sample_count']}) ===")
        for field, acc in data["field_accuracy"].items():
            print(f"  {field:<24} {acc * 100:6.2f}%")
        print(f"  {'line_item_f1':<24} {data['mean_line_item_f1'] * 100:6.2f}%")
        print(f"  {'evidence_coverage':<24} {data['mean_evidence_coverage'] * 100:6.2f}%")
    print(f"\nSaved evaluation report to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
