"""API and integration tests for Milestone 2 invoice intake endpoints & migrations."""

from __future__ import annotations

import uuid
from collections.abc import Generator
from pathlib import Path
from unittest.mock import patch

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from invoice_intel.api.deps import get_storage
from invoice_intel.api.main import create_app
from invoice_intel.core.config import AppSettings, get_settings
from invoice_intel.core.exceptions import InvalidStatusTransitionError
from invoice_intel.core.schemas.intake import InvoiceStatus
from invoice_intel.repositories import Base
from invoice_intel.repositories.db import get_db
from invoice_intel.repositories.invoice_repo import InvoiceRepository
from invoice_intel.services.storage import LocalDocumentStorage

PDF_A = b"%PDF-1.7\n%Invoice A synthetic bytes\n%%EOF\n"
PDF_B = b"%PDF-1.7\n%Invoice B synthetic bytes\n%%EOF\n"
PNG_BYTES = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01"


@pytest.fixture()
def test_env(tmp_path: Path) -> tuple[TestClient, sessionmaker[Session], LocalDocumentStorage]:
    db_path = tmp_path / "test_intake.sqlite"
    engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    Base.metadata.create_all(engine)
    session_local = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    storage = LocalDocumentStorage(tmp_path / "storage")
    settings = AppSettings(
        app_env="test",
        storage_root=tmp_path / "storage",
        max_upload_size_mb=1,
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

    return TestClient(app), session_local, storage


def test_health_endpoint_reports_unconfigured_db_safely(
    test_env: tuple[TestClient, sessionmaker[Session], LocalDocumentStorage],
) -> None:
    client, _, _ = test_env
    with patch("invoice_intel.api.main.check_db_connection", return_value="unconfigured"):
        res = client.get("/health")
    assert res.status_code == 200
    body = res.json()
    assert body["app_env"] == "test"
    assert body["status"] == "degraded"
    assert body["database"] == "unconfigured"


def test_upload_idempotency_and_download_headers(
    test_env: tuple[TestClient, sessionmaker[Session], LocalDocumentStorage],
) -> None:
    client, _, _ = test_env

    # First upload creates invoice (201)
    res1 = client.post(
        "/api/v1/invoices/upload",
        files={"file": ("INV_001.pdf", PDF_A, "application/pdf")},
    )
    assert res1.status_code == 201
    data1 = res1.json()
    assert data1["is_duplicate_upload"] is False
    invoice_id = data1["invoice"]["id"]
    assert data1["invoice"]["status"] == "UPLOADED"
    assert len(data1["invoice"]["source_file_sha256"]) == 64

    # Re-upload identical bytes in same tenant returns 200 idempotently
    res2 = client.post(
        "/api/v1/invoices/upload",
        files={"file": ("INV_001_copy.pdf", PDF_A, "application/pdf")},
    )
    assert res2.status_code == 200
    data2 = res2.json()
    assert data2["is_duplicate_upload"] is True
    assert data2["invoice"]["id"] == invoice_id

    # Detail includes both audit events
    detail = client.get(f"/api/v1/invoices/{invoice_id}")
    assert detail.status_code == 200
    event_types = [ev["event_type"] for ev in detail.json()["audit_events"]]
    assert event_types == ["INVOICE_UPLOADED", "DUPLICATE_UPLOAD_DETECTED"]

    # File download streams exact bytes with hardened headers
    download = client.get(f"/api/v1/invoices/{invoice_id}/file")
    assert download.status_code == 200
    assert download.content == PDF_A
    assert download.headers["x-content-type-options"] == "nosniff"
    assert "attachment;" in download.headers["content-disposition"]


def test_tenant_isolation_across_upload_get_and_download(
    test_env: tuple[TestClient, sessionmaker[Session], LocalDocumentStorage],
) -> None:
    client, _, _ = test_env

    res_a = client.post(
        "/api/v1/invoices/upload",
        headers={"X-Organization-Code": "tenant-alpha"},
        files={"file": ("shared.pdf", PDF_A, "application/pdf")},
    )
    assert res_a.status_code == 201
    id_a = res_a.json()["invoice"]["id"]

    # Identical bytes in a DIFFERENT tenant create a separate isolated record
    res_b = client.post(
        "/api/v1/invoices/upload",
        headers={"X-Organization-Code": "tenant-beta"},
        files={"file": ("shared.pdf", PDF_A, "application/pdf")},
    )
    assert res_b.status_code == 201
    assert res_b.json()["is_duplicate_upload"] is False
    assert res_b.json()["invoice"]["id"] != id_a

    # tenant-beta cannot access tenant-alpha's invoice or file
    assert (
        client.get(f"/api/v1/invoices/{id_a}", headers={"X-Organization-Code": "tenant-beta"}).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/v1/invoices/{id_a}/file", headers={"X-Organization-Code": "tenant-beta"}
        ).status_code
        == 404
    )

    # List is tenant-scoped
    list_alpha = client.get("/api/v1/invoices", headers={"X-Organization-Code": "tenant-alpha"})
    assert list_alpha.status_code == 200
    assert list_alpha.json()["total"] == 1


