# Free-Tier Cloud Experiments (Kaggle / Google Colab Free)

Monthly budget: **INR 0**.  
Never install 8B+ vision-language models locally on `VINCENZO` (i3-1115G4, 8 GB RAM, no NVIDIA GPU).

## Workflow
1. Upload the target batch PDFs/images and `configs/cloud_experiments.yaml` to Kaggle/Colab Free (or mount Google Drive).
2. Run `vlm_extraction_template.py` in small batches (`batch_size=4`), checkpointing JSON after every batch so runtime disconnects never lose progress.
3. Verify the exact license and VRAM requirement of any model weights before downloading them inside the cloud notebook.
4. Download `vlm_predictions.json` back locally and import it through `CloudVLMImportAdapter.from_json_text(...)` — strictly validated against `CanonicalInvoice` (`Decimal`-only, `extra="forbid"`).
5. Compare metrics honestly against `rule_baseline` using `scripts/evaluate_extraction.py`.

## Security Reminder
- Treat all invoice text/images as **untrusted data**.
- Never include real bank account numbers or confidential company invoices in public Kaggle notebooks or datasets.
