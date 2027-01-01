"""CPU-friendly baseline document processor powered by `pypdfium2` and `Pillow`.

Processes one page at a time and releases native handles immediately to stay
well inside the memory envelope of an 8 GB RAM development laptop.
"""

from __future__ import annotations

import io
import time
from typing import Any

import psutil
import pypdfium2 as pdfium
from PIL import Image, UnidentifiedImageError

from invoice_intel.core.exceptions import DocumentProcessingError
from invoice_intel.core.schemas.evidence import BoundingBox, ExtractionMethod
from invoice_intel.document_processing.hashing import compute_dhash
from invoice_intel.document_processing.layout import (
    cluster_spans_into_lines,
    detect_tables_from_lines,
)
from invoice_intel.document_processing.schemas import (
    DocumentProcessingResult,
    PageArtifacts,
    ProcessingMetrics,
    TextSpan,
)

_IMAGE_MIME_TYPES = frozenset(
    {"image/png", "image/jpeg", "image/tiff", "image/webp"}
)


def _rss_mb(proc: psutil.Process) -> float:
    return round(proc.memory_info().rss / (1024 * 1024), 2)


def _pdf_rect_to_normalized_bbox(
    left: float,
    bottom: float,
    right: float,
    top: float,
    width_pt: float,
    height_pt: float,
) -> BoundingBox | None:
    if width_pt <= 0 or height_pt <= 0:
        return None
    x0 = max(0.0, min(1.0, left / width_pt))
    x1 = max(0.0, min(1.0, right / width_pt))
    y0 = max(0.0, min(1.0, 1.0 - (top / height_pt)))
    y1 = max(0.0, min(1.0, 1.0 - (bottom / height_pt)))
    if x1 <= x0 or y1 <= y0:
        return None
    return BoundingBox(
        x0=round(x0, 6),
        y0=round(y0, 6),
        x1=round(x1, 6),
        y1=round(y1, 6),
        coordinate_unit="normalized",
    )


def _extract_spans_from_textpage(
    *,
    textpage: Any,
    page_number: int,
    width_pt: float,
    height_pt: float,
) -> list[TextSpan]:
    spans: list[TextSpan] = []
    rect_count = textpage.count_rects()
    for rect_idx in range(rect_count):
        left, bottom, right, top = textpage.get_rect(rect_idx)
        bbox = _pdf_rect_to_normalized_bbox(left, bottom, right, top, width_pt, height_pt)
        if bbox is None:
            continue
        raw = textpage.get_text_bounded(left, bottom, right, top)
        text = " ".join(raw.split())
        if not text:
            continue
        spans.append(
            TextSpan(
                page_number=page_number,
                text=text,
                bbox=bbox,
                extraction_method=ExtractionMethod.EMBEDDED_TEXT,
            )
        )
    return spans


