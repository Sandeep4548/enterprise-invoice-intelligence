"""Multi-signal supplier invoice duplicate detection engine.

Combines SHA-256 content hashes, normalized invoice numbers, vendor identity,
amount/date proximity, and perceptual `dHash` page similarity.

Safety rule: NEVER automatically reject an invoice solely on approximate
similarity scores — always route duplicate candidates for human review.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from invoice_intel.document_processing.hashing import hamming_distance


class DuplicateClassification(StrEnum):
    """Tiered duplicate detection outcomes."""

    EXACT_DUPLICATE = "EXACT_DUPLICATE"
    LIKELY_DUPLICATE = "LIKELY_DUPLICATE"
    POSSIBLE_DUPLICATE = "POSSIBLE_DUPLICATE"
    NO_DUPLICATE_FOUND = "NO_DUPLICATE_FOUND"


class ExistingInvoiceFingerprint(BaseModel):
    """Minimal tenant-scoped invoice snapshot used for duplicate comparison."""

    model_config = ConfigDict(extra="forbid")

    invoice_id: str
    source_file_sha256: str | None = None
    vendor_tax_id: str | None = None
    vendor_code: str | None = None
    normalized_invoice_number: str
    grand_total: Decimal
    invoice_date: date
    currency: str = "INR"
    page_dhashes: list[str] = Field(default_factory=list)
    payment_status: str = "UNPAID"


class DuplicateCandidate(BaseModel):
    """Explainable duplicate match candidate with triggering signals."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    matched_invoice_id: str
    classification: DuplicateClassification
    similarity_score: Decimal
    signals: list[str]
    matched_payment_status: str
    requires_human_review: bool = True


class DuplicateDetectionResult(BaseModel):
    """Aggregated duplicate-check outcome for one invoice."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    classification: DuplicateClassification
    candidates: list[DuplicateCandidate]
    auto_reject: bool = False  # Enforced invariant: never auto-reject on similarity
    warnings: list[str] = Field(default_factory=list)


def _same_vendor(a: ExistingInvoiceFingerprint, b: ExistingInvoiceFingerprint) -> bool:
    if a.vendor_tax_id and b.vendor_tax_id:
        return a.vendor_tax_id.strip().upper() == b.vendor_tax_id.strip().upper()
    if a.vendor_code and b.vendor_code:
        return a.vendor_code.strip().upper() == b.vendor_code.strip().upper()
    return False


def _min_page_hamming(hashes_a: list[str], hashes_b: list[str]) -> int | None:
    if not hashes_a or not hashes_b:
        return None
    distances = [
        hamming_distance(hashes_a[0], hashes_b[0])
        for _ in [0]
        if len(hashes_a[0]) == len(hashes_b[0])
    ]
    return min(distances) if distances else None


def detect_duplicates(
    candidate: ExistingInvoiceFingerprint,
    history: list[ExistingInvoiceFingerprint],
    *,
    amount_tolerance: Decimal = Decimal("1.00"),
    date_window_days: int = 30,
    dhash_threshold: int = 6,
) -> DuplicateDetectionResult:
    """Compare a candidate invoice against prior tenant invoices."""
    matches: list[DuplicateCandidate] = []
    warnings: list[str] = []

    for prior in history:
        if prior.invoice_id == candidate.invoice_id:
            continue

        signals: list[str] = []
        same_vendor = _same_vendor(candidate, prior)
        same_sha = bool(
            candidate.source_file_sha256
            and prior.source_file_sha256
            and candidate.source_file_sha256.lower() == prior.source_file_sha256.lower()
        )
        same_norm_num = bool(
            candidate.normalized_invoice_number
            and prior.normalized_invoice_number
            and candidate.normalized_invoice_number == prior.normalized_invoice_number
        )
        same_currency = candidate.currency.upper() == prior.currency.upper()
        close_amount = same_currency and abs(candidate.grand_total - prior.grand_total) <= amount_tolerance
        day_diff = abs((candidate.invoice_date - prior.invoice_date).days)
        close_date = day_diff <= date_window_days
        p_dist = _min_page_hamming(candidate.page_dhashes, prior.page_dhashes)
        visual_match = p_dist is not None and p_dist <= dhash_threshold

        if same_sha:
            signals.append("EXACT_SHA256_MATCH")
        if same_vendor:
            signals.append("SAME_VENDOR")
        if same_norm_num:
            signals.append("SAME_NORMALIZED_INVOICE_NUMBER")
        if close_amount:
            signals.append("MATCHING_AMOUNT")
        if close_date:
            signals.append(f"WITHIN_{date_window_days}D_WINDOW({day_diff}d)")
        if visual_match:
            signals.append(f"VISUAL_DHASH_MATCH(dist={p_dist})")

        classification = DuplicateClassification.NO_DUPLICATE_FOUND
        score = Decimal("0.00")

        if same_sha:
            classification = DuplicateClassification.EXACT_DUPLICATE
            score = Decimal("1.00")
        elif same_vendor and same_norm_num:
            classification = DuplicateClassification.LIKELY_DUPLICATE
            score = Decimal("0.96") if close_amount else Decimal("0.88")
        elif same_vendor and close_amount and close_date and visual_match:
            classification = DuplicateClassification.LIKELY_DUPLICATE
            score = Decimal("0.85")
        elif (same_vendor and close_amount and close_date) or (visual_match and close_amount):
            classification = DuplicateClassification.POSSIBLE_DUPLICATE
            score = Decimal("0.72") if same_vendor else Decimal("0.68")
        elif visual_match:
            classification = DuplicateClassification.POSSIBLE_DUPLICATE
            score = Decimal("0.60")

        if classification != DuplicateClassification.NO_DUPLICATE_FOUND:
            if prior.payment_status.upper() in {"PAID", "POSTED", "APPROVED"}:
                warnings.append(
                    f"Matched invoice {prior.invoice_id} already has status={prior.payment_status}; "
                    "verify payment hold before proceeding."
                )
            matches.append(
                DuplicateCandidate(
                    matched_invoice_id=prior.invoice_id,
                    classification=classification,
                    similarity_score=score,
                    signals=signals,
                    matched_payment_status=prior.payment_status,
                )
            )

    rank = {
        DuplicateClassification.EXACT_DUPLICATE: 3,
        DuplicateClassification.LIKELY_DUPLICATE: 2,
        DuplicateClassification.POSSIBLE_DUPLICATE: 1,
        DuplicateClassification.NO_DUPLICATE_FOUND: 0,
    }
    matches.sort(key=lambda m: (rank[m.classification], m.similarity_score), reverse=True)
    overall = matches[0].classification if matches else DuplicateClassification.NO_DUPLICATE_FOUND

    return DuplicateDetectionResult(
        classification=overall,
        candidates=matches,
        auto_reject=False,
        warnings=warnings,
    )
