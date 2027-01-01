"""FastAPI application factory and Milestone 2 invoice intake routes."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import Depends, FastAPI, File, HTTPException, Query, Response, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from invoice_intel import __version__
from invoice_intel.api.deps import (
    get_optional_principal,
    get_organization_code,
    get_storage,
    require_principal,
)
from invoice_intel.core.config import AppSettings, get_settings
from invoice_intel.core.exceptions import (
    DocumentProcessingError,
    EmptyFileError,
    FileTooLargeError,
    InvalidStatusTransitionError,
    InvoiceNotFoundError,
    StorageError,
    UnsupportedFileTypeError,
)
from invoice_intel.core.schemas.intake import (
    AuditEventSummary,
    DocumentProcessResponse,
    ExtractedDetailResponse,
    ExtractedFieldResponse,
    ExtractedLineItemResponse,
    ExtractedTaxResponse,
    ExtractionResponse,
    HealthResponse,
    InvoiceDetailResponse,
    InvoiceListResponse,
    InvoicePageResponse,
    InvoiceStatus,
    InvoiceSummaryResponse,
    InvoiceUploadResponse,
)
from invoice_intel.core.schemas.invoice import CanonicalInvoice
from invoice_intel.core.schemas.validation import ValidationReport
from invoice_intel.datasets.schemas import (
    GoodsReceiptRecord,
    PurchaseOrderRecord,
    VendorRecord,
)
from invoice_intel.document_processing.service import DocumentProcessingService
from invoice_intel.extraction.service import ExtractionService
from invoice_intel.integrations.mock_erp import ERPPostRequest, ERPPostResponse, MockERPService
from invoice_intel.matching import (
    DuplicateDetectionResult,
    ERPMatchResult,
    ExistingInvoiceFingerprint,
    MatchType,
    detect_duplicates,
    match_invoice_to_erp,
)
from invoice_intel.rag import (
    HybridRAGRetriever,
    KnowledgeDocument,
    RAGQueryRequest,
    RAGQueryResult,
)
from invoice_intel.rag.chunker import DocumentChunk, KnowledgeSourceType
from invoice_intel.repositories.db import check_db_connection, get_db
from invoice_intel.repositories.invoice_repo import InvoiceRepository
from invoice_intel.repositories.models import (
    DocumentEmbedding,
    DuplicateCandidateRow,
    Invoice,
    MatchResultRow,
    PolicyDocument,
    Supplier,
    User,
    ValidationResultRow,
)
from invoice_intel.risk import (
    RiskAssessment,
    VendorCheckResult,
    assess_invoice_risk,
    verify_vendor_and_bank,
)
from invoice_intel.security import (
    ALL_ROLES,
    ERP_POST_ROLES,
    AuthPrincipal,
    create_access_token,
    hash_password,
    require_roles,
    verify_password,
)
from invoice_intel.security.tokens import resolve_signing_secret
from invoice_intel.services.intake import InvoiceIntakeService
from invoice_intel.services.pipeline import FinancialIntelligencePipeline
from invoice_intel.services.storage import DocumentStorage
from invoice_intel.validation import validate_invoice
from invoice_intel.workflows import (
    ApprovalDecisionRequest,
    FieldOverrideRequest,
    ReviewCaseCreateRequest,
    ReviewCaseResponse,
    ReviewDetailResponse,
    ReviewWorkflowService,
)
from invoice_intel.workflows.review import AuthorizationError


class RegisterUserRequest(BaseModel):
    organization_code: str = Field(min_length=2, max_length=64)
    email: str = Field(min_length=3, max_length=255)
    full_name: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=6, max_length=128)
    role: str = "AP_OPERATOR"


class LoginRequest(BaseModel):
    organization_code: str = Field(min_length=2, max_length=64)
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: uuid.UUID
    organization_code: str
    email: str
    role: str


class IntelligenceAnalyzeRequest(BaseModel):
    """Input payload for deterministic financial verification, dedup, matching & risk."""

    invoice: CanonicalInvoice
    source_file_sha256: str | None = None
    page_dhashes: list[str] = Field(default_factory=list)
    vendors: list[VendorRecord] = Field(default_factory=list)
    purchase_orders: list[PurchaseOrderRecord] = Field(default_factory=list)
    goods_receipts: list[GoodsReceiptRecord] = Field(default_factory=list)
    historical_invoices: list[ExistingInvoiceFingerprint] = Field(default_factory=list)
    match_type: MatchType = MatchType.THREE_WAY


class IntelligenceAnalyzeResponse(BaseModel):
    """Combined deterministic intelligence decision with full explanations."""

    validation: ValidationReport
    duplicates: DuplicateDetectionResult
    vendor_check: VendorCheckResult
    erp_match: ERPMatchResult
    risk: RiskAssessment


class RAGStatelessQueryRequest(BaseModel):
    """Self-contained query payload for testing access-filtered hybrid RAG."""

    documents: list[KnowledgeDocument]
    query: RAGQueryRequest


class RAGDBSearchRequest(BaseModel):
    """Tenant-scoped query against persisted PostgreSQL policy & contract chunks."""

    query: str = Field(min_length=2, max_length=500)
    supplier_id: uuid.UUID | None = None
    allowed_scopes: list[str] = Field(default_factory=lambda: ["AP_INTERNAL"])
    top_k: int = Field(default=5, ge=1, le=20)


def create_app() -> FastAPI:
    """Create and configure the FastAPI application instance."""
    app = FastAPI(
        title="Enterprise Invoice Intelligence API",
        version=__version__,
        description=(
            "Accounts Payable Intelligence and Automation Platform. "
            "Includes intake, document processing, evidence-backed extraction, "
            "auto-wired financial validation/matching/risk, hybrid RAG, human review, "
            "JWT/RBAC security, and simulated idempotent Mock ERP posting."
        ),
    )

    _cfg = get_settings()
    origins = [o.strip() for o in _cfg.cors_origins.split(",") if o.strip()]
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    @app.exception_handler(EmptyFileError)
    async def _empty_file_handler(_request, exc: EmptyFileError) -> JSONResponse:
        return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content={"detail": str(exc)})

    @app.exception_handler(UnsupportedFileTypeError)
    async def _unsupported_file_handler(
        _request, exc: UnsupportedFileTypeError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, content={"detail": str(exc)}
        )

    @app.exception_handler(FileTooLargeError)
    async def _file_too_large_handler(_request, exc: FileTooLargeError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE, content={"detail": str(exc)}
        )

    @app.exception_handler(InvoiceNotFoundError)
    async def _not_found_handler(_request, exc: InvoiceNotFoundError) -> JSONResponse:
        return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content={"detail": str(exc)})

    @app.exception_handler(InvalidStatusTransitionError)
    async def _invalid_transition_handler(
        _request, exc: InvalidStatusTransitionError
    ) -> JSONResponse:
        return JSONResponse(status_code=status.HTTP_409_CONFLICT, content={"detail": str(exc)})

    @app.exception_handler(StorageError)
    async def _storage_error_handler(_request, _exc: StorageError) -> JSONResponse:
        # Never expose internal filesystem paths to API callers.
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "Document storage operation failed."},
        )

    @app.exception_handler(DocumentProcessingError)
    async def _doc_processing_error_handler(
        _request, exc: DocumentProcessingError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={"detail": str(exc)},
        )

    @app.exception_handler(AuthorizationError)
    async def _auth_error_handler(_request, exc: AuthorizationError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content={"detail": str(exc)},
        )

    @app.get("/health", response_model=HealthResponse, tags=["system"])
    def health(
        settings: Annotated[AppSettings, Depends(get_settings)],
    ) -> HealthResponse:
        db_state = check_db_connection()
        overall = "ok" if db_state == "connected" else "degraded"
        return HealthResponse(
            status=overall,
            app_name=settings.app_name,
            app_env=settings.app_env,
            database=db_state,
        )

    @app.post(
        "/api/v1/invoices/upload",
        response_model=InvoiceUploadResponse,
        status_code=status.HTTP_201_CREATED,
        tags=["invoices"],
    )
    async def upload_invoice(
        response: Response,
        file: Annotated[UploadFile, File(...)],
        org_code: Annotated[str, Depends(get_organization_code)],
        session: Annotated[Session, Depends(get_db)],
        storage: Annotated[DocumentStorage, Depends(get_storage)],
        settings: Annotated[AppSettings, Depends(get_settings)],
    ) -> InvoiceUploadResponse:
        # Enforce hard read cap (+1 byte) to prevent unbounded memory growth on 8 GB laptop.
        max_bytes = settings.max_upload_size_mb * 1024 * 1024
        content = await file.read(max_bytes + 1)
        service = InvoiceIntakeService(session=session, storage=storage, settings=settings)
        result = service.ingest_upload(
            organization_code=org_code,
            filename=file.filename,
            content=content,
        )
        if result.is_duplicate_upload:
            response.status_code = status.HTTP_200_OK
        return InvoiceUploadResponse(
            invoice=InvoiceSummaryResponse.model_validate(result.invoice),
            is_duplicate_upload=result.is_duplicate_upload,
            message=result.message,
        )

    @app.get("/api/v1/invoices", response_model=InvoiceListResponse, tags=["invoices"])
    def list_invoices(
        org_code: Annotated[str, Depends(get_organization_code)],
        session: Annotated[Session, Depends(get_db)],
        storage: Annotated[DocumentStorage, Depends(get_storage)],
        settings: Annotated[AppSettings, Depends(get_settings)],
        invoice_status: Annotated[InvoiceStatus | None, Query(alias="status")] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> InvoiceListResponse:
        service = InvoiceIntakeService(session=session, storage=storage, settings=settings)
        items, total = service.list_invoices(
            organization_code=org_code,
            status=invoice_status,
            limit=limit,
            offset=offset,
        )
        return InvoiceListResponse(
            items=[InvoiceSummaryResponse.model_validate(inv) for inv in items],
            total=total,
            limit=limit,
            offset=offset,
        )

    @app.get(
        "/api/v1/invoices/{invoice_id}",
        response_model=InvoiceDetailResponse,
        tags=["invoices"],
    )
    def get_invoice(
        invoice_id: uuid.UUID,
        org_code: Annotated[str, Depends(get_organization_code)],
        session: Annotated[Session, Depends(get_db)],
        storage: Annotated[DocumentStorage, Depends(get_storage)],
        settings: Annotated[AppSettings, Depends(get_settings)],
    ) -> InvoiceDetailResponse:
        service = InvoiceIntakeService(session=session, storage=storage, settings=settings)
        invoice, events = service.get_invoice_with_audit(
            organization_code=org_code, invoice_id=invoice_id
        )
        summary = InvoiceSummaryResponse.model_validate(invoice)
        return InvoiceDetailResponse(
            **summary.model_dump(),
            storage_key=invoice.storage_key,
            audit_events=[AuditEventSummary.model_validate(ev) for ev in events],
        )

    @app.get("/api/v1/invoices/{invoice_id}/file", tags=["invoices"])
    def download_invoice_file(
        invoice_id: uuid.UUID,
        org_code: Annotated[str, Depends(get_organization_code)],
        session: Annotated[Session, Depends(get_db)],
        storage: Annotated[DocumentStorage, Depends(get_storage)],
        settings: Annotated[AppSettings, Depends(get_settings)],
    ) -> Response:
        service = InvoiceIntakeService(session=session, storage=storage, settings=settings)
        invoice, content = service.read_invoice_file(
            organization_code=org_code, invoice_id=invoice_id
        )
        return Response(
            content=content,
            media_type=invoice.mime_type,
            headers={
                "X-Content-Type-Options": "nosniff",
                "Content-Disposition": f'attachment; filename="{invoice.original_filename}"',
            },
        )

    @app.post(
        "/api/v1/invoices/{invoice_id}/process",
        response_model=DocumentProcessResponse,
        tags=["document-processing"],
    )
    def process_invoice_document(
        invoice_id: uuid.UUID,
        org_code: Annotated[str, Depends(get_organization_code)],
        session: Annotated[Session, Depends(get_db)],
        storage: Annotated[DocumentStorage, Depends(get_storage)],
        settings: Annotated[AppSettings, Depends(get_settings)],
    ) -> DocumentProcessResponse:
        service = DocumentProcessingService(
            session=session, storage=storage, settings=settings
        )
        result = service.process_invoice(
            organization_code=org_code, invoice_id=invoice_id
        )
        pages = service.list_invoice_pages(
            organization_code=org_code, invoice_id=invoice_id
        )
        return DocumentProcessResponse(
            invoice_id=invoice_id,
            status=InvoiceStatus.EXTRACTING,
            backend=result.metrics.backend,
            page_count=result.page_count,
            pages_with_text=result.metrics.pages_with_text,
            total_spans=result.total_spans,
            total_tables=result.total_tables,
            elapsed_ms=result.metrics.elapsed_ms,
            peak_rss_mb=result.metrics.peak_rss_mb,
            warnings=result.warnings,
            pages=[InvoicePageResponse.model_validate(p) for p in pages],
        )

    @app.get(
        "/api/v1/invoices/{invoice_id}/pages",
        response_model=list[InvoicePageResponse],
        tags=["document-processing"],
    )
    def list_invoice_pages(
        invoice_id: uuid.UUID,
        org_code: Annotated[str, Depends(get_organization_code)],
        session: Annotated[Session, Depends(get_db)],
        storage: Annotated[DocumentStorage, Depends(get_storage)],
        settings: Annotated[AppSettings, Depends(get_settings)],
    ) -> list[InvoicePageResponse]:
        service = DocumentProcessingService(
            session=session, storage=storage, settings=settings
        )
        pages = service.list_invoice_pages(
            organization_code=org_code, invoice_id=invoice_id
        )
        return [InvoicePageResponse.model_validate(p) for p in pages]

    @app.post(
        "/api/v1/invoices/{invoice_id}/extract",
        response_model=ExtractionResponse,
        tags=["extraction"],
    )
    def extract_invoice_fields(
        invoice_id: uuid.UUID,
        org_code: Annotated[str, Depends(get_organization_code)],
        session: Annotated[Session, Depends(get_db)],
        storage: Annotated[DocumentStorage, Depends(get_storage)],
        settings: Annotated[AppSettings, Depends(get_settings)],
    ) -> ExtractionResponse:
        service = ExtractionService(session=session, storage=storage, settings=settings)
        invoice, output, ev_coverage = service.extract_invoice(
            organization_code=org_code, invoice_id=invoice_id
        )
        # P0 fix: automatically run & persist deterministic validation, dedup, ERP match & risk!
        pipeline = FinancialIntelligencePipeline(session=session, settings=settings)
        pipeline.analyze_invoice(organization_code=org_code, invoice_id=invoice.id)
        session.refresh(invoice)
        fields, lines, taxes = service.get_extracted_artifacts(
            organization_code=org_code, invoice_id=invoice_id
        )[1:]
        return ExtractionResponse(
            invoice_id=invoice.id,
            status=InvoiceStatus(invoice.status),
            adapter=f"{output.adapter_name}:{output.adapter_version}",
            invoice_number=invoice.invoice_number,
            invoice_date=invoice.invoice_date,
            currency=invoice.currency,
            grand_total_amount=invoice.grand_total_amount,
            field_count=len(fields),
            line_count=len(lines),
            tax_count=len(taxes),
            evidence_coverage=round(ev_coverage, 4),
            warnings=output.warnings,
        )

    @app.get(
        "/api/v1/invoices/{invoice_id}/extracted",
        response_model=ExtractedDetailResponse,
        tags=["extraction"],
    )
    def get_extracted_invoice(
        invoice_id: uuid.UUID,
        org_code: Annotated[str, Depends(get_organization_code)],
        session: Annotated[Session, Depends(get_db)],
        storage: Annotated[DocumentStorage, Depends(get_storage)],
        settings: Annotated[AppSettings, Depends(get_settings)],
    ) -> ExtractedDetailResponse:
        service = ExtractionService(session=session, storage=storage, settings=settings)
        invoice, fields, lines, taxes = service.get_extracted_artifacts(
            organization_code=org_code, invoice_id=invoice_id
        )
        return ExtractedDetailResponse(
            invoice_id=invoice.id,
            invoice_number=invoice.invoice_number,
            status=InvoiceStatus(invoice.status),
            fields=[ExtractedFieldResponse.model_validate(f) for f in fields],
            line_items=[ExtractedLineItemResponse.model_validate(ln) for ln in lines],
            taxes=[ExtractedTaxResponse.model_validate(t) for t in taxes],
        )

    @app.post(
        "/api/v1/intelligence/analyze",
        response_model=IntelligenceAnalyzeResponse,
        tags=["financial-intelligence"],
    )
    def analyze_invoice_intelligence(
        payload: IntelligenceAnalyzeRequest,
    ) -> IntelligenceAnalyzeResponse:
        inv = payload.invoice
        validation = validate_invoice(inv)
        cand = ExistingInvoiceFingerprint(
            invoice_id=inv.document_id,
            source_file_sha256=payload.source_file_sha256,
            vendor_tax_id=inv.seller.tax_id,
            vendor_code=inv.seller.vendor_code,
            normalized_invoice_number=inv.normalize_invoice_number(),
            grand_total=inv.totals.grand_total,
            invoice_date=inv.invoice_date,
            currency=inv.currency,
            page_dhashes=payload.page_dhashes,
        )
        duplicates = detect_duplicates(cand, payload.historical_invoices)
        vendor_check = verify_vendor_and_bank(inv, payload.vendors)
        erp_match = match_invoice_to_erp(
            inv,
            payload.purchase_orders,
            payload.goods_receipts,
            vendors=payload.vendors or None,
            match_type=payload.match_type,
        )
        risk = assess_invoice_risk(
            validation=validation,
            duplicates=duplicates,
            erp_match=erp_match,
            vendor_check=vendor_check,
        )
        return IntelligenceAnalyzeResponse(
            validation=validation,
            duplicates=duplicates,
            vendor_check=vendor_check,
            erp_match=erp_match,
            risk=risk,
        )

    @app.post(
        "/api/v1/rag/query",
        response_model=RAGQueryResult,
        tags=["rag"],
    )
    def query_rag_knowledge(
        payload: RAGStatelessQueryRequest,
    ) -> RAGQueryResult:
        retriever = HybridRAGRetriever()
        retriever.index_documents(payload.documents)
        return retriever.query(payload.query)

    @app.post(
        "/api/v1/rag/search",
        response_model=RAGQueryResult,
        tags=["rag"],
    )
    def search_persisted_rag_knowledge(
        payload: RAGDBSearchRequest,
        org_code: Annotated[str, Depends(get_organization_code)],
        session: Annotated[Session, Depends(get_db)],
        settings: Annotated[AppSettings, Depends(get_settings)],
    ) -> RAGQueryResult:
        repo = InvoiceRepository(session)
        org = repo.get_or_create_organization(
            org_code,
            default_currency=settings.default_currency,
            validation_profile=settings.default_jurisdiction_profile,
        )
        policy_meta = {
            p.id: (p.title, p.version, p.status)
            for p in session.scalars(
                select(PolicyDocument).where(PolicyDocument.organization_id == org.id)
            ).all()
        }
        rows = list(
            session.scalars(
                select(DocumentEmbedding).where(
                    DocumentEmbedding.organization_id == org.id,
                    DocumentEmbedding.is_active.is_(True),
                )
            ).all()
        )
        retriever = HybridRAGRetriever()
        chunks: list[DocumentChunk] = []
        for row in rows:
            title, version, status_val = policy_meta.get(
                row.source_id, ("Contract / Policy", "1.0", "ACTIVE")
            )
            src_type = (
                KnowledgeSourceType(row.source_type)
                if row.source_type in KnowledgeSourceType.__members__
                else KnowledgeSourceType.POLICY
            )
            chunks.append(
                DocumentChunk(
                    chunk_id=str(row.id),
                    document_id=str(row.source_id),
                    organization_id=org.code,
                    source_type=src_type,
                    title=title,
                    version=version,
                    status=status_val,
                    supplier_id=str(row.supplier_id) if row.supplier_id else None,
                    access_scope=row.access_scope,
                    page_number=row.page_number,
                    section_heading=row.section_heading or "General",
                    chunk_index=row.chunk_index,
                    text=row.chunk_text,
                )
            )
        if chunks:
            vectors = retriever._embedder.embed_texts([c.text for c in chunks])
            retriever._chunks.extend(chunks)
            retriever._vectors.extend(vectors)
        return retriever.query(
            RAGQueryRequest(
                organization_id=org.code,
                query=payload.query,
                allowed_scopes=payload.allowed_scopes,
                supplier_id=str(payload.supplier_id) if payload.supplier_id else None,
                top_k=payload.top_k,
            )
        )

    @app.get(
        "/api/v1/invoices/{invoice_id}/pages/{page_number}/image",
        tags=["document-processing"],
    )
    def render_invoice_page_image(
        invoice_id: uuid.UUID,
        page_number: int,
        org_code: Annotated[str, Depends(get_organization_code)],
        session: Annotated[Session, Depends(get_db)],
        storage: Annotated[DocumentStorage, Depends(get_storage)],
        settings: Annotated[AppSettings, Depends(get_settings)],
    ) -> Response:
        import io

        import pypdfium2 as pdfium

        intake = InvoiceIntakeService(session=session, storage=storage, settings=settings)
        invoice, content = intake.read_invoice_file(
            organization_code=org_code, invoice_id=invoice_id
        )
        if invoice.mime_type != "application/pdf":
            return Response(content=content, media_type=invoice.mime_type)
        pdf = pdfium.PdfDocument(content)
        try:
            if page_number < 1 or page_number > len(pdf):
                raise InvoiceNotFoundError(f"Page {page_number} does not exist.")
            page = pdf[page_number - 1]
            bitmap = page.render(scale=settings.doc_render_dpi / 72.0)
            pil_img = bitmap.to_pil()
            try:
                buf = io.BytesIO()
                pil_img.save(buf, format="PNG")
                return Response(content=buf.getvalue(), media_type="image/png")
            finally:
                pil_img.close()
                bitmap.close()
                page.close()
        finally:
            pdf.close()

    @app.get("/api/v1/review/queue", response_model=list[ReviewCaseResponse], tags=["review"])
    def list_review_queue(
        org_code: Annotated[str, Depends(get_organization_code)],
        session: Annotated[Session, Depends(get_db)],
        settings: Annotated[AppSettings, Depends(get_settings)],
    ) -> list[ReviewCaseResponse]:
        svc = ReviewWorkflowService(session=session, settings=settings)
        return [ReviewCaseResponse.model_validate(c) for c in svc.list_queue(organization_code=org_code)]

    @app.post(
        "/api/v1/invoices/{invoice_id}/review-cases",
        response_model=ReviewCaseResponse,
        tags=["review"],
    )
    def open_review_case(
        invoice_id: uuid.UUID,
        payload: ReviewCaseCreateRequest,
        org_code: Annotated[str, Depends(get_organization_code)],
        session: Annotated[Session, Depends(get_db)],
        settings: Annotated[AppSettings, Depends(get_settings)],
    ) -> ReviewCaseResponse:
        svc = ReviewWorkflowService(session=session, settings=settings)
        case = svc.open_or_refresh_case(
            organization_code=org_code, invoice_id=invoice_id, payload=payload
        )
        return ReviewCaseResponse.model_validate(case)

    @app.patch(
        "/api/v1/invoices/{invoice_id}/fields",
        response_model=ExtractedFieldResponse,
        tags=["review"],
    )
    def override_invoice_field(
        invoice_id: uuid.UUID,
        payload: FieldOverrideRequest,
        org_code: Annotated[str, Depends(get_organization_code)],
        principal: Annotated[AuthPrincipal | None, Depends(get_optional_principal)],
        session: Annotated[Session, Depends(get_db)],
        settings: Annotated[AppSettings, Depends(get_settings)],
    ) -> ExtractedFieldResponse:
        effective = payload
        if principal is not None:
            effective = payload.model_copy(
                update={"actor_label": principal.email, "actor_role": principal.role}
            )
        svc = ReviewWorkflowService(session=session, settings=settings)
        field = svc.override_field(
            organization_code=org_code, invoice_id=invoice_id, payload=effective
        )
        return ExtractedFieldResponse.model_validate(field)

    @app.post(
        "/api/v1/invoices/{invoice_id}/decisions",
        response_model=ReviewDetailResponse,
        tags=["review"],
    )
    def submit_review_decision(
        invoice_id: uuid.UUID,
        payload: ApprovalDecisionRequest,
        org_code: Annotated[str, Depends(get_organization_code)],
        principal: Annotated[AuthPrincipal | None, Depends(get_optional_principal)],
        session: Annotated[Session, Depends(get_db)],
        settings: Annotated[AppSettings, Depends(get_settings)],
    ) -> ReviewDetailResponse:
        effective = payload
        if principal is not None:
            effective = payload.model_copy(
                update={"actor_label": principal.email, "actor_role": principal.role}
            )
        svc = ReviewWorkflowService(session=session, settings=settings)
        return svc.submit_decision(
            organization_code=org_code, invoice_id=invoice_id, payload=effective
        )

    @app.get(
        "/api/v1/invoices/{invoice_id}/reviews",
        response_model=ReviewDetailResponse,
        tags=["review"],
    )
    def get_invoice_reviews(
        invoice_id: uuid.UUID,
        org_code: Annotated[str, Depends(get_organization_code)],
        session: Annotated[Session, Depends(get_db)],
        settings: Annotated[AppSettings, Depends(get_settings)],
    ) -> ReviewDetailResponse:
        svc = ReviewWorkflowService(session=session, settings=settings)
        return svc.get_review_detail(organization_code=org_code, invoice_id=invoice_id)

    # --- Milestone 9: Auth / JWT / RBAC ---
    @app.post("/api/v1/auth/register", response_model=TokenResponse, status_code=201, tags=["auth"])
    def register_user(
        payload: RegisterUserRequest,
        session: Annotated[Session, Depends(get_db)],
        settings: Annotated[AppSettings, Depends(get_settings)],
    ) -> TokenResponse:
        role = payload.role.strip().upper()
        if role not in ALL_ROLES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid role {role!r}. Allowed: {', '.join(sorted(ALL_ROLES))}.",
            )
        repo = InvoiceRepository(session)
        org = repo.get_or_create_organization(
            payload.organization_code,
            default_currency=settings.default_currency,
            validation_profile=settings.default_jurisdiction_profile,
        )
        email = payload.email.strip().lower()
        existing = session.scalar(
            select(User).where(User.organization_id == org.id, User.email == email)
        )
        if existing is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A user with this email already exists in this organization.",
            )
        user = User(
            organization_id=org.id,
            email=email,
            full_name=payload.full_name.strip(),
            role=role,
            password_hash=hash_password(payload.password),
            is_active=True,
        )
        session.add(user)
        session.commit()
        session.refresh(user)
        secret = resolve_signing_secret(
            settings.secret_key.get_secret_value() if settings.secret_key else None
        )
        token = create_access_token(
            subject=str(user.id),
            organization_code=org.code,
            email=user.email,
            role=user.role,
            secret=secret,
            expires_minutes=settings.access_token_expire_minutes,
        )
        return TokenResponse(
            access_token=token,
            user_id=user.id,
            organization_code=org.code,
            email=user.email,
            role=user.role,
        )

    @app.post("/api/v1/auth/login", response_model=TokenResponse, tags=["auth"])
    def login_user(
        payload: LoginRequest,
        session: Annotated[Session, Depends(get_db)],
        settings: Annotated[AppSettings, Depends(get_settings)],
    ) -> TokenResponse:
        repo = InvoiceRepository(session)
        org = repo.get_or_create_organization(
            payload.organization_code,
            default_currency=settings.default_currency,
            validation_profile=settings.default_jurisdiction_profile,
        )
        email = payload.email.strip().lower()
        user = session.scalar(
            select(User).where(
                User.organization_id == org.id, User.email == email, User.is_active.is_(True)
            )
        )
        if user is None or not verify_password(payload.password, user.password_hash):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email, password, or organization.",
            )
        secret = resolve_signing_secret(
            settings.secret_key.get_secret_value() if settings.secret_key else None
        )
        token = create_access_token(
            subject=str(user.id),
            organization_code=org.code,
            email=user.email,
            role=user.role,
            secret=secret,
            expires_minutes=settings.access_token_expire_minutes,
        )
        return TokenResponse(
            access_token=token,
            user_id=user.id,
            organization_code=org.code,
            email=user.email,
            role=user.role,
        )

    @app.get("/api/v1/auth/me", response_model=AuthPrincipal, tags=["auth"])
    def get_current_user(
        principal: Annotated[AuthPrincipal, Depends(require_principal)],
    ) -> AuthPrincipal:
        return principal

    # --- P0 Auto-Wired DB Financial Intelligence ---
    @app.post(
        "/api/v1/invoices/{invoice_id}/analyze",
        tags=["financial-intelligence"],
    )
    def run_invoice_db_analysis(
        invoice_id: uuid.UUID,
        org_code: Annotated[str, Depends(get_organization_code)],
        session: Annotated[Session, Depends(get_db)],
        settings: Annotated[AppSettings, Depends(get_settings)],
    ) -> dict[str, object]:
        pipeline = FinancialIntelligencePipeline(session=session, settings=settings)
        return pipeline.analyze_invoice(organization_code=org_code, invoice_id=invoice_id)

    @app.get(
        "/api/v1/invoices/{invoice_id}/analysis",
        tags=["financial-intelligence"],
    )
    def get_invoice_db_analysis(
        invoice_id: uuid.UUID,
        org_code: Annotated[str, Depends(get_organization_code)],
        session: Annotated[Session, Depends(get_db)],
        settings: Annotated[AppSettings, Depends(get_settings)],
    ) -> dict[str, object]:
        repo = InvoiceRepository(session)
        org = repo.get_or_create_organization(
            org_code,
            default_currency=settings.default_currency,
            validation_profile=settings.default_jurisdiction_profile,
        )
        inv = repo.get_invoice_by_id(org.id, invoice_id)
        vals = list(
            session.scalars(
                select(ValidationResultRow).where(
                    ValidationResultRow.organization_id == org.id,
                    ValidationResultRow.invoice_id == inv.id,
                )
            ).all()
        )
        dups = list(
            session.scalars(
                select(DuplicateCandidateRow).where(
                    DuplicateCandidateRow.organization_id == org.id,
                    DuplicateCandidateRow.invoice_id == inv.id,
                )
            ).all()
        )
        matches = list(
            session.scalars(
                select(MatchResultRow).where(
                    MatchResultRow.organization_id == org.id,
                    MatchResultRow.invoice_id == inv.id,
                )
            ).all()
        )
        return {
            "invoice_id": str(inv.id),
            "risk_level": inv.risk_level,
            "validation_results": [
                {
                    "rule_code": v.rule_code,
                    "severity": v.severity,
                    "passed": v.passed,
                    "expected_value": v.expected_value,
                    "actual_value": v.actual_value,
                    "difference_value": v.difference_value,
                    "message": v.message,
                }
                for v in vals
            ],
            "duplicate_candidates": [
                {
                    "matched_invoice_id": str(d.matched_invoice_id),
                    "classification": d.classification,
                    "similarity_score": str(d.similarity_score),
                    "signals_json": d.signals_json,
                }
                for d in dups
            ],
            "match_results": [
                {
                    "match_type": m.match_type,
                    "overall_status": m.overall_status,
                    "exceptions": m.exceptions_json,
                    "line_matches": m.line_matches_json,
                }
                for m in matches
            ],
        }

    # --- Milestone 9: Mock ERP Idempotent Posting ---
    @app.post(
        "/api/v1/erp/invoices/{invoice_id}/post",
        response_model=ERPPostResponse,
        tags=["mock-erp"],
    )
    def post_invoice_to_mock_erp(
        invoice_id: uuid.UUID,
        org_code: Annotated[str, Depends(get_organization_code)],
        principal: Annotated[AuthPrincipal | None, Depends(get_optional_principal)],
        session: Annotated[Session, Depends(get_db)],
        settings: Annotated[AppSettings, Depends(get_settings)],
        payload: ERPPostRequest | None = None,
    ) -> ERPPostResponse:
        if principal is not None:
            require_roles(principal, ERP_POST_ROLES)
        svc = MockERPService(session=session, settings=settings)
        return svc.post_invoice(
            organization_code=org_code,
            invoice_id=invoice_id,
            actor_id=principal.user_id if principal else None,
            actor_label=principal.email if principal else "dev-local",
            request=payload,
        )

    # --- Real DB-Backed Dashboard KPIs & Suppliers ---
    @app.get("/api/v1/dashboard/summary", tags=["dashboard"])
    def get_dashboard_summary(
        org_code: Annotated[str, Depends(get_organization_code)],
        session: Annotated[Session, Depends(get_db)],
        settings: Annotated[AppSettings, Depends(get_settings)],
    ) -> dict[str, object]:
        repo = InvoiceRepository(session)
        org = repo.get_or_create_organization(
            org_code,
            default_currency=settings.default_currency,
            validation_profile=settings.default_jurisdiction_profile,
        )
        rows = session.execute(
            select(Invoice.status, func.count(Invoice.id))
            .where(Invoice.organization_id == org.id)
            .group_by(Invoice.status)
        ).all()
        by_status = {st: int(cnt) for st, cnt in rows}
        failed_val_count = int(
            session.scalar(
                select(func.count(func.distinct(ValidationResultRow.invoice_id))).where(
                    ValidationResultRow.organization_id == org.id,
                    ValidationResultRow.passed.is_(False),
                    ValidationResultRow.severity.in_(["ERROR", "CRITICAL"]),
                )
            )
            or 0
        )
        dup_count = int(
            session.scalar(
                select(func.count(func.distinct(DuplicateCandidateRow.invoice_id))).where(
                    DuplicateCandidateRow.organization_id == org.id
                )
            )
            or 0
        )
        return {
            "organization_code": org.code,
            "total_invoices": sum(by_status.values()),
            "by_status": by_status,
            "pending_review": by_status.get("IN_REVIEW", 0) + by_status.get("READY_FOR_APPROVAL", 0),
            "approved": by_status.get("APPROVED", 0),
            "posted": by_status.get("POSTED", 0),
            "rejected": by_status.get("REJECTED", 0),
            "failed_processing": by_status.get("FAILED_PROCESSING", 0),
            "financial_exceptions": failed_val_count,
            "duplicate_candidates": dup_count,
        }

    @app.get("/api/v1/suppliers", tags=["suppliers"])
    def list_suppliers(
        org_code: Annotated[str, Depends(get_organization_code)],
        session: Annotated[Session, Depends(get_db)],
        settings: Annotated[AppSettings, Depends(get_settings)],
    ) -> list[dict[str, object]]:
        repo = InvoiceRepository(session)
        org = repo.get_or_create_organization(
            org_code,
            default_currency=settings.default_currency,
            validation_profile=settings.default_jurisdiction_profile,
        )
        suppliers = list(
            session.scalars(
                select(Supplier)
                .where(Supplier.organization_id == org.id)
                .order_by(Supplier.vendor_code.asc())
            ).all()
        )
        return [
            {
                "id": str(s.id),
                "vendor_code": s.vendor_code,
                "legal_name": s.legal_name,
                "tax_id": s.tax_id,
                "state_code": s.state_code,
                "status": s.status,
                "is_verified": s.is_verified,
            }
            for s in suppliers
        ]

    return app


app = create_app()
