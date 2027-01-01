"""Honest, reproducible extraction accuracy and evidence-coverage evaluator."""

from __future__ import annotations

from collections import Counter
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from invoice_intel.core.schemas.invoice import CanonicalInvoice

REQUIRED_EVIDENCE_FIELDS: tuple[str, ...] = (
    "invoice_number",
    "invoice_date",
    "seller.tax_id",
    "totals.taxable_total",
    "totals.tax_total",
    "totals.grand_total",
    "totals.amount_due",
)


class SampleEvalResult(BaseModel):
    """Per-document extraction comparison against ground truth."""

    model_config = ConfigDict(frozen=True)

    sample_id: str
    field_matches: dict[str, bool]
    line_item_f1: float
    evidence_coverage: float
    mismatches: dict[str, str]


class ExtractionEvalReport(BaseModel):
    """Aggregate reproducible metrics across an evaluation split."""

    model_config = ConfigDict(frozen=True)

    split: str
    adapter: str
    sample_count: int
    field_accuracy: dict[str, float]
    mean_line_item_f1: float
    mean_evidence_coverage: float
    samples: list[SampleEvalResult]


def _line_signature(inv: CanonicalInvoice) -> Counter[tuple[str, Decimal]]:
    return Counter(
        ((item.hsn_sac_code or item.description.strip().lower()), item.taxable_amount.quantize(Decimal("0.01")))
        for item in inv.line_items
    )


def _compute_line_item_f1(pred: CanonicalInvoice, truth: CanonicalInvoice) -> float:
    if not truth.line_items and not pred.line_items:
        return 1.0
    if not truth.line_items or not pred.line_items:
        return 0.0
    pred_sig = _line_signature(pred)
    truth_sig = _line_signature(truth)
    matched = sum((pred_sig & truth_sig).values())
    precision = matched / len(pred.line_items)
    recall = matched / len(truth.line_items)
    if precision + recall == 0:
        return 0.0
    return round(2 * precision * recall / (precision + recall), 4)


def _decimal_eq(a: Decimal, b: Decimal, tol: Decimal = Decimal("0.01")) -> bool:
    return abs(a - b) <= tol


def evaluate_extraction_pair(
    *,
    sample_id: str,
    predicted: CanonicalInvoice,
    ground_truth: CanonicalInvoice,
) -> SampleEvalResult:
    """Compare one predicted `CanonicalInvoice` against its ground-truth record."""
    checks: dict[str, tuple[bool, str]] = {
        "invoice_number": (
            predicted.normalize_invoice_number() == ground_truth.normalize_invoice_number(),
            f"pred={predicted.invoice_number!r} vs gt={ground_truth.invoice_number!r}",
        ),
        "invoice_date": (
            predicted.invoice_date == ground_truth.invoice_date,
            f"pred={predicted.invoice_date} vs gt={ground_truth.invoice_date}",
        ),
        "seller.tax_id": (
            (predicted.seller.tax_id or "") == (ground_truth.seller.tax_id or ""),
            f"pred={predicted.seller.tax_id!r} vs gt={ground_truth.seller.tax_id!r}",
        ),
        "buyer.tax_id": (
            (predicted.buyer.tax_id or "") == (ground_truth.buyer.tax_id or ""),
            f"pred={predicted.buyer.tax_id!r} vs gt={ground_truth.buyer.tax_id!r}",
        ),
        "currency": (
            predicted.currency == ground_truth.currency,
            f"pred={predicted.currency!r} vs gt={ground_truth.currency!r}",
        ),
        "po_references": (
            sorted(predicted.po_references) == sorted(ground_truth.po_references),
            f"pred={predicted.po_references} vs gt={ground_truth.po_references}",
        ),
        "totals.taxable_total": (
            _decimal_eq(predicted.totals.taxable_total, ground_truth.totals.taxable_total),
            f"pred={predicted.totals.taxable_total} vs gt={ground_truth.totals.taxable_total}",
        ),
        "totals.tax_total": (
            _decimal_eq(predicted.totals.tax_total, ground_truth.totals.tax_total),
            f"pred={predicted.totals.tax_total} vs gt={ground_truth.totals.tax_total}",
        ),
        "totals.grand_total": (
            _decimal_eq(predicted.totals.grand_total, ground_truth.totals.grand_total),
            f"pred={predicted.totals.grand_total} vs gt={ground_truth.totals.grand_total}",
        ),
        "totals.amount_due": (
            _decimal_eq(predicted.totals.amount_due, ground_truth.totals.amount_due),
            f"pred={predicted.totals.amount_due} vs gt={ground_truth.totals.amount_due}",
        ),
    }

    matches = {k: ok for k, (ok, _) in checks.items()}
    mismatches = {k: detail for k, (ok, detail) in checks.items() if not ok}
    f1 = _compute_line_item_f1(predicted, ground_truth)
    ev_cov = float(predicted.evidence_coverage(list(REQUIRED_EVIDENCE_FIELDS)))

    return SampleEvalResult(
        sample_id=sample_id,
        field_matches=matches,
        line_item_f1=f1,
        evidence_coverage=round(ev_cov, 4),
        mismatches=mismatches,
    )


def summarize_evaluation(
    *,
    split: str,
    adapter: str,
    results: list[SampleEvalResult],
) -> ExtractionEvalReport:
    """Aggregate per-sample results into honest split-level accuracy metrics."""
    n = len(results)
    if n == 0:
        return ExtractionEvalReport(
            split=split,
            adapter=adapter,
            sample_count=0,
            field_accuracy={},
            mean_line_item_f1=0.0,
            mean_evidence_coverage=0.0,
            samples=[],
        )
    keys = list(results[0].field_matches.keys())
    field_acc = {
        key: round(sum(1 for r in results if r.field_matches[key]) / n, 4) for key in keys
    }
    return ExtractionEvalReport(
        split=split,
        adapter=adapter,
        sample_count=n,
        field_accuracy=field_acc,
        mean_line_item_f1=round(sum(r.line_item_f1 for r in results) / n, 4),
        mean_evidence_coverage=round(sum(r.evidence_coverage for r in results) / n, 4),
        samples=results,
    )
