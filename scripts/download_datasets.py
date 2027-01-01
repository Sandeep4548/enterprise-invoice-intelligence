"""Safe, opt-in helper for verifying and recording public invoice datasets.

By default runs in `--dry-run` mode and NEVER downloads large archives
automatically. Large public datasets should live on D:\\invoice_intel_data
(206 GB free) rather than C:\\ (64 GB free) and be processed on Kaggle/Colab.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class DatasetEntry:
    name: str
    url: str
    license: str
    requires_portal_acceptance: bool
    notes: str


REGISTRY: dict[str, DatasetEntry] = {
    "fatura": DatasetEntry(
        name="FATURA",
        url="https://zenodo.org/record/8261508",
        license="CC BY 4.0",
        requires_portal_acceptance=False,
        notes="10k synthetic invoice images across 50 layouts (DOI 10.5281/zenodo.10371464). Use a small subset on Kaggle/Colab.",
    ),
    "cord-v2": DatasetEntry(
        name="CORD-v2",
        url="https://huggingface.co/datasets/naver-clova-ix/cord-v2",
        license="CC BY 4.0",
        requires_portal_acceptance=False,
        notes="Real scanned receipts with line-item JSON. Load via Kaggle/Colab `datasets` library in streaming mode.",
    ),
    "docile": DatasetEntry(
        name="DocILE",
        url="https://docile.rossum.ai/",
        license="Code: MIT; Dataset: official portal terms",
        requires_portal_acceptance=True,
        notes="Accept license terms on docile.rossum.ai before downloading. Do not redistribute raw files.",
    ),
    "sroie": DatasetEntry(
        name="SROIE (ICDAR 2019)",
        url="https://rrc.cvc.uab.es/?ch=13",
        license="CC BY 4.0",
        requires_portal_acceptance=False,
        notes="Noisy scanned receipts for OCR robustness checks.",
    ),
}


def compute_file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def check_disk_free_gb(target_dir: Path) -> float:
    probe = target_dir if target_dir.exists() else target_dir.anchor or "."
    usage = shutil.disk_usage(probe)
    return round(usage.free / (1024**3), 2)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Inspect and verify public invoice datasets.")
    parser.add_argument(
        "--dataset",
        choices=["all", *sorted(REGISTRY)],
        default="all",
        help="Dataset entry to inspect.",
    )
    parser.add_argument(
        "--target-dir",
        type=Path,
        default=Path(r"D:\invoice_intel_data"),
        help="Recommended destination directory for public archives.",
    )
    parser.add_argument(
        "--verify-file",
        type=Path,
        default=None,
        help="Compute SHA-256 checksum of an already-downloaded archive file.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=True,
        help="Print manifest details without downloading (safe default).",
    )
    args = parser.parse_args(argv)

    if args.verify_file is not None:
        if not args.verify_file.is_file():
            print(f"ERROR: file not found: {args.verify_file}")
            return 1
        print(f"SHA-256 ({args.verify_file.name}): {compute_file_sha256(args.verify_file)}")
        return 0

    selected = list(REGISTRY.values()) if args.dataset == "all" else [REGISTRY[args.dataset]]
    print(f"Target directory: {args.target_dir} (free: {check_disk_free_gb(args.target_dir)} GB)")
    if str(args.target_dir).upper().startswith("C:"):
        print("WARNING: C: has limited free space; prefer D:\\invoice_intel_data for large datasets.")
    print("\n--- Public Dataset Manifest (NO automatic downloads performed) ---")
    for entry in selected:
        gate = "YES (accept terms on portal)" if entry.requires_portal_acceptance else "No"
        print(f"\n[{entry.name}]")
        print(f"  URL:            {entry.url}")
        print(f"  License:        {entry.license}")
        print(f"  Portal Gate:    {gate}")
        print(f"  Notes:          {entry.notes}")
    print("\nDry-run complete. Record download date & SHA-256 in docs/requirements/DATASET_MANIFEST.md.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
