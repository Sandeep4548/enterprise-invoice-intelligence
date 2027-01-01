"""Duplicate detection and explainable 2-way / 3-way ERP reconciliation."""

from invoice_intel.matching.duplicates import (
    DuplicateCandidate,
    DuplicateClassification,
    DuplicateDetectionResult,
    ExistingInvoiceFingerprint,
    detect_duplicates,
)
from invoice_intel.matching.erp_matcher import (
    ERPMatchResult,
    LineMatchOutcome,
    MatchingTolerances,
    MatchStatus,
    MatchType,
    match_invoice_to_erp,
)

__all__ = [
    "DuplicateCandidate",
    "DuplicateClassification",
    "DuplicateDetectionResult",
    "ERPMatchResult",
    "ExistingInvoiceFingerprint",
    "LineMatchOutcome",
    "MatchStatus",
    "MatchType",
    "MatchingTolerances",
    "detect_duplicates",
    "match_invoice_to_erp",
]
