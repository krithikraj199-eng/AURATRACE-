# AURA TRACE — Laboratory Quality Inspection & Contamination Verification (Day 13)

> **Concept (English + Tanglish):**  
> Day 13 adds the official laboratory Quality Assurance (QA) gate before any processed botanical batch can enter Ayurvedic medicine manufacturing (`Day 14`). Simple-ah sonna, processor batch-a dry/grade panni anuppuna apram (`qa_pending`), approved laboratory Quality Inspector actual moisture, ash, heavy metals, pesticide, microbial, and visual contamination test results-a enter panni `PASSED` (`qa_passed`) or `FAILED` (`qa_failed`) verdict kudupparu. Failed batches manufacturer stock-ku poga mudiyaathu — permanent-ah block aagidum!

---

## 1. Eligible Inspection Queue & Prerequisite Enforcement

Only processed herb batches meeting **all** of the following database invariants are eligible for Day 13 laboratory QA:

1. `herb_batches.batch_status = 'qa_pending'`
2. `herb_batches.remaining_quantity > 0`
3. At least one completed record exists in `processing_records` for the batch (`processing_id IS NOT NULL`)
4. Zero unresolved transfers exist in `custody_transfers` (`transfer_status IN ('initiated', 'in_transit', 'disputed')`)
5. Zero finalized (`overall_status IN ('passed', 'failed')`) reports already exist in `quality_reports`

### Strict Concurrency & Locking Order

Inside `app/services/quality_service.py::record_quality_inspection(...)`:
1. Revalidate active & approved `quality_inspector` account.
2. Lock `herb_batches` (`FOR UPDATE`) first.
3. Lock any open `custody_transfers` (`FOR UPDATE`).
4. Verify latest `processing_records` completion timestamp (`tested_at >= processed_at`, `tested_at <= UTC NOW + 5m`).
5. Lock existing `quality_reports` (`FOR UPDATE`) to prevent duplicate verdicts (`HTTP 409`).
6. Compute canonical SHA-256 fingerprint, insert `quality_reports`, update `herb_batches.batch_status` (`qa_passed` or `qa_failed`), insert `pending` row in `blockchain_transactions`, and record `audit_logs`.

> **Inventory & Custody Preservation:** Laboratory inspection never alters `original_quantity`, `processed_quantity`, `remaining_quantity`, or `current_custodian_id`. Notice that Day 12 processing yield (`50.000 kg -> 35.000 kg`) and processor custody remain intact after QA clearance.

---

## 2. Analytical Measurements & Zero-Fabrication Rules

- **Mandatory numeric measurements:** `moisture_pct` (`0.00–100.00`), `ash_content_pct` (`0.00–100.00`), `heavy_metals_ppm` (`0.000–10000.000`), all parsed strictly with Python `Decimal` rejecting `NaN`, `Infinity`, negative values, and excess precision.
- **Optional measurement:** `foreign_matter_pct` (`0.00–100.00`) stays SQL `NULL` when not measured rather than inventing `0.00`.
- **Contamination screenings:** `pesticide_residue_pass`, `microbial_pass`, and `visual_adulteration_pass` must be explicitly recorded (`Pass`/`Fail`).
- **Logical verdict enforcement:** Submitting `overall_status = 'passed'` is blocked (`HTTP 400`) if any contamination screening (`pesticide`, `microbial`, or `visual/adulteration`) failed.
- **Failure traceability:** Submitting `overall_status = 'failed'` requires inspector remarks (`>= 5` characters).

---

## 3. Private Laboratory Certificate & Evidence Security

Uploaded COA documents (`PDF`) and microscopy/lab photographs (`JPEG`, `PNG`) are handled by `app/services/upload_security.py` under private storage `uploads/certificates/<uuid>.<ext>` (never served from `app/static/`):

