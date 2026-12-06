# AURA TRACE — Herb Batch Registration & Botanical Collection Module

## 1. Curated Botanical Master Catalog (`app/services/catalog_service.py`)

Ten initial medicinal herb species are stored in MySQL `herbs` via the idempotent CLI command or `seed_botanical_catalog()`:
*(Pathu mooligai species-um exact botanical names-oda `herbs` table-la safely seed aagum; existing rows overwrite aagadhu.)*

```powershell
.\venv\Scripts\flask.exe --app run.py seed-herbs
```

| # | Common Name | Botanical Name | Initial Catalog Part | Standard Unit |
| --- | --- | --- | --- | --- |
| 1 | Ashwagandha | *Withania somnifera* | Root | `kg` |
| 2 | Tulsi | *Ocimum tenuiflorum* | Leaves | `kg` |
| 3 | Neem | *Azadirachta indica* | Leaves | `kg` |
| 4 | Turmeric | *Curcuma longa* | Rhizome | `kg` |
| 5 | Amla | *Phyllanthus emblica* | Fruit | `kg` |
| 6 | Brahmi | *Bacopa monnieri* | Whole plant | `kg` |
| 7 | Giloy | *Tinospora cordifolia* | Stem | `kg` |
| 8 | Shatavari | *Asparagus racemosus* | Root | `kg` |
| 9 | Mulethi | *Glycyrrhiza glabra* | Root | `kg` |
| 10 | Bhringraj | *Eclipta prostrata* | Whole plant | `kg` |

> **Scope Disclaimer:** Listed Ayurvedic parts are initial platform selections for batch classification only — not an exhaustive monograph, organic certification, or medical claim.

---

## 2. Collector Routes (`app/routes/farmer.py`)

Every route is guarded by `@role_required("farmer_collector")` (enforcing login, `approval_status='approved'`, `is_active=1`, matching `session_version`, and `farmer_collector` role) plus CSRF validation on state-changing requests:

- `GET /farmer/batches` — Collector-scoped searchable/filterable batch directory (`search`, `herb_id`, `batch_status`, `date_from`, `date_to`, allowlisted `sort_by`, pagination, unit-grouped totals).
- `GET /farmer/batches/new` — Four-section registration form issuing a single-use `submission_token` in session.
- `POST /farmer/batches/new` — Duplicate-submit guard + validation + atomic registration + safe photo persistence.
- `GET /farmer/batches/<batch_code>` — Ownership-guarded (`403` for unrelated collectors, `404` if absent) batch profile, SHA-256 status card, private image preview, and timeline.
- `GET /farmer/batches/<batch_code>/photo` — Authorized private photograph stream (`Cache-Control: private, no-store`, `X-Content-Type-Options: nosniff`).
- `GET /farmer/collections` — Collector-scoped origin collection log directory.
- `GET /farmer/locations` — Collector-scoped interactive Leaflet map & filtered origin location directory with wild-harvest privacy guard.

---

## 3. Server Validation & Unique Batch Codes (`app/services/collection_service.py`)

- **Batch Identifier Format:** `AT-HB-YYYYMMDD-<6_HEX>` generated via `secrets.token_hex(3).upper()` and verified unique inside the DB transaction (`uq_herb_batches_code`).
- **Validation Rules:**
  - `herb_id` must match an active catalog species; `collection_type` in `('cultivated', 'wild_harvested')`; `unit` in `('kg', 'g', 'ton')`.
  - Quantities & coordinates use `Decimal` (rejecting `NaN`, `Infinity`, `<= 0`, excessive decimal scales, or out-of-range latitude/longitude).
  - Collection timestamps normalized to UTC and blocked if future-dated (`> now + 5m`) or earlier than year `2000`.
  - `location_capture_method` supports both `'gps'` (device-captured browser geolocation requiring `location_captured_at` and explicit origin confirmation) and `'manual'` (type-in, map click, or marker drag, clearing stale accuracy & capture timestamps cleanly). See [GEOLOCATION.md](GEOLOCATION.md).
  - Server derives `collector_id` and `current_custodian_id` strictly from `g.current_user['user_id']`, ignoring any spoofed client IDs or statuses.

