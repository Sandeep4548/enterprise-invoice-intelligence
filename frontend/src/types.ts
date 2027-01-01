export interface BoundingBox {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
  coordinate_unit: string;
}

export interface InvoiceSummary {
  id: string;
  original_filename: string;
  mime_type: string;
  file_size_bytes: number;
  page_count: number | null;
  invoice_number: string | null;
  invoice_date: string | null;
  currency: string;
  grand_total_amount: string | null;
  status: string;
  jurisdiction_profile: string;
}

export interface AuditEvent {
  id: string;
  event_type: string;
  actor_type: string;
  payload_json: Record<string, unknown>;
  created_at: string;
}

export interface InvoiceDetail extends InvoiceSummary {
  storage_key: string;
  audit_events: AuditEvent[];
}

export interface ExtractedField {
  id: string;
  field_path: string;
  raw_value: string | null;
  normalized_value: string | null;
  page_number: number | null;
  bbox_json: BoundingBox | null;
  source_text: string | null;
  extraction_method: string;
  is_reviewer_override: boolean;
}

export interface ExtractedDetail {
  invoice_id: string;
  invoice_number: string | null;
  status: string;
  fields: ExtractedField[];
  line_items: Array<{
    line_number: number;
    description: string;
    hsn_sac_code: string | null;
    quantity: string;
    unit_price: string;
    taxable_amount: string;
    tax_rate: string | null;
    line_total_amount: string;
  }>;
}

export interface ApprovalEvent {
  id: string;
  actor_label: string;
  actor_role: string;
  decision: string;
  comment: string | null;
  snapshot_hash: string;
  created_at: string;
}

export interface ReviewDetail {
  invoice_id: string;
  invoice_status: string;
  review_case: {
    id: string;
    risk_category: string;
    exception_codes_json: string[];
    recommended_action: string;
    status: string;
    requires_dual_approval: boolean;
  } | null;
  approval_events: ApprovalEvent[];
  dual_approval_satisfied: boolean;
}
