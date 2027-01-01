"""Field-level evidence and provenance schemas.

Every extracted invoice field should link back to one or more concrete source
anchors (page number, bounding box, source text snippet, or XML element path).
"""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ExtractionMethod(StrEnum):
    """Source mechanism that produced an extracted value."""

    EMBEDDED_TEXT = "EMBEDDED_TEXT"
    OCR = "OCR"
    LAYOUT_TABLE = "LAYOUT_TABLE"
    RULE_BASED = "RULE_BASED"
    VLM = "VLM"
    LLM = "LLM"
    XML_STRUCTURED = "XML_STRUCTURED"
    MANUAL_REVIEW = "MANUAL_REVIEW"
    DERIVED = "DERIVED"


class BoundingBox(BaseModel):
    """Rectangular coordinate region locating a value on a rendered invoice page.

    Note: Coordinates are geometric positions (not accounting numbers), so float
    is appropriate here. By default coordinates are normalized to [0.0, 1.0].
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    x0: float
    y0: float
    x1: float
    y1: float
    coordinate_unit: Literal["normalized", "pdf_points", "pixels"] = "normalized"

    @model_validator(mode="after")
    def _validate_box(self) -> BoundingBox:
        if self.x0 < 0 or self.y0 < 0 or self.x1 < 0 or self.y1 < 0:
            raise ValueError("BoundingBox coordinates must be non-negative.")
        if self.coordinate_unit == "normalized" and (
            self.x0 > 1.0 or self.y0 > 1.0 or self.x1 > 1.0 or self.y1 > 1.0
        ):
            raise ValueError("Normalized BoundingBox coordinates must lie in [0.0, 1.0].")
        if self.x1 <= self.x0 or self.y1 <= self.y0:
            raise ValueError("BoundingBox requires x1 > x0 and y1 > y0.")
        return self


class EvidenceRef(BaseModel):
    """Provenance record connecting a single extracted field to its source document.

    `confidence` represents the raw model/OCR score when available; it is NOT a
    calibrated probability of correctness.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    document_id: str = Field(min_length=1)
    page_number: int | None = Field(default=None, ge=1)
    bbox: BoundingBox | None = None
    source_text: str | None = None
    extraction_method: ExtractionMethod
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    xml_element_path: str | None = None
    model_version: str | None = None

    @model_validator(mode="after")
    def _require_provenance_anchor(self) -> EvidenceRef:
        has_text = bool(self.source_text and self.source_text.strip())
        has_xml = bool(self.xml_element_path and self.xml_element_path.strip())
        if self.bbox is None and not has_text and not has_xml and self.page_number is None:
            raise ValueError(
                "EvidenceRef requires at least one provenance anchor "
                "(page_number, bbox, source_text, or xml_element_path)."
            )
        if self.bbox is not None and self.page_number is None:
            raise ValueError("EvidenceRef with a bbox must specify page_number.")
        return self


FieldEvidenceMap = dict[str, list[EvidenceRef]]
