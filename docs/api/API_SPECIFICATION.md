# API Specification — Enterprise Invoice Intelligence

Interactive OpenAPI docs available live at `http://127.0.0.1:8000/docs`.

| Group | Method & Path | Purpose | Auth / Role |
| --- | --- | --- | --- |
| System | `GET /health` | Liveness + PG readiness | Public |
| Auth | `POST /api/v1/auth/register` | Create tenant user (`scrypt`) & return JWT | Public |
| Auth | `POST /api/v1/auth/login` | Verify credentials & issue HS256 JWT | Public |
| Auth | `GET /api/v1/auth/me` | Inspect authenticated principal | Bearer JWT |
| Intake | `POST /api/v1/invoices/upload` | Validate magic bytes, SHA-256 idempotency, store PDF/image | Tenant |
| Intake | `GET /api/v1/invoices` | List/filter tenant invoices | Tenant |
| Intake | `GET /api/v1/invoices/{id}` | Invoice detail + audit events | Tenant |
| Intake | `GET /api/v1/invoices/{id}/file` | Download original file (`nosniff`, `attachment`) | Tenant |
| Doc Proc | `POST /api/v1/invoices/{id}/process` | `pypdfium2` parse, layout/tables, `dHash`, checkpoint | Tenant |
| Doc Proc | `GET /api/v1/invoices/{id}/pages` | Persisted page metadata | Tenant |
| Doc Proc | `GET /api/v1/invoices/{id}/pages/{page}/image` | On-demand PNG render for bbox viewer | Tenant |
| Extraction | `POST /api/v1/invoices/{id}/extract` | Extract fields/lines/taxes + **auto-run validation, dedup, ERP match & risk** | Tenant |
| Extraction | `GET /api/v1/invoices/{id}/extracted` | Extracted fields with bbox evidence, lines & taxes | Tenant |
| Intelligence | `POST /api/v1/invoices/{id}/analyze` | Re-run & persist validation, dedup, PO/GRN match, bank & risk | Tenant |
| Intelligence | `GET /api/v1/invoices/{id}/analysis` | Retrieve persisted validation, dup & match results | Tenant |
| Intelligence | `POST /api/v1/intelligence/analyze` | Stateless sandbox analyzer | Public/Dev |
| RAG | `POST /api/v1/rag/query` | Pre-filtered BM25+Dense hybrid search with citations | Public/Dev |
| Review | `GET /api/v1/review/queue` | List tenant review cases | Tenant |
| Review | `POST /api/v1/invoices/{id}/review-cases` | Open/refresh review case | Tenant |
| Review | `PATCH /api/v1/invoices/{id}/fields` | Audited field override (`payment.*` = APPROVER/ADMIN) | REVIEWER+ |
| Review | `POST /api/v1/invoices/{id}/decisions` | Approve/Bank Approve/Escalate/Reject (dual control) | REVIEWER+ |
| Review | `GET /api/v1/invoices/{id}/reviews` | Review case + append-only approval events | Tenant |
| Mock ERP | `POST /api/v1/erp/invoices/{id}/post` | Idempotent simulated posting, failure sim & retry | APPROVER/ADMIN |
| Dashboard | `GET /api/v1/dashboard/summary` | Real DB KPI counts | Tenant |
| Suppliers | `GET /api/v1/suppliers` | Tenant vendor master list | Tenant |