---

## 4. Atomic Transaction & Inventory Initialization

One atomic `with db_transaction(dictionary=True)` transaction creates:
*(Oruthan collection submit pannumbodhu MySQL-la 4 tables-um orae transaction-la save aagum; edhavadhu fail aana muzhusa rollback aagidum.)*

1. `herb_batches` (`original_quantity=Q`, `processed_quantity=0.000`, `remaining_quantity=Q`, `collector_id=current_user`, `current_custodian_id=current_user`, `batch_status='collected'`).
2. `collection_records` (`location_capture_method='manual'`, `photo_path`, `record_hash`).
3. `blockchain_transactions` (`event_uuid`, `entity_type='herb_batch'`, `batch_code`, `event_type='BATCH_REGISTERED'`, `data_hash`, `tx_status='pending'`, leaving `tx_hash`, `block_number`, and `confirmed_at` `NULL`).
4. `audit_logs` (`action='HERB_BATCH_REGISTERED'`).

---

## 5. Canonical Serialization & SHA-256 Fingerprints (`app/services/hashing.py`)

Canonical JSON (`schema_version="1.0"`, sorted keys, UTF-8, zero whitespace) captures fixed precision decimals (`"25.500"`, `"11.6854000"`), UTC `"Z"` timestamps, botanical identifiers, capture method, region, and optional sanitized `photo_sha256` — **excluding** mutable inventory fields (`remaining_quantity`), mutable user profile strings, and local file paths. SHA-256 produces a 64-character lowercase hex digest stored for future Ethereum `bytes32` registration (distinct from Ethereum's internal Keccak-256 mapping keys).

### Future `AuraTraceRegistry.registerHerbBatch` Mapping (Days 15–16)
- `batchId` -> MySQL `herb_batches.batch_code`
- `eventId` -> MySQL `blockchain_transactions.event_uuid`
- `herbCode` -> Botanical catalog identifier (`BOT-<herb_id>` / botanical slug)
- `dataHash` -> `0x` + MySQL `blockchain_transactions.data_hash` (`bytes32`)
- `msg.sender` -> Authorized collector's registered `users.wallet_address` (never substituted with an admin wallet).

---

## 6. Secure Photograph Upload (`app/services/upload_security.py`)

- Accepts genuine `JPEG` or `PNG` verified via Pillow (`Image.verify()`), max `5 MB`, max `6000x6000` pixels (anti-decompression bomb guard).
- Transposes orientation cleanly and strips **all EXIF / camera GPS metadata** before saving to private storage (`uploads/collections/<uuid4>.<ext>`, ignored by Git via `.gitignore`).
- Computes `photo_sha256` over the final stripped image bytes; deletes the file safely if the MySQL transaction rolls back.
- *Consistency note:* Disk file deletion on transaction error prevents orphan files during active runtime, though OS-level disk crash recovery remains separate from SQL rollback.

---

## 7. Security & Session Enhancements (Day 9)

- Added `database/migrations/003_user_session_version.sql` (`users.session_version`) so suspending or deactivating an account increments `session_version`, permanently invalidating older session cookies even if reactivation occurs before the user's next request.
- Farmer batch quantities group strictly by compatible units (`kg`, `g`, `ton`) instead of summing incompatible units together.

---

## 8. Day 10 GPS & Mapping Integration (Completed)

- Integrated vendored Leaflet `1.9.4` + OpenStreetMap raster tiles (`app/static/vendor/leaflet/` + `app/static/js/geolocation.js`) for interactive origin picking, batch detail read-only maps, and the `/farmer/locations` overview map with wild-harvest tile privacy mode. See [GEOLOCATION.md](GEOLOCATION.md).
