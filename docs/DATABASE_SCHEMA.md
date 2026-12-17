# AURA TRACE — Database Schema Documentation

- **Engine:** MySQL 8.4 LTS (`MySQL84` service on `127.0.0.1:3307`)
- **Database Name:** `auratrace`
- **Character Set / Collation:** `utf8mb4` / `utf8mb4_unicode_ci`
- **Storage Engine:** `InnoDB`
- **Migration & Schema Files:**
  - [database/schema.sql](../database/schema.sql) — Full standalone idempotent DDL
  - [database/migrations/001_initial_schema.sql](../database/migrations/001_initial_schema.sql) — Initial 12-table migration
  - [database/migrations/002_user_approval_status.sql](../database/migrations/002_user_approval_status.sql) — Stakeholder approval tracking columns
  - [database/migrations/003_user_session_version.sql](../database/migrations/003_user_session_version.sql) — Session invalidation version counter
  - [database/migrations/004_collection_location_metadata.sql](../database/migrations/004_collection_location_metadata.sql) — Collection `location_captured_at` & `hash_schema_version`
  - [database/migrations/009_blockchain_integration.sql](../database/migrations/009_blockchain_integration.sql) — Day 15 wallet governance columns, `wallet_challenges`, `blockchain_deployments`, `wallet_governance_events`, and expanded `blockchain_transactions` lifecycle columns
  - [database/init_db.py](../database/init_db.py) — Repeatable Python initialization runner

---

## Entity Relationship Diagram

```mermaid
erDiagram
    users ||--o{ herb_batches : "collects / holds custody"
    herbs ||--o{ herb_batches : "classifies"
    herb_batches ||--o{ collection_records : "geo-tagged harvest"
    users ||--o{ collection_records : "records"
    herb_batches ||--o{ custody_transfers : "transfers custody"
    users ||--o{ custody_transfers : "from / to stakeholder"
    herb_batches ||--o{ processing_records : "processed in"
    users ||--o{ processing_records : "processes"
    herb_batches ||--o{ quality_reports : "tested in"
    users ||--o{ quality_reports : "inspects"
    users ||--o{ products : "manufactures"
    products ||--o{ product_ingredients : "contains"
    herb_batches ||--o{ product_ingredients : "supplies"
    products ||--o{ qr_codes : "generates"
    users ||--o{ audit_logs : "acts (nullable)"
```

---

## Tables & Columns

### 1. `users`
Stores authenticated supply-chain actors and administrators (consumers verify products publicly via QR without registration). Updated via [002_user_approval_status.sql](../database/migrations/002_user_approval_status.sql) with stakeholder approval tracking (`approval_status`, `approved_by`, `approved_at`).
- **Primary Key:** `user_id` (`BIGINT UNSIGNED AUTO_INCREMENT`)
- **Unique Key:** `uq_users_email` (`email`)
- **Foreign Key:** `approved_by -> users(user_id)` (`ON DELETE SET NULL`)
- **Indexes:** `idx_users_role` (`role`), `idx_users_active` (`is_active`), `idx_users_approval_status` (`approval_status`)

Column | Data Type | Constraints
---|---|---
`user_id` | `BIGINT UNSIGNED` | `NOT NULL`, `AUTO_INCREMENT`, `PRIMARY KEY`
`full_name` | `VARCHAR(120)` | `NOT NULL`
`email` | `VARCHAR(160)` | `NOT NULL`, `UNIQUE`
`phone` | `VARCHAR(20)` | `NULL`
`role` | `ENUM('administrator','farmer_collector','transporter','processor','quality_inspector','manufacturer')` | `NOT NULL`
`organization_name` | `VARCHAR(160)` | `NULL`
`license_number` | `VARCHAR(80)` | `NULL`
`wallet_address` | `VARCHAR(42)` | `NULL`
`password_hash` | `VARCHAR(255)` | `NOT NULL`
`is_active` | `TINYINT(1)` | `NOT NULL`, `DEFAULT 1`
`approval_status` | `ENUM('pending','approved','rejected')` | `NOT NULL`, `DEFAULT 'pending'`
`approved_by` | `BIGINT UNSIGNED` | `NULL`, `FK -> users(user_id)`
`approved_at` | `DATETIME` | `NULL`
`session_version` | `INT UNSIGNED` | `NOT NULL`, `DEFAULT 1`
`created_at` | `TIMESTAMP` | `NOT NULL`, `DEFAULT CURRENT_TIMESTAMP`
`updated_at` | `TIMESTAMP` | `NOT NULL`, `DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP`

