# AURA TRACE — Ayurvedic Product Manufacturing & Multi-Herb Formulation (Day 14)

> **Concept (English + Tanglish):**  
> Day 14 activates the Manufacturer formulation engine. Simple-ah sonna, laboratory Quality Inspector `qa_passed` kudutha processed herb batch-a Processor manufacturer-ku custody handover pannuvaaru (`processor_to_manufacturer`). Manufacturer acceptance kudutha apram dhaan, avunga multi-herb Ayurvedic formulation (`Powder`, `Tablet`, `Capsule`, `Extract`, etc.) create panni remaining stock-a exact Decimal math-la deduct panna mudiyum! Uninspected, `qa_failed`, alladhu unheld stock use panna mudiyaadhu.

---

## 1. Quality Safeguard Verification & Eligibility Policy

Before enabling manufacturing, Day 13 QA safeguards were verified and hardened in `app/services/upload_security.py`, `app/routes/quality.py`, `app/services/quality_service.py`, and `app/services/hashing.py`:

- **Specification & Acceptance Criteria (`v1.1` QA Hash Schema):** New QA reports require documented `specification_reference` and `acceptance_criteria` references (without inventing universal pharmacopeial caps).
- **Mandatory Passing COA / Evidence:** Issuing a `passed` verdict requires a valid PDF Certificate of Analysis or EXIF-stripped JPEG/PNG laboratory image with SHA-256 digest (`certificate_sha256`).
- **Hardened PDF Security:** `sanitize_and_prepare_photo(..., allow_pdf=True)` checks PDF header (`%PDF-1.x`/`2.x`), internal `obj`/`endobj` structure, tail `%%EOF` (`4096` bytes), and blocks dangerous active PDF directives (`/JavaScript`, `/JS`, `/OpenAction`, `/AA`, `/Launch`, `/RichMedia`, `/EmbeddedFile`, `/GoToE`, `/GoToR`, `/SubmitForm`, `/ImportData`).
- **Attachment Delivery:** `GET /quality/reports/<id>/certificate` serves PDFs strictly as attachments (`Content-Disposition: attachment`, `X-Content-Type-Options: nosniff`, `Cache-Control: no-store`, `Content-Security-Policy: default-src 'none'; sandbox`) to prevent browser active-script execution.
- **Prototype Limitation Honesty:** Structural PDF validation checks headers, object framing, EOF markers, and active-content directives; it is **not** a dedicated antivirus/malware scanning engine (e.g., ClamAV), which remains deferred for production hardening.
- **Historical Data Integrity:** `quality_service.py::verify_batch_quality_clearance(...)` enforces full evidence/specification/finding completeness on manufacturing without rewriting historical finalized `quality_reports` rows.

---

## 2. Processor-to-Manufacturer Custody Workflow (`app/services/custody_service.py`)

`STAGE_TRANSITIONS` now supports:
- `processor` &rarr; `manufacturer` (`transfer_stage = 'processor_to_manufacturer'`, required `batch_status = 'qa_passed'`).

**Key Guarantees:**
- Sender (`processor`) must be active, approved, and the current custodian; batch must pass `verify_batch_quality_clearance(...)` and have positive `remaining_quantity` with zero unresolved transfers.
- While `initiated`, custody remains with Processor (`batch_status = 'qa_passed'`).
- On `manufacturer` acceptance (`received`), `current_custodian_id` becomes `manufacturer`, **`batch_status` stays `'qa_passed'`** (never reset to `'in_transit'`), `original_quantity`, `processed_quantity`, and `remaining_quantity` remain untouched, canonical `CUSTODY_TRANSFERRED` SHA-256 hash is computed, and a `pending` `blockchain_transactions` event is queued.

---

## 3. Manufacturing Business Rules & Inventory Accounting

Inside `app/services/manufacturing_service.py`:

1. **Strict Manufacturer Authorization:** Server-side session user must be active, administrator-approved `manufacturer` holding `current_custodian_id` on every allocated batch (`batch_status = 'qa_passed'`, `remaining_quantity > 0`, completed `processing_records`, full QA clearance, accepted `processor_to_manufacturer` custody receipt, zero unresolved transfers).
2. **Dynamic Multi-Herb Allocation:**
   - Duplicate selection of the same `batch_id` in one submission is rejected (`400 Bad Request`).
   - Supports multiple herb species OR multiple distinct batches of the same species in a single product, and allows partial reuse of remaining stock across multiple products.
   - `original_quantity` and `processed_quantity` remain intact as immutable history; deductions strictly subtract `quantity_used` from `remaining_quantity` via `Decimal` arithmetic (`0.001` precision).
   - **Partial vs. Exhausted Consumption:** If `remaining_quantity > 0`, `batch_status` remains `'qa_passed'` for subsequent products. When `remaining_quantity == 0.000`, `batch_status` transitions atomically to `'manufactured'`, preventing any future reuse.
3. **Mass-Balance & Output Integrity:** Discrete package counts (`bottles`, `units`, `jars`, `pouches`, `packs`) stay separate from kilogram weights; whenever output unit or net package weight is mass-based (`kg`, `g`, `ton`), server checks ensure `output_mass <= total_allocated_mass` (and `output_mass + loss <= total_allocated_mass`). No therapeutic claims or medicinal recipes are fabricated.

---

## 4. Atomic Multi-Ingredient Transaction & Concurrency Protection

`record_manufactured_product(...)` runs inside `db_transaction(dictionary=True)`:
1. Revalidate active approved `manufacturer`.
2. Deduplicate and sort all `batch_id`s ascending (`ORDER BY hb.batch_id ASC`) to prevent deadlocks across concurrent multi-ingredient submissions.
3. Lock `herb_batches` (`FOR UPDATE`), lock open `custody_transfers` (`FOR UPDATE`), lock/verify `processing_records` and `quality_reports`, verify `manufactured_at >= MAX(processed_at, tested_at, receipt_time)`.
4. Generate unique server code `AT-PD-YYYYMMDD-XXXXXX` (`uuid4`-derived) and `event_uuid`.
5. Insert `products` row (`output_quantity`, `output_unit`, optional `package_count`, `net_quantity_per_package`, `manufacturing_loss`, `packaging_info`, EXIF-stripped `photo_path` + `photo_sha256`).
6. Insert one row per batch in `product_ingredients` (`quantity_used`, `unit`, `processing_id`, `quality_report_id`, normalized `percentage_share`) and deduct `herb_batches.remaining_quantity`.
7. Compute canonical `PRODUCT_MANUFACTURED` SHA-256 fingerprint (`schema_version = "1.0"`), store `products.record_hash`, insert `pending` row in `blockchain_transactions` (`entity_type = 'product'`, `tx_hash = NULL`), and append `PRODUCT_MANUFACTURED` to `audit_logs`.
8. Any error rolls back the entire SQL transaction and deletes any newly written private product photo under `uploads/products/`.

---

## 5. Canonical Product SHA-256 Fingerprint (`v1.0`) & Smart Contract Compatibility

`app/services/hashing.py::hash_product_event(...)` serializes deterministic sorted-key UTF-8 JSON (`schema_version = "1.0"`, `event_type = "PRODUCT_MANUFACTURED"`):
- Includes `product_id`, `product_code`, `product_name`, `formulation_type`, `manufacturer_id`, `facility_reference`, `production_reference`, `manufactured_at_utc`, `expiry_date`, `output_quantity`, `output_unit`, `package_count`, `net_quantity_per_package`, `net_package_unit`, `manufacturing_loss`, `packaging_info`, `product_description`, `formulation_notes`, `photo_sha256`, and `ingredients[]` **sorted by `(batch_id, batch_code)`** (`batch_id`, `batch_code`, `herb_id`, `quantity_used`, `unit`, `percentage_share`, `processing_id`, `quality_report_id`).
- Mutable fields (`remaining_quantity`, user profile updates) are excluded; changing any ingredient quantity or batch ID invalidates verification in `verify_persisted_product_hash(...)`.

