"""Deterministic, seeded synthetic India-first AP invoice PDF & ERP generator.

Generates:
- Realistic multi-layout GST invoice PDFs (strictly template-disjoint splits)
- Ground-truth `CanonicalInvoice` JSON annotations
- Matching mock ERP Vendor Master, Purchase Orders, and Goods Receipt Notes
- Independent `dev` and `golden_eval` splits (vendor-disjoint + template-disjoint)
"""

from __future__ import annotations

import hashlib
import random
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from invoice_intel.core.schemas.invoice import (
    AllowanceOrCharge,
    CanonicalInvoice,
    CreditNoteReference,
    InvoiceLineItem,
    InvoiceType,
    MonetaryTotals,
    PartyAddress,
    PartyInfo,
    PaymentDetails,
    PrepaymentInfo,
    TaxBreakdownItem,
    TaxType,
)
from invoice_intel.datasets.schemas import (
    DatasetSampleRecord,
    GoodsReceiptLineRecord,
    GoodsReceiptRecord,
    PurchaseOrderLineRecord,
    PurchaseOrderRecord,
    ScenarioType,
    SyntheticSplitManifest,
    VendorBankRecord,
    VendorRecord,
)

BUYER_PARTY = PartyInfo(
    legal_name="Horizon Manufacturing India Ltd",
    tax_id="27AAACH5678M1Z2",
    address=PartyAddress(
        line1="Plot 42, MIDC Chakan",
        city="Pune",
        state="Maharashtra",
        state_code="27",
        postal_code="410501",
        country_code="IN",
    ),
)

DEV_TEMPLATES: tuple[str, ...] = ("classic_corporate", "modern_sidebar")
GOLDEN_TEMPLATES: tuple[str, ...] = ("compact_ledger",)

_TWO_DP = Decimal("0.01")
_HUNDRED = Decimal("100")


def _q2(value: Decimal) -> Decimal:
    return value.quantize(_TWO_DP, rounding=ROUND_HALF_UP)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _make_vendor(
    code: str,
    name: str,
    tax_id: str,
    state_code: str,
    city: str,
    bank: str,
    ifsc: str,
    last4: str,
) -> VendorRecord:
    fp = hashlib.sha256(f"{code}:{ifsc}:{last4}".encode()).hexdigest()[:24]
    return VendorRecord(
        vendor_code=code,
        legal_name=name,
        tax_id=tax_id,
        state_code=state_code,
        city=city,
        bank_account=VendorBankRecord(
            bank_name=bank,
            account_holder_name=name,
            ifsc_code=ifsc,
            account_number_masked=f"XXXX-XXXX-{last4}",
            account_number_last4=last4,
            account_fingerprint=fp,
        ),
    )


DEV_VENDORS: tuple[VendorRecord, ...] = (
    _make_vendor("DEV-V01", "Vertex Industrial Supplies Pvt Ltd", "27AABCV1001F1Z5", "27", "Mumbai", "HDFC Bank", "HDFC0001001", "4101"),
    _make_vendor("DEV-V02", "Deccan Precision Engineering LLP", "29AABCD2002G1Z8", "29", "Bengaluru", "ICICI Bank", "ICIC0002002", "5202"),
    _make_vendor("DEV-V03", "Capital Office Logistics Pvt Ltd", "07AABCC3003H1Z2", "07", "New Delhi", "State Bank of India", "SBIN0003003", "6303"),
    _make_vendor("DEV-V04", "Coromandel Steel & Alloys Ltd", "33AABCC4004J1Z9", "33", "Chennai", "Axis Bank", "UTIB0004004", "7404"),
    _make_vendor("DEV-V05", "Sabarmati Packaging Systems", "24AABCS5005K1Z1", "24", "Ahmedabad", "Kotak Mahindra Bank", "KKBK0005005", "8505"),
    _make_vendor("DEV-V06", "Hooghly Electrical Components Pvt Ltd", "19AABCH6006L1Z4", "19", "Kolkata", "HDFC Bank", "HDFC0006006", "9606"),
)