class PyPDFium2Processor:
    """Default local document processor: PDF rendering, embedded text, layout, dHash."""

    backend_name: str = "pypdfium2_baseline"

    def process(
        self,
        *,
        document_id: str,
        organization_id: str,
        content: bytes,
        mime_type: str,
        max_pages: int = 25,
        render_dpi: int = 150,
    ) -> DocumentProcessingResult:
        proc = psutil.Process()
        start_rss = _rss_mb(proc)
        peak_rss = start_rss
        started = time.perf_counter()
        warnings: list[str] = []

        if mime_type == "application/pdf":
            pages, peak_rss = self._process_pdf(
                content=content,
                max_pages=max_pages,
                render_dpi=render_dpi,
                proc=proc,
                initial_peak=peak_rss,
                warnings=warnings,
            )
        elif mime_type in _IMAGE_MIME_TYPES:
            pages, peak_rss = self._process_image(
                content=content,
                proc=proc,
                initial_peak=peak_rss,
                warnings=warnings,
            )
        else:
            raise DocumentProcessingError(
                f"Unsupported MIME type for document processing: {mime_type!r}."
            )

        elapsed_ms = int((time.perf_counter() - started) * 1000)
        end_rss = _rss_mb(proc)
        peak_rss = max(peak_rss, end_rss)
        pages_with_text = sum(1 for p in pages if p.has_embedded_text)

        return DocumentProcessingResult(
            document_id=document_id,
            organization_id=organization_id,
            mime_type=mime_type,
            page_count=len(pages),
            pages=pages,
            metrics=ProcessingMetrics(
                backend=self.backend_name,
                elapsed_ms=elapsed_ms,
                start_rss_mb=start_rss,
                peak_rss_mb=peak_rss,
                end_rss_mb=end_rss,
                page_count=len(pages),
                pages_with_text=pages_with_text,
            ),
            warnings=warnings,
        )

    def _process_pdf(
        self,
        *,
        content: bytes,
        max_pages: int,
        render_dpi: int,
        proc: psutil.Process,
        initial_peak: float,
        warnings: list[str],
    ) -> tuple[list[PageArtifacts], float]:
        peak_rss = initial_peak
        try:
            pdf = pdfium.PdfDocument(content)
        except Exception as exc:
            raise DocumentProcessingError(f"Failed to open PDF document: {exc}") from exc

        try:
            total_pages = len(pdf)
            if total_pages == 0:
                raise DocumentProcessingError("PDF document contains zero pages.")
            if total_pages > max_pages:
                raise DocumentProcessingError(
                    f"PDF has {total_pages} pages, exceeding max_pages limit ({max_pages})."
                )

            scale = render_dpi / 72.0
            pages: list[PageArtifacts] = []

            for page_idx in range(total_pages):
                page_number = page_idx + 1
                page = pdf[page_idx]
                textpage = None
                bitmap = None
                pil_image = None
                try:
                    width_pt, height_pt = page.get_size()
                    textpage = page.get_textpage()
                    raw_text = textpage.get_text_bounded().strip()
                    spans = _extract_spans_from_textpage(
                        textpage=textpage,
                        page_number=page_number,
                        width_pt=float(width_pt),
                        height_pt=float(height_pt),
                    )
                    lines = cluster_spans_into_lines(spans)
                    tables = detect_tables_from_lines(lines)

                    bitmap = page.render(scale=scale)
                    pil_image = bitmap.to_pil()
                    width_px, height_px = pil_image.size
                    perceptual_hash = compute_dhash(pil_image)

                    has_text = bool(raw_text)
                    if not has_text:
                        warnings.append(
                            f"Page {page_number} has no embedded text; "
                            "OCR or cloud VLM extraction is required for this page."
                        )

                    pages.append(
                        PageArtifacts(
                            page_number=page_number,
                            width_pt=round(float(width_pt), 2),
                            height_pt=round(float(height_pt), 2),
                            width_px=width_px,
                            height_px=height_px,
                            has_embedded_text=has_text,
                            perceptual_hash=perceptual_hash,
                            raw_text=raw_text,
                            spans=spans,
                            lines=lines,
                            tables=tables,
                        )
                    )
                    peak_rss = max(peak_rss, _rss_mb(proc))
                finally:
                    if pil_image is not None:
                        pil_image.close()
                    if bitmap is not None:
                        bitmap.close()
                    if textpage is not None:
                        textpage.close()
                    page.close()

            return pages, peak_rss
        finally:
            pdf.close()

    def _process_image(
        self,
        *,
        content: bytes,
        proc: psutil.Process,
        initial_peak: float,
        warnings: list[str],
    ) -> tuple[list[PageArtifacts], float]:
        try:
            with Image.open(io.BytesIO(content)) as img:
                img.load()
                width_px, height_px = img.size
                perceptual_hash = compute_dhash(img)
        except (UnidentifiedImageError, OSError) as exc:
            raise DocumentProcessingError(f"Failed to decode image document: {exc}") from exc

        warnings.append(
            "Image document requires OCR or cloud VLM extraction for text content; "
            "no embedded text layer exists."
        )
        peak_rss = max(initial_peak, _rss_mb(proc))
        return (
            [
                PageArtifacts(
                    page_number=1,
                    width_px=width_px,
                    height_px=height_px,
                    has_embedded_text=False,
                    perceptual_hash=perceptual_hash,
                )
            ],
            peak_rss,
        )
