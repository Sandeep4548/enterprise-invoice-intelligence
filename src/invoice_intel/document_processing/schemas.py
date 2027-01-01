"""Structured document-processing artifacts preserving page and bounding-box provenance."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from invoice_intel.core.schemas.evidence import BoundingBox, EvidenceRef, ExtractionMethod


class TextSpan(BaseModel):
    """Single extracted text token/segment anchored to a page bounding box."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    page_number: int = Field(ge=1)
    text: str
    bbox: BoundingBox
    extraction_method: ExtractionMethod = ExtractionMethod.EMBEDDED_TEXT
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)

    def to_evidence_ref(self, *, document_id: str, model_version: str | None = None) -> EvidenceRef:
        """Convert this span directly into a canonical field-level `EvidenceRef`."""
        return EvidenceRef(
            document_id=document_id,
            page_number=self.page_number,
            bbox=self.bbox,
            source_text=self.text,
            extraction_method=self.extraction_method,
            confidence=self.confidence,
            model_version=model_version,
        )


class LayoutLine(BaseModel):
    """Ordered horizontal line reconstructed from spatially aligned `TextSpan`s."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    page_number: int = Field(ge=1)
    text: str
    bbox: BoundingBox
    spans: list[TextSpan] = Field(default_factory=list)

    def to_evidence_ref(
        self,
        *,
        document_id: str,
        extraction_method: ExtractionMethod = ExtractionMethod.EMBEDDED_TEXT,
        model_version: str | None = None,
    ) -> EvidenceRef:
        return EvidenceRef(
            document_id=document_id,
            page_number=self.page_number,
            bbox=self.bbox,
            source_text=self.text,
            extraction_method=extraction_method,
            model_version=model_version,
        )


class TableCell(BaseModel):
    """Cell recovered from a multi-column document region."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    row_index: int = Field(ge=0)
    col_index: int = Field(ge=0)
    text: str
    bbox: BoundingBox

    def to_evidence_ref(
        self,
        *,
        document_id: str,
        page_number: int,
        model_version: str | None = None,
    ) -> EvidenceRef:
        return EvidenceRef(
            document_id=document_id,
            page_number=page_number,
            bbox=self.bbox,
            source_text=self.text,
            extraction_method=ExtractionMethod.LAYOUT_TABLE,
            model_version=model_version,
        )


class ExtractedTable(BaseModel):
    """Recovered table structure with row/column cells and bounding box."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    page_number: int = Field(ge=1)
    bbox: BoundingBox
    rows: list[list[TableCell]] = Field(default_factory=list)
    extraction_method: ExtractionMethod = ExtractionMethod.LAYOUT_TABLE

    @property
    def row_count(self) -> int:
        return len(self.rows)

    @property
    def col_count(self) -> int:
        return max((len(r) for r in self.rows), default=0)


class PageArtifacts(BaseModel):
    """Extracted artifacts and perceptual fingerprint for a single invoice page."""

    model_config = ConfigDict(extra="forbid")

    page_number: int = Field(ge=1)
    width_pt: float | None = None
    height_pt: float | None = None
    width_px: int = Field(ge=1)
    height_px: int = Field(ge=1)
    has_embedded_text: bool
    perceptual_hash: str
    raw_text: str = ""
    spans: list[TextSpan] = Field(default_factory=list)
    lines: list[LayoutLine] = Field(default_factory=list)
    tables: list[ExtractedTable] = Field(default_factory=list)
    rendered_image_key: str | None = None


class ProcessingMetrics(BaseModel):
    """Resource and timing measurements recorded for local laptop monitoring."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    backend: str
    elapsed_ms: int = Field(ge=0)
    start_rss_mb: float = Field(ge=0.0)
    peak_rss_mb: float = Field(ge=0.0)
    end_rss_mb: float = Field(ge=0.0)
    page_count: int = Field(ge=1)
    pages_with_text: int = Field(ge=0)


class DocumentProcessingResult(BaseModel):
    """Full parsed representation of an invoice document with provenance."""

    model_config = ConfigDict(extra="forbid")

    document_id: str
    organization_id: str
    mime_type: str
    page_count: int = Field(ge=1)
    pages: list[PageArtifacts]
    metrics: ProcessingMetrics
    warnings: list[str] = Field(default_factory=list)

    @property
    def full_text(self) -> str:
        return "\n\n".join(
            f"--- PAGE {page.page_number} ---\n{page.raw_text}".rstrip()
            for page in self.pages
        )

    @property
    def total_spans(self) -> int:
        return sum(len(p.spans) for p in self.pages)

    @property
    def total_tables(self) -> int:
        return sum(len(p.tables) for p in self.pages)