GOLDEN_VENDORS: tuple[VendorRecord, ...] = (
    _make_vendor("GLD-V01", "Sahyadri Automation Tech Pvt Ltd", "27AABGS7001M1Z3", "27", "Pune", "ICICI Bank", "ICIC0007001", "1701"),
    _make_vendor("GLD-V02", "Kaveri Bearings & Drives Ltd", "29AABGK8002N1Z6", "29", "Mysuru", "HDFC Bank", "HDFC0008002", "2802"),
    _make_vendor("GLD-V03", "Indraprastha Advisory Services LLP", "07AABGI9003P1Z7", "07", "Gurugram", "Axis Bank", "UTIB0009003", "3903"),
    _make_vendor("GLD-V04", "Charminar Polymers Pvt Ltd", "36AABGC9504Q1Z1", "36", "Hyderabad", "State Bank of India", "SBIN0009504", "4904"),
)

_CATALOG: tuple[tuple[str, str, str, Decimal, Decimal], ...] = (
    ("ITM-101", "Industrial Ball Valve", "8481", Decimal("12500.00"), Decimal("18")),
    ("ITM-102", "Spiral Wound Gasket", "8484", Decimal("850.00"), Decimal("18")),
    ("ITM-103", "Carbon Steel Flange", "7307", Decimal("3200.00"), Decimal("18")),
    ("ITM-104", "Hydraulic Hose Assembly", "4009", Decimal("4500.00"), Decimal("12")),
    ("ITM-105", "Corrugated Export Carton", "4819", Decimal("220.00"), Decimal("5")),
    ("ITM-106", "Precision Bearing Unit", "8482", Decimal("6800.00"), Decimal("28")),
    ("ITM-107", "PLC Control Cable 50m", "8544", Decimal("9400.00"), Decimal("18")),
    ("ITM-108", "Safety Helmet ISI", "6506", Decimal("650.00"), Decimal("12")),
)


