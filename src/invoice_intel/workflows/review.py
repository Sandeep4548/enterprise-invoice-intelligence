"""Human review queue, audited field edits, and dual-control approval workflow.

Sensitive changes — especially supplier bank-account changes or CRITICAL risk
cases — strictly require two distinct authorized sign-offs before transitioning
an invoice to `APPROVED`.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from invoice_intel.core.config import AppSettings
from invoice_intel.core.exceptions import InvalidStatusTransitionError, InvoiceIntelError
from invoice_intel.core.schemas.intake import InvoiceStatus
from invoice_intel.repositories.invoice_repo import InvoiceRepository
from invoice_intel.repositories.models import ApprovalEvent, Invoice, InvoiceField, ReviewCase


class AuthorizationError(InvoiceIntelError):
    """Raised when an actor lacks role permission or violates dual-control separation."""


class ApprovalDecision(StrEnum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"
    ESCALATE = "ESCALATE"
    REQUEST_INFO = "REQUEST_INFO"
    BANK_CHANGE_APPROVE = "BANK_CHANGE_APPROVE"


class ReviewCaseCreateRequest(BaseModel):
    risk_category: str = "MEDIUM"
    exception_codes: list[str] = Field(default_factory=list)
    recommended_action: str = "HUMAN_REVIEW"
    requires_dual_approval: bool = False
    priority: str = "NORMAL"


class FieldOverrideRequest(BaseModel):
    field_path: str = Field(min_length=1, max_length=120)
    new_value: str
    reason: str = Field(min_length=2, max_length=500)
    actor_label: str = "reviewer@demo"
    actor_role: str = "REVIEWER"


class ApprovalDecisionRequest(BaseModel):
    decision: ApprovalDecision
    comment: str | None = None
    actor_label: str = Field(min_length=1, max_length=128)
    actor_role: str = Field(min_length=1, max_length=32)


class ReviewCaseResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    invoice_id: uuid.UUID
    priority: str
    risk_category: str
    exception_codes_json: list[str]
    recommended_action: str
    status: str
    requires_dual_approval: bool
    opened_at: datetime
    closed_at: datetime | None = None


class ApprovalEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    review_case_id: uuid.UUID
    invoice_id: uuid.UUID
    actor_label: str
    actor_role: str
    decision: str
    comment: str | None = None
    snapshot_hash: str
    created_at: datetime


class ReviewDetailResponse(BaseModel):
    invoice_id: uuid.UUID
    invoice_status: str
    review_case: ReviewCaseResponse | None = None
    approval_events: list[ApprovalEventResponse] = []
    dual_approval_satisfied: bool = True


_PRIVILEGED_ROLES = frozenset({"APPROVER", "ADMIN"})
_REVIEW_ROLES = frozenset({"REVIEWER", "APPROVER", "ADMIN"})
_PRE_REVIEW_TRANSITIONABLE = frozenset(
    {
        InvoiceStatus.VALIDATING.value,
        InvoiceStatus.MATCHING.value,
        InvoiceStatus.RISK_SCORING.value,
        InvoiceStatus.DUPLICATE_EXACT.value,
        InvoiceStatus.FAILED_PROCESSING.value,
        InvoiceStatus.POST_FAILED.value,
    }
)
_TERMINAL_INVOICE_STATUSES = frozenset(
    {
        InvoiceStatus.APPROVED.value,
        InvoiceStatus.REJECTED.value,
        InvoiceStatus.POSTED.value,
    }
)
_NOT_READY_FOR_REVIEW_STATUSES = frozenset(
    {
        InvoiceStatus.UPLOADED.value,
        InvoiceStatus.PROCESSING_DOC.value,
        InvoiceStatus.EXTRACTING.value,
    }
)


def _compute_snapshot_hash(invoice: Invoice, fields: list[InvoiceField]) -> str:
    payload = {
        "invoice_id": str(invoice.id),
        "invoice_number": invoice.invoice_number,
        "grand_total": str(invoice.grand_total_amount),
        "status": invoice.status,
        "fields": sorted(
            (f.field_path, f.normalized_value or "", f.is_reviewer_override) for f in fields
        ),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


class ReviewWorkflowService:
    """Tenant-scoped human review orchestration with dual-control & audit trail."""

    def __init__(self, *, session: Session, settings: AppSettings) -> None:
        self._session = session
        self._repo = InvoiceRepository(session)
        self._settings = settings

    def _org(self, org_code: str):
        return self._repo.get_or_create_organization(
            org_code,
            default_currency=self._settings.default_currency,
            validation_profile=self._settings.default_jurisdiction_profile,
        )

    def _get_latest_case(
        self, org_id: uuid.UUID, invoice_id: uuid.UUID
    ) -> ReviewCase | None:
        stmt = (
            select(ReviewCase)
            .where(
                ReviewCase.organization_id == org_id,
                ReviewCase.invoice_id == invoice_id,
            )
            .order_by(ReviewCase.opened_at.desc())
            .limit(1)
        )
        return self._session.scalar(stmt)

    def open_or_refresh_case(
        self,
        *,
        organization_code: str,
        invoice_id: uuid.UUID,
        payload: ReviewCaseCreateRequest,
    ) -> ReviewCase:
        org = self._org(organization_code)
        invoice = self._repo.get_invoice_by_id(org.id, invoice_id)

        case = self._get_latest_case(org.id, invoice.id)
        requires_dual = payload.requires_dual_approval or (
            payload.risk_category.upper() == "CRITICAL"
            or "BANK_ACCOUNT_CHANGED" in payload.exception_codes
        )
        if case is None:
            case = ReviewCase(
                organization_id=org.id,
                invoice_id=invoice.id,
                priority=payload.priority.upper(),
                risk_category=payload.risk_category.upper(),
                exception_codes_json=payload.exception_codes,
                recommended_action=payload.recommended_action,
                status="OPEN",
                requires_dual_approval=requires_dual,
            )
            self._session.add(case)
        else:
            case.priority = payload.priority.upper()
            case.risk_category = payload.risk_category.upper()
            case.exception_codes_json = payload.exception_codes
            case.recommended_action = payload.recommended_action
            case.requires_dual_approval = case.requires_dual_approval or requires_dual
            if case.status == "CLOSED":
                case.status = "OPEN"

        # Bring invoice into reviewable status cleanly when coming from processing/extraction/validation
        if invoice.status in _PRE_REVIEW_TRANSITIONABLE:
            self._repo.transition_status(
                organization_id=org.id,
                invoice_id=invoice.id,
                target_status=InvoiceStatus.IN_REVIEW,
                reason="Opened human review case.",
            )
        invoice.risk_level = payload.risk_category.upper()
        self._session.commit()
        self._session.refresh(case)
        return case

    def override_field(
        self,
        *,
        organization_code: str,
        invoice_id: uuid.UUID,
        payload: FieldOverrideRequest,
    ) -> InvoiceField:
        org = self._org(organization_code)
        invoice = self._repo.get_invoice_by_id(org.id, invoice_id)
        role = payload.actor_role.strip().upper()
        if role not in _REVIEW_ROLES:
            raise AuthorizationError(f"Role {role!r} cannot edit invoice fields.")

        is_bank_field = payload.field_path.startswith("payment.")
        if is_bank_field and role not in _PRIVILEGED_ROLES:
            raise AuthorizationError(
                "Editing supplier bank/payment fields requires APPROVER or ADMIN role."
            )

        stmt = select(InvoiceField).where(
            InvoiceField.organization_id == org.id,
            InvoiceField.invoice_id == invoice.id,
            InvoiceField.field_path == payload.field_path,
        )
        field = self._session.scalar(stmt)
        old_val = field.normalized_value if field is not None else None
        if field is None:
            field = InvoiceField(
                organization_id=org.id,
                invoice_id=invoice.id,
                field_path=payload.field_path,
                raw_value=payload.new_value,
                normalized_value=payload.new_value,
                extraction_method="MANUAL_REVIEW",
                is_reviewer_override=True,
            )
            self._session.add(field)
        else:
            field.normalized_value = payload.new_value
            field.is_reviewer_override = True

        # Escalate to dual approval if a bank/payment field is edited manually.
        if is_bank_field:
            case = self._get_latest_case(org.id, invoice.id)
            if case is not None:
                case.requires_dual_approval = True
                if "BANK_ACCOUNT_CHANGED" not in case.exception_codes_json:
                    case.exception_codes_json = [*case.exception_codes_json, "BANK_ACCOUNT_CHANGED"]

        self._repo.record_audit_event(
            organization_id=org.id,
            entity_type="INVOICE",
            entity_id=invoice.id,
            event_type="FIELD_OVERRIDDEN",
            actor_type="USER",
            payload_json={
                "field_path": payload.field_path,
                "old_value": old_val,
                "new_value": payload.new_value,
                "actor_label": payload.actor_label,
                "actor_role": role,
                "reason": payload.reason,
                "sensitive_bank_edit": is_bank_field,
            },
        )
        self._session.commit()
        self._session.refresh(field)
        return field

    def submit_decision(
        self,
        *,
        organization_code: str,
        invoice_id: uuid.UUID,
        payload: ApprovalDecisionRequest,
    ) -> ReviewDetailResponse:
        org = self._org(organization_code)
        invoice = self._repo.get_invoice_by_id(org.id, invoice_id)
        role = payload.actor_role.strip().upper()
        if role not in _REVIEW_ROLES:
            raise AuthorizationError(f"Role {role!r} is not authorized to submit review decisions.")

        if invoice.status in _TERMINAL_INVOICE_STATUSES:
            raise InvalidStatusTransitionError(
                f"Invoice is already in final status {invoice.status}; further review decisions are locked."
            )
        if invoice.status in _NOT_READY_FOR_REVIEW_STATUSES:
            raise InvalidStatusTransitionError(
                f"Invoice status is {invoice.status}; run Process PDF and Extract Fields before submitting a review decision."
            )

        case = self._get_latest_case(org.id, invoice.id)
        if case is None:
            case = self.open_or_refresh_case(
                organization_code=organization_code,
                invoice_id=invoice.id,
                payload=ReviewCaseCreateRequest(),
            )
            invoice = self._repo.get_invoice_by_id(org.id, invoice.id)
        elif invoice.status in _PRE_REVIEW_TRANSITIONABLE:
            # Handle cases opened earlier before extraction finished.
            self._repo.transition_status(
                organization_id=org.id,
                invoice_id=invoice.id,
                target_status=InvoiceStatus.IN_REVIEW,
                reason="Moved invoice into IN_REVIEW before applying decision.",
            )

        fields, _, _ = self._repo.get_extracted_artifacts(org.id, invoice.id)
        snap_hash = _compute_snapshot_hash(invoice, fields)

        existing_events = list(
            self._session.scalars(
                select(ApprovalEvent)
                .where(
                    ApprovalEvent.organization_id == org.id,
                    ApprovalEvent.review_case_id == case.id,
                )
                .order_by(ApprovalEvent.created_at.asc())
            ).all()
        )
        approvers_so_far = {
            ev.actor_label.lower()
            for ev in existing_events
            if ev.decision in {
                ApprovalDecision.APPROVE.value,
                ApprovalDecision.BANK_CHANGE_APPROVE.value,
            }
        }

        decision = payload.decision
        if decision == ApprovalDecision.BANK_CHANGE_APPROVE and role not in _PRIVILEGED_ROLES:
            raise AuthorizationError("BANK_CHANGE_APPROVE requires APPROVER or ADMIN role.")

        if decision in {ApprovalDecision.APPROVE, ApprovalDecision.BANK_CHANGE_APPROVE}:
            if case.requires_dual_approval and payload.actor_label.lower() in approvers_so_far:
                raise AuthorizationError(
                    "Dual approval violation: the same user cannot provide both required sign-offs."
                )

            event = ApprovalEvent(
                organization_id=org.id,
                review_case_id=case.id,
                invoice_id=invoice.id,
                actor_label=payload.actor_label,
                actor_role=role,
                decision=decision.value,
                comment=payload.comment,
                snapshot_hash=snap_hash,
            )
            self._session.add(event)
            self._session.flush()

            distinct_approvals = approvers_so_far | {payload.actor_label.lower()}
            has_privileged = (role in _PRIVILEGED_ROLES) or any(
                ev.actor_role in _PRIVILEGED_ROLES
                for ev in existing_events
                if ev.decision
                in {ApprovalDecision.APPROVE.value, ApprovalDecision.BANK_CHANGE_APPROVE.value}
            )
            dual_ok = (not case.requires_dual_approval) or (
                len(distinct_approvals) >= 2 and has_privileged
            )

            if dual_ok:
                if invoice.status == InvoiceStatus.IN_REVIEW.value:
                    self._repo.transition_status(
                        organization_id=org.id,
                        invoice_id=invoice.id,
                        target_status=InvoiceStatus.READY_FOR_APPROVAL,
                        reason="Review cleared; proceeding to final approval.",
                    )
                if invoice.status == InvoiceStatus.READY_FOR_APPROVAL.value:
                    self._repo.transition_status(
                        organization_id=org.id,
                        invoice_id=invoice.id,
                        target_status=InvoiceStatus.APPROVED,
                        reason=f"Approved by {payload.actor_label} ({role}).",
                    )
                else:
                    raise InvalidStatusTransitionError(
                        f"Invoice status {invoice.status} cannot transition to APPROVED."
                    )
                case.status = "APPROVED"
                case.closed_at = datetime.now(UTC)
            else:
                if invoice.status == InvoiceStatus.IN_REVIEW.value:
                    self._repo.transition_status(
                        organization_id=org.id,
                        invoice_id=invoice.id,
                        target_status=InvoiceStatus.READY_FOR_APPROVAL,
                        reason="First approval recorded; awaiting second privileged sign-off.",
                    )
                case.status = "ESCALATED"

        elif decision == ApprovalDecision.REJECT:
            event = ApprovalEvent(
                organization_id=org.id,
                review_case_id=case.id,
                invoice_id=invoice.id,
                actor_label=payload.actor_label,
                actor_role=role,
                decision=decision.value,
                comment=payload.comment,
                snapshot_hash=snap_hash,
            )
            self._session.add(event)
            if invoice.status in {
                InvoiceStatus.FAILED_PROCESSING.value,
                InvoiceStatus.POST_FAILED.value,
            }:
                self._repo.transition_status(
                    organization_id=org.id,
                    invoice_id=invoice.id,
                    target_status=InvoiceStatus.IN_REVIEW,
                    reason="Moved failed invoice to IN_REVIEW before rejection.",
                )
            self._repo.transition_status(
                organization_id=org.id,
                invoice_id=invoice.id,
                target_status=InvoiceStatus.REJECTED,
                reason=payload.comment or f"Rejected by {payload.actor_label}.",
            )
            case.status = "REJECTED"
            case.closed_at = datetime.now(UTC)

        else:  # ESCALATE / REQUEST_INFO
            event = ApprovalEvent(
                organization_id=org.id,
                review_case_id=case.id,
                invoice_id=invoice.id,
                actor_label=payload.actor_label,
                actor_role=role,
                decision=decision.value,
                comment=payload.comment,
                snapshot_hash=snap_hash,
            )
            self._session.add(event)
            case.status = "ESCALATED" if decision == ApprovalDecision.ESCALATE else "IN_REVIEW"

        self._repo.record_audit_event(
            organization_id=org.id,
            entity_type="INVOICE",
            entity_id=invoice.id,
            event_type=f"DECISION_{decision.value}",
            actor_type="USER",
            payload_json={
                "actor_label": payload.actor_label,
                "actor_role": role,
                "decision": decision.value,
                "snapshot_hash": snap_hash,
                "comment": payload.comment,
            },
        )
        self._session.commit()
        return self.get_review_detail(organization_code=organization_code, invoice_id=invoice.id)

    def get_review_detail(
        self, *, organization_code: str, invoice_id: uuid.UUID
    ) -> ReviewDetailResponse:
        org = self._org(organization_code)
        invoice = self._repo.get_invoice_by_id(org.id, invoice_id)
        case = self._get_latest_case(org.id, invoice.id)
        if case is None:
            return ReviewDetailResponse(
                invoice_id=invoice.id,
                invoice_status=invoice.status,
                review_case=None,
                approval_events=[],
                dual_approval_satisfied=True,
            )
        events = list(
            self._session.scalars(
                select(ApprovalEvent)
                .where(
                    ApprovalEvent.organization_id == org.id,
                    ApprovalEvent.review_case_id == case.id,
                )
                .order_by(ApprovalEvent.created_at.asc())
            ).all()
        )
        distinct_approvers = {
            ev.actor_label.lower()
            for ev in events
            if ev.decision
            in {ApprovalDecision.APPROVE.value, ApprovalDecision.BANK_CHANGE_APPROVE.value}
        }
        has_priv = any(
            ev.actor_role in _PRIVILEGED_ROLES
            for ev in events
            if ev.decision
            in {ApprovalDecision.APPROVE.value, ApprovalDecision.BANK_CHANGE_APPROVE.value}
        )
        dual_ok = (not case.requires_dual_approval) or (len(distinct_approvers) >= 2 and has_priv)
        return ReviewDetailResponse(
            invoice_id=invoice.id,
            invoice_status=invoice.status,
            review_case=ReviewCaseResponse.model_validate(case),
            approval_events=[ApprovalEventResponse.model_validate(ev) for ev in events],
            dual_approval_satisfied=dual_ok,
        )

    def list_queue(self, *, organization_code: str) -> list[ReviewCase]:
        org = self._org(organization_code)
        stmt = (
            select(ReviewCase)
            .where(ReviewCase.organization_id == org.id)
            .order_by(ReviewCase.opened_at.desc())
        )
        return list(self._session.scalars(stmt).all())