### 2. `herbs`
Master botanical catalog separating static herb species metadata from batch records.
- **Primary Key:** `herb_id` (`BIGINT UNSIGNED AUTO_INCREMENT`)
- **Unique Key:** `uq_herbs_botanical_name` (`botanical_name`)
- **Index:** `idx_herbs_name` (`herb_name`)

Column | Data Type | Constraints
---|---|---
`herb_id` | `BIGINT UNSIGNED` | `NOT NULL`, `AUTO_INCREMENT`, `PRIMARY KEY`
`herb_name` | `VARCHAR(120)` | `NOT NULL`
`botanical_name` | `VARCHAR(160)` | `NOT NULL`, `UNIQUE`
`ayurvedic_part` | `VARCHAR(80)` | `NOT NULL`
`description` | `TEXT` | `NULL`
`standard_unit` | `ENUM('kg','g','ton')` | `NOT NULL`, `DEFAULT 'kg'`
`is_active` | `TINYINT(1)` | `NOT NULL`, `DEFAULT 1`
`created_at` / `updated_at` | `TIMESTAMP` | `NOT NULL`, auto-managed

### 3. `herb_batches`
Tracks each raw herb batch's unique code, current custodian, status, original quantity, processed quantity, and remaining stock.
- **Primary Key:** `batch_id` (`BIGINT UNSIGNED AUTO_INCREMENT`)
- **Unique Key:** `uq_herb_batches_code` (`batch_code`)
- **Foreign Keys:** `herb_id -> herbs(herb_id)`, `collector_id -> users(user_id)`, `current_custodian_id -> users(user_id)` (`ON DELETE RESTRICT`)
- **Checks:** `original_quantity > 0`, `processed_quantity >= 0`, `remaining_quantity >= 0`, `processed_quantity <= original_quantity AND remaining_quantity <= original_quantity`

Column | Data Type | Constraints
---|---|---
`batch_id` | `BIGINT UNSIGNED` | `NOT NULL`, `AUTO_INCREMENT`, `PRIMARY KEY`
`batch_code` | `VARCHAR(64)` | `NOT NULL`, `UNIQUE`
`herb_id` | `BIGINT UNSIGNED` | `NOT NULL`, `FK`
`collector_id` | `BIGINT UNSIGNED` | `NOT NULL`, `FK`
`current_custodian_id` | `BIGINT UNSIGNED` | `NOT NULL`, `FK`
`original_quantity` | `DECIMAL(12,3)` | `NOT NULL`, `CHECK > 0`
`processed_quantity` | `DECIMAL(12,3)` | `NOT NULL`, `DEFAULT 0.000`
`remaining_quantity` | `DECIMAL(12,3)` | `NOT NULL`, `CHECK >= 0`
`unit` | `ENUM('kg','g','ton')` | `NOT NULL`, `DEFAULT 'kg'`
`batch_status` | `ENUM('collected','in_transit','processing','qa_pending','qa_passed','qa_failed','manufactured','recalled')` | `NOT NULL`, `DEFAULT 'collected'`
`created_at` / `updated_at` | `TIMESTAMP` | `NOT NULL`, auto-managed

### 4. `collection_records`
Immutable geo-tagged harvest/wild-collection record distinguishing `gps` vs `manual` coordinates.
- **Primary Key:** `collection_id`
- **Foreign Keys:** `batch_id -> herb_batches(batch_id)`, `collector_id -> users(user_id)`
- **Checks:** `collection_quantity > 0`, `latitude BETWEEN -90 AND 90`, `longitude BETWEEN -180 AND 180`, `location_accuracy_m IS NULL OR >= 0`