def test_rejects_invalid_magic_empty_oversized_and_bad_org_header(
    test_env: tuple[TestClient, sessionmaker[Session], LocalDocumentStorage],
) -> None:
    client, _, _ = test_env

    bad_magic = client.post(
        "/api/v1/invoices/upload",
        files={"file": ("spoof.pdf", b"not a pdf", "application/pdf")},
    )
    assert bad_magic.status_code == 415

    empty = client.post(
        "/api/v1/invoices/upload",
        files={"file": ("empty.pdf", b"", "application/pdf")},
    )
    assert empty.status_code == 400

    oversized = client.post(
        "/api/v1/invoices/upload",
        files={"file": ("big.pdf", PDF_B + b"x" * (1024 * 1024), "application/pdf")},
    )
    assert oversized.status_code == 413

    bad_header = client.get("/api/v1/invoices", headers={"X-Organization-Code": "../hack"})
    assert bad_header.status_code == 400


def test_png_upload_and_status_filtering(
    test_env: tuple[TestClient, sessionmaker[Session], LocalDocumentStorage],
) -> None:
    client, _, _ = test_env
    up = client.post(
        "/api/v1/invoices/upload",
        files={"file": ("receipt.png", PNG_BYTES, "image/png")},
    )
    assert up.status_code == 201
    assert up.json()["invoice"]["mime_type"] == "image/png"

    uploaded_list = client.get("/api/v1/invoices?status=UPLOADED")
    assert uploaded_list.json()["total"] == 1
    posted_list = client.get("/api/v1/invoices?status=POSTED")
    assert posted_list.json()["total"] == 0


def test_rollback_cleans_up_stored_blob_on_db_failure(
    test_env: tuple[TestClient, sessionmaker[Session], LocalDocumentStorage],
) -> None:
    client, _, storage = test_env
    with patch.object(
        InvoiceRepository, "record_audit_event", side_effect=RuntimeError("simulated DB failure")
    ), pytest.raises(RuntimeError, match="simulated DB failure"):
        client.post(
            "/api/v1/invoices/upload",
            files={"file": ("fail.pdf", PDF_B, "application/pdf")},
        )
    saved_files = [p for p in storage.root.rglob("*") if p.is_file()]
    assert saved_files == []


def test_status_transition_guard_enforces_lifecycle(
    test_env: tuple[TestClient, sessionmaker[Session], LocalDocumentStorage],
) -> None:
    client, session_local, _ = test_env
    up = client.post(
        "/api/v1/invoices/upload",
        files={"file": ("state.pdf", PDF_A, "application/pdf")},
    )
    inv_id = uuid.UUID(up.json()["invoice"]["id"])
    org_id = uuid.UUID(up.json()["invoice"]["organization_id"])

    with session_local() as session:
        repo = InvoiceRepository(session)
        with pytest.raises(InvalidStatusTransitionError):
            repo.transition_status(
                organization_id=org_id,
                invoice_id=inv_id,
                target_status=InvoiceStatus.POSTED,
            )
        repo.transition_status(
            organization_id=org_id,
            invoice_id=inv_id,
            target_status=InvoiceStatus.PROCESSING_DOC,
            reason="Queued for document processing",
        )
        session.commit()

    detail = client.get(f"/api/v1/invoices/{inv_id}")
    assert detail.json()["status"] == "PROCESSING_DOC"


def test_alembic_initial_migration_upgrade_and_downgrade(tmp_path: Path) -> None:
    db_file = tmp_path / "alembic_smoke.sqlite"
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_file}")

    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
