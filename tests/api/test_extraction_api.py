"""API and migration tests for Milestone 5 extraction endpoints & Alembic 0002."""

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
from invoice_intel.datasets.schemas import ScenarioType
from invoice_intel.repositories import Base
from invoice_intel.repositories.db import get_db
from invoice_intel.services.storage import LocalDocumentStorage


@pytest.fixture()
def extract_env(tmp_path: Path) -> tuple[TestClient, Path]:
    db_path = tmp_path / "extract.sqlite"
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
        extraction_provider="rule_baseline",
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

    dataset_root = tmp_path / "synthetic"
    generate_split(output_root=dataset_root, split="dev", seed=55)
    return TestClient(app), dataset_root


def test_full_upload_process_extract_pipeline_with_evidence(
    extract_env: tuple[TestClient, Path],
) -> None:
    client, dataset_root = extract_env
    pdf_path = next((dataset_root / "dev" / "pdfs").glob("*normal_intra_state.pdf"))

    up = client.post(
        "/api/v1/invoices/upload",
        files={"file": (pdf_path.name, pdf_path.read_bytes(), "application/pdf")},
    )
    assert up.status_code == 201
    invoice_id = up.json()["invoice"]["id"]

    # Calling /extract before /process returns 422 cleanly
    too_early = client.post(f"/api/v1/invoices/{invoice_id}/extract")
    assert too_early.status_code == 422

    proc = client.post(f"/api/v1/invoices/{invoice_id}/process")
    assert proc.status_code == 200
    assert proc.json()["status"] == "EXTRACTING"

    ext = client.post(f"/api/v1/invoices/{invoice_id}/extract")
    assert ext.status_code == 200
    body = ext.json()
    assert body["status"] in {"IN_REVIEW", "READY_FOR_APPROVAL"}
    assert body["adapter"] == "rule_baseline:1.0.0"
    assert body["line_count"] >= 2
    assert float(body["evidence_coverage"]) == 1.0

    # Confirm P0 auto-wired analysis persisted validation_results & match_results
    analysis = client.get(f"/api/v1/invoices/{invoice_id}/analysis")
    assert analysis.status_code == 200
    assert len(analysis.json()["validation_results"]) > 0
    assert len(analysis.json()["match_results"]) == 1

    fetched = client.get(f"/api/v1/invoices/{invoice_id}/extracted")
    assert fetched.status_code == 200
    detail = fetched.json()
    assert len(detail["fields"]) > 5
    inv_num_field = next(f for f in detail["fields"] if f["field_path"] == "invoice_number")
    assert inv_num_field["page_number"] == 1
    assert inv_num_field["bbox_json"] is not None
    assert ScenarioType.NORMAL_INTRA_STATE.value  # sanity import used


def test_alembic_upgrade_0002_and_downgrade_roundtrip(tmp_path: Path) -> None:
    db_file = tmp_path / "alembic_m5.sqlite"
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_file}")

    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0001_initial_intake")
    command.upgrade(cfg, "head")
