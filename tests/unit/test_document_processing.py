"""Unit tests for Milestone 3 document understanding, layout, hashing, and Docling guard."""

from __future__ import annotations

import io

import pytest
from PIL import Image, ImageDraw
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from invoice_intel.core.exceptions import DocumentProcessingError
from invoice_intel.document_processing.docling_processor import DoclingDocumentProcessor
from invoice_intel.document_processing.factory import build_document_processor
from invoice_intel.document_processing.hashing import compute_dhash, hamming_distance
from invoice_intel.document_processing.pypdfium2_processor import PyPDFium2Processor


def _build_two_page_gst_pdf() -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    w, h = A4

    # Page 1: Header + line-item table (well-separated columns)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(40, h - 50, "TAX INVOICE")
    c.setFont("Helvetica", 10)
    c.drawString(40, h - 80, "Seller: Vertex Industrial Supplies Pvt Ltd")
    c.drawString(40, h - 98, "GSTIN: 27AABCV1234F1Z5")
    c.drawString(360, h - 80, "Invoice No: VIS/2026-27/001")
    c.drawString(360, h - 98, "Date: 2026-12-15")

    # Table rows with distinct horizontal gaps
    rows = [
        ("Item", "HSN", "Qty", "Rate", "Amount"),
        ("Valve", "8481", "10", "50000.00", "500000.00"),
        ("Gasket", "8484", "20", "1000.00", "20000.00"),
        ("Flange", "7307", "5", "4000.00", "20000.00"),
    ]
    col_x = [40, 200, 290, 370, 465]
    y = h - 160
    for row in rows:
        for x, val in zip(col_x, row, strict=True):
            c.drawString(x, y, val)
        y -= 20

    c.showPage()

    # Page 2: Tax summary & bank footer
    c.setFont("Helvetica-Bold", 12)
    c.drawString(40, h - 60, "Tax Summary (Page 2)")
    c.setFont("Helvetica", 10)
    c.drawString(40, h - 90, "Subtotal: 540000.00")
    c.drawString(40, h - 110, "CGST 9%: 48600.00")
    c.drawString(40, h - 130, "SGST 9%: 48600.00")
    c.drawString(40, h - 150, "Grand Total: 637200.00")
    c.showPage()
    c.save()
    return buf.getvalue()


def _make_png(variant: int = 0) -> bytes:
    img = Image.new("RGB", (120, 160), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    if variant == 0:
        draw.rectangle([10, 15, 110, 40], fill=(20, 20, 20))
        draw.line([10, 80, 100, 80], fill=(0, 0, 0), width=4)
    elif variant == 1:
        # Near duplicate with tiny brightness/pixel tweak
        draw.rectangle([11, 15, 110, 40], fill=(25, 25, 25))
        draw.line([10, 80, 100, 80], fill=(10, 10, 10), width=4)
    else:
        draw.ellipse([20, 60, 100, 140], fill=(0, 0, 0))
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def test_dhash_similarity_and_distance() -> None:
    h0 = compute_dhash(Image.open(io.BytesIO(_make_png(0))))
    h1 = compute_dhash(Image.open(io.BytesIO(_make_png(1))))
    h2 = compute_dhash(Image.open(io.BytesIO(_make_png(2))))

    assert len(h0) == 16
    assert hamming_distance(h0, h0) == 0
    assert hamming_distance(h0, h1) < hamming_distance(h0, h2)


def test_pypdfium2_parses_multipage_pdf_with_bboxes_and_tables() -> None:
    pdf_bytes = _build_two_page_gst_pdf()
    processor = PyPDFium2Processor()
    result = processor.process(
        document_id="doc-mp-1",
        organization_id="org-demo",
        content=pdf_bytes,
        mime_type="application/pdf",
        max_pages=10,
        render_dpi=120,
    )

    assert result.page_count == 2
    assert result.metrics.pages_with_text == 2
    assert result.metrics.peak_rss_mb >= result.metrics.start_rss_mb
    assert result.metrics.elapsed_ms >= 0

    page1, page2 = result.pages
    assert page1.has_embedded_text is True
    assert len(page1.perceptual_hash) == 16
    assert len(page1.spans) > 0
    assert "VIS/2026-27/001" in page1.raw_text
    assert "Grand Total: 637200.00" in page2.raw_text
    assert page1.tables, "Expected multi-column line-item table on page 1"
    assert page1.tables[0].col_count >= 4

    # All normalized bounding boxes must stay strictly within [0.0, 1.0]
    for span in page1.spans:
        assert 0.0 <= span.bbox.x0 < span.bbox.x1 <= 1.0
        assert 0.0 <= span.bbox.y0 < span.bbox.y1 <= 1.0

    # Verify direct conversion to canonical EvidenceRef
    ev = page1.spans[0].to_evidence_ref(document_id="doc-mp-1", model_version="pypdfium2")
    assert ev.page_number == 1
    assert ev.bbox is not None


def test_pypdfium2_enforces_max_pages_and_rejects_corrupt_pdf() -> None:
    pdf_bytes = _build_two_page_gst_pdf()
    processor = PyPDFium2Processor()

    with pytest.raises(DocumentProcessingError, match="max_pages"):
        processor.process(
            document_id="doc-limit",
            organization_id="org-demo",
            content=pdf_bytes,
            mime_type="application/pdf",
            max_pages=1,
        )

    with pytest.raises(DocumentProcessingError, match="Failed to open PDF"):
        processor.process(
            document_id="doc-bad",
            organization_id="org-demo",
            content=b"%PDF-1.7\ncorrupted garbage",
            mime_type="application/pdf",
        )


def test_image_processing_computes_dhash_and_warns_ocr_needed() -> None:
    png_bytes = _make_png(0)
    processor = PyPDFium2Processor()
    result = processor.process(
        document_id="doc-img-1",
        organization_id="org-demo",
        content=png_bytes,
        mime_type="image/png",
    )
    assert result.page_count == 1
    assert result.pages[0].has_embedded_text is False
    assert result.pages[0].width_px == 120
    assert result.pages[0].height_px == 160
    assert len(result.pages[0].perceptual_hash) == 16
    assert any("OCR" in w for w in result.warnings)


def test_docling_lazy_adapter_and_factory() -> None:
    assert isinstance(build_document_processor("pypdfium2_baseline"), PyPDFium2Processor)
    docling = build_document_processor("docling")
    assert isinstance(docling, DoclingDocumentProcessor)

    with pytest.raises(DocumentProcessingError, match="docling"):
        docling.process(
            document_id="d1",
            organization_id="o1",
            content=b"%PDF-1.7",
            mime_type="application/pdf",
        )

    with pytest.raises(DocumentProcessingError, match="Unknown document processor"):
        build_document_processor("nonexistent_backend")