- **Images (`JPEG`/`PNG`):** Decoded via Pillow, `ImageOps.exif_transpose`, dimensions bounded (`>= 16x16`, `<= 8000x8000`), re-encoded cleanly to strip EXIF/GPS metadata, hashed via SHA-256 (`certificate_sha256`).
- **PDFs:** Validated for `%PDF-1.x`/`2.x` header, internal `obj`/`endobj` structure, `%%EOF` footer within the final 4096 bytes, and rejection of active PDF directives (`/JavaScript`, `/JS`, `/OpenAction`, `/AA`, `/Launch`, `/RichMedia`, `/EmbeddedFile`, `/GoToE`, `/GoToR`, `/SubmitForm`, `/ImportData`).
- **Specification & Supporting Evidence Enforcement (Verified Day 14):** New inspections require `specification_reference` and documented `acceptance_criteria` references; `passed` verdicts additionally require a supporting COA PDF or lab photograph digest (`v1.1` QA schema) and are verified by `verify_batch_quality_clearance(...)` before `processor_to_manufacturer` custody transfer or formulation. *(Note: structural PDF inspection does not replace dedicated antivirus/malware scanning in production deployments.)*
- **Authorized download endpoint:** `GET /quality/reports/<report_id>/certificate` restricts access to active approved inspectors (`quality_inspector`) and read-only `administrator`, delivering PDFs as strict attachments (`Content-Disposition: attachment`, `X-Content-Type-Options: nosniff`, `Cache-Control: no-store`, `Content-Security-Policy: default-src 'none'; sandbox`).

---

## 4. Canonical SHA-256 Fingerprint (`v1.0`)

`app/services/hashing.py::hash_quality_event(...)` serializes deterministic sorted canonical JSON with `QUALITY_EVENT_TYPE = "QUALITY_INSPECTED"` and `QUALITY_SCHEMA_VERSION = "1.0"`:

- `report_id`, `report_code`, `inspector_id`, `laboratory_name`, `tested_at_utc`
- Fixed-scale strings: `moisture_pct` (`2dp`), `ash_content_pct` (`2dp`), `heavy_metals_ppm` (`3dp`), optional `foreign_matter_pct` (`2dp` or `null`)
- Booleans: `pesticide_residue_pass`, `microbial_pass`, `visual_adulteration_pass`
- `overall_status`, `remarks`, `certificate_sha256`

A matching row is inserted in `blockchain_transactions` with `entity_type = 'quality_report'`, `event_type = 'QUALITY_INSPECTED'`, `tx_hash = NULL`, and `tx_status = 'pending'`. Actual wallet/RPC on-chain submission via `AuraTraceRegistry.sol::recordQualityInspection(...)` stays scheduled for Days 15–16.

---

## 5. Manufacturer Gate & Read-Only Oversight

- **Manufacturer Dashboard (`/dashboard/manufacturer`):** Queries only `herb_batches WHERE batch_status = 'qa_passed' AND remaining_quantity > 0`. Both `qa_pending` and `qa_failed` batches remain invisible and blocked from formulations.
- **Administrator Oversight (`/dashboard/admin`, `/quality/reports`):** Read-only access to QA reports, evidence certificates, SHA-256 verification status, and audit logs (`QUALITY_REPORT_PASSED` / `QUALITY_REPORT_FAILED`), with zero mutation controls.
- **Routes Added (`app/routes/quality.py`):**
  - `GET /quality/queue` — Searchable/sortable queue of eligible `qa_pending` processed batches
  - `GET/POST /quality/reports/new` — Laboratory inspection submission (`CSRF` + one-time `submission_token`)
  - `GET /quality/reports` — Searchable/filterable QA verdict archive
  - `GET /quality/reports/<report_id>` — Full report, SHA-256 verification check, certificate preview, batch timeline
  - `GET /quality/reports/<report_id>/certificate` — Private authorized certificate/photo endpoint

---

## 6. Pending Verification Scope

- Physical smartphone outdoor GPS field testing remains pending until an ngrok/HTTPS phone verification pass.
- Automated EVM on-chain signing for `QUALITY_INSPECTED` transactions awaits Days 15–16 blockchain synchronization.
