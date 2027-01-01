"""Checkpointed cloud notebook template for VLM invoice extraction experiments.

Run ONLY on Kaggle Free / Google Colab Free GPU runtimes (never locally on 8 GB RAM).
Produces a JSON dictionary mapping `document_id` -> `CanonicalInvoice`-compatible dict,
directly consumable by `invoice_intel.extraction.CloudVLMImportAdapter`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def load_checkpoint(path: Path) -> dict[str, dict[str, Any]]:
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Checkpoint must be a JSON object mapping document_id -> dict.")
    return data


def save_checkpoint(path: Path, predictions: dict[str, dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(predictions, indent=2), encoding="utf-8")
    tmp.replace(path)


def run_batch_template(
    *,
    sample_ids: list[str],
    checkpoint_path: Path,
    checkpoint_every: int = 4,
) -> dict[str, dict[str, Any]]:
    """Restartable batch loop skeleton skipping already-checkpointed samples."""
    predictions = load_checkpoint(checkpoint_path)
    processed_since_save = 0

    for doc_id in sample_ids:
        if doc_id in predictions:
            print(f"[skip] {doc_id} already checkpointed")
            continue
        # Replace this placeholder inside the cloud notebook after verifying model license & VRAM.
        print(f"[todo] Run cloud VLM inference for {doc_id} and assign structured dict.")
        processed_since_save += 1
        if processed_since_save >= checkpoint_every:
            save_checkpoint(checkpoint_path, predictions)
            processed_since_save = 0

    save_checkpoint(checkpoint_path, predictions)
    return predictions


if __name__ == "__main__":
    print("Cloud notebook template ready. Execute inside Kaggle/Colab Free with checkpointing.")
