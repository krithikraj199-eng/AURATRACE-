# AURA TRACE — Botanical Processing & Yield Accounting (Day 12)

## 1. Processing Architecture & Role Permissions
- **Authorized Routes (`app/routes/processor.py`):**
  - `GET /processor/batches` — `@role_required("processor")`: searchable, filterable, sortable directory of batches held in the authenticated processor's custody.
  - `GET, POST /processor/processing/new` — `@role_required("processor")`: whole-batch processing registration form with CSRF and single-use `submission_token` replay protection.
  - `GET /processor/processing` — `@role_required("processor", "administrator")`: processing history directory (scoped to processor's own records; read-only platform overview for administrators).
  - `GET /processor/processing/<int:record_id>` & `/photo` — `@role_required("processor", "administrator")`: immutable processing log, SHA-256 verification, timeline, and private sanitized photograph download.
- **Eligibility Rules:** Only an active, approved `processor` who currently holds the batch (`current_custodian_id == processor_id`), received it via an accepted `custody_transfers` receipt (`transfer_status = 'received'`), has positive stock (`remaining_quantity > 0`), is in `'in_transit'` lifecycle state, has zero unresolved transfers (`initiated`/`in_transit`/`disputed`), and has zero existing completed `processing_records` for that batch may process it.
- *(Oru batch-ah processor accept panni custody-la eduthathukku apparam mattum thaan, oru murai whole-batch processing log panna mudiyum.)*

---

## 2. Supported Processing Methods
Server-side allowlisted `processing_records.process_type` ENUM values:
- `cleaning` — Cleaning & Washing
- `drying` — Controlled Shade / Thermal Drying
- `sorting` — Botanical Sorting & De-stoning
- `grading` — Size & Potency Grading
- `cutting` — Chopped / Cut Stem & Root Prep
- `grinding` — Coarse Grinding
- `powdering` — Fine Churna Powdering
- `extraction` — Aqueous / Solvent Extraction (strictly within the supported mass-accounting model; no unverified potency/medical claims)
- `packaging` — Intermediate Bulk Packaging
- `other` — Other Documented Processing Method

---

## 3. Authoritative Inventory Accounting & Yield Calculation
- **Backend `Decimal` Math (`app/services/processing_service.py`):** Client-submitted calculations are never trusted.
  - `input_quantity`: equals locked `herb_batches.remaining_quantity` (whole-batch prototype rule).
  - `output_quantity`: strictly positive (`> 0`), finite `Decimal` (`max 3 decimals`), `<= input_quantity`, matching exact unit (`kg`, `g`, `ton`).
  - `weight_reduction` = `(input_quantity - output_quantity).quantize(0.001)`
  - `yield_pct` = `((output_quantity / input_quantity) * 100).quantize(0.01)`
  - `reduction_pct` = `((weight_reduction / input_quantity) * 100).quantize(0.01)`
- **Inventory Column Semantics (`herb_batches`):**
  - `original_quantity` stays **unchanged** as the permanent raw harvest figure (e.g., `50.000 kg`).
  - `processed_quantity` is updated to the usable processed output produced (`35.000 kg`).
  - `remaining_quantity` becomes the usable available stock (`35.000 kg`) so future Day 13 QA and Day 14 manufacturing consume usable yield without double-subtracting moisture/trimming loss.
  - `batch_status` transitions cleanly from `'in_transit'` to `'qa_pending'`.
- *(Original harvested weight `50 kg` maaraadhu; loss `15 kg` poga meedhi irukkura usable processed stock `35 kg` mattum `remaining_quantity`-la store aagum — double subtraction aagaadhu.)*

---

## 4. Moisture, Dry-Matter Conservation & Private Photograph Security
- **Moisture & Dry-Matter Conservation Validation (`validate_processing_dry_matter_balance`):**
  - Optional `moisture_before_pct` and `moisture_after_pct` (`0.00` to `100.00`); omitted readings stay `NULL` (never fabricated or assumed compliant).
  - For solids-conserving processing methods (`SOLIDS_CONSERVING_PROCESS_TYPES`: `cleaning`, `drying`, `sorting`, `grading`, `cutting`, `grinding`, `powdering`, `packaging`) whenever **both** pre- and post-processing moisture readings are supplied, the server enforces physical dry-matter conservation:
    $$\text{dry\_matter\_out} \le \text{dry\_matter\_in} + \max(0.005,\; \text{input\_quantity} \times 0.001)$$
    allowing strictly bounded 3-decimal scale / 2-decimal moisture rounding tolerance without rejecting valid lots.
  - For `drying`, `moisture_after_pct` cannot increase significantly above `moisture_before_pct` (`moisture_after_pct <= moisture_before_pct + 0.50`).
  - Methods where solids composition can legitimately change or require bespoke formulation accounting (`extraction`, `other`) and records lacking both moisture figures are exempted from dry-matter rejection.
- **Timestamp Validation:** Start (`started_at`) and completion (`processed_at`) timestamps normalize to naive UTC, enforce `processed_at >= started_at`, enforce `started_at >= accepted_receipt_time`, and prevent far-future values.
- **Private Uploads (`app/services/upload_security.py`):** Optional processing photos (`JPEG`/`PNG`, max `5 MB`, dimensions checked) strip all EXIF/GPS tags via Pillow, save under `uploads/processing/` outside `app/static/`, record `photo_sha256` inside the canonical event hash, and auto-delete if the MySQL transaction fails.

---

## 5. Atomic Transaction, Concurrency & Canonical Hashing
- **Consistent Row Locking:** Locks `herb_batches` (`FOR UPDATE`) before checking `custody_transfers` and `processing_records` (`FOR UPDATE`) inside `db_transaction()`. Simultaneous duplicate processing attempts receive `409 Conflict`.
- **Canonical Hash (`v1.0`, `app/services/hashing.py`):** `hash_processing_event(...)` computes SHA-256 over UTF-8 sorted JSON (`schema_version="1.0"`, `event_type="PROCESSING_RECORDED"`, `event_uuid`, `batch_code`, `actor_id`, `timestamp_utc`, and immutable `payload` including `processing_id`, `process_type`, `facility_location`, UTC timestamps, fixed `Decimal` quantities/yields, optional moisture/remarks, and `photo_sha256`).
- **Pending Blockchain Event & QA Readiness:** Inserts `blockchain_transactions` (`entity_type='processing_record'`, `event_type='PROCESSING_RECORDED'`, `tx_status='pending'`, `tx_hash=NULL`) mapping directly to `AuraTraceRegistry.recordProcessing(...)` for Day 15–16 wallet signing, and queues the batch in the Quality Inspector dashboard (`qa_pending`) without auto-approving lab quality.

---

## 6. Test Results & Known Limitations
- Verified via `tests/test_day12_processing.py` (all 5 test suites covering 45+ scenarios including concurrent `FOR UPDATE` locks, atomic rollback + photo cleanup, Decimal accuracy, tamper detection, and ACLs), full Days 3–12 regression suite, Hardhat contract tests, and live Playwright Chromium workflows (`0` horizontal overflow across `1440x900`..`360x800`).
- **Limitations:** Supports one completed whole-batch processing operation per batch without partial lot splitting, multi-batch blending, or automated lab QA verdicts (reserved for Days 13–14). Physical smartphone field GPS verification remains pending outside `localhost` Playwright geolocation emulation.
