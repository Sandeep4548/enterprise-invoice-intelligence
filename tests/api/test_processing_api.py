"""API integration tests for Milestone 3 document-processing endpoints."""

from __future__ import annotations

import io
import json
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from invoice_intel.api.deps import get_storage
from invoice_intel.api.main import create_app
from invoice_intel.core.config import AppSettings, get_settings
from invoice_intel.repositories import Base
from invoice_intel.repositories.db import get_db
from invoice_intel.services.storage import LocalDocumentStorage


def _sample_pdf() -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    w, h = A4
    c.drawString(40, h - 60, "Invoice No: API-TEST-001")
    c.drawString(40, h - 80, "GSTIN: 27AABCV1234F1Z5")
    c.drawString(40, h - 120, "Item")
    c.drawString(220, h - 120, "Qty")
    c.drawString(320, h - 120, "Price")
    c.drawString(420, h - 120, "Total")
    c.drawString(40, h - 140, "Widget")
    c.drawString(220, h - 140, "2")
    c.drawString(320, h - 140, "100.00")
    c.drawString(420, h - 140, "200.00")
    c.showPage()
    c.drawString(40, h - 60, "Page 2 Terms")
    c.showPage()
    c.save()
    return buf.getvalue()


@pytest.fixture()
def proc_env(tmp_path: Path) -> tuple[TestClient, LocalDocumentStorage]:
    db_path = tmp_path / "proc.sqlite"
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
        doc_render_dpi=120,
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

    return TestClient(app), storage


def test_upload_and_process_multipage_pdf_persists_pages_and_artifact(
    proc_env: tuple[TestClient, LocalDocumentStorage],
) -> None:
    client, storage = proc_env
    pdf = _sample_pdf()

    up = client.post(
        "/api/v1/invoices/upload",
        files={"file": ("api_test.pdf", pdf, "application/pdf")},
    )
    assert up.status_code == 201
    invoice_id = up.json()["invoice"]["id"]

    proc = client.post(f"/api/v1/invoices/{invoice_id}/process")
    assert proc.status_code == 200
    body = proc.json()
    assert body["status"] == "EXTRACTING"
    assert body["page_count"] == 2
    assert body["pages_with_text"] == 2
    assert body["total_tables"] >= 1
    assert body["peak_rss_mb"] > 0

    pages_res = client.get(f"/api/v1/invoices/{invoice_id}/pages")
    assert pages_res.status_code == 200
    pages = pages_res.json()
    assert len(pages) == 2
    assert pages[0]["perceptual_hash"]
    artifact_key = pages[0]["extracted_text_key"]
    assert artifact_key is not None

    # Saved JSON checkpoint is valid and contains page 2 text
    artifact_payload = json.loads(storage.read(artifact_key).decode("utf-8"))
    assert artifact_payload["page_count"] == 2
    assert "Page 2 Terms" in artifact_payload["pages"][1]["raw_text"]

    # Audit events capture complete state transition + metrics
    detail = client.get(f"/api/v1/invoices/{invoice_id}")
    event_types = [ev["event_type"] for ev in detail.json()["audit_events"]]
    assert "INVOICE_UPLOADED" in event_types
    assert "DOCUMENT_PROCESSED" in event_types


def test_corrupt_pdf_transitions_to_failed_processing(
    proc_env: tuple[TestClient, LocalDocumentStorage],
) -> None:
    client, _ = proc_env
    up = client.post(
        "/api/v1/invoices/upload",
        files={"file": ("broken.pdf", b"%PDF-1.7\ngarbage-not-valid", "application/pdf")},
    )
    assert up.status_code == 201
    invoice_id = up.json()["invoice"]["id"]

    proc = client.post(f"/api/v1/invoices/{invoice_id}/process")
    assert proc.status_code == 422

    detail = client.get(f"/api/v1/invoices/{invoice_id}")
    assert detail.json()["status"] == "FAILED_PROCESSING"
    event_types = [ev["event_type"] for ev in detail.json()["audit_events"]]
    assert "DOCUMENT_PROCESSING_FAILED" in event_types
