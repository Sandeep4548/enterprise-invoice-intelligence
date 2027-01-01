import { useCallback, useEffect, useState } from "react";
import type {
  ExtractedDetail,
  ExtractedField,
  InvoiceDetail,
  InvoiceSummary,
  ReviewDetail,
} from "./types";

interface DashboardSummary {
  total_invoices: number;
  pending_review: number;
  approved: number;
  posted: number;
  rejected: number;
  financial_exceptions: number;
  duplicate_candidates: number;
}

interface AnalysisDetail {
  risk_level: string | null;
  validation_results: Array<{
    rule_code: string;
    severity: string;
    passed: boolean;
    expected_value: string | null;
    actual_value: string | null;
    difference_value: string | null;
    message: string;
  }>;
  duplicate_candidates: Array<{
    matched_invoice_id: string;
    classification: string;
    similarity_score: string;
  }>;
  match_results: Array<{
    match_type: string;
    overall_status: string;
    exceptions: string[];
  }>;
}

interface RAGResult {
  has_sufficient_evidence: boolean;
  answer: string;
  warnings: string[];
  passages: Array<{
    citation_id: string;
    title: string;
    version: string;
    page_number: number;
    section_heading: string;
    text: string;
    hybrid_score: number;
    injection_flagged: boolean;
  }>;
}

interface SupplierItem {
  id: string;
  vendor_code: string;
  legal_name: string;
  tax_id: string | null;
  state_code: string | null;
  status: string;
  is_verified: boolean;
}

interface AuthSession {
  access_token: string;
  email: string;
  role: string;
  organization_code: string;
}

type InspectorTab = "fields" | "analysis" | "lines" | "policies" | "vendors" | "review";

