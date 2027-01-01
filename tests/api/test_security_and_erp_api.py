"""Security, RBAC, auto-wired P0 validation, and Mock ERP idempotency tests (M9)."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from invoice_intel.api.deps import get_storage
from invoice_intel.api.main import create_app
from invoice_intel.core.config import AppSettings, get_settings
from invoice_intel.datasets import generate_split
from invoice_intel.repositories import Base
from invoice_intel.repositories.db import get_db
from invoice_intel.security import redact_sensitive_dict
from invoice_intel.services.storage import LocalDocumentStorage


@pytest.fixture()
def secure_env(tmp_path: Path) -> tuple[TestClient, Path]:
    db_path = tmp_path / "m9.sqlite"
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
        default_organization_code="org-alpha",
        require_auth=True,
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
    generate_split(output_root=dataset_root, split="dev", seed=99)
    return TestClient(app), dataset_root


def _register(client: TestClient, org: str, email: str, role: str) -> str:
    res = client.post(
        "/api/v1/auth/register",
        json={
            "organization_code": org,
            "email": email,
            "full_name": f"{role} User",
            "password": "TestPassword!23",
            "role": role,
        },
    )
    assert res.status_code == 201, res.text
    return res.json()["access_token"]


def test_auth_tenant_isolation_rbac_and_mock_erp_idempotency(
    secure_env: tuple[TestClient, Path],
) -> None:
    client, dataset_root = secure_env

    # Unauthenticated request strictly rejected when require_auth=True
    assert client.get("/api/v1/invoices").status_code == 401

    approver_token = _register(client, "org-alpha", "cfo@alpha.local", "APPROVER")
    reviewer_token = _register(client, "org-alpha", "rev@alpha.local", "REVIEWER")
    other_org_token = _register(client, "org-beta", "cfo@beta.local", "APPROVER")

    auth_approver = {"Authorization": f"Bearer {approver_token}"}
    auth_reviewer = {"Authorization": f"Bearer {reviewer_token}"}
    auth_beta = {"Authorization": f"Bearer {other_org_token}"}

    # Verify /auth/me
    assert client.get("/api/v1/auth/me", headers=auth_approver).json()["role"] == "APPROVER"

    # P0 verification: DEV-003_incorrect_total.pdf MUST auto-flag HDR_004 on /extract!
    bad_pdf = next((dataset_root / "dev" / "pdfs").glob("*incorrect_total.pdf"))
    up = client.post(
        "/api/v1/invoices/upload",
        headers=auth_approver,
        files={"file": (bad_pdf.name, bad_pdf.read_bytes(), "application/pdf")},
    )
    assert up.status_code == 201
    inv_id = up.json()["invoice"]["id"]

    # Cross-tenant access blocked even with valid org-beta JWT
    assert client.get(f"/api/v1/invoices/{inv_id}", headers=auth_beta).status_code == 404

    assert client.post(f"/api/v1/invoices/{inv_id}/process", headers=auth_approver).status_code == 200
    ext = client.post(f"/api/v1/invoices/{inv_id}/extract", headers=auth_approver)
    assert ext.status_code == 200

    analysis = client.get(f"/api/v1/invoices/{inv_id}/analysis", headers=auth_approver).json()
    failed_codes = {v["rule_code"] for v in analysis["validation_results"] if not v["passed"]}
    assert "HDR_004" in failed_codes
    assert analysis["risk_level"] in {"HIGH", "CRITICAL"}

    # Cannot post unapproved invoice (409)
    assert (
        client.post(f"/api/v1/erp/invoices/{inv_id}/post", headers=auth_approver).status_code == 409
    )

    # Approve via authorized APPROVER (cannot spoof role from REVIEWER token!)
    review_detail = client.get(f"/api/v1/invoices/{inv_id}/reviews", headers=auth_approver).json()
    if review_detail["review_case"]["requires_dual_approval"]:
        client.post(
            f"/api/v1/invoices/{inv_id}/decisions",
            headers=auth_reviewer,
            json={"decision": "APPROVE", "actor_label": "SPOOF", "actor_role": "ADMIN"},
        )
    approved = client.post(
        f"/api/v1/invoices/{inv_id}/decisions",
        headers=auth_approver,
        json={"decision": "APPROVE", "actor_label": "cfo@alpha.local", "actor_role": "APPROVER"},
    )
    assert approved.status_code == 200
    assert approved.json()["invoice_status"] == "APPROVED"

    # REVIEWER cannot post to Mock ERP (403)
    assert (
        client.post(f"/api/v1/erp/invoices/{inv_id}/post", headers=auth_reviewer).status_code == 403
    )

    # Simulated failure preserves idempotency key for safe retry
    fail_post = client.post(
        f"/api/v1/erp/invoices/{inv_id}/post",
        headers=auth_approver,
        json={"simulate_failure": True},
    )
    assert fail_post.status_code == 200
    assert fail_post.json()["status"] == "POST_FAILED"
    idem_key = fail_post.json()["erp_posting_idempotency_key"]

    # Retry succeeds reusing same idempotency key
    ok_post = client.post(
        f"/api/v1/erp/invoices/{inv_id}/post",
        headers=auth_approver,
        json={"simulate_failure": False},
    )
    assert ok_post.status_code == 200
    assert ok_post.json()["status"] == "POSTED"
    assert ok_post.json()["erp_posting_idempotency_key"] == idem_key
    assert ok_post.json()["simulated"] is True
    ref_id = ok_post.json()["erp_reference_id"]

    # Repeat POST returns exact same reference idempotently (no duplicate posting!)
    replay = client.post(f"/api/v1/erp/invoices/{inv_id}/post", headers=auth_approver)
    assert replay.status_code == 200
    assert replay.json()["idempotent_replay"] is True
    assert replay.json()["erp_reference_id"] == ref_id

    # Real DB-backed dashboard KPIs reflect state
    dash = client.get("/api/v1/dashboard/summary", headers=auth_approver).json()
    assert dash["total_invoices"] == 1
    assert dash["posted"] == 1
    assert dash["financial_exceptions"] == 1


def test_log_redaction_masks_sensitive_fields() -> None:
    cleaned = redact_sensitive_dict(
        {
            "invoice_number": "INV-1",
            "password": "super-secret",
            "nested": {"access_token": "jwt.abc.def", "safe": "ok"},
        }
    )
    assert cleaned["invoice_number"] == "INV-1"
    assert cleaned["password"] == "***REDACTED***"
    assert cleaned["nested"]["access_token"] == "***REDACTED***"
    assert cleaned["nested"]["safe"] == "ok"