Column | Data Type | Constraints
---|---|---
`collection_id` | `BIGINT UNSIGNED` | `NOT NULL`, `AUTO_INCREMENT`, `PRIMARY KEY`
`batch_id` | `BIGINT UNSIGNED` | `NOT NULL`, `FK`
`collector_id` | `BIGINT UNSIGNED` | `NOT NULL`, `FK`
`collection_type` | `ENUM('cultivated','wild_harvested')` | `NOT NULL`
`collection_date` | `DATETIME` | `NOT NULL`
`collection_quantity` | `DECIMAL(12,3)` | `NOT NULL`
`unit` | `ENUM('kg','g','ton')` | `NOT NULL`, `DEFAULT 'kg'`
`latitude` | `DECIMAL(10,7)` | `NOT NULL`
`longitude` | `DECIMAL(10,7)` | `NOT NULL`
`location_accuracy_m` | `DECIMAL(10,2)` | `NULL`
`location_capture_method` | `ENUM('gps','manual')` | `NOT NULL`
`location_captured_at` | `DATETIME` | `NULL`
`collection_region` | `VARCHAR(160)` | `NOT NULL`
`photo_path` | `VARCHAR(255)` | `NULL`
`notes` | `TEXT` | `NULL`
`record_hash` | `CHAR(64)` | `NULL`
`hash_schema_version` | `VARCHAR(16)` | `NOT NULL`, `DEFAULT '1.0'`
`created_at` / `updated_at` | `TIMESTAMP` | `NOT NULL`, auto-managed

### 5. `custody_transfers`
Append-only supply-chain handoff log between distinct stakeholders, extended safely in Migration `005_custody_transfer_governance.sql` for Day 11 two-party acceptance, dispute, cancellation, handover geolocation accuracy, and canonical hash versioning.
- **Primary Key:** `transfer_id`
- **Unique Key:** `uq_transfer_event_uuid` (`event_uuid`)
- **Foreign Keys:** `batch_id -> herb_batches(batch_id)`, `from_user_id -> users(user_id)` (`ON UPDATE RESTRICT`), `to_user_id -> users(user_id)` (`ON UPDATE RESTRICT`), `decided_by -> users(user_id)` (`ON DELETE SET NULL`)
- **Checks:** `from_user_id <> to_user_id`, `transferred_quantity > 0`, valid lat/lng bounds, `location_accuracy_m IS NULL OR >= 0`

Columns: `transfer_id`, `batch_id`, `event_uuid` (`CHAR(36)`), `from_user_id`, `to_user_id`, `transfer_stage` (`ENUM`), `transferred_quantity` (`DECIMAL(12,3)`), `unit`, `handover_region` (`VARCHAR(160)`), `transfer_latitude` (`DECIMAL(10,7)`), `transfer_longitude` (`DECIMAL(10,7)`), `location_accuracy_m` (`DECIMAL(10,2)`), `location_capture_method` (`ENUM('gps','manual')`), `location_captured_at` (`DATETIME`), `transport_vehicle`, `dispatch_time`, `received_time`, `transfer_status` (`ENUM('initiated','in_transit','received','disputed','cancelled')`), `remarks`, `decision_reason`, `decided_by`, `decided_at`, `record_hash`, `hash_schema_version` (`VARCHAR(16)`), `created_at`, `updated_at`.

### 6. `processing_records`
Records cleaning, drying, sorting, grading, cutting, grinding, powdering, extraction, packaging, and other botanical processing operations, extended safely in Migration `006_processing_governance.sql` with `event_uuid`, yield/reduction accounting, optional pre/post moisture, start timestamp, EXIF-stripped photo SHA-256 references, and canonical `hash_schema_version`.
- **Primary Key:** `processing_id`
- **Unique Key:** `uq_processing_event_uuid` (`event_uuid`)
- **Foreign Keys:** `batch_id -> herb_batches(batch_id)`, `processor_id -> users(user_id)`
- **Checks:** `input_quantity > 0`, `output_quantity > 0 AND output_quantity <= input_quantity`, `weight_reduction >= 0`, `yield_pct > 0 AND yield_pct <= 100`, `moisture_before_pct` and `moisture_after_pct` in `[0, 100]`

