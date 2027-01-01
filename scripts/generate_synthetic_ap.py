"""CLI wrapper generating reproducible India-first synthetic AP splits."""

from __future__ import annotations

import argparse
from pathlib import Path

from invoice_intel.datasets import generate_all_splits, validate_dataset_splits


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate synthetic India-first invoice PDFs and matching mock ERP records."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("data/synthetic"),
        help="Output directory root (defaults to git-ignored data/synthetic).",
    )
    parser.add_argument("--dev-seed", type=int, default=202701)
    parser.add_argument("--golden-seed", type=int, default=909901)
    args = parser.parse_args(argv)

    dev, golden = generate_all_splits(
        output_root=args.output_dir,
        dev_seed=args.dev_seed,
        golden_seed=args.golden_seed,
    )
    report = validate_dataset_splits(args.output_dir)
    print(f"Generated dev split:         {dev.sample_count} samples ({len(dev.vendor_codes)} vendors, templates={dev.template_names})")
    print(f"Generated golden_eval split: {golden.sample_count} samples ({len(golden.vendor_codes)} vendors, templates={golden.template_names})")
    print(f"Quality check passed:        {report.passed}")
    if report.errors:
        for err in report.errors:
            print(f"  ERROR: {err}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
