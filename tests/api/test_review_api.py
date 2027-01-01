"""API and migration tests for Milestone 8 human review, dual-control & page images."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from invoice_intel.api.deps import get_storage
from invoice_intel.api.main import create_app
from invoice_intel.core.config import AppSettings, get_settings
from invoice_intel.datasets import generate_split
from invoice_intel.repositories import Base
from invoice_intel.repositories.db import get_db
from invoice_intel.services.storage import LocalDocumentStorage


@pytest.fixture()
def review_env(tmp_path: Path) -> tuple[TestClient, Path]:
    db_path = tmp_path / "review.sqlite"
    engine = create_engine(
        f"sqlite:///{db_path}", connect_args={"check_same_thread": False}, future=True
    )
    Base.metadata.create_all(engine)
    session_local = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    storage = LocalDocumentStorage(tmp_path / "storage")
    settings = AppSettings(
        app_env="test",
        storage_root=tmp_path / "storage",
        max_upload_size_mb=5,
        doc_max_pages=10,
        doc_render_dpi=110,
        default_organization_code="demo-org-in",
    )

    app = create_app()

    def _override_db() -> Generator[Session, None, None]:
        db = session_local()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_storage] = lambda: storage
    app.dependency_overrides[get_settings] = lambda: settings

    dataset_root = tmp_path / "syn"
    generate_split(output_root=dataset_root, split="dev", seed=808)
    return TestClient(app), dataset_root


def test_dual_control_bank_change_field_override_and_page_image(
    review_env: tuple[TestClient, Path],
) -> None:
    client, dataset_root = review_env
    pdf = next((dataset_root / "dev" / "pdfs").glob("*bank_account_change.pdf"))

    up = client.post(
        "/api/v1/invoices/upload",
        files={"file": (pdf.name, pdf.read_bytes(), "application/pdf")},
    )
    inv_id = up.json()["invoice"]["id"]
    assert client.post(f"/api/v1/invoices/{inv_id}/process").status_code == 200
    assert client.post(f"/api/v1/invoices/{inv_id}/extract").status_code == 200

    # Render page 1 PNG for evidence overlay viewer
    img_res = client.get(f"/api/v1/invoices/{inv_id}/pages/1/image")
    assert img_res.status_code == 200
    assert img_res.headers["content-type"] == "image/png"
    assert img_res.content.startswith(b"\x89PNG")

    # Open CRITICAL dual-approval review case
    case_res = client.post(
        f"/api/v1/invoices/{inv_id}/review-cases",
        json={
            "risk_category": "CRITICAL",
            "exception_codes": ["BANK_ACCOUNT_CHANGED"],
            "recommended_action": "HOLD_SECURITY_REVIEW",
            "requires_dual_approval": True,
        },
    )
    assert case_res.status_code == 200
    assert case_res.json()["requires_dual_approval"] is True

    # Reviewer cannot edit sensitive bank field (403)
    blocked_edit = client.patch(
        f"/api/v1/invoices/{inv_id}/fields",
        json={
            "field_path": "payment.ifsc_or_bic",
            "new_value": "HDFC0001001",
            "reason": "Reverting after call",
            "actor_label": "rev1@demo",
            "actor_role": "REVIEWER",
        },
    )
    assert blocked_edit.status_code == 403

    # Reviewer can edit normal field (audited!)
    ok_edit = client.patch(
        f"/api/v1/invoices/{inv_id}/fields",
        json={
            "field_path": "invoice_number",
            "new_value": "CORRECTED-001",
            "reason": "Fixed OCR hyphen",
            "actor_label": "rev1@demo",
            "actor_role": "REVIEWER",
        },
    )
    assert ok_edit.status_code == 200
    assert ok_edit.json()["is_reviewer_override"] is True

    # First sign-off by reviewer keeps case awaiting 2nd privileged approval
    first = client.post(
        f"/api/v1/invoices/{inv_id}/decisions",
        json={
            "decision": "APPROVE",
            "comment": "Verified PO and invoice items",
            "actor_label": "rev1@demo",
            "actor_role": "REVIEWER",
        },
    )
    assert first.status_code == 200
    assert first.json()["dual_approval_satisfied"] is False
    assert first.json()["invoice_status"] != "APPROVED"

    # Same user trying to self-approve twice is blocked (403)
    self_dup = client.post(
        f"/api/v1/invoices/{inv_id}/decisions",
        json={
            "decision": "APPROVE",
            "actor_label": "rev1@demo",
            "actor_role": "APPROVER",
        },
    )
    assert self_dup.status_code == 403

    # Second distinct privileged APPROVER completes dual approval -> APPROVED!
    second = client.post(
        f"/api/v1/invoices/{inv_id}/decisions",
        json={
            "decision": "BANK_CHANGE_APPROVE",
            "comment": "Confirmed bank change via callback",
            "actor_label": "cfo@demo",
            "actor_role": "APPROVER",
        },
    )
    assert second.status_code == 200
    assert second.json()["dual_approval_satisfied"] is True
    assert second.json()["invoice_status"] == "APPROVED"

    queue = client.get("/api/v1/review/queue")
    assert queue.status_code == 200
    assert len(queue.json()) == 1


def test_alembic_upgrade_0005_all_23_tables_roundtrip(tmp_path: Path) -> None:
    db_file = tmp_path / "alembic_m8.sqlite"
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_file}")
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0004_rag_tables")
    command.upgrade(cfg, "head")


def test_review_state_guards_prevent_premature_and_post_approval_decisions(
    review_env: tuple[TestClient, Path],
) -> None:
    client, dataset_root = review_env
    pdf = next((dataset_root / "dev" / "pdfs").glob("*normal_intra_state.pdf"))
    up = client.post(
        "/api/v1/invoices/upload",
        files={"file": (pdf.name, pdf.read_bytes(), "application/pdf")},
    )
    inv_id = up.json()["invoice"]["id"]

    # Bug 1 regression: premature decision on UPLOADED must fail cleanly with 409
    premature = client.post(
        f"/api/v1/invoices/{inv_id}/decisions",
        json={
            "decision": "ESCALATE",
            "actor_label": "rev@demo",
            "actor_role": "APPROVER",
        },
    )
    assert premature.status_code == 409
    assert client.get(f"/api/v1/invoices/{inv_id}/reviews").json()["review_case"] is None

    # Process & extract -> VALIDATING
    assert client.post(f"/api/v1/invoices/{inv_id}/process").status_code == 200
    assert client.post(f"/api/v1/invoices/{inv_id}/extract").status_code == 200

    # Approve cleanly -> APPROVED
    approved = client.post(
        f"/api/v1/invoices/{inv_id}/decisions",
        json={
            "decision": "APPROVE",
            "actor_label": "cfo@demo",
            "actor_role": "APPROVER",
        },
    )
    assert approved.status_code == 200
    assert approved.json()["invoice_status"] == "APPROVED"

    # Bug 2 regression: cannot escalate or re-decide an already-APPROVED invoice
    after_approved = client.post(
        f"/api/v1/invoices/{inv_id}/decisions",
        json={
            "decision": "ESCALATE",
            "actor_label": "cfo@demo",
            "actor_role": "APPROVER",
        },
    )
    assert after_approved.status_code == 409
    assert client.get(f"/api/v1/invoices/{inv_id}/reviews").json()["review_case"]["status"] == "APPROVED"


def test_existing_case_on_validating_invoice_transitions_cleanly_on_approve(
    review_env: tuple[TestClient, Path],
) -> None:
    client, dataset_root = review_env
    pdf = next((dataset_root / "dev" / "pdfs").glob("*gst_rate_variation.pdf"))
    up = client.post(
        "/api/v1/invoices/upload",
        files={"file": (pdf.name, pdf.read_bytes(), "application/pdf")},
    )
    inv_id = up.json()["invoice"]["id"]

    # Simulate legacy premature case opened while UPLOADED (same state as DEV-V04)
    assert (
        client.post(
            f"/api/v1/invoices/{inv_id}/review-cases",
            json={"risk_category": "MEDIUM", "exception_codes": []},
        ).status_code
        == 200
    )
    assert client.post(f"/api/v1/invoices/{inv_id}/process").status_code == 200
    assert client.post(f"/api/v1/invoices/{inv_id}/extract").status_code == 200

    # Approve must auto-transition VALIDATING -> IN_REVIEW -> READY_FOR_APPROVAL -> APPROVED
    res = client.post(
        f"/api/v1/invoices/{inv_id}/decisions",
        json={
            "decision": "APPROVE",
            "actor_label": "cfo@demo",
            "actor_role": "APPROVER",
        },
    )
    assert res.status_code == 200
    assert res.json()["invoice_status"] == "APPROVED"
    assert res.json()["review_case"]["status"] == "APPROVED"