Columns: `processing_id`, `batch_id`, `event_uuid` (`CHAR(36)`), `processor_id`, `process_type` (`ENUM('cleaning','drying','sorting','grading','cutting','grinding','powdering','extraction','packaging','other')`), `input_quantity` (`DECIMAL(12,3)`), `output_quantity` (`DECIMAL(12,3)`), `weight_reduction` (`DECIMAL(12,3)`), `yield_pct` (`DECIMAL(6,2)`), `unit`, `moisture_before_pct` (`DECIMAL(5,2)`), `moisture_after_pct` (`DECIMAL(5,2)`), `facility_location`, `loss_reason`, `equipment_notes`, `started_at`, `processed_at`, `notes`, `photo_path`, `photo_sha256` (`CHAR(64)`), `record_hash`, `hash_schema_version` (`VARCHAR(16)`), `created_at`, `updated_at`.

### 7. `quality_reports`
Laboratory inspection and contaminant test records, extended safely in Migration `007_quality_inspection_governance.sql` with `event_uuid`, `laboratory_name`, optional `foreign_matter_pct`, `visual_adulteration_pass`, `certificate_sha256`, and `hash_schema_version` (`'1.0'`).
- **Primary Key:** `report_id`
- **Unique Keys:** `uq_quality_report_code` (`report_code`), `uq_quality_event_uuid` (`event_uuid`)
- **Foreign Keys:** `batch_id -> herb_batches(batch_id)`, `inspector_id -> users(user_id)`
- **Checks:** `moisture_pct` & `ash_content_pct` in `[0, 100]`, `heavy_metals_ppm >= 0`, optional `foreign_matter_pct` in `[0, 100]`

Columns: `report_id`, `batch_id`, `event_uuid` (`CHAR(36)`), `inspector_id`, `laboratory_name` (`VARCHAR(160)`), `report_code`, `moisture_pct` (`DECIMAL(5,2)`), `ash_content_pct` (`DECIMAL(5,2)`), `heavy_metals_ppm` (`DECIMAL(8,3)`), `foreign_matter_pct` (`DECIMAL(5,2)` nullable), `pesticide_residue_pass`, `microbial_pass`, `visual_adulteration_pass`, `overall_status` (`ENUM('passed','failed','pending')`), `certificate_path`, `certificate_sha256` (`CHAR(64)`), `tested_at`, `remarks`, `record_hash`, `hash_schema_version` (`VARCHAR(16)`), `created_at`, `updated_at`.

### 8. `products`
Finished Ayurvedic product batches produced by manufacturers, extended safely in Migration `008_manufacturing_governance.sql` with `event_uuid`, product descriptions, facility/production references, detailed `output_quantity` / `output_unit`, optional discrete package counts/net weights, `manufacturing_loss`, `manufactured_at`, EXIF-stripped `photo_path` / `photo_sha256`, and `hash_schema_version` (`'1.0'`).
- **Primary Key:** `product_id`
- **Unique Keys:** `uq_products_code` (`product_code`), `uq_products_event_uuid` (`event_uuid`)
- **Foreign Key:** `manufacturer_id -> users(user_id)`
- **Checks:** `batch_size > 0`, `output_quantity > 0`, `package_count > 0`, `net_quantity_per_package > 0`, `manufacturing_loss >= 0`, `expiry_date > manufacture_date`

Columns: `product_id`, `product_code`, `event_uuid`, `product_name`, `product_description`, `formulation_type`, `manufacturer_id`, `facility_reference`, `production_reference`, `batch_size`, `output_quantity`, `output_unit`, `package_count`, `net_quantity_per_package`, `net_package_unit`, `manufacturing_loss`, `packaging_info`, `batch_unit`, `manufacture_date`, `manufactured_at`, `expiry_date`, `product_status`, `formulation_notes`, `photo_path`, `photo_sha256`, `record_hash`, `hash_schema_version`, `created_at`, `updated_at`.

### 9. `product_ingredients`
Many-to-many bridge linking multiple source `herb_batches` to each finished `product`, including processing and QA report provenance foreign keys added in Migration `008_manufacturing_governance.sql`.
- **Primary Key:** `ingredient_id`
- **Unique Key:** `uq_product_ingredient_pair` (`product_id`, `batch_id`)
- **Foreign Keys:** `product_id -> products(product_id)`, `batch_id -> herb_batches(batch_id)`, `processing_id -> processing_records(processing_id)`, `quality_report_id -> quality_reports(report_id)`
- **Checks:** `quantity_used > 0`, `percentage_share` in `(0, 100]`