export default function App() {
  const [auth, setAuth] = useState<AuthSession | null>(null);
  const [showLogin, setShowLogin] = useState(false);
  const [loginEmail, setLoginEmail] = useState("approver@demo.local");
  const [loginPassword, setLoginPassword] = useState("");
  const [loginOrg, setLoginOrg] = useState("demo-org-in");

  const [dashboard, setDashboard] = useState<DashboardSummary | null>(null);
  const [invoices, setInvoices] = useState<InvoiceSummary[]>([]);
  const [searchText, setSearchText] = useState("");
  const [statusFilter, setStatusFilter] = useState("ALL");
  const [suppliers, setSuppliers] = useState<SupplierItem[]>([]);

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<InvoiceDetail | null>(null);
  const [extracted, setExtracted] = useState<ExtractedDetail | null>(null);
  const [analysis, setAnalysis] = useState<AnalysisDetail | null>(null);
  const [review, setReview] = useState<ReviewDetail | null>(null);
  const [activePage, setActivePage] = useState(1);
  const [activeField, setActiveField] = useState<ExtractedField | null>(null);
  const [tab, setTab] = useState<InspectorTab>("fields");

  const [ragQuery, setRagQuery] = useState("price variance tolerance");
  const [ragResult, setRagResult] = useState<RAGResult | null>(null);

  const [actorLabel, setActorLabel] = useState("reviewer1@demo");
  const [actorRole, setActorRole] = useState("REVIEWER");
  const [comment, setComment] = useState("");
  const [message, setMessage] = useState<string>("");
  const [busy, setBusy] = useState(false);

  const buildHeaders = useCallback(
    (extra: Record<string, string> = {}) => {
      const h: Record<string, string> = {
        "X-Organization-Code": auth?.organization_code ?? "demo-org-in",
        ...extra,
      };
      if (auth?.access_token) {
        h.Authorization = `Bearer ${auth.access_token}`;
      }
      return h;
    },
    [auth]
  );

  const loadList = useCallback(async () => {
    const [listRes, dashRes, supRes] = await Promise.all([
      fetch("/api/v1/invoices", { headers: buildHeaders() }),
      fetch("/api/v1/dashboard/summary", { headers: buildHeaders() }),
      fetch("/api/v1/suppliers", { headers: buildHeaders() }),
    ]);
    if (listRes.ok) {
      const data = await listRes.json();
      setInvoices(data.items ?? []);
    }
    if (dashRes.ok) setDashboard(await dashRes.json());
    if (supRes.ok) setSuppliers(await supRes.json());
  }, [buildHeaders]);

  const loadInvoiceBundle = useCallback(
    async (id: string) => {
      const [dRes, eRes, aRes, rRes] = await Promise.all([
        fetch(`/api/v1/invoices/${id}`, { headers: buildHeaders() }),
        fetch(`/api/v1/invoices/${id}/extracted`, { headers: buildHeaders() }),
        fetch(`/api/v1/invoices/${id}/analysis`, { headers: buildHeaders() }),
        fetch(`/api/v1/invoices/${id}/reviews`, { headers: buildHeaders() }),
      ]);
      if (dRes.ok) setDetail(await dRes.json());
      if (eRes.ok) setExtracted(await eRes.json());
      else setExtracted(null);
      if (aRes.ok) setAnalysis(await aRes.json());
      else setAnalysis(null);
      if (rRes.ok) setReview(await rRes.json());
      setActivePage(1);
      setActiveField(null);
    },
    [buildHeaders]
  );

  useEffect(() => {
    void loadList();
  }, [loadList]);

  useEffect(() => {
    if (selectedId) void loadInvoiceBundle(selectedId);
  }, [selectedId, loadInvoiceBundle]);

  async function handleLogin(ev: React.FormEvent) {
    ev.preventDefault();
    setBusy(true);
    const res = await fetch("/api/v1/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        organization_code: loginOrg,
        email: loginEmail,
        password: loginPassword,
      }),
    });
    const body = await res.json();
    setBusy(false);
    if (!res.ok) {
      setMessage(`Login failed: ${body.detail ?? res.statusText}`);
      return;
    }
    setAuth(body);
    setActorLabel(body.email);
    setActorRole(body.role);
    setLoginPassword("");
    setShowLogin(false);
    setMessage(`Signed in as ${body.email} (${body.role})`);
  }

  async function handleUpload(ev: React.ChangeEvent<HTMLInputElement>) {
    const file = ev.target.files?.[0];
    if (!file) return;
    setBusy(true);
    setMessage("Uploading invoice...");
    const form = new FormData();
    form.append("file", file);
    const res = await fetch("/api/v1/invoices/upload", {
      method: "POST",
      headers: buildHeaders(),
      body: form,
    });
    const body = await res.json();
    setBusy(false);
    if (!res.ok) {
      setMessage(`Upload failed: ${body.detail ?? res.statusText}`);
      return;
    }
    setMessage(body.message);
    await loadList();
    setSelectedId(body.invoice.id);
  }

  async function runAction(path: string, successText: string) {
    if (!selectedId) return;
    setBusy(true);
    const res = await fetch(path, { method: "POST", headers: buildHeaders() });
    const body = await res.json();
    setBusy(false);
    if (!res.ok) {
      setMessage(`Error: ${body.detail ?? res.statusText}`);
      return;
    }
    setMessage(body.message ?? successText);
    await loadList();
    await loadInvoiceBundle(selectedId);
  }

  async function handleRagSearch(ev: React.FormEvent) {
    ev.preventDefault();
    setBusy(true);
    const res = await fetch("/api/v1/rag/search", {
      method: "POST",
      headers: buildHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ query: ragQuery, top_k: 4 }),
    });
    const body = await res.json();
    setBusy(false);
    if (res.ok) setRagResult(body);
    else setMessage(`RAG search failed: ${body.detail ?? res.statusText}`);
  }

  async function handleOverride(field: ExtractedField, newValue: string) {
    if (!selectedId) return;
    setBusy(true);
    const res = await fetch(`/api/v1/invoices/${selectedId}/fields`, {
      method: "PATCH",
      headers: buildHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({
        field_path: field.field_path,
        new_value: newValue,
        reason: "Manual reviewer edit from console",
        actor_label: auth?.email ?? actorLabel,
        actor_role: auth?.role ?? actorRole,
      }),
    });
    const body = await res.json();
    setBusy(false);
    if (!res.ok) {
      setMessage(`Override blocked: ${body.detail ?? res.statusText}`);
      return;
    }
    setMessage(`Saved override for ${field.field_path}`);
    await loadInvoiceBundle(selectedId);
  }

  async function handleDecision(decision: string) {
    if (!selectedId) return;
    setBusy(true);
    const res = await fetch(`/api/v1/invoices/${selectedId}/decisions`, {
      method: "POST",
      headers: buildHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({
        decision,
        comment: comment || undefined,
        actor_label: auth?.email ?? actorLabel,
        actor_role: auth?.role ?? actorRole,
      }),
    });
    const body = await res.json();
    setBusy(false);
    if (!res.ok) {
      setMessage(`Decision rejected: ${body.detail ?? res.statusText}`);
      return;
    }
    setComment("");
    setMessage(`Recorded ${decision} (status: ${body.invoice_status})`);
    await loadList();
    await loadInvoiceBundle(selectedId);
  }

  const filteredInvoices = invoices.filter((inv) => {
    const matchStatus = statusFilter === "ALL" || inv.status === statusFilter;
    const q = searchText.trim().toLowerCase();
    const matchSearch =
      !q ||
      (inv.invoice_number ?? "").toLowerCase().includes(q) ||
      inv.original_filename.toLowerCase().includes(q);
    return matchStatus && matchSearch;
  });

  const bbox =
    activeField && activeField.page_number === activePage
      ? activeField.bbox_json
      : null;

  const isTerminal =
    detail !== null &&
    ["APPROVED", "REJECTED", "POSTED"].includes(detail.status);
  const notExtractedYet =
    detail !== null &&
    ["UPLOADED", "PROCESSING_DOC", "EXTRACTING"].includes(detail.status);
  const decisionsDisabled = !detail || busy || isTerminal || notExtractedYet;
  const canPostErp =
    detail !== null && ["APPROVED", "POST_FAILED"].includes(detail.status);

  return (
    <div className="shell">
      <header className="topbar">
        <div>
          <strong>Enterprise Invoice Intelligence</strong>
          <span className="badge">India GST · Mock ERP</span>
        </div>
        <div className="topbar-right">
          <span className="status-msg">{message || "Ready"}</span>
          {auth ? (
            <button onClick={() => setAuth(null)}>
              {auth.email} ({auth.role}) · Sign out
            </button>
          ) : (
            <button onClick={() => setShowLogin((v) => !v)}>Sign in</button>
          )}
        </div>
      </header>

      {dashboard && (
        <div className="kpi-strip">
          <div className="kpi">
            <span>Total</span>
            <strong>{dashboard.total_invoices}</strong>
          </div>
          <div className="kpi">
            <span>Pending Review</span>
            <strong>{dashboard.pending_review}</strong>
          </div>
          <div className="kpi warn">
            <span>Math Exceptions</span>
            <strong>{dashboard.financial_exceptions}</strong>
          </div>
          <div className="kpi warn">
            <span>Duplicates</span>
            <strong>{dashboard.duplicate_candidates}</strong>
          </div>
          <div className="kpi ok">
            <span>Approved</span>
            <strong>{dashboard.approved}</strong>
          </div>
          <div className="kpi ok">
            <span>Posted (Mock ERP)</span>
            <strong>{dashboard.posted}</strong>
          </div>
        </div>
      )}

      {showLogin && (
        <form className="login-bar" onSubmit={handleLogin}>
          <input
            value={loginOrg}
            onChange={(e) => setLoginOrg(e.target.value)}
            placeholder="org-code"
            required
          />
          <input
            value={loginEmail}
            onChange={(e) => setLoginEmail(e.target.value)}
            placeholder="email"
            required
          />
          <input
            type="password"
            value={loginPassword}
            onChange={(e) => setLoginPassword(e.target.value)}
            placeholder="password"
            required
          />
          <button className="primary" type="submit" disabled={busy}>
            Login
          </button>
          <button type="button" onClick={() => setShowLogin(false)}>
            Cancel
          </button>
        </form>
      )}

      <div className="grid">
        <aside className="sidebar">
          <div className="upload-box">
            <label className="upload-btn">
              {busy ? "Working..." : "+ Upload Invoice PDF/Image"}
              <input
                type="file"
                accept=".pdf,.png,.jpg,.jpeg,.tiff,.webp"
                onChange={handleUpload}
                hidden
              />
            </label>
            <input
              className="filter-input"
              value={searchText}
              onChange={(e) => setSearchText(e.target.value)}
              placeholder="Search invoice # or file..."
            />
            <select
              className="filter-input"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
            >
              <option value="ALL">All statuses ({invoices.length})</option>
              <option value="UPLOADED">UPLOADED</option>
              <option value="EXTRACTING">EXTRACTING</option>
              <option value="IN_REVIEW">IN_REVIEW</option>
              <option value="READY_FOR_APPROVAL">READY_FOR_APPROVAL</option>
              <option value="APPROVED">APPROVED</option>
              <option value="POSTED">POSTED</option>
              <option value="REJECTED">REJECTED</option>
            </select>
          </div>
          <div className="list">
            {filteredInvoices.length === 0 && (
              <p className="muted">No matching invoices.</p>
            )}
            {filteredInvoices.map((inv) => (
              <button
                key={inv.id}
                className={`inv-item ${inv.id === selectedId ? "active" : ""}`}
                onClick={() => setSelectedId(inv.id)}
              >
                <div className="inv-title">
                  {inv.invoice_number ?? inv.original_filename}
                </div>
                <div className="inv-meta">
                  <span className="pill">{inv.status}</span>
                  <span>
                    {inv.grand_total_amount
                      ? `${inv.currency} ${inv.grand_total_amount}`
                      : inv.original_filename}
                  </span>
                </div>
              </button>
            ))}
          </div>
        </aside>

        <main className="viewer">
          {!detail ? (
            <div className="empty">
              Select or upload an invoice to inspect bounding-box evidence.
            </div>
          ) : (
            <>
              <div className="toolbar">
                <span>
                  {detail.original_filename} · Page {activePage} /{" "}
                  {detail.page_count ?? "?"}
                </span>
                <div className="btn-row">
                  <button
                    disabled={activePage <= 1}
                    onClick={() => setActivePage((p) => p - 1)}
                  >
                    Prev
                  </button>
                  <button
                    disabled={
                      !detail.page_count || activePage >= detail.page_count
                    }
                    onClick={() => setActivePage((p) => p + 1)}
                  >
                    Next
                  </button>
                  {detail.status === "UPLOADED" && (
                    <button
                      className="primary"
                      disabled={busy}
                      onClick={() =>
                        runAction(
                          `/api/v1/invoices/${detail.id}/process`,
                          "Document processed."
                        )
                      }
                    >
                      1. Process PDF
                    </button>
                  )}
                  {detail.status === "EXTRACTING" && (
                    <button
                      className="primary"
                      disabled={busy}
                      onClick={() =>
                        runAction(
                          `/api/v1/invoices/${detail.id}/extract`,
                          "Extracted & analyzed."
                        )
                      }
                    >
                      2. Extract & Analyze
                    </button>
                  )}
                  {canPostErp && (
                    <button
                      className="primary"
                      disabled={busy}
                      onClick={() =>
                        runAction(
                          `/api/v1/erp/invoices/${detail.id}/post`,
                          "Posted to Mock ERP."
                        )
                      }
                    >
                      Post to Mock ERP
                    </button>
                  )}
                </div>
              </div>
              <div className="canvas-wrap">
                <div className="page-frame">
                  <img
                    src={`/api/v1/invoices/${detail.id}/pages/${activePage}/image`}
                    alt={`Invoice page ${activePage}`}
                  />
                  {bbox && (
                    <div
                      className="bbox-highlight"
                      style={{
                        left: `${bbox.x0 * 100}%`,
                        top: `${bbox.y0 * 100}%`,
                        width: `${(bbox.x1 - bbox.x0) * 100}%`,
                        height: `${(bbox.y1 - bbox.y0) * 100}%`,
                      }}
                      title={activeField?.source_text ?? ""}
                    />
                  )}
                </div>
              </div>
            </>
          )}
        </main>

        <section className="inspector">
          <div className="tabs">
            {(
              [
                ["fields", "Fields"],
                ["analysis", "Checks"],
                ["lines", "Lines"],
                ["policies", "Policy"],
                ["vendors", "Vendors"],
                ["review", "Review"],
              ] as Array<[InspectorTab, string]>
            ).map(([key, label]) => (
              <button
                key={key}
                className={tab === key ? "active" : ""}
                onClick={() => setTab(key)}
              >
                {label}
              </button>
            ))}
          </div>

          {tab === "fields" && (
            <div className="panel">
              {!extracted ? (
                <p className="muted">
                  Run Process and Extract to inspect fields and evidence.
                </p>
              ) : (
                extracted.fields.map((f) => (
                  <FieldRow
                    key={f.id}
                    field={f}
                    isSelected={activeField?.id === f.id}
                    onSelect={() => {
                      setActiveField(f);
                      if (f.page_number) setActivePage(f.page_number);
                    }}
                    onSave={(val) => handleOverride(f, val)}
                  />
                ))
              )}
            </div>
          )}

          {tab === "analysis" && (
            <div className="panel">
              {!analysis || analysis.validation_results.length === 0 ? (
                <>
                  <p className="muted">No persisted validation results yet.</p>
                  {detail && !notExtractedYet && (
                    <button
                      className="primary"
                      disabled={busy}
                      onClick={() =>
                        runAction(
                          `/api/v1/invoices/${detail.id}/analyze`,
                          "Analysis refreshed."
                        )
                      }
                    >
                      Run Validation & ERP Match
                    </button>
                  )}
                </>
              ) : (
                <>
                  <div className="case-card">
                    Risk: <strong>{analysis.risk_level ?? "N/A"}</strong> · ERP
                    Match:{" "}
                    <strong>
                      {analysis.match_results[0]?.overall_status ?? "N/A"}
                    </strong>{" "}
                    · Duplicates:{" "}
                    <strong>{analysis.duplicate_candidates.length}</strong>
                  </div>
                  <h4>Failed / Advisory Rules</h4>
                  {analysis.validation_results
                    .filter((v) => !v.passed)
                    .map((v, i) => (
                      <div key={i} className="field-card fail-card">
                        <div className="field-head">
                          <span>{v.rule_code}</span>
                          <span>{v.severity}</span>
                        </div>
                        <div className="muted">{v.message}</div>
                        {v.difference_value && (
                          <div className="muted">
                            Expected: {v.expected_value} | Actual:{" "}
                            {v.actual_value} | Diff: {v.difference_value}
                          </div>
                        )}
                      </div>
                    ))}
                  {analysis.validation_results.every((v) => v.passed) && (
                    <p className="muted">
                      All {analysis.validation_results.length} deterministic
                      financial rules passed.
                    </p>
                  )}
                </>
              )}
            </div>
          )}

          {tab === "lines" && (
            <div className="panel">
              {!extracted || extracted.line_items.length === 0 ? (
                <p className="muted">No line items extracted.</p>
              ) : (
                <table className="line-table">
                  <thead>
                    <tr>
                      <th>#</th>
                      <th>Desc</th>
                      <th>Qty</th>
                      <th>Taxable</th>
                    </tr>
                  </thead>
                  <tbody>
                    {extracted.line_items.map((ln) => (
                      <tr key={ln.line_number}>
                        <td>{ln.line_number}</td>
                        <td>{ln.description}</td>
                        <td>{ln.quantity}</td>
                        <td>{ln.taxable_amount}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          )}

          {tab === "policies" && (
            <div className="panel">
              <form className="field-edit" onSubmit={handleRagSearch}>
                <input
                  value={ragQuery}
                  onChange={(e) => setRagQuery(e.target.value)}
                  placeholder="Ask about AP policy or contract..."
                />
                <button className="primary" type="submit" disabled={busy}>
                  Search
                </button>
              </form>
              {ragResult && (
                <>
                  <div className="case-card">
                    <strong>
                      {ragResult.has_sufficient_evidence
                        ? "Grounded Citations Found"
                        : "Insufficient Evidence"}
                    </strong>
                    <div className="muted">{ragResult.answer}</div>
                  </div>
                  {ragResult.passages.map((p) => (
                    <div
                      key={p.citation_id}
                      className={`field-card ${p.injection_flagged ? "fail-card" : ""}`}
                    >
                      <div className="field-head">
                        <span>{p.section_heading}</span>
                        <span className="muted">
                          v{p.version} · p.{p.page_number}
                        </span>
                      </div>
                      <div className="muted">{p.text}</div>
                    </div>
                  ))}
                </>
              )}
            </div>
          )}

          {tab === "vendors" && (
            <div className="panel">
              {suppliers.length === 0 ? (
                <p className="muted">No suppliers seeded yet.</p>
              ) : (
                suppliers.map((s) => (
                  <div key={s.id} className="field-card">
                    <div className="field-head">
                      <span>{s.vendor_code}</span>
                      <span className="pill">
                        {s.is_verified ? "VERIFIED" : "UNVERIFIED"}
                      </span>
                    </div>
                    <div>{s.legal_name}</div>
                    <div className="muted">
                      GSTIN: {s.tax_id ?? "N/A"} · State: {s.state_code ?? "-"}
                    </div>
                  </div>
                ))
              )}
            </div>
          )}

          {tab === "review" && (
            <div className="panel">
              {!auth && (
                <div className="actor-bar">
                  <input
                    value={actorLabel}
                    onChange={(e) => setActorLabel(e.target.value)}
                    placeholder="Dev actor email"
                  />
                  <select
                    value={actorRole}
                    onChange={(e) => setActorRole(e.target.value)}
                  >
                    <option value="REVIEWER">REVIEWER</option>
                    <option value="APPROVER">APPROVER</option>
                    <option value="ADMIN">ADMIN</option>
                  </select>
                </div>
              )}
              {review?.review_case && (
                <div className="case-card">
                  <div>
                    Risk: <strong>{review.review_case.risk_category}</strong> ·{" "}
                    Dual Approval:{" "}
                    <strong>
                      {review.review_case.requires_dual_approval ? "YES" : "NO"}
                    </strong>
                  </div>
                  <div className="muted">
                    Exceptions:{" "}
                    {review.review_case.exception_codes_json.join(", ") ||
                      "None"}
                  </div>
                </div>
              )}
              {notExtractedYet && (
                <div className="case-card">
                  Run <strong>1. Process PDF</strong> and{" "}
                  <strong>2. Extract & Analyze</strong> before submitting a
                  review decision.
                </div>
              )}
              {isTerminal && (
                <div className="case-card">
                  Final status: <strong>{detail?.status}</strong>. Review
                  decisions are locked.
                </div>
              )}
              <textarea
                rows={3}
                placeholder="Reviewer comment (recorded immutably)"
                value={comment}
                onChange={(e) => setComment(e.target.value)}
                disabled={decisionsDisabled}
              />
              <div className="btn-row wrap">
                <button
                  className="primary"
                  disabled={decisionsDisabled}
                  onClick={() => handleDecision("APPROVE")}
                >
                  Approve
                </button>
                <button
                  disabled={decisionsDisabled}
                  onClick={() => handleDecision("BANK_CHANGE_APPROVE")}
                >
                  Bank Approve
                </button>
                <button
                  disabled={decisionsDisabled}
                  onClick={() => handleDecision("ESCALATE")}
                >
                  Escalate
                </button>
                <button
                  className="danger"
                  disabled={decisionsDisabled}
                  onClick={() => handleDecision("REJECT")}
                >
                  Reject
                </button>
              </div>
              <h4>Audit Timeline</h4>
              {(detail?.audit_events ?? []).map((ev) => (
                <div key={ev.id} className="audit-row">
                  <strong>{ev.event_type}</strong>
                  <span className="muted">
                    {new Date(ev.created_at).toLocaleString()}
                  </span>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}

function FieldRow({
  field,
  isSelected,
  onSelect,
  onSave,
}: {
  field: ExtractedField;
  isSelected: boolean;
  onSelect: () => void;
  onSave: (val: string) => void;
}) {
  const [draft, setDraft] = useState(field.normalized_value ?? "");
  useEffect(() => {
    setDraft(field.normalized_value ?? "");
  }, [field.normalized_value]);

  return (
    <div
      className={`field-card ${isSelected ? "selected" : ""}`}
      onClick={onSelect}
    >
      <div className="field-head">
        <span>{field.field_path}</span>
        <span className="muted">
          p.{field.page_number ?? "-"} ·{" "}
          {field.is_reviewer_override ? "OVERRIDDEN" : field.extraction_method}
        </span>
      </div>
      <div className="field-edit">
        <input value={draft} onChange={(e) => setDraft(e.target.value)} />
        <button
          disabled={draft === (field.normalized_value ?? "")}
          onClick={(e) => {
            e.stopPropagation();
            onSave(draft);
          }}
        >
          Save
        </button>
      </div>
    </div>
  );
}
