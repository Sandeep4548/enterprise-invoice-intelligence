"""Idempotent demo seeder loading synthetic ERP records, policies, and demo users into PostgreSQL.

Reads credentials from environment variables (or generates ephemeral random
passwords printed once to stdout) — NEVER stores hardcoded plaintext passwords
in source code.
"""

from __future__ import annotations

import json
import os
import secrets
from pathlib import Path

from sqlalchemy import select

from invoice_intel.core.config import load_settings
from invoice_intel.datasets.schemas import (
    GoodsReceiptRecord,
    PurchaseOrderRecord,
    VendorRecord,
)
from invoice_intel.rag import KnowledgeDocument, chunk_document
from invoice_intel.rag.chunker import KnowledgeSourceType
from invoice_intel.repositories.db import create_engine_from_url
from invoice_intel.repositories.invoice_repo import InvoiceRepository
from invoice_intel.repositories.models import (
    Contract,
    DocumentEmbedding,
    GoodsReceipt,
    GoodsReceiptLine,
    PolicyDocument,
    PurchaseOrder,
    PurchaseOrderLine,
    Supplier,
    SupplierBankAccount,
    User,
)
from invoice_intel.security import hash_password


def main() -> int:
    settings = load_settings()
    if settings.database_url is None:
        print("ERROR: DATABASE_URL is not configured in .env")
        return 1

    from sqlalchemy.orm import sessionmaker

    engine = create_engine_from_url(settings.database_url.get_secret_value())
    session_local = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    erp_dir = Path("data/synthetic/dev/erp")
    if not erp_dir.exists():
        print("ERROR: Run scripts/generate_synthetic_ap.py first.")
        return 1

    vendors = [
        VendorRecord.model_validate(v)
        for v in json.loads((erp_dir / "vendors.json").read_text(encoding="utf-8"))
    ]
    pos = [
        PurchaseOrderRecord.model_validate(p)
        for p in json.loads((erp_dir / "purchase_orders.json").read_text(encoding="utf-8"))
    ]
    grns = [
        GoodsReceiptRecord.model_validate(g)
        for g in json.loads((erp_dir / "goods_receipts.json").read_text(encoding="utf-8"))
    ]

    with session_local() as session:
        repo = InvoiceRepository(session)
        org = repo.get_or_create_organization(
            settings.default_organization_code,
            name="Horizon Manufacturing India Ltd (Demo)",
            default_currency="INR",
            validation_profile="IN-GST-v1",
        )

        # 1. Seed Suppliers & Verified Active Bank Accounts
        supplier_by_code: dict[str, Supplier] = {}
        for v in vendors:
            s = session.scalar(
                select(Supplier).where(
                    Supplier.organization_id == org.id,
                    Supplier.vendor_code == v.vendor_code,
                )
            )
            if s is None:
                s = Supplier(
                    organization_id=org.id,
                    vendor_code=v.vendor_code,
                    legal_name=v.legal_name,
                    normalized_name=v.legal_name.strip().upper(),
                    tax_id=v.tax_id,
                    country_code=v.country_code,
                    state_code=v.state_code,
                    status="ACTIVE",
                    is_verified=True,
                )
                session.add(s)
                session.flush()
            supplier_by_code[v.vendor_code] = s

            existing_bank = session.scalar(
                select(SupplierBankAccount).where(
                    SupplierBankAccount.organization_id == org.id,
                    SupplierBankAccount.supplier_id == s.id,
                    SupplierBankAccount.status == "ACTIVE",
                )
            )
            if existing_bank is None:
                session.add(
                    SupplierBankAccount(
                        organization_id=org.id,
                        supplier_id=s.id,
                        account_holder_name=v.bank_account.account_holder_name,
                        bank_name=v.bank_account.bank_name,
                        ifsc_or_bic=v.bank_account.ifsc_code,
                        account_number_masked=v.bank_account.account_number_masked,
                        account_number_hash=v.bank_account.account_fingerprint,
                        status="ACTIVE",
                    )
                )

        # 2. Seed Purchase Orders & Lines
        po_by_num: dict[str, PurchaseOrder] = {}
        po_line_map: dict[tuple[str, int], PurchaseOrderLine] = {}
        for p in pos:
            po = session.scalar(
                select(PurchaseOrder).where(
                    PurchaseOrder.organization_id == org.id,
                    PurchaseOrder.po_number == p.po_number,
                )
            )
            if po is None:
                po = PurchaseOrder(
                    organization_id=org.id,
                    supplier_id=supplier_by_code[p.vendor_code].id,
                    po_number=p.po_number,
                    currency=p.currency,
                    issue_date=p.issue_date,
                    status=p.status,
                    total_amount=p.total_amount,
                )
                session.add(po)
                session.flush()
                for ln in p.lines:
                    row = PurchaseOrderLine(
                        organization_id=org.id,
                        purchase_order_id=po.id,
                        line_number=ln.line_number,
                        item_code=ln.item_code,
                        description=ln.description,
                        hsn_sac_code=ln.hsn_sac_code,
                        ordered_qty=ln.ordered_qty,
                        unit_code=ln.unit_code,
                        unit_price=ln.unit_price,
                        tax_rate=ln.tax_rate_percent,
                        line_total=ln.line_total,
                    )
                    session.add(row)
                    session.flush()
                    po_line_map[(p.po_number, ln.line_number)] = row
            else:
                for row in session.scalars(
                    select(PurchaseOrderLine).where(
                        PurchaseOrderLine.purchase_order_id == po.id
                    )
                ).all():
                    po_line_map[(p.po_number, row.line_number)] = row
            po_by_num[p.po_number] = po

        # 3. Seed Goods Receipts & Lines
        for g in grns:
            existing_grn = session.scalar(
                select(GoodsReceipt).where(
                    GoodsReceipt.organization_id == org.id,
                    GoodsReceipt.grn_number == g.grn_number,
                )
            )
            if existing_grn is None and g.po_number in po_by_num:
                grn = GoodsReceipt(
                    organization_id=org.id,
                    purchase_order_id=po_by_num[g.po_number].id,
                    grn_number=g.grn_number,
                    received_date=g.received_date,
                    warehouse_code=g.warehouse_code,
                )
                session.add(grn)
                session.flush()
                for gl in g.lines:
                    po_line = po_line_map.get((g.po_number, gl.po_line_number))
                    if po_line is not None:
                        session.add(
                            GoodsReceiptLine(
                                organization_id=org.id,
                                goods_receipt_id=grn.id,
                                po_line_id=po_line.id,
                                received_qty=gl.received_qty,
                                accepted_qty=gl.accepted_qty,
                                rejected_qty=gl.rejected_qty,
                            )
                        )

        # 4. Seed Sample Active AP Policy & Supplier Contract + Chunk Embeddings
        pol = session.scalar(
            select(PolicyDocument).where(
                PolicyDocument.organization_id == org.id,
                PolicyDocument.title == "India AP Variance & Bank Change Policy",
            )
        )
        if pol is None:
            pol = PolicyDocument(
                organization_id=org.id,
                doc_type="POLICY",
                title="India AP Variance & Bank Change Policy",
                version="2.0",
                jurisdiction_code="IN",
                status="ACTIVE",
                access_scope="AP_INTERNAL",
            )
            session.add(pol)
            session.flush()
            pol_doc = KnowledgeDocument(
                document_id=str(pol.id),
                organization_id=org.code,
                source_type=KnowledgeSourceType.POLICY,
                title=pol.title,
                version="2.0",
                status="ACTIVE",
                content=(
                    "--- PAGE 1 ---\n"
                    "## Price Variance Tolerance\n"
                    "Invoices exceeding PO unit price by more than 0.5% or INR 10 must be held for Finance Approver review.\n\n"
                    "## Duplicate Invoice Handling\n"
                    "Exact SHA-256 and normalized duplicates must never be auto-rejected without human verification.\n\n"
                    "## Bank Account Change Controls\n"
                    "Any change to supplier IFSC or bank account number requires dual control approval and out-of-band callback verification."
                ),
            )
            for ch in chunk_document(pol_doc):
                session.add(
                    DocumentEmbedding(
                        organization_id=org.id,
                        source_type="POLICY",
                        source_id=pol.id,
                        chunk_index=ch.chunk_index,
                        page_number=ch.page_number,
                        section_heading=ch.section_heading,
                        chunk_text=ch.text,
                        embedding_model="local-hashing-256",
                        access_scope="AP_INTERNAL",
                        is_active=True,
                    )
                )

        if "DEV-V01" in supplier_by_code:
            existing_ctr = session.scalar(
                select(Contract).where(
                    Contract.organization_id == org.id,
                    Contract.contract_number == "MSA-DEV-V01",
                )
            )
            if existing_ctr is None:
                ctr = Contract(
                    organization_id=org.id,
                    supplier_id=supplier_by_code["DEV-V01"].id,
                    contract_number="MSA-DEV-V01",
                    title="Vertex Industrial Supplies MSA",
                    version="1.0",
                    payment_terms_days=45,
                    status="ACTIVE",
                    access_scope="AP_INTERNAL",
                )
                session.add(ctr)

        # 5. Seed Demo Reviewer & Approver Users (only if absent; never hardcode passwords!)
        demo_pw = os.environ.get("DEMO_USER_PASSWORD") or secrets.token_urlsafe(12)
        created_users: list[tuple[str, str]] = []
        for email, full_name, role in (
            ("reviewer@demo.local", "Demo AP Reviewer", "REVIEWER"),
            ("approver@demo.local", "Demo Finance Approver", "APPROVER"),
        ):
            u = session.scalar(
                select(User).where(User.organization_id == org.id, User.email == email)
            )
            if u is None:
                session.add(
                    User(
                        organization_id=org.id,
                        email=email,
                        full_name=full_name,
                        role=role,
                        password_hash=hash_password(demo_pw),
                        is_active=True,
                    )
                )
                created_users.append((email, role))

        session.commit()
        print(
            f"Seeded org={org.code}: vendors={len(vendors)}, pos={len(pos)}, "
            f"grns={len(grns)}, new_users={len(created_users)}"
        )
        if created_users and not os.environ.get("DEMO_USER_PASSWORD"):
            print(f"Generated one-time demo password for new users: {demo_pw}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