Columns: `ingredient_id`, `product_id`, `batch_id`, `quantity_used` (`DECIMAL(12,3)`), `unit`, `processing_id`, `quality_report_id`, `percentage_share` (`DECIMAL(5,2)`), `created_at`, `updated_at`.

### 10. `blockchain_transactions`
On-chain anchor tracking extended in Migration `009_blockchain_integration.sql` with the 7-state lifecycle (`pending`, `blocked_prerequisites`, `awaiting_signature`, `submitted`, `confirmed`, `failed`, `reconciliation_required`), `target_function`, `signer_user_id`, `signer_address`, `unsigned_payload_json`, `integrity_verified`, `block_hash`, `gas_used`, `nonce_used`, `receipt_json`, `chain_id`, `deployment_block_hash`, `submitted_at`, `reconciled_at`, and `retry_count` (verified under `FOR UPDATE` locks and scoped by `contract_address` during receipt audits).
- **Primary Key:** `tx_record_id`
- **Unique Keys:** `uq_btx_event_uuid` (`event_uuid`), `uq_btx_tx_hash` (`tx_hash`)

### 11. `qr_codes` (Extended in Migration `011_qr_codes_governance.sql`)
Generated consumer verification QR tokens (`ATQR-...`), trusted verification URLs, private `uploads/qrcodes/` PNG/SVG paths & SHA-256 digests (`qr_image_path`, `qr_svg_path`, `image_sha256`, `svg_sha256`), revocation metadata (`revoked_by_user_id`, `revoked_at`, `revocation_reason`, `replaced_by_qr_id`), `scan_count`, and engine-enforced single-active-QR uniqueness (`active_product_guard` `VIRTUAL` generated column).
- **Primary Key:** `qr_id`
- **Unique Keys:** `uq_qr_token` (`qr_token`), `uq_qr_active_product` (`active_product_guard`)
- **Foreign Keys:** `product_id -> products(product_id)`, `created_by_user_id -> users(user_id)`, `revoked_by_user_id -> users(user_id)`

### 12. `audit_logs`
Append-only audit log for stakeholder actions and anonymous public QR scans (`actor_user_id` nullable with `ON DELETE SET NULL`).
- **Primary Key:** `audit_id`
- **Foreign Key:** `actor_user_id -> users(user_id)`

### 13. `wallet_challenges` (Migration `009`, extended in `010`)
Server-issued 10-minute one-time EIP-191 ownership challenges (`challenge_uuid`, `user_id`, `wallet_address`, `nonce`, `chain_id`, `contract_address`, `deployment_block_hash`, `runtime_bytecode_hash`, `message_text`, `message_sha256`, `status`, `expires_at`, `verified_at`, `signature_sha256`). Zero private keys stored.

### 14. `blockchain_deployments` (Migration `009`)
Tracks active/historical `AuraTraceRegistry` deployments (`chain_id`, `contract_address`, `deployment_tx_hash`, `deployment_block_hash`, `runtime_bytecode_hash`, `abi_sha256`, `is_active`, `reset_detected`).

### 15. `wallet_governance_events` (Migration `009`)
Tracks wallet links, EIP-191 ownership proofs, `registerAccount` / `revokeAccount` transactions, unlinks, and detected on-chain role mismatches.

### 16. `integrity_verifications` (Migration `010`)
Tracks bounded administrative integrity scan and verification run snapshots (`verification_uuid`, `scope_type`, `target_identifier`, `actor_user_id`, `chain_id`, `contract_address`, `deployment_block_hash`, `runtime_bytecode_hash`, `overall_status`, `scanned_count`, `verified_count`, `mismatch_count`, `evidence_issue_count`, `pending_count`, `unavailable_count`, `summary_json`, `verified_at`) separately from immutable operational tables and `blockchain_transactions`.

---

## Safe Database Initialization Instructions

Run either repeatable, non-destructive command from `D:\PROJECTS\AURA TRACE` (targets only `auratrace` on MySQL 8.4 port `3307`):

```powershell
.\venv\Scripts\flask.exe --app run.py init-db
```
or:
```powershell
.\venv\Scripts\python.exe -m database.init_db
```