def _render_invoice_pdf(
    invoice: CanonicalInvoice,
    *,
    template_name: str,
    output_path: Path,
) -> int:
    """Render a `CanonicalInvoice` into a visually distinct PDF template."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(output_path), pagesize=A4)
    w, h = A4
    page_count = 1

    def _draw_header(page_num: int) -> float:
        if template_name == "classic_corporate":
            c.setStrokeColor(colors.HexColor("#1e3a5f"))
            c.setLineWidth(2)
            c.line(36, h - 38, w - 36, h - 38)
            c.setFont("Helvetica-Bold", 15)
            c.setFillColor(colors.HexColor("#1e3a5f"))
            doc_title = "CREDIT NOTE" if invoice.invoice_type == InvoiceType.CREDIT_NOTE else "TAX INVOICE"
            c.drawCentredString(w / 2, h - 60, doc_title)
            c.setFillColor(colors.black)
            c.setFont("Helvetica", 9)
            c.drawString(40, h - 86, f"Seller: {invoice.seller.legal_name}")
            c.drawString(40, h - 100, f"GSTIN: {invoice.seller.tax_id}")
            c.drawString(40, h - 114, f"Buyer: {invoice.buyer.legal_name} ({invoice.buyer.tax_id})")
            c.drawString(355, h - 86, f"Invoice No: {invoice.invoice_number}")
            c.drawString(355, h - 100, f"Invoice Date: {invoice.invoice_date.isoformat()}")
            c.drawString(355, h - 114, f"PO Ref: {', '.join(invoice.po_references) or 'N/A'} | POS: {invoice.place_of_supply or 'N/A'}")
            if page_num > 1:
                c.drawString(355, h - 128, f"Page {page_num} (Continued)")
            return h - 150

        if template_name == "modern_sidebar":
            c.setFillColor(colors.HexColor("#0f766e"))
            c.rect(0, 0, 16, h, fill=1, stroke=0)
            c.setFillColor(colors.HexColor("#0f766e"))
            c.setFont("Helvetica-Bold", 14)
            doc_title = "CREDIT NOTE" if invoice.invoice_type == InvoiceType.CREDIT_NOTE else "INVOICE"
            c.drawString(36, h - 52, f"{doc_title}  •  {invoice.seller.legal_name}")
            c.setFillColor(colors.black)
            c.setFont("Helvetica", 9)
            c.drawString(36, h - 72, f"Seller GSTIN: {invoice.seller.tax_id}")
            c.drawString(36, h - 86, f"Bill To: {invoice.buyer.legal_name}")
            c.drawString(36, h - 100, f"Buyer GSTIN: {invoice.buyer.tax_id}")
            c.drawRightString(w - 36, h - 72, f"No: {invoice.invoice_number}")
            c.drawRightString(w - 36, h - 86, f"Date: {invoice.invoice_date.isoformat()}")
            c.drawRightString(w - 36, h - 100, f"PO: {', '.join(invoice.po_references) or 'NONE'} | Page {page_num}")
            c.setStrokeColor(colors.HexColor("#cbd5e1"))
            c.setLineWidth(1)
            c.line(36, h - 114, w - 36, h - 114)
            return h - 138

        # compact_ledger (held-out golden_eval template!)
        c.setStrokeColor(colors.black)
        c.setLineWidth(1)
        c.rect(32, h - 122, w - 64, 92, fill=0, stroke=1)
        c.setFont("Courier-Bold", 12)
        tag = "CR NOTE" if invoice.invoice_type == InvoiceType.CREDIT_NOTE else "GST INV"
        c.drawString(42, h - 48, f"{tag} | {invoice.invoice_number}")
        c.setFont("Courier", 8.5)
        c.drawString(42, h - 64, f"FROM: {invoice.seller.legal_name} [{invoice.seller.tax_id}]")
        c.drawString(42, h - 78, f"TO:   {invoice.buyer.legal_name} [{invoice.buyer.tax_id}]")
        c.drawString(42, h - 92, f"DATE: {invoice.invoice_date.isoformat()}  DUE: {invoice.due_date.isoformat() if invoice.due_date else 'N/A'}  POS: {invoice.place_of_supply or 'N/A'}")
        c.drawString(42, h - 106, f"PO:   {', '.join(invoice.po_references) or 'N/A'}  RCM: {'YES' if invoice.is_reverse_charge else 'NO'}  P{page_num}")
        return h - 144

    col_x = [38, 225, 290, 340, 415, 488]
    font_name = "Courier" if template_name == "compact_ledger" else "Helvetica"

    def _draw_table_header(y_pos: float) -> float:
        c.setFont(f"{font_name}-Bold", 8.5)
        for x, label in zip(col_x, ("Description", "HSN", "Qty", "Rate", "Tax%", "Taxable"), strict=True):
            c.drawString(x, y_pos, label)
        c.setLineWidth(0.6)
        c.line(36, y_pos - 5, w - 36, y_pos - 5)
        return y_pos - 18

    y = _draw_header(page_count)
    if invoice.line_items:
        y = _draw_table_header(y)
        c.setFont(font_name, 8.5)
        for item in invoice.line_items:
            if y < 140:
                c.showPage()
                page_count += 1
                y = _draw_header(page_count)
                y = _draw_table_header(y)
                c.setFont(font_name, 8.5)
            vals = (
                item.description[:30],
                item.hsn_sac_code or "-",
                str(item.quantity),
                f"{item.unit_price:.2f}",
                f"{item.tax_rate_percent:.0f}" if item.tax_rate_percent is not None else "-",
                f"{item.taxable_amount:.2f}",
            )
            for x, val in zip(col_x, vals, strict=True):
                c.drawString(x, y, val)
            y -= 17

    if y < 160:
        c.showPage()
        page_count += 1
        y = _draw_header(page_count)

    y -= 16
    c.setFont(f"{font_name}-Bold", 9)
    c.drawString(38, y, "Tax & Financial Summary")
    y -= 16
    c.setFont(font_name, 9)
    for t in invoice.tax_breakdown:
        c.drawString(38, y, f"{t.tax_type.value} ({t.tax_rate_percent}%): {invoice.currency} {t.tax_amount:.2f}")
        y -= 14

    totals = invoice.totals
    if totals.allowance_total != 0:
        c.drawString(320, y + 14, f"Discount: -{totals.allowance_total:.2f}")
    if totals.charge_total != 0:
        c.drawString(320, y, f"Freight/Charges: +{totals.charge_total:.2f}")
        y -= 14
    c.drawString(320, y, f"Taxable Subtotal: {invoice.currency} {totals.taxable_total:.2f}")
    y -= 14
    c.drawString(320, y, f"Tax Total: {invoice.currency} {totals.tax_total:.2f}")
    y -= 14
    if totals.rounding_amount != 0:
        c.drawString(320, y, f"Rounding: {totals.rounding_amount:+.2f}")
        y -= 14
    c.setFont(f"{font_name}-Bold", 10)
    c.drawString(320, y, f"Grand Total: {invoice.currency} {totals.grand_total:.2f}")
    y -= 15
    if totals.prepaid_amount != 0:
        c.setFont(font_name, 9)
        c.drawString(320, y, f"Prepaid: -{totals.prepaid_amount:.2f}")
        y -= 14
    c.setFont(f"{font_name}-Bold", 9.5)
    c.drawString(320, y, f"Amount Due: {invoice.currency} {totals.amount_due:.2f}")

    if invoice.payment:
        y -= 28
        c.setFont(font_name, 8.5)
        c.drawString(
            38,
            max(y, 50),
            f"Bank: {invoice.payment.bank_name} | IFSC: {invoice.payment.ifsc_or_bic} | A/C: {invoice.payment.account_number_masked}",
        )

    c.setFont(font_name, 7.5)
    c.drawString(38, 28, "SYNTHETIC TEST INVOICE — NOT A REAL TAX DOCUMENT")
    c.save()
    return page_count


def _build_tax_breakdown(
    *,
    is_intra: bool,
    rate_buckets: dict[Decimal, Decimal],
) -> tuple[list[TaxBreakdownItem], Decimal]:
    rows: list[TaxBreakdownItem] = []
    total_tax = Decimal("0.00")
    for rate, taxable in sorted(rate_buckets.items()):
        tax_amt = _q2(taxable * rate / _HUNDRED)
        if is_intra:
            half_rate = rate / Decimal("2")
            cgst = _q2(tax_amt / Decimal("2"))
            sgst = tax_amt - cgst
            rows.append(TaxBreakdownItem(tax_type=TaxType.CGST, tax_rate_percent=half_rate, taxable_amount=taxable, tax_amount=cgst))
            rows.append(TaxBreakdownItem(tax_type=TaxType.SGST, tax_rate_percent=half_rate, taxable_amount=taxable, tax_amount=sgst))
        else:
            rows.append(TaxBreakdownItem(tax_type=TaxType.IGST, tax_rate_percent=rate, taxable_amount=taxable, tax_amount=tax_amt))
        total_tax += tax_amt
    return rows, _q2(total_tax)


def _create_po_and_grn(
    *,
    po_number: str,
    grn_prefix: str,
    vendor: VendorRecord,
    line_specs: list[tuple[str, str, str, Decimal, Decimal, Decimal]],
    issue_date: date,
    scenario: ScenarioType,
) -> tuple[PurchaseOrderRecord | None, list[GoodsReceiptRecord]]:
    if scenario == ScenarioType.MISSING_PO:
        return None, []

    po_lines: list[PurchaseOrderLineRecord] = []
    po_total = Decimal("0.00")
    for idx, (code, desc, hsn, qty, price, rate) in enumerate(line_specs, start=1):
        taxable = _q2(qty * price)
        line_total = _q2(taxable * (Decimal("1") + rate / _HUNDRED))
        po_lines.append(
            PurchaseOrderLineRecord(
                line_number=idx,
                item_code=code,
                description=desc,
                hsn_sac_code=hsn,
                ordered_qty=qty,
                unit_price=price,
                tax_rate_percent=rate,
                line_total=line_total,
            )
        )
        po_total += line_total

    po = PurchaseOrderRecord(
        po_number=po_number,
        vendor_code=vendor.vendor_code,
        issue_date=issue_date - timedelta(days=14),
        lines=po_lines,
        total_amount=po_total,
    )

    if scenario == ScenarioType.MISSING_GRN:
        return po, []

    if scenario == ScenarioType.PARTIAL_DELIVERY:
        grn1_lines = [
            GoodsReceiptLineRecord(
                po_line_number=ln.line_number,
                received_qty=_q2(ln.ordered_qty / Decimal("2")),
                accepted_qty=_q2(ln.ordered_qty / Decimal("2")),
            )
            for ln in po_lines
        ]
        grn2_lines = [
            GoodsReceiptLineRecord(
                po_line_number=ln.line_number,
                received_qty=ln.ordered_qty - _q2(ln.ordered_qty / Decimal("2")),
                accepted_qty=ln.ordered_qty - _q2(ln.ordered_qty / Decimal("2")),
            )
            for ln in po_lines
        ]
        return po, [
            GoodsReceiptRecord(grn_number=f"{grn_prefix}-A", po_number=po_number, received_date=issue_date - timedelta(days=7), lines=grn1_lines),
            GoodsReceiptRecord(grn_number=f"{grn_prefix}-B", po_number=po_number, received_date=issue_date - timedelta(days=2), lines=grn2_lines),
        ]

    grn_lines: list[GoodsReceiptLineRecord] = []
    for ln in po_lines:
        accepted = max(Decimal("1"), ln.ordered_qty - Decimal("2")) if scenario == ScenarioType.QTY_SHORTAGE else ln.ordered_qty
        rejected = ln.ordered_qty - accepted
        grn_lines.append(
            GoodsReceiptLineRecord(
                po_line_number=ln.line_number,
                received_qty=ln.ordered_qty,
                accepted_qty=accepted,
                rejected_qty=rejected,
            )
        )
    return po, [
        GoodsReceiptRecord(grn_number=grn_prefix, po_number=po_number, received_date=issue_date - timedelta(days=4), lines=grn_lines)
    ]


def generate_split(
    *,
    output_root: Path,
    split: str,
    seed: int,
    scenarios: list[ScenarioType] | None = None,
) -> SyntheticSplitManifest:
    """Generate one deterministic, vendor/template-isolated synthetic AP split."""
    if split == "dev":
        vendors = DEV_VENDORS
        templates = DEV_TEMPLATES
    elif split == "golden_eval":
        vendors = GOLDEN_VENDORS
        templates = GOLDEN_TEMPLATES
    else:
        raise ValueError(f"Unsupported split {split!r}; expected 'dev' or 'golden_eval'.")

    rng = random.Random(seed)
    split_dir = output_root / split
    pdf_dir = split_dir / "pdfs"
    ann_dir = split_dir / "annotations"
    erp_dir = split_dir / "erp"
    for d in (pdf_dir, ann_dir, erp_dir):
        d.mkdir(parents=True, exist_ok=True)

    active_scenarios = scenarios or list(ScenarioType)
    base_date = date(2026, 12, 1)

    purchase_orders: list[PurchaseOrderRecord] = []
    goods_receipts: list[GoodsReceiptRecord] = []
    samples: list[DatasetSampleRecord] = []
    anchor_sample: tuple[DatasetSampleRecord, CanonicalInvoice, Path] | None = None

    for idx, scenario in enumerate(active_scenarios, start=1):
        sample_id = f"{split[:3].upper()}-{idx:03d}"
        if scenario in (ScenarioType.EXACT_DUPLICATE, ScenarioType.NORM_DUPLICATE) and anchor_sample is not None:
            orig_rec, orig_inv, orig_pdf = anchor_sample
            pdf_out = pdf_dir / f"{sample_id}_{scenario.value.lower()}.pdf"
            ann_out = ann_dir / f"{sample_id}.json"

            if scenario == ScenarioType.EXACT_DUPLICATE:
                raw_bytes = orig_pdf.read_bytes()
                pdf_out.write_bytes(raw_bytes)
                dup_inv = orig_inv.model_copy(update={"document_id": sample_id})
                page_count = orig_rec.page_count
                exc_codes = ["DUP_EXACT"]
            else:
                alt_num = orig_inv.invoice_number.replace("/", "-")
                dup_inv = orig_inv.model_copy(
                    update={"document_id": sample_id, "invoice_number": alt_num}
                )
                page_count = _render_invoice_pdf(
                    dup_inv, template_name=orig_rec.template_name, output_path=pdf_out
                )
                raw_bytes = pdf_out.read_bytes()
                exc_codes = ["DUP_NORMALIZED"]

            ann_out.write_text(dup_inv.model_dump_json(indent=2), encoding="utf-8")
            samples.append(
                DatasetSampleRecord(
                    sample_id=sample_id,
                    split=split,
                    scenario=scenario,
                    template_name=orig_rec.template_name,
                    vendor_code=orig_rec.vendor_code,
                    vendor_tax_id=orig_rec.vendor_tax_id,
                    pdf_path=pdf_out.relative_to(output_root).as_posix(),
                    annotation_path=ann_out.relative_to(output_root).as_posix(),
                    pdf_sha256=_sha256_bytes(raw_bytes),
                    page_count=page_count,
                    po_number=orig_rec.po_number,
                    duplicate_of_sample_id=orig_rec.sample_id,
                    expected_validation_valid=True,
                    expected_exception_codes=exc_codes,
                )
            )
            continue

        # Pick vendor matching intra/inter-state intent.
        if scenario == ScenarioType.NORMAL_INTER_STATE:
            vendor_pool = [v for v in vendors if v.state_code != "27"]
        elif scenario == ScenarioType.NORMAL_INTRA_STATE:
            vendor_pool = [v for v in vendors if v.state_code == "27"]
        else:
            vendor_pool = list(vendors)
        vendor = rng.choice(vendor_pool)
        template_name = templates[(idx - 1) % len(templates)]

        inv_date = base_date + timedelta(days=rng.randint(0, 20))
        due_date = inv_date + timedelta(days=30)
        inv_num = f"{vendor.vendor_code}/26-27/{idx:04d}"
        po_num = f"PO-{split[:3].upper()}-{idx:04d}"
        grn_prefix = f"GRN-{split[:3].upper()}-{idx:04d}"

        if scenario == ScenarioType.MULTIPAGE_TABLE:
            chosen_items = [(_CATALOG[i % len(_CATALOG)]) for i in range(38)]
        elif scenario == ScenarioType.GST_RATE_VARIATION:
            chosen_items = [_CATALOG[4], _CATALOG[3], _CATALOG[0], _CATALOG[5]]
        else:
            chosen_items = rng.sample(_CATALOG, k=rng.randint(2, 3))

        # Build base PO line specs (qty >= 4 so qty shortage test is clean)
        po_specs: list[tuple[str, str, str, Decimal, Decimal, Decimal]] = []
        for code, desc, hsn, price, rate in chosen_items:
            qty = Decimal(str(rng.randint(4, 12)))
            po_specs.append((code, desc, hsn, qty, price, rate))

        po_rec, grn_recs = _create_po_and_grn(
            po_number=po_num,
            grn_prefix=grn_prefix,
            vendor=vendor,
            line_specs=po_specs,
            issue_date=inv_date,
            scenario=scenario,
        )
        if po_rec is not None:
            purchase_orders.append(po_rec)
        goods_receipts.extend(grn_recs)

        is_intra = vendor.state_code == "27"
        line_items: list[InvoiceLineItem] = []
        rate_buckets: dict[Decimal, Decimal] = {}
        line_ext_total = Decimal("0.00")

        for line_no, (code, desc, hsn, qty, po_price, rate) in enumerate(po_specs, start=1):
            inv_price = _q2(po_price * Decimal("1.15")) if (scenario == ScenarioType.PRICE_VARIANCE and line_no == 1) else po_price
            sign = Decimal("-1") if scenario == ScenarioType.CREDIT_NOTE else Decimal("1")
            taxable = _q2(sign * qty * inv_price)
            eff_rate = Decimal("0") if scenario == ScenarioType.REVERSE_CHARGE else rate
            tax_amt = _q2(taxable * eff_rate / _HUNDRED)
            line_items.append(
                InvoiceLineItem(
                    line_number=line_no,
                    description=desc,
                    item_code=code,
                    hsn_sac_code=hsn,
                    quantity=qty if sign > 0 else -qty,
                    unit_code="NOS",
                    unit_price=inv_price,
                    taxable_amount=taxable,
                    tax_rate_percent=eff_rate,
                    tax_amount=tax_amt,
                    line_total_amount=taxable + tax_amt,
                    po_number=None if scenario == ScenarioType.MISSING_PO else po_num,
                    po_line_reference=str(line_no) if scenario != ScenarioType.MISSING_PO else None,
                )
            )
            line_ext_total += taxable
            rate_buckets[eff_rate] = rate_buckets.get(eff_rate, Decimal("0.00")) + taxable

        allowances: list[AllowanceOrCharge] = []
        allowance_total = Decimal("0.00")
        charge_total = Decimal("0.00")
        rounding_amt = Decimal("0.00")
        prepayments: list[PrepaymentInfo] = []
        prepaid_amt = Decimal("0.00")

        if scenario == ScenarioType.DISCOUNT_AND_FREIGHT:
            allowance_total = Decimal("5000.00")
            charge_total = Decimal("1200.00")
            rounding_amt = Decimal("0.40")
            prepaid_amt = Decimal("20000.00")
            allowances = [
                AllowanceOrCharge(is_charge=False, reason="Early volume discount", amount=allowance_total),
                AllowanceOrCharge(is_charge=True, reason="Insured freight", amount=charge_total),
            ]
            prepayments = [PrepaymentInfo(reference=f"ADV-{sample_id}", amount=prepaid_amt)]

        taxable_total = line_ext_total - allowance_total + charge_total
        if scenario == ScenarioType.REVERSE_CHARGE:
            tax_breakdown: list[TaxBreakdownItem] = []
            tax_total = Decimal("0.00")
            grand_total = taxable_total + rounding_amt
        else:
            tax_breakdown, tax_total = _build_tax_breakdown(
                is_intra=is_intra, rate_buckets=rate_buckets
            )
            # Recompute tax on adjusted taxable total for DISCOUNT_AND_FREIGHT cleanly
            if scenario == ScenarioType.DISCOUNT_AND_FREIGHT:
                tax_breakdown, tax_total = _build_tax_breakdown(
                    is_intra=is_intra,
                    rate_buckets={Decimal("18"): taxable_total},
                )
                line_items = [
                    item.model_copy(
                        update={
                            "tax_rate_percent": Decimal("18"),
                            "tax_amount": _q2(item.taxable_amount * Decimal("0.18")),
                            "line_total_amount": item.taxable_amount + _q2(item.taxable_amount * Decimal("0.18")),
                        }
                    )
                    for item in line_items
                ]
            grand_total = taxable_total + tax_total + rounding_amt

        if scenario == ScenarioType.INCORRECT_TOTAL:
            grand_total = grand_total + Decimal("60000.00")

        amount_due = grand_total - prepaid_amt

        bank = vendor.bank_account
        if scenario == ScenarioType.BANK_ACCOUNT_CHANGE:
            payment = PaymentDetails(
                bank_name="Unknown Offshore Bank",
                account_holder_name=vendor.legal_name,
                ifsc_or_bic="FAKE0009999",
                account_number_masked="XXXX-XXXX-8888",
                account_number_last4="8888",
                account_number_fingerprint="tampered-bank-fp-0000",
            )
        else:
            payment = PaymentDetails(
                bank_name=bank.bank_name,
                account_holder_name=bank.account_holder_name,
                ifsc_or_bic=bank.ifsc_code,
                account_number_masked=bank.account_number_masked,
                account_number_last4=bank.account_number_last4,
                account_number_fingerprint=bank.account_fingerprint,
            )

        invoice = CanonicalInvoice(
            organization_id="demo-org-in",
            document_id=sample_id,
            jurisdiction_profile="IN-GST-v1",
            invoice_number=inv_num,
            invoice_type=InvoiceType.CREDIT_NOTE if scenario == ScenarioType.CREDIT_NOTE else InvoiceType.TAX_INVOICE,
            invoice_date=inv_date,
            due_date=due_date,
            currency="INR",
            seller=PartyInfo(
                legal_name=vendor.legal_name,
                tax_id=vendor.tax_id,
                vendor_code=vendor.vendor_code,
                address=PartyAddress(city=vendor.city, state_code=vendor.state_code, country_code="IN"),
            ),
            buyer=BUYER_PARTY,
            place_of_supply="27",
            is_reverse_charge=scenario == ScenarioType.REVERSE_CHARGE,
            po_references=[] if scenario == ScenarioType.MISSING_PO else [po_num],
            credit_note_references=(
                [CreditNoteReference(referenced_invoice_number=f"{vendor.vendor_code}/26-27/0001")]
                if scenario == ScenarioType.CREDIT_NOTE
                else []
            ),
            payment=payment,
            allowances_and_charges=allowances,
            line_items=line_items,
            tax_breakdown=tax_breakdown,
            prepayments=prepayments,
            totals=MonetaryTotals(
                line_extension_total=line_ext_total,
                allowance_total=allowance_total,
                charge_total=charge_total,
                taxable_total=taxable_total,
                tax_total=tax_total,
                rounding_amount=rounding_amt,
                grand_total=grand_total,
                prepaid_amount=prepaid_amt,
                amount_due=amount_due,
            ),
        )

        pdf_out = pdf_dir / f"{sample_id}_{scenario.value.lower()}.pdf"
        ann_out = ann_dir / f"{sample_id}.json"
        page_count = _render_invoice_pdf(invoice, template_name=template_name, output_path=pdf_out)
        ann_out.write_text(invoice.model_dump_json(indent=2), encoding="utf-8")

        exc_map: dict[ScenarioType, list[str]] = {
            ScenarioType.INCORRECT_TOTAL: ["HDR_004"],
            ScenarioType.PRICE_VARIANCE: ["PO_PRICE_VARIANCE"],
            ScenarioType.QTY_SHORTAGE: ["GRN_QTY_SHORTAGE"],
            ScenarioType.MISSING_PO: ["MISSING_PO"],
            ScenarioType.MISSING_GRN: ["MISSING_GRN"],
            ScenarioType.BANK_ACCOUNT_CHANGE: ["BANK_ACCOUNT_CHANGED"],
        }
        rec = DatasetSampleRecord(
            sample_id=sample_id,
            split=split,
            scenario=scenario,
            template_name=template_name,
            vendor_code=vendor.vendor_code,
            vendor_tax_id=vendor.tax_id,
            pdf_path=pdf_out.relative_to(output_root).as_posix(),
            annotation_path=ann_out.relative_to(output_root).as_posix(),
            pdf_sha256=_sha256_bytes(pdf_out.read_bytes()),
            page_count=page_count,
            po_number=None if scenario == ScenarioType.MISSING_PO else po_num,
            expected_validation_valid=scenario != ScenarioType.INCORRECT_TOTAL,
            expected_exception_codes=exc_map.get(scenario, []),
        )
        samples.append(rec)
        if scenario == ScenarioType.NORMAL_INTRA_STATE:
            anchor_sample = (rec, invoice, pdf_out)

    # Persist mock ERP JSON files for this split
    (erp_dir / "vendors.json").write_text(
        "[\n" + ",\n".join(v.model_dump_json(indent=2) for v in vendors) + "\n]\n",
        encoding="utf-8",
    )
    (erp_dir / "purchase_orders.json").write_text(
        "[\n" + ",\n".join(p.model_dump_json(indent=2) for p in purchase_orders) + "\n]\n",
        encoding="utf-8",
    )
    (erp_dir / "goods_receipts.json").write_text(
        "[\n" + ",\n".join(g.model_dump_json(indent=2) for g in goods_receipts) + "\n]\n",
        encoding="utf-8",
    )

    manifest = SyntheticSplitManifest(
        split=split,
        seed=seed,
        vendor_codes=[v.vendor_code for v in vendors],
        template_names=list(templates),
        sample_count=len(samples),
        samples=samples,
    )
    (split_dir / "manifest.json").write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
    return manifest


def generate_all_splits(
    *,
    output_root: Path,
    dev_seed: int = 202701,
    golden_seed: int = 909901,
) -> tuple[SyntheticSplitManifest, SyntheticSplitManifest]:
    """Generate independent vendor-disjoint and template-disjoint `dev` and `golden_eval` splits."""
    dev_manifest = generate_split(output_root=output_root, split="dev", seed=dev_seed)
    golden_manifest = generate_split(output_root=output_root, split="golden_eval", seed=golden_seed)
    return dev_manifest, golden_manifest
