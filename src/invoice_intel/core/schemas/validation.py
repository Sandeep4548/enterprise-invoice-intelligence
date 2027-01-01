"""Schemas for deterministic financial validation results."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class ValidationSeverity(StrEnum):
    """Severity levels for deterministic validation findings."""

    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


class ValidationIssue(BaseModel):
    """Single rule evaluation outcome from a validation profile."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    rule_code: str = Field(min_length=1)
    severity: ValidationSeverity
    passed: bool
    message: str
    field_path: str | None = None
    expected_value: str | None = None
    actual_value: str | None = None
    difference_value: str | None = None


class ValidationReport(BaseModel):
    """Aggregated deterministic validation output for one invoice."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    invoice_number: str
    document_id: str
    profile_id: str
    profile_version: str
    currency: str
    is_valid: bool
    issues: list[ValidationIssue]

    @property
    def failed_issues(self) -> list[ValidationIssue]:
        """All checks that did not pass."""
        return [issue for issue in self.issues if not issue.passed]

    @property
    def error_count(self) -> int:
        """Count of failed ERROR and CRITICAL checks."""
        return sum(
            1
            for issue in self.issues
            if not issue.passed
            and issue.severity in (ValidationSeverity.ERROR, ValidationSeverity.CRITICAL)
        )

    @property
    def warning_count(self) -> int:
        """Count of failed WARNING checks."""
        return sum(
            1
            for issue in self.issues
            if not issue.passed and issue.severity == ValidationSeverity.WARNING
        )