### Smart Contract Compatibility (`AuraTraceRegistry.sol::registerProduct`)
- Signature: `registerProduct(string productId, string eventId, string[] sourceBatchIds, bytes32 dataHash)`.
- Supports multiple source batches (`sourceBatchIds[]`), rejects duplicates in the same product, and enforces `QualityState.Approved` for each ingredient batch.
- **Observed Contract Limitations (Documented Without Altering Active Deployment):**
  1. `registerProduct` sets `batch.status = BatchStatus.Manufactured` immediately without tracking partial decimal stock balances on-chain (MySQL `remaining_quantity` remains authoritative for multi-product splits; `qualityState` stays `Approved` so subsequent products referencing the same batch are not blocked on `QualityState`).
  2. `registerProduct` checks `onlyAuthorizedRole(Role.Manufacturer)` and `QualityState.Approved`, but does not enforce `batch.currentCustodian == msg.sender` or `quantity_used` math inside Solidity (Flask + MySQL strictly enforce manufacturer custody and decimal deductions before creating pending events).
  3. Day 15–16 blockchain orchestration must anchor events in exact order: **Collection &rarr; Custody Transfers &rarr; Processing &rarr; Quality Inspection &rarr; Processor-to-Manufacturer Custody &rarr; Product Registration** using authorized stakeholder wallets rather than arbitrary admin keys.

---

## 6. Blueprint Routes, Dashboards & Lineage Tree

- **Routes (`app/routes/manufacturer.py`):**
  - `GET /manufacturer/ingredients` — Searchable/sortable inventory separating held stock vs. processor-held batches awaiting transfer.
  - `GET /manufacturer/products` — Searchable/filterable finished product registry (`manufacturer` scoped to own products, `administrator` read-only).
  - `GET / POST /manufacturer/products/new` — Dynamic four-section formulation builder (`CSRF` + one-time `submission_token`).
  - `GET /manufacturer/products/<product_code>` — Detail view with SHA-256 verification, optional private photo, and **Multi-Ingredient Traceability Tree** (`build_product_traceability_tree`, reusable for Day 20 consumer verification).
  - `GET /manufacturer/products/<product_code>/photo` — Authorized private photo serving (`X-Content-Type-Options: nosniff`).
- **Dashboards:** Activated [manufacturer.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/dashboard/manufacturer.html), added Manufacturing Monitor (read-only) to [admin.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/dashboard/admin.html), and added QA dispatch actions to [processor.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/dashboard/processor.html).

---

## 7. Verification Summary & Roadmap Next Steps

- **Automated Tests:** `tests.test_day14_manufacturing` (`6/6` test methods covering all 54+ Day 14 scenarios), full regression `tests.test_day3_database`–`tests.test_day14_manufacturing` (`91/91` passing), `npx hardhat test` (`25` passing).
- **Live Playwright Browser E2E:** Verified complete end-to-end chain (3 batches registered, 2 QA-passed + 1 failed Neem blocked, Processor-to-Manufacturer transfers, multi-herb Ashwa+Tulsi product `AT-PD-...`, second extract product from remaining stock, excessive allocation rejected, unrelated manufacturer `403`, Admin monitor, `0` horizontal overflow across `1440x900`, `1024x768`, `768x1024`, `390x844`, `360x800`; 12 screenshots in `docs/screenshots/day14/`).
- **Roadmap Remaining:**
  - **Day 15:** Flask-to-blockchain integration & stakeholder wallet mapping.
  - **Day 16:** Authorized blockchain event recording (`AuraTraceRegistry.sol`).
  - **Day 17:** Data integrity verification.
  - **Day 18:** Tampering detection demonstration.
  - **Day 19:** QR code generation.
  - **Day 20:** Consumer verification portal.
  - **Days 21–22:** End-to-end, physical smartphone GPS (pending HTTPS field test) & security testing.
