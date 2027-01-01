"""Transparent rule-based risk & decision engine.

Important: `rule_points` is a deterministic, human-auditable additive score
(0–100) for exception triage — it is NOT a calibrated probability of fraud.
"""

from __future__ import annotations

from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from invoice_intel.core.schemas.validation import ValidationReport
from invoice_intel.matching.duplicates import DuplicateClassification, DuplicateDetectionResult
from invoice_intel.matching.erp_matcher import ERPMatchResult
from invoice_intel.risk.vendor_check import VendorCheckResult


class RiskCategory(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class RecommendedAction(StrEnum):
    AUTO_ROUTE_APPROVAL = "AUTO_ROUTE_APPROVAL"
    HUMAN_REVIEW = "HUMAN_REVIEW"
    ESCALATE_FINANCE_LEAD = "ESCALATE_FINANCE_LEAD"
    HOLD_DUPLICATE_REVIEW = "HOLD_DUPLICATE_REVIEW"
    HOLD_SECURITY_REVIEW = "HOLD_SECURITY_REVIEW"


class RiskAssessment(BaseModel):
    """Explainable decision outcome combining deterministic intelligence checks."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    risk_category: RiskCategory
    rule_points: int = Field(ge=0, le=100)
    exception_codes: list[str]
    reasons: list[str]
    recommended_action: RecommendedAction
    requires_dual_approval: bool


def assess_invoice_risk(
    *,
    validation: ValidationReport,
    duplicates: DuplicateDetectionResult,
    erp_match: ERPMatchResult,
    vendor_check: VendorCheckResult,
    evidence_coverage: Decimal = Decimal("1"),
) -> RiskAssessment:
    """Aggregate independent deterministic checks into an auditable risk decision."""
    points = 0
    codes: list[str] = []
    reasons: list[str] = []
    requires_dual = False

    # 1. Financial validation findings
    for issue in validation.failed_issues:
        if issue.severity.value in ("ERROR", "CRITICAL"):
            points += 35
            codes.append(issue.rule_code)
            reasons.append(f"[{issue.rule_code}] {issue.message}")
        elif issue.severity.value == "WARNING":
            points += 10
            codes.append(issue.rule_code)
            reasons.append(f"[{issue.rule_code}] {issue.message}")

    # 2. Vendor & bank-account security checks
    if vendor_check.bank_account_changed:
        points += 60
        requires_dual = True
        codes.extend(vendor_check.exception_codes)
        reasons.extend(vendor_check.reasons)
    elif vendor_check.exception_codes:
        points += 30
        codes.extend(vendor_check.exception_codes)
        reasons.extend(vendor_check.reasons)

    # 3. Duplicate findings (never auto-reject!)
    if duplicates.classification == DuplicateClassification.EXACT_DUPLICATE:
        points += 55
        codes.append("DUP_EXACT")
        reasons.append("Exact SHA-256 duplicate detected; route for human duplicate confirmation.")
    elif duplicates.classification == DuplicateClassification.LIKELY_DUPLICATE:
        points += 40
        codes.append("DUP_NORMALIZED")
        reasons.append("Likely duplicate invoice detected; human review required.")
    elif duplicates.classification == DuplicateClassification.POSSIBLE_DUPLICATE:
        points += 20
        codes.append("DUP_POSSIBLE")
        reasons.append("Possible duplicate candidate found; verify before approval.")

    # 4. ERP 2W/3W matching discrepancies
    for code in erp_match.exception_codes:
        codes.append(code)
        if code in {"SUPPLIER_MISMATCH", "CURRENCY_MISMATCH"}:
            points += 45
            requires_dual = True
        elif code in {"PO_PRICE_VARIANCE", "GRN_QTY_SHORTAGE"}:
            points += 30
        else:
            points += 25
    if erp_match.exception_codes:
        reasons.append(erp_match.summary)

    # 5. Low evidence coverage advisory
    if evidence_coverage < Decimal("0.8"):
        points += 20
        codes.append("LOW_EVIDENCE_COVERAGE")
        reasons.append(
            f"Extraction evidence coverage is {evidence_coverage:.0%} (< 80% threshold)."
        )

    capped_points = min(100, points)
    dedup_codes = list(dict.fromkeys(codes))

    if vendor_check.bank_account_changed or "SUPPLIER_MISMATCH" in dedup_codes:
        category = RiskCategory.CRITICAL
        action = RecommendedAction.HOLD_SECURITY_REVIEW
        requires_dual = True
    elif duplicates.classification in (
        DuplicateClassification.EXACT_DUPLICATE,
        DuplicateClassification.LIKELY_DUPLICATE,
    ):
        category = RiskCategory.HIGH
        action = RecommendedAction.HOLD_DUPLICATE_REVIEW
    elif capped_points >= 60:
        category = RiskCategory.CRITICAL
        action = RecommendedAction.ESCALATE_FINANCE_LEAD
        requires_dual = True
    elif capped_points >= 30:
        category = RiskCategory.HIGH
        action = RecommendedAction.HUMAN_REVIEW
    elif capped_points >= 10:
        category = RiskCategory.MEDIUM
        action = RecommendedAction.HUMAN_REVIEW
    else:
        category = RiskCategory.LOW
        action = RecommendedAction.AUTO_ROUTE_APPROVAL

    return RiskAssessment(
        risk_category=category,
        rule_points=capped_points,
        exception_codes=dedup_codes,
        reasons=reasons,
        recommended_action=action,
        requires_dual_approval=requires_dual,
    )
