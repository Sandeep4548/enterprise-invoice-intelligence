"""API tests for DB-backed persisted RAG search and tenant-scoped suppliers."""

from __future__ import annotations

import uuid
from collections.abc import Generator
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from invoice_intel.api.main import create_app
from invoice_intel.core.config import AppSettings, get_settings
from invoice_intel.repositories import Base
from invoice_intel.repositories.db import get_db
from invoice_intel.repositories.invoice_repo import InvoiceRepository
from invoice_intel.repositories.models import DocumentEmbedding, PolicyDocument, Supplier


def test_db_backed_rag_search_and_tenant_isolation(tmp_path: Path) -> None:
    engine = create_engine(
        f"sqlite:///{tmp_path / 'ragdb.sqlite'}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    Base.metadata.create_all(engine)
    session_local = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    settings = AppSettings(app_env="test", default_organization_code="org-a")

    with session_local() as db:
        repo = InvoiceRepository(db)
        org_a = repo.get_or_create_organization("org-a")
        org_b = repo.get_or_create_organization("org-b")

        pol_a = PolicyDocument(
            id=uuid.uuid4(),
            organization_id=org_a.id,
            doc_type="POLICY",
            title="Org A Variance Policy",
            version="2.0",
            status="ACTIVE",
            access_scope="AP_INTERNAL",
        )
        pol_b = PolicyDocument(
            id=uuid.uuid4(),
            organization_id=org_b.id,
            doc_type="POLICY",
            title="Org B Secret Policy",
            version="1.0",
            status="ACTIVE",
            access_scope="AP_INTERNAL",
        )
        db.add_all([pol_a, pol_b])
        db.flush()
        db.add_all(
            [
                DocumentEmbedding(
                    organization_id=org_a.id,
                    source_type="POLICY",
                    source_id=pol_a.id,
                    chunk_index=0,
                    page_number=1,
                    section_heading="Price Tolerance",
                    chunk_text="Price variance above 0.5% requires Finance Approver sign-off.",
                    embedding_model="local-hashing-256",
                    access_scope="AP_INTERNAL",
                    is_active=True,
                ),
                DocumentEmbedding(
                    organization_id=org_b.id,
                    source_type="POLICY",
                    source_id=pol_b.id,
                    chunk_index=0,
                    page_number=1,
                    section_heading="Secret Tolerance",
                    chunk_text="Price variance tolerance for org B is 99%.",
                    embedding_model="local-hashing-256",
                    access_scope="AP_INTERNAL",
                    is_active=True,
                ),
                Supplier(
                    organization_id=org_a.id,
                    vendor_code="V-100",
                    legal_name="Alpha Steel",
                    normalized_name="ALPHA STEEL",
                    tax_id="27AABCA1000F1Z5",
                    is_verified=True,
                ),
            ]
        )
        db.commit()

    app = create_app()

    def _override_db() -> Generator[Session, None, None]:
        s = session_local()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_settings] = lambda: settings

    client = TestClient(app)
    res = client.post(
        "/api/v1/rag/search",
        headers={"X-Organization-Code": "org-a"},
        json={"query": "price variance tolerance", "top_k": 3},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["has_sufficient_evidence"] is True
    assert body["passages"][0]["title"] == "Org A Variance Policy"
    assert all(p["title"] != "Org B Secret Policy" for p in body["passages"])

    sup = client.get("/api/v1/suppliers", headers={"X-Organization-Code": "org-a"})
    assert sup.status_code == 200
    assert len(sup.json()) == 1
    assert sup.json()[0]["vendor_code"] == "V-100"
