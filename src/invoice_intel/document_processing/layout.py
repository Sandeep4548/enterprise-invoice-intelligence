"""Geometry-based line and table-row clustering from normalized text spans.

Runs purely on CPU with zero ML weights, providing a deterministic layout
baseline while preserving cell-level bounding boxes for evidence highlighting.
"""

from __future__ import annotations

from invoice_intel.core.schemas.evidence import BoundingBox
from invoice_intel.document_processing.schemas import (
    ExtractedTable,
    LayoutLine,
    TableCell,
    TextSpan,
)


def _merge_boxes(boxes: list[BoundingBox]) -> BoundingBox:
    return BoundingBox(
        x0=min(b.x0 for b in boxes),
        y0=min(b.y0 for b in boxes),
        x1=max(b.x1 for b in boxes),
        y1=max(b.y1 for b in boxes),
        coordinate_unit=boxes[0].coordinate_unit,
    )


def _group_spans_into_cells(
    spans: list[TextSpan], *, x_gap_threshold: float
) -> list[tuple[str, BoundingBox]]:
    ordered = sorted(spans, key=lambda s: (s.bbox.x0, s.bbox.y0))
    groups: list[list[TextSpan]] = []
    for span in ordered:
        if not groups:
            groups.append([span])
            continue
        prev_x1 = max(item.bbox.x1 for item in groups[-1])
        if (span.bbox.x0 - prev_x1) > x_gap_threshold:
            groups.append([span])
        else:
            groups[-1].append(span)

    cells: list[tuple[str, BoundingBox]] = []
    for group in groups:
        text = " ".join(s.text.strip() for s in group if s.text.strip()).strip()
        if text:
            cells.append((text, _merge_boxes([s.bbox for s in group])))
    return cells


def cluster_spans_into_lines(
    spans: list[TextSpan],
    *,
    y_tolerance: float = 0.008,
) -> list[LayoutLine]:
    """Group spatially aligned spans into ordered top-to-bottom horizontal lines."""
    if not spans:
        return []

    sorted_spans = sorted(
        spans, key=lambda s: (((s.bbox.y0 + s.bbox.y1) / 2.0), s.bbox.x0)
    )
    buckets: list[tuple[float, list[TextSpan]]] = []

    for span in sorted_spans:
        cy = (span.bbox.y0 + span.bbox.y1) / 2.0
        placed = False
        for idx, (bucket_y, bucket_spans) in enumerate(buckets):
            if abs(cy - bucket_y) <= y_tolerance:
                bucket_spans.append(span)
                new_avg = sum(
                    (s.bbox.y0 + s.bbox.y1) / 2.0 for s in bucket_spans
                ) / len(bucket_spans)
                buckets[idx] = (new_avg, bucket_spans)
                placed = True
                break
        if not placed:
            buckets.append((cy, [span]))

    buckets.sort(key=lambda item: item[0])

    lines: list[LayoutLine] = []
    for _, bucket_spans in buckets:
        ordered = sorted(bucket_spans, key=lambda s: s.bbox.x0)
        text = " ".join(s.text.strip() for s in ordered if s.text.strip()).strip()
        if not text:
            continue
        lines.append(
            LayoutLine(
                page_number=ordered[0].page_number,
                text=text,
                bbox=_merge_boxes([s.bbox for s in ordered]),
                spans=ordered,
            )
        )
    return lines


def detect_tables_from_lines(
    lines: list[LayoutLine],
    *,
    min_columns: int = 3,
    min_rows: int = 2,
    x_gap_threshold: float = 0.025,
    max_row_vertical_gap: float = 0.055,
) -> list[ExtractedTable]:
    """Detect contiguous multi-column row blocks as lightweight `ExtractedTable`s."""
    if not lines:
        return []

    tables: list[ExtractedTable] = []
    current_rows: list[list[tuple[str, BoundingBox]]] = []
    prev_y1: float | None = None

    def _flush() -> None:
        if len(current_rows) < min_rows:
            current_rows.clear()
            return
        table_cells: list[list[TableCell]] = []
        all_boxes: list[BoundingBox] = []
        for r_idx, row in enumerate(current_rows):
            row_cells: list[TableCell] = []
            for c_idx, (cell_text, cell_box) in enumerate(row):
                row_cells.append(
                    TableCell(
                        row_index=r_idx,
                        col_index=c_idx,
                        text=cell_text,
                        bbox=cell_box,
                    )
                )
                all_boxes.append(cell_box)
            table_cells.append(row_cells)
        tables.append(
            ExtractedTable(
                page_number=lines[0].page_number,
                bbox=_merge_boxes(all_boxes),
                rows=table_cells,
            )
        )
        current_rows.clear()

    for line in lines:
        cells = _group_spans_into_cells(line.spans, x_gap_threshold=x_gap_threshold)
        is_table_candidate = len(cells) >= min_columns
        vertical_break = (
            prev_y1 is not None and (line.bbox.y0 - prev_y1) > max_row_vertical_gap
        )
        if is_table_candidate and not vertical_break:
            current_rows.append(cells)
            prev_y1 = line.bbox.y1
        else:
            _flush()
            if is_table_candidate:
                current_rows.append(cells)
                prev_y1 = line.bbox.y1
            else:
                prev_y1 = None

    _flush()
    return tables
