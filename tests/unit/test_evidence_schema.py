"""Unit tests for field-level evidence and bounding box schemas."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from invoice_intel.core.schemas import BoundingBox, EvidenceRef, ExtractionMethod


def test_valid_normalized_bbox_and_evidence() -> None:
    box = BoundingBox(x0=0.1, y0=0.2, x1=0.45, y1=0.25)
    ev = EvidenceRef(
        document_id="doc-001",
        page_number=1,
        bbox=box,
        source_text="INV-2026-0042",
        extraction_method=ExtractionMethod.EMBEDDED_TEXT,
        confidence=0.98,
        model_version="baseline-v1",
    )
    assert ev.page_number == 1
    assert ev.bbox is not None
    assert ev.bbox.x1 == 0.45


def test_bbox_rejects_inverted_coordinates() -> None:
    with pytest.raises(ValidationError):
        BoundingBox(x0=0.5, y0=0.2, x1=0.4, y1=0.3)


def test_normalized_bbox_rejects_out_of_range() -> None:
    with pytest.raises(ValidationError):
        BoundingBox(x0=0.1, y0=0.2, x1=1.2, y1=0.5, coordinate_unit="normalized")


def test_pixel_bbox_allows_coordinates_above_one() -> None:
    box = BoundingBox(x0=100, y0=200, x1=420, y1=260, coordinate_unit="pixels")
    assert box.x1 == 420


def test_evidence_requires_anchor() -> None:
    with pytest.raises(ValidationError):
        EvidenceRef(
            document_id="doc-001",
            extraction_method=ExtractionMethod.OCR,
        )


def test_evidence_with_bbox_requires_page_number() -> None:
    with pytest.raises(ValidationError):
        EvidenceRef(
            document_id="doc-001",
            bbox=BoundingBox(x0=0.1, y0=0.1, x1=0.2, y1=0.2),
            extraction_method=ExtractionMethod.OCR,
        )


def test_evidence_supports_xml_path_without_page_number() -> None:
    ev = EvidenceRef(
        document_id="xml-doc-1",
        xml_element_path="/Invoice/cbc:ID",
        source_text="EU-2026-01",
        extraction_method=ExtractionMethod.XML_STRUCTURED,
    )
    assert ev.xml_element_path == "/Invoice/cbc:ID"
