# AURA TRACE — Progress Log

## Day 1 — Environment Inspection (Completed)
- Verified Windows 11 workspace at `D:\PROJECTS\AURA TRACE`.
- Verified Python `3.11.9`, Node.js `v24.13.0`, npm `11.6.2`, Git `2.55.0.windows.3`.
- Identified dual MySQL setup (`MySQL80` on `3306`, `MySQL84` on `3307`); selected MySQL 8.4 LTS on port `3307` for AURA TRACE.

## Day 2 — Project Initialization & Verification (Completed)
- Verified project Python 3.11 `venv` interpreter (`D:\PROJECTS\AURA TRACE\venv\Scripts\python.exe`, `Python 3.11.9`).
- Verified installed packages: `Flask==3.1.3`, `web3==8.0.0`, `qrcode==8.2`, `pillow==13.0.0`, `mysql-connector-python==26.10.0`, `python-dotenv==1.2.4`.
- Verified Git exclusions via `git check-ignore -v`: `.env`, `venv/`, and `blockchain/node_modules/` are ignored.
- Configured MySQL 8.4 (`127.0.0.1:3307`) database `auratrace` (`8.4.13`) and `auratrace_user` (`localhost` and `127.0.0.1`).
- Verified Flask live HTTP server: `GET /` -> `200`, `GET /health` -> `200 OK`.

## Day 3 — Database Schema Design & Python Data Layer (Completed)
- Implemented normalized 12-table InnoDB schema (`auratrace` on `127.0.0.1:3307`) with 17 foreign keys, 22 check constraints, and 9 unique constraints.
- Built idempotent schema commands (`flask --app run.py init-db`, `python -m database.init_db`) and modular parameterized data layer (`app/db.py`, `app/models/`).
- Connected GitHub remote `origin` (`https://github.com/krithikraj199-eng/AURATRACE-.git`), configured permanent push workflow in `AGENTS.md`, and pushed initial `main` checkpoint (`c863c9a`).

## Day 4 — Solidity Smart Contract Development & Verification (Completed)
- Updated roadmap (`docs/PROJECT_PLAN_25_DAYS.md`) to place blockchain foundation on Day 4 and frontend/auth on Days 5–6.
- Built and tested `AuraTraceRegistry.sol` (`25 passing (3 solidity, 22 mocha)` including 20 AURA TRACE tests), deployed to `0x5FbDB2315678afecb367f032d93F642f64180aa3` (`chainId: 31337`), verified with `Web3.py` (`3/3` tests) and Day 3 regression tests (`6/6`), and pushed `cde69e6` to GitHub.

## Day 5 — Cinematic Botanical Website & Visual Verification (Completed)
- Built the cinematic botanical frontend (`Space Grotesk`, `Playfair Display`, `Inter`, Deep Forest `#0B2D1C`, Warm Ivory `#F7F7E9`), 3-zone navbar, capsule hero, 5 herb catalog cards, and supporting pages (`docs/screenshots/day5/`).
- Restricted `/status` to local dev/loopback mode (`403` otherwise) and pushed Day 5 (`26ddd5a`).

## Day 6 — Secure Stakeholder Registration & Role-Based Authentication (Completed)
- **Database Migration (`002_user_approval_status.sql`):** Safely added `approval_status` (`ENUM('pending','approved','rejected') DEFAULT 'pending'`), `approved_by`, and `approved_at` to `users` without destroying existing data.
- **Authentication, CSRF & Session Security:**
  - Installed `Flask-WTF==1.3.0` (`WTForms==3.3.2`) and enabled global `CSRFProtect` across `/register`, `/login`, and `POST /logout`.
  - Configured salted `scrypt` password hashing (`werkzeug.security`), timing-safe generic login errors, HttpOnly/SameSite session cookies, per-request DB re-verification in `load_logged_in_user()`, sliding-window login rate limiting (`app/auth/rate_limit.py`), and safe redirect validation (`app/auth/validators.py`).
  - Added RBAC decorators (`@login_required`, `@role_required`, `@admin_required` in `app/auth/decorators.py`), interactive `flask --app run.py create-admin` CLI command, authenticated navbar, role dashboard foundation stubs (`app/routes/dashboard.py`), custom `403` page (`errors/403.html`), and `/health` production redaction.
  - Resolved mobile `.row.g-5` negative margin bleed (`g-4 g-lg-5` + `html { overflow-x: clip }`), verified exact `391<=391` (`390x844`) and `360<=360` (`360x800`) zero overflow in Chrome DevTools.
- **Automated & Regression Results:**
  - `tests.test_day6_auth`: `22/22` passed (registration, invalid/dup emails, weak/long passwords, scrypt hash, admin signup rejection, invalid role rejection, pending/rejected/disabled login blocks, generic wrong/nonexistent errors, session cookie flags, POST-only logout, unauthenticated redirect, RBAC `403`, CSRF rejection, `create-admin` CLI, rate limiting, unsafe redirect rejection, mid-session disablement revocation, `/health` redaction).
  - `tests.test_day3_database`: `6/6` passed.
  - `tests.test_day4_web3`: `3/3` passed.
  - `tests.test_day5_frontend`: `6/6` passed.
  - `npx hardhat test`: `25 passing (3 solidity, 22 mocha)`.
- **Browser Testing & Screenshots (`docs/screenshots/day6/`):**
  - Verified live `/register` validation, pending flash, pending `/login` warning, approved `/dashboard/farmer` redirect, authenticated navbar, `/dashboard/manufacturer` `403`, `360x800`/`390x844` mobile drawer & overflow, and `POST /logout` (`0` unexpected console errors; all password inputs masked in screenshots).
- **Known Limitations:** Role dashboards are Day 6 foundation stubs; full dashboards begin Day 7 and admin approval UI on Day 8.

## Day 7 — Role-Based Operational Dashboards (Completed)
- **Step 0 Post-Restart Environment Recovery:**
  - Verified Git branch `main` (`6dee33a`), Python `3.11.9` virtual environment, MySQL 8.4 (`127.0.0.1:3307`, 12 tables + `approval_status` migration intact, `0` stale `blockchain_transactions` rows).
  - Restarted Hardhat local RPC (`8545`, `chainId: 31337`), redeployed `AuraTraceRegistry` (`0x5FbDB2315678afecb367f032d93F642f64180aa3`, bytecode verified), restarted Flask (`5000`), and verified `GET /` (`200`) and `GET /health` (`200`).
- **Role Dashboard Data Layer & UI Implementation:**
  - Created `app/services/dashboard_service.py` with parameterized read-only MySQL 8.4 queries (`get_farmer_dashboard_data`, `get_transporter_dashboard_data`, `get_processor_dashboard_data`, `get_quality_dashboard_data`, `get_manufacturer_dashboard_data`, `get_admin_dashboard_data`).
  - Built reusable dashboard shell (`app/templates/dashboard/layout.html`), Jinja2 macros (`app/templates/components/dashboard_macros.html`), operational styles (`app/static/css/auratrace.css`), and six role-specific workspaces (`farmer.html`, `transporter.html`, `processor.html`, `quality_inspector.html`, `manufacturer.html`, `admin.html`).
  - Wired all 6 `@role_required(...)` endpoints in `app/routes/dashboard.py`, maintaining read-only Day 7 scope on the Admin pending registration queue (approval/reject actions reserved for Day 8) and zero fabricated metrics or fake blockchain hashes.
  - Updated `tests/test_day6_auth.py` (`test_10`) heading assertion from `Quality Inspector Dashboard Foundation` to `Quality Inspector Dashboard` and removed legacy `app/templates/dashboard/role_home.html`.
- **Automated & Regression Results:**
  - `tests.test_day7_dashboards`: `10/10` passed (unauthenticated redirects, `6x5` cross-role `403` isolation, empty states, real MySQL data & user scoping for all 6 roles, read-only admin guard, session/secret hygiene).
  - `tests.test_day3_database`: `6/6` passed.
  - `tests.test_day4_web3`: `3/3` passed.
  - `tests.test_day5_frontend`: `6/6` passed.
  - `tests.test_day6_auth`: `22/22` passed.
  - `npx hardhat test`: `25 passing (3 solidity, 22 mocha)`.
- **Browser Testing & Screenshots (`docs/screenshots/day7/`):**
  - Chrome DevTools MCP could not attach (`DevToolsActivePort` missing / unexpected 403), so all six live dashboards were verified via isolated Playwright Chromium against `http://127.0.0.1:5000` at desktop (`1440x900`) and mobile (`390x844` farmer, `360x800` admin) viewports with `0` horizontal overflow, `0` console errors, `0` failed requests, verified `403` cross-role isolation UI, and clean removal of all temporary `browser_day7_` DB records afterward.
- **Known Limitations:** Admin approval/rejection action controls begin Day 8; interactive herb batch, custody, processing, QA, and formulation write forms begin on Days 9–17.

## Day 8 — Administrator Management & Stakeholder Approval System (Completed)
- **Transactional Admin Governance Service (`app/services/admin_service.py`):**
  - Reused existing MySQL `users` (`approval_status`, `approved_by`, `approved_at`, `is_active`, `wallet_address`) and `audit_logs` columns without destructive migrations or schema resets.
  - Implemented strict state transitions with `SELECT ... FOR UPDATE` row locking and conditional updates inside atomic `db_transaction(...)` blocks (updates + audit inserts commit or roll back together): `approve_stakeholder`, `reject_stakeholder`, `suspend_stakeholder`, and `reactivate_stakeholder`.
  - Enforced server-side guards preventing duplicate approval, auto-reactivation of suspended accounts via approval, missing/short reasons on rejection or suspension, self-suspension, administrator target modification (`403`), last active administrator disablement (`409`), and role/wallet form tampering.
- **Administrator Blueprint & Governance UI (`app/routes/admin.py`, `app/templates/admin/`):**
  - Built `@admin_required` routes (`/admin/users`, `/admin/approvals`, `/admin/users/<id>`, `POST /approve`, `POST /reject`, `POST /suspend`, `POST /reactivate`, `/admin/audit-logs`) with CSRF protection and safe redirects.
  - Built forest-green sidebar console (`admin/layout.html`), searchable/filterable/paginated directory (`admin/users.html`), pending approval queue with confirmation modals (`admin/approvals.html`), stakeholder detail & history page (`admin/user_detail.html`), filterable audit viewer (`admin/audit_logs.html`), accessible icon+label status badges (amber Pending, green Approved & Active, red Rejected, neutral grey Suspended), and wired Day 7 `/dashboard/admin` overview links.
- **Documentation Added/Updated:** Created `docs/ADMINISTRATION.md` and `docs/DASHBOARDS.md`; updated `docs/ARCHITECTURE.md`, `README.md`, and `docs/PROGRESS.md`.
- **Automated & Regression Results:**
  - `tests.test_day8_admin`: `8/8` test groups (`30` scenarios) passed.
  - `tests.test_day3_database`: `6/6` passed.
  - `tests.test_day4_web3`: `3/3` passed.
  - `tests.test_day5_frontend`: `6/6` passed.
  - `tests.test_day6_auth`: `22/22` passed.
  - `tests.test_day7_dashboards`: `10/10` passed.
  - `npx hardhat test`: `25 passing (3 solidity, 22 mocha)`.
- **Browser Testing & Screenshots (`docs/screenshots/day8/`):**
  - Verified live 15-step registration -> pending block -> admin approval -> farmer login -> live suspension & mid-session revocation -> reactivation -> rejected account -> audit logs workflow in isolated Playwright Chromium (`1440x900` desktop, `768x1024` tablet, `390x844` and `360x800` mobile) with `0` horizontal overflow, `0` console errors, `0` unexpected network errors, and clean cleanup of temporary `browser_day8_` DB records.
- **Known Limitations:** Web approval grants MySQL authentication only (does not auto-assign Ethereum private keys or contract roles); login rate limiter uses in-memory storage; `create-admin` CLI preserves single-CLI provisioning rules.

## Day 9 — Herb Batch Registration & Botanical Collection Module (Completed)
- **Botanical Catalog & Safe Migration:**
  - Created `app/services/catalog_service.py` and `.\venv\Scripts\flask.exe --app run.py seed-herbs` CLI command idempotently seeding 10 curated Ayurvedic herb species (*Ashwagandha, Tulsi, Neem, Turmeric, Amla, Brahmi, Giloy, Shatavari, Mulethi, Bhringraj*).
  - Added versioned Migration `003_user_session_version.sql` (`users.session_version`) and enforced `session_version` verification in `load_logged_in_user()` so pre-suspension cookies cannot silently regain access after admin reactivation.
- **Collection Validation, Canonical SHA-256 & Upload Security:**
  - Created `app/services/hashing.py` (`schema_version="1.0"`, sorted-key UTF-8 JSON, exact `Decimal` / UTC `"Z"` normalization, optional `photo_sha256`, 64-char SHA-256 hex digest).
  - Created `app/services/upload_security.py` validating genuine Pillow JPEG/PNG bytes (max `5 MB`, max `6000x6000`), stripping all EXIF/GPS metadata, preventing path traversal, storing privately in `uploads/collections/`, and cleaning up files on SQL rollback.
  - Created `app/services/collection_service.py` enforcing `Decimal` bounds, finite values, future-date prevention, `manual` capture mode lock, unique `AT-HB-YYYYMMDD-XXXXXX` codes, and single-transaction atomic inserts across `herb_batches`, `collection_records`, `blockchain_transactions` (`tx_status='pending'`, null `tx_hash`), and `audit_logs`.
- **Farmer Blueprint, Templates & Dashboard Updates:**
  - Built `@role_required("farmer_collector")` routes in `app/routes/farmer.py` (`/farmer/batches`, `/farmer/batches/new`, `/farmer/batches/<batch_code>`, `/farmer/batches/<batch_code>/photo`, `/farmer/collections`) with single-use session submission tokens, CSRF, and strict cross-collector `403` ownership checks.
  - Activated Farmer Dashboard links and unit-compatible quantity grouping (`kg`, `g`, `ton`) in `app/services/dashboard_service.py` + `app/templates/dashboard/farmer.html`, and read-only recent batch monitoring in `app/templates/dashboard/admin.html`.
- **Documentation Added/Updated:** Created `docs/HERB_COLLECTION.md`; updated `docs/DATABASE_SCHEMA.md`, `docs/BLOCKCHAIN_ARCHITECTURE.md`, `docs/ARCHITECTURE.md`, `README.md`, and `docs/PROGRESS.md`.
- **Automated & Regression Results:**
  - `tests.test_day9_collection`: `8/8` test groups (`35` scenarios) passed.
  - `tests.test_day3_database`: `6/6` passed.
  - `tests.test_day4_web3`: `3/3` passed.
  - `tests.test_day5_frontend`: `6/6` passed.
  - `tests.test_day6_auth`: `22/22` passed.
  - `tests.test_day7_dashboards`: `10/10` passed.
  - `tests.test_day8_admin`: `8/8` (`30` scenarios) passed.
  - `npx hardhat test`: `25 passing (3 solidity, 22 mocha)`.
- **Browser Testing & Screenshots (`docs/screenshots/day9/`):**
  - Verified live registration -> EXIF-stripped photo upload -> batch directory -> batch details -> dashboard updates -> `400` validation -> `403` cross-collector isolation -> mobile `360x800` / `390x844` / tablet `768x1024` responsiveness (`0` overflow, `0` console errors, `0` unexpected network errors) and cleaned all temporary `browser_day9_*` DB rows & uploaded files.
- **Known Limitations:** Capture method is restricted to `manual` until Day 10 browser GPS & Leaflet maps; blockchain registration remains `pending` until collector wallet authorization and smart-contract submission in Days 15–16.

## Day 10 — GPS Geo-Tagging & Interactive Leaflet Maps (Completed)
- **Leaflet & OpenStreetMap Integration:**
  - Vendored official Leaflet `1.9.4` (`leaflet.js`, `leaflet.css`, `images/*`, BSD-2-Clause `LICENSE`) locally under `app/static/vendor/leaflet/`.
  - Built reusable `app/static/js/geolocation.js` supporting explicit user-triggered `navigator.geolocation.getCurrentPosition()`, permission/timeout/unavailable/insecure-context/poor-accuracy (`> 100 m`) handling, offline tile fallbacks, draggable map pins, accuracy radius rings for GPS captures, and automatic downgrade to `manual` (clearing `location_accuracy_m` and `location_captured_at`) whenever coordinates are clicked, dragged, or typed manually.
- **Database Migration & Canonical Hashing (`v1.0` + `v1.1`):**
  - Applied idempotent Migration `004_collection_location_metadata.sql` (`collection_records.location_captured_at` and `hash_schema_version`), preserving all historical `v1.0` records while storing separate `collection_date`, `location_captured_at`, and `created_at` timestamps.
  - Added canonical schema `v1.1` in `app/services/hashing.py` and `verify_persisted_collection_hash(...)` reconstructing both `v1.0` and `v1.1` deterministically.
- **Farmer Locations, Batch Detail Map & Privacy Controls:**
  - Activated `@role_required("farmer_collector")` route `GET /farmer/locations` (`app/routes/farmer.py`, `app/templates/farmer/locations.html`) with herb, collection-type, capture-method, and date filters plus bounded `fitBounds` Leaflet display.
  - Added read-only interactive map on `batch_detail.html` and updated `dashboard/farmer.html` with **Recent Collection Location Activity** & map links.
  - Implemented **Wild-Harvest Privacy Mode** withholding external OpenStreetMap tile requests by default for `wild_harvested` points until explicit collector confirmation.
- **Documentation Added/Updated:** Created `docs/GEOLOCATION.md`; updated `docs/DATABASE_SCHEMA.md`, `docs/BLOCKCHAIN_ARCHITECTURE.md`, `docs/HERB_COLLECTION.md`, `docs/ARCHITECTURE.md`, `README.md`, and `docs/PROGRESS.md`.
- **Automated & Regression Results:**
  - `tests.test_day10_geolocation`: `4/4` test groups (`34` scenarios) passed.
  - `tests.test_day3_database`: `6/6` passed.
  - `tests.test_day4_web3`: `3/3` passed.
  - `tests.test_day5_frontend`: `6/6` passed.
  - `tests.test_day6_auth`: `22/22` passed.
  - `tests.test_day7_dashboards`: `10/10` passed.
  - `tests.test_day8_admin`: `8/8` (`30` scenarios) passed.
  - `tests.test_day9_collection`: `8/8` (`35` scenarios) passed.
  - `npx hardhat test`: `25 passing (3 solidity, 22 mocha)`.
- **Browser Testing & Screenshots (`docs/screenshots/day10/`):**
  - Verified simulated Playwright geolocation workflows (device location capture, marker + 18 m accuracy circle, manual map click/edit downgrade clearing stale accuracy, permission-denied/unavailable/timeout/poor-accuracy/tile-abort handling, wild-harvest privacy gate, cross-collector `403`, and 5 responsive viewports `1440x900`, `1024x768`, `768x1024`, `390x844`, `360x800` with `0` overflow, `0` console errors, `0` unexpected network errors) and cleaned all temporary `browser_day10_*` records.
- **Known Limitations:** Physical smartphone HTTPS field GPS testing remains pending (Playwright emulated geolocation verified locally on `localhost`); client-submitted `gps` coordinates are not independently proven physical presence; blockchain registration stays `pending` until Days 15–16.

## Day 11 — Supply Chain Custody Transfer & Transportation (Completed)
- **Database Migration (`005_custody_transfer_governance.sql`):** Safely extended `custody_transfers` with unique `event_uuid`, `handover_region`, `location_accuracy_m`, `location_captured_at`, `'cancelled'` status in `transfer_status`, `decision_reason`, `decided_by` (`FK -> users`), `decided_at`, and `hash_schema_version` without losing existing data, keeping `database/schema.sql` and `app/db.py` synchronized.
- **Canonical Transfer Hashing (`v1.0`, `app/services/hashing.py`):** Added `build_canonical_transfer_payload`, `hash_custody_transfer_event` (`event_type = "CUSTODY_TRANSFERRED"`), and `verify_persisted_transfer_hash` while preserving Day 9/10 `v1.0`/`v1.1` collection hashes intact.
- **Transactional Two-Party Custody Service (`app/services/custody_service.py`):**
  - Enforced strict stage transitions (`farmer_collector -> transporter` via `collection_to_transport`, `transporter -> processor` via `transport_to_processor`), whole-batch quantity/unit equality, approved/active stakeholder checks, consistent `FOR UPDATE` row lock ordering (`herb_batches` before `custody_transfers`), single-unresolved-transfer guards (`409` on active/disputed duplicates), and atomic rollback on error.
  - Kept `herb_batches.current_custodian_id` and `batch_status` unchanged upon initiation (`initiated`, `record_hash=NULL`, no `blockchain_transactions` row), updating custodian (`to_user_id`), computing `record_hash`, creating a `pending` `blockchain_transactions` entry (`entity_type='custody_transfer'`, `tx_hash=NULL`), and logging audit entries **only upon recipient acceptance** (`received`).
  - Implemented recipient dispute (`disputed`, mandatory reason, zero custody shift) and sender cancellation (`cancelled`, mandatory reason) to unlock disputed batches for safe re-dispatch without erasing audit history.
- **Custody Routes, UI & Dashboard Integration (`app/routes/custody.py`, `app/templates/custody/`):**
  - Built `/custody/transfers`, `/incoming`, `/outgoing`, `/new`, `/<transfer_id>`, `/accept`, `/dispute`, and `/cancel` with CSRF protection, single-use replay tokens, participant-only `403` isolation, reusable Leaflet handover map controls (`app/static/js/geolocation.js`), and Day 10 wild-harvest coordinate privacy gating (`data-sensitive-wild="true"`).
  - Updated `farmer`, `transporter`, `processor`, and read-only `administrator` dashboards (`app/services/dashboard_service.py`) and extended `farmer/batch_detail.html` (`app/services/collection_service.py`) with the full chronological batch custody timeline.
- **Documentation Added/Updated:** Created `docs/CUSTODY_TRANSFER.md`; updated `docs/ARCHITECTURE.md`, `docs/DATABASE_SCHEMA.md`, `docs/DASHBOARDS.md`, `docs/BLOCKCHAIN_ARCHITECTURE.md`, `README.md`, and `docs/PROGRESS.md`.
- **Automated & Regression Results:**
  - `tests.test_day11_custody`: `7/7` test methods passed (including multi-connection concurrent `accept` and concurrent `initiate` row-locking tests, rollback test, dispute/cancel re-dispatch, hash determinism, privacy gate, `403` cross-party isolation, read-only admin, and session revocation).
  - Full Python regression suite (`tests.test_day3_database` through `tests.test_day11_custody`): `74/74` passed (`61.48s`).
  - `npx hardhat test`: `25 passing (3 solidity, 22 mocha)`.
- **Browser Testing & Screenshots (`docs/screenshots/day11/`):**
  - Verified full live Playwright Chromium workflow (Farmer GPS initiation -> Transporter accept -> Transporter-to-Processor manual handover -> Processor accept -> Wild-harvest privacy gate + dispute + cancel -> Unauthorized `403` check -> Admin read-only monitor -> mobile `360x800` responsive layouts across `1440x900`, `1024x768`, `768x1024`, `390x844`, `360x800` with `0` horizontal overflow, `0` unexpected console/network errors) and removed all temporary `browser_day11_*` DB records.
- **Known Limitations:** Partial batch splitting, herb processing yields (Day 12), laboratory QA inspection (Day 13), manufacturing (Day 14), and on-chain wallet transaction signing (Days 15–16) remain separated and unimplemented until their respective roadmap days.

## Day 12 — Botanical Processing & Yield Tracking (Completed)
- **Database Migration (`006_processing_governance.sql`):** Safely extended `processing_records` with expanded allowlisted `process_type` ENUM (`cleaning`, `drying`, `sorting`, `grading`, `cutting`, `grinding`, `powdering`, `extraction`, `packaging`, `other`), unique `event_uuid`, `weight_reduction`, `yield_pct`, `moisture_before_pct`, `loss_reason`, `equipment_notes`, `started_at`, `photo_path`, `photo_sha256`, and `hash_schema_version` (`'1.0'`), preserving all data and keeping `database/schema.sql` & `app/db.py` synchronized.
- **Upload Security & Canonical Hashing (`v1.0`):**
  - Extended `app/services/upload_security.py` to support EXIF/GPS-stripped private processing photos under `uploads/processing/`.
  - Extended `app/services/hashing.py` with `build_canonical_processing_payload`, `hash_processing_event` (`event_type = "PROCESSING_RECORDED"`), and `verify_persisted_processing_hash` referencing the immutable `processing_id`, UTC timestamps, fixed `Decimal` quantities/yields, optional moisture/remarks, and optional `photo_sha256`.
- **Transactional Processing Service (`app/services/processing_service.py`):**
  - Enforced active approved processor custody, accepted `custody_transfers` receipt, `in_transit` status, zero unresolved transfers, single whole-batch processing operation per batch, consistent `FOR UPDATE` locking (`herb_batches` before child checks), backend `Decimal` math (`yield_pct`, `weight_reduction`), strict moisture `[0, 100]` / UTC timestamp bounds (`NULL` preserved when omitted), and atomic rollback + photo cleanup on failure.
  - Preserved `herb_batches.original_quantity`, updated `processed_quantity` and `remaining_quantity` to exact usable output stock without double-subtracting weight loss, transitioned `batch_status` to `qa_pending` without auto-approving quality, queued a `pending` `blockchain_transactions` event (`entity_type='processing_record'`, `tx_hash=NULL`), and appended `HERB_BATCH_PROCESSED` to `audit_logs`.
- **Processor Blueprint, Dashboards & QA Readiness (`app/routes/processor.py`, `app/templates/processor/`):**
  - Built `/processor/batches`, `/processor/processing`, `/processor/processing/new`, `/processor/processing/<id>`, and `/processor/processing/<id>/photo` with CSRF, single-use replay tokens, strict participant ACLs, and live yield calculation preview UI.
  - Updated `processor`, `quality_inspector`, and read-only `administrator` dashboards (`app/services/dashboard_service.py`) with unit-grouped yield metrics, `qa_pending` queue metadata, and complete chronological timelines (`Origin -> Handovers -> Receipt -> Processing -> QA Pending`).
- **Documentation Added/Updated:** Created `docs/PROCESSING.md`; updated `docs/ARCHITECTURE.md`, `docs/DATABASE_SCHEMA.md`, `docs/DASHBOARDS.md`, `docs/BLOCKCHAIN_ARCHITECTURE.md`, `README.md`, and `docs/PROGRESS.md`.
- **Automated & Regression Results:**
  - `tests.test_day12_processing`: `5/5` comprehensive test methods (`45+` scenarios) passed (RBAC, eligibility, full chain, exact Decimal yield accounting, moisture/timestamp bounds, tamper/compat hashes, multi-connection concurrent processing lock, atomic rollback + photo deletion, private EXIF-stripped photo ACL, QA queue readiness).
  - Full Python regression suite (`tests.test_day3_database` through `tests.test_day12_processing`): `79/79` passed (`71.68s`).
  - `npx hardhat test`: `25 passing (3 solidity, 22 mocha)`.
- **Browser Testing & Screenshots (`docs/screenshots/day12/`):**
  - Verified full 22-step live Playwright Chromium workflow (50 kg Ashwagandha registration -> Farmer->Transporter->Processor handovers -> live 35 kg / 70.00% yield / 15.000 kg reduction preview -> invalid 60 kg output rejection -> submission -> history/detail -> QA inspector queue -> unrelated processor `403` -> Admin read-only monitor -> complete timeline -> responsive checks at `1440x900`, `1024x768`, `768x1024`, `390x844`, `360x800` with `0` overflow and `0` unexpected console/network errors) and cleaned all temporary `browser_day12_*` records.
- **Known Limitations:** Partial lot splitting, multi-batch blending, automated laboratory quality approval (Day 13), finished product manufacturing (Day 14), and on-chain wallet transaction signing (Days 15–16) remain intentionally deferred; physical smartphone field GPS testing remains pending.

## Day 13 — Laboratory Quality Inspection & Contamination Verification (Completed)
- **Database Migration (`007_quality_inspection_governance.sql`):** Safely extended `quality_reports` with unique `event_uuid`, `laboratory_name`, optional `foreign_matter_pct`, `visual_adulteration_pass`, `certificate_sha256`, and `hash_schema_version` (`'1.0'`) while preserving all historical data and keeping `database/schema.sql` & `app/db.py` synchronized.
- **Certificate Security & Canonical Hashing (`v1.0`):**
  - Extended `app/services/upload_security.py` with `uploads/certificates/` storage allowing genuine EXIF-stripped JPEG/PNG lab photographs and `%PDF-` / `%%EOF` validated PDF Certificates of Analysis (`<= 5 MB`), served privately with `X-Content-Type-Options: nosniff`.
  - Extended `app/services/hashing.py` with `build_canonical_quality_payload`, `hash_quality_event` (`event_type = "QUALITY_INSPECTED"`), and `verify_persisted_quality_hash` while keeping Days 9–12 canonical hash schemas untouched.
- **Transactional QA Service (`app/services/quality_service.py`):**
  - Enforced active approved `quality_inspector` role, strict eligible-queue gating (`qa_pending`, `remaining_quantity > 0`, completed `processing_records`, zero unresolved `custody_transfers`, zero finalized QA reports), consistent `herb_batches FOR UPDATE` locking, finite `Decimal` measurement validation without invented pharmacopeial caps (`foreign_matter_pct` remains SQL `NULL` when omitted), contamination consistency checks (failing pesticide/microbial/visual screening blocks `'passed'`), and mandatory failure remarks.
  - Preserved `original_quantity`, `processed_quantity`, `remaining_quantity`, and `current_custodian_id`; transitioned `batch_status` atomically to `'qa_passed'` or `'qa_failed'`, queued `pending` `blockchain_transactions` (`entity_type='quality_report'`, `tx_hash=NULL`), appended `QUALITY_REPORT_PASSED`/`QUALITY_REPORT_FAILED` audit entries, and rolled back DB + uploaded files cleanly on error.
- **Quality Blueprint, Manufacturer Gate & Dashboards (`app/routes/quality.py`, `app/templates/quality/`):**
  - Built `/quality/queue`, `/quality/reports/new`, `/quality/reports`, `/quality/reports/<id>`, and `/quality/reports/<id>/certificate` with CSRF, single-use replay tokens, and strict inspector/read-only admin ACLs.
  - Activated [quality_inspector.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/dashboard/quality_inspector.html), restricted [manufacturer.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/dashboard/manufacturer.html) strictly to `qa_passed` batches with positive usable stock, added the read-only Quality Monitor panel to [admin.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/dashboard/admin.html), and extended complete chronological batch timelines (`Origin -> Handovers -> Processing -> Quality Inspection Passed/Failed`).
- **Documentation Added/Updated:** Created `docs/QUALITY_INSPECTION.md`; updated `docs/ARCHITECTURE.md`, `docs/DATABASE_SCHEMA.md`, `docs/DASHBOARDS.md`, `docs/BLOCKCHAIN_ARCHITECTURE.md`, `README.md`, and `docs/PROGRESS.md`.
- **Automated & Regression Results:**
  - `tests.test_day13_quality`: `6/6` comprehensive test methods passed (access controls & mid-session revocation, eligible queue filtering, passed PDF COA flow unlocking Manufacturer stock + canonical SHA-256 verification, failed batch blocking Manufacturer + mandatory remarks, numeric/timestamp/spoofed-upload bounds, multi-connection concurrent `record_quality_inspection` `[201, 409]` locking & atomic rollback cleanup).
  - Full Python regression suite (`tests.test_day3_database` through `tests.test_day13_quality`): `85/85` passed (`121.79s`).
  - `npx hardhat test`: `25 passing (3 solidity, 22 mocha)`.
- **Browser Testing & Screenshots (`docs/screenshots/day13/`):**
  - Verified live Playwright Chromium workflow (`AT-D13-LIVE-PASS` passing PDF COA flow -> `AT-QA-20261206-88539E` `qa_passed`, `AT-D13-LIVE-FAIL` failing PNG microscopy flow -> `AT-QA-20261206-8054A0` `qa_failed`, Manufacturer dashboard showing `35.000 kg` approved Ashwagandha while blocking `AT-D13-LIVE-FAIL`, Manufacturer `403` on `/quality/reports/new`, Admin read-only QA Monitor, Farmer full timeline, and 5 responsive viewports `1440x900`, `1024x768`, `768x1024`, `390x844`, `360x800` with `0` horizontal overflow) and removed all temporary `browser_day13_*` records.
- **Known Limitations:** Finished Ayurvedic product formulation (Day 14), consumer QR generation (Day 19), public consumer portal (Day 20), and live wallet transaction signing via `AuraTraceRegistry.sol` (Days 15–16) remained deferred at Day 13; physical smartphone outdoor GPS verification remains pending.

## Day 14 — Ayurvedic Product Manufacturing & Multi-Herb Formulation (Completed)
- **Day 13 QA Safeguard Hardening & Migration (`008_manufacturing_governance.sql`):**
  - Extended `quality_reports` (`specification_reference`, `acceptance_criteria`), `custody_transfers` (`processor_to_manufacturer` stage), `products` (`event_uuid`, description, facility/production references, `output_quantity`/`output_unit`, optional package count/net weights, `manufacturing_loss`, `packaging_info`, `manufactured_at`, `photo_path`, `photo_sha256`, `hash_schema_version`), and `product_ingredients` (`processing_id`, `quality_report_id`) cleanly while keeping `database/schema.sql` & `app/db.py` synchronized (`init-db` idempotent).
  - Hardened PDF COA validation (`%PDF-1.x`/`2.x`, internal `obj`/`endobj` structure, `%%EOF`, blocking active `/JavaScript`, `/JS`, `/OpenAction`, `/AA`, `/Launch`, `/RichMedia`, `/EmbeddedFile`, etc.) and enforced attachment certificate delivery (`Content-Disposition: attachment`, `X-Content-Type-Options: nosniff`, `CSP` sandbox), plus required `specification_reference`, `acceptance_criteria`, and passing supporting COA evidence (`v1.1` QA schema) without rewriting historical rows.
- **Processor-to-Manufacturer Custody (`app/services/custody_service.py`, `app/routes/custody.py`):**
  - Added `processor -> manufacturer` handover stage (`processor_to_manufacturer`) gated strictly by active approved accounts and `verify_batch_quality_clearance(...)`. Recipient acceptance shifts `current_custodian_id` to Manufacturer while preserving `batch_status = 'qa_passed'`, `original_quantity`, `processed_quantity`, and `remaining_quantity`.
- **Canonical Product Hashing & Manufacturing Service (`app/services/hashing.py`, `app/services/manufacturing_service.py`):**
  - Implemented `PRODUCT_MANUFACTURED` canonical SHA-256 hashing (`v1.0`, deterministic sorted-by-`(batch_id, batch_code)` ingredient payloads) and tamper detection while preserving Days 9–13 hashes.
  - Implemented ascending `FOR UPDATE` row locking across multiple ingredient batches, duplicate batch blocking, exact `Decimal` deductions (`remaining_quantity > 0` retains `qa_passed`; `remaining_quantity == 0` transitions cleanly to `manufactured`), mass-balance validation separating package counts from kg weights, `AT-PD-YYYYMMDD-XXXXXX` product identifiers, `pending` blockchain `product` events (`tx_hash = NULL`), EXIF-stripped private product photos (`uploads/products/`), and atomic transaction rollback + photo cleanup on failure.
- **Manufacturer Blueprint, Dashboards & Lineage (`app/routes/manufacturer.py`, `app/templates/manufacturer/`):**
  - Built `/manufacturer/ingredients`, `/manufacturer/products`, `/manufacturer/products/new`, `/manufacturer/products/<product_code>`, and `/manufacturer/products/<product_code>/photo` with CSRF, one-time replay tokens, and multi-ingredient lineage tree (`build_product_traceability_tree`).
  - Activated [manufacturer.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/dashboard/manufacturer.html), added `qa_passed` dispatch actions to [processor.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/dashboard/processor.html), and added read-only **Ayurvedic Manufacturing Monitor** to [admin.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/dashboard/admin.html).
- **Documentation Added/Updated:** Created `docs/MANUFACTURING.md`; updated `docs/PROGRESS.md`, `docs/ARCHITECTURE.md`, `docs/DATABASE_SCHEMA.md`, `docs/DASHBOARDS.md`, `docs/CUSTODY_TRANSFER.md`, `docs/QUALITY_INSPECTION.md`, `docs/BLOCKCHAIN_ARCHITECTURE.md`, `docs/GEOLOCATION.md`, `docs/PROJECT_PLAN_25_DAYS.md`, and `README.md` (aligning QR code milestone to **Day 19** & consumer portal to **Day 20**).
- **Automated & Regression Results:**
  - `tests.test_day14_manufacturing`: `6/6` comprehensive test methods passed (`54+` scenarios covering RBAC, custody handoffs, multi-herb and partial/exhausted formulations, Day 13 QA safeguards, validation bounds, multi-thread concurrency, rollbacks, canonical hashing, and complete lineage).
  - Full Python regression suite (`tests.test_day3_database` through `tests.test_day14_manufacturing`): `91/91` passed (`149.90s`).
  - `npx hardhat test`: `25 passing (3 solidity, 22 mocha)`.
- **Browser Testing & Screenshots (`docs/screenshots/day14/`):**
  - Executed live Playwright Chromium E2E workflow (3 herb batches registered, 2 QA-passed + 1 QA-failed Neem excluded, Processor->Manufacturer transfers, multi-herb product formulation + second extract product, excessive allocation rejected, unrelated manufacturer `403`, Admin monitor, and 5 responsive viewports `1440x900`, `1024x768`, `768x1024`, `390x844`, `360x800` with `0` horizontal overflow) and cleaned all temporary `browser_day14_*` records.
- **Known Limitations:** Live EVM transaction signing & wallet authorization (Days 15–16), blockchain integrity & tampering demonstrations (Days 17–18), QR code generation (Day 19), public consumer portal (Day 20), and physical smartphone outdoor GPS verification remain intentionally deferred; PDF structural checks do not provide dedicated antivirus malware scanning.

## Day 15 — Flask-to-Blockchain Integration & Stakeholder Wallet Governance (Completed)
- **Contract Compatibility & ABI Synchronization (`blockchain/contracts/AuraTraceRegistry.sol`, `deploy.ts`, `test/AuraTraceRegistry.ts`):**
  - Updated `registerProduct` to enforce `batch.currentCustodian == msg.sender` per source batch (`UnauthorizedCustodian` revert otherwise) and added `batchProductIds` (`getBatchProductIds`) + `BatchAllocatedToProduct` event so partial-batch reuse across multiple finished products tracks reverse lineage accurately on-chain while MySQL `herb_batches.remaining_quantity` governs decimal stock balances.
  - Enhanced `blockchain/scripts/deploy.ts` to emit `deploymentBlockHash`, `runtimeBytecodeHash`, and non-secret `app/contracts/deployment.json`, synced `app/contracts/AuraTraceRegistry.abi.json`, and verified **29 passing** Hardhat tests (`3` solidity + `26` mocha).
- **Database Migration (`009_blockchain_integration.sql`):**
  - Extended `users` with `wallet_ownership_verified`, `wallet_verified_at`, `wallet_governance_state`, `onchain_role_name`, `onchain_role_authorized`, `onchain_role_tx_hash`, `onchain_role_block_number`, `onchain_role_synced_at`, `wallet_notes`, and unique key `uq_users_wallet_address`.
  - Added `wallet_challenges` (10-minute one-time EIP-191 nonce tracking), `blockchain_deployments` (runtime bytecode/block hash & Hardhat node reset detection), and `wallet_governance_events`; widened `blockchain_transactions.tx_status` to the 7-state lifecycle (`pending`, `blocked_prerequisites`, `awaiting_signature`, `submitted`, `confirmed`, `failed`, `reconciliation_required`) with integrity/receipt/reconciliation columns. Verified idempotent `flask --app run.py init-db` (`15` tables).
- **Wallet Ownership Proof & Role Governance (`app/blockchain.py`, `app/services/wallet_service.py`, `app/services/admin_service.py`):**
  - Strictly separated Platform Web Login (`approval_status='approved'`), Cryptographic Wallet Ownership (`personal_sign` challenge via `eth_account.messages.encode_defunct` / `Account.recover_message`), and Explicit Admin Smart Contract Role Assignment (`registerAccount` / `revokeAccount` + live `getAccountRole` read-back).
  - Enforced zero server-side private key storage, duplicate-wallet blocking, replay/expiry challenge guards, suspension automatic `revocation_pending` flagging in `suspend_stakeholder`, and live mismatch detection (`sync_user_onchain_role`).
- **Web3 Integration, Integrity, Dependency Ordering & Reconciliation (`app/services/blockchain_service.py`):**
  - Implemented strict 5-event-to-function mapping (`BATCH_REGISTERED -> registerHerbBatch`, `CUSTODY_TRANSFERRED -> recordCustodyTransfer`, `PROCESSING_RECORDED -> recordProcessing`, `QUALITY_INSPECTED -> recordQualityInspection`, `PRODUCT_MANUFACTURED -> registerProduct`) filtering GPS coords, PII, and private image paths off-chain.
  - Added pre-submission canonical SHA-256 + `uploads/` disk evidence re-verification (`verify_event_record_integrity`) blocking altered records without overwriting stored hashes, chronological dependency gates (`evaluate_event_prerequisites`), historical actor attribution (`custody_transfers.from_user_id` signs `recordCustodyTransfer`), `.call()` + `.estimate_gas()` simulation (`prepare_blockchain_event_tx`), receipt verification/event decoding (`submit_or_confirm_blockchain_event`), and post-commit recovery (`reconcile_blockchain_event`).
- **Stakeholder Wallet Portal, Admin Web3 Console & Browser MetaMask Script (`app/routes/wallet.py`, `app/routes/admin.py`, `app/static/js/wallet_web3.js`):**
  - Built `/wallet` (ownership verification, MetaMask `personal_sign` & event anchoring, governance audit trail) and `@admin_required` `/admin/blockchain`, `/admin/blockchain/wallets`, `/admin/blockchain/events`, and `/admin/blockchain/events/<uuid>`.
  - Updated [layout.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/dashboard/layout.html), [admin.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/dashboard/admin.html), [admin/layout.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/admin/layout.html), and [user_detail.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/admin/user_detail.html); aligned obsolete Day 7 placeholder assertion in [test_day7_dashboards.py](file:///d:/PROJECTS/AURA%20TRACE/tests/test_day7_dashboards.py) from `Scheduled for Day 8` to `Web3 Governance Console`.
- **Documentation Added/Updated:** Created `docs/BLOCKCHAIN_INTEGRATION.md`; updated `docs/BLOCKCHAIN_ARCHITECTURE.md`, `docs/ARCHITECTURE.md`, `docs/DATABASE_SCHEMA.md`, `docs/ADMINISTRATION.md`, `docs/DASHBOARDS.md`, `docs/MANUFACTURING.md`, `docs/PROGRESS.md`, and `README.md`.
- **Automated & Regression Results:**
  - `tests.test_day15_blockchain_integration`: `6/6` comprehensive test classes passed (deployment & stale reset checks, address validation/uniqueness, EIP-191 replay/expiry/mismatch guards, role governance & suspend revocation, end-to-end 5-role live local EVM anchoring + multi-product partial sourcing + reconciliation + tamper rejection, RBAC & CSRF).
  - Full Python regression suite (`tests.test_day3_database` through `tests.test_day15_blockchain_integration`): `97/97` passed (`157.56s`).
  - `npx hardhat test`: `29 passing (3 solidity, 26 mocha)`.
- **Browser Testing & Screenshots (`docs/screenshots/day15/`):**
  - Verified live `/wallet/`, EIP-191 challenge issuance, `/admin/blockchain` (`403` for Farmer), Admin `/admin/blockchain`, `/admin/blockchain/wallets`, `/admin/blockchain/events`, and event diagnostics across `1440x900`, `1024x768`, `768x1024`, `390x844`, and `360x800` with `0` horizontal overflow and `0` unexpected console/network errors; cleaned all temporary `browser_day15_` DB records and exposed `filter_*` `for`/`id` accessibility labels plus unassigned pending actor events in `/wallet/`.
- **Known Limitations:** Automated full-pipeline batch anchoring execution (`Day 16`), formal data integrity showcase (`Day 17`), tamper simulation suite (`Day 18`), QR generation (`Day 19`), and public consumer portal (`Day 20`) remain scheduled for subsequent days; browser signing relies on an injected EIP-1193 provider (e.g., MetaMask) or pre-signed raw tx submission outside server storage.

## Day 16 — Actual On-Chain Supply Chain Event Recording & Verification (Completed)
- **Active Deployment & Challenge Binding (`app/services/wallet_service.py`):**
  - Tightened `verify_wallet_challenge` to re-validate active `chain_id` (`31337`) and `contract_address` (`0x5FbDB2315678afecb367f032d93F642f64180aa3`) before accepting any EIP-191 ownership proof (`HTTP 409` on deployment drift/reset). Zero server-side private key storage preserved.
- **Strict 14-Point Receipt & On-Chain State Verification (`app/blockchain.py`, `app/services/blockchain_service.py`):**
  - Enhanced `decode_registry_receipt` to include emitting contract `"address"` per decoded log and added `_verify_mined_transaction_and_state` with `EVENT_EXPECTED_LOG_MAP` to validate `chainId`, `tx["to"]` & `receipt["to"]` contract destination, `receipt["status"] == 1`, live `w3.eth.get_block(blockNumber)["hash"]`, `tx["from"] == expected_signer`, prepared `tx["input"]` & ABI decoded arguments, contract-emitted `RecordHashAnchored` + mapped domain event, plus live `verifyEventHash`, `getBatch` (`currentCustodian` & `qualityState`), `getProduct`, and `getBatchProductIds` state read-backs.
- **Concurrency Locking, Idempotency, Client Errors & Reconciliation (`app/services/blockchain_service.py`, `app/routes/wallet.py`, `app/routes/admin.py`):**
  - Added `SELECT ... FOR UPDATE` row locking across `prepare_blockchain_event_tx`, `_finalize_confirmed_receipt`, and `submit_or_confirm_blockchain_event`; repeated identical confirmation returns idempotently (`already_confirmed: True`) while conflicting tx hashes fail (`409`).
  - Added `record_client_tx_error` (`/wallet/events/<uuid>/client-error` & `/admin/blockchain/events/<uuid>/client-error`) treating EIP-1193 code `4001` rejection cleanly as `awaiting_signature`, strengthened `reconcile_blockchain_event`, and added `scan_confirmed_transactions_against_chain` (`POST /admin/blockchain/scan-receipts`) scoped cleanly by active `contract_address`, plus unified search & status chips in `admin/blockchain_events.html`.
- **Dashboard & Wallet Portal Integration (`app/static/js/wallet_web3.js`, `app/templates/wallet/index.html`, `app/templates/components/dashboard_macros.html`, `app/services/dashboard_service.py`):**
  - Added `accountsChanged` / `chainChanged` listeners and `4001` error reporting to `wallet_web3.js`; upgraded `/wallet/` personal event queue with integrity badges, dependency blockers, and confirmed `tx_hash` / `block_number` visibility.
  - Upgraded `tx_status_pill(tx_status, tx_hash=None, block_number=None)` and surfaced live confirmed transaction hashes & block numbers across all 5 operational dashboards (`farmer.html`, `transporter.html`, `processor.html`, `quality_inspector.html`, `manufacturer.html`).
- **Live Retained 5-Role Supply Chain Demonstration (`0x5FbDB2315678afecb367f032d93F642f64180aa3`):**
  - Executed and anchored all 5 role authorizations (`blocks 226–230`) plus 19 operational supply chain anchors (`blocks 231–249`) across Ashwagandha Batch A (`AT-HB-20261207-761E48`), Tulsi Batch B (`AT-HB-20261207-F5DBAE`), QA-failed Brahmi Batch C (`AT-HB-20261207-3F21E6`, `QualityState.Rejected`), multi-herb Product 1 (`AT-PD-20261207-B134E3`, block `248`), and repeated-batch Product 2 (`AT-PD-20261207-5F1DDA`, block `249`; `getBatchProductIds(Batch A) == [B134E3, 5F1DDA]`).
- **Documentation Added/Updated:** Created `docs/BLOCKCHAIN_RECORDING.md` (with verbatim governance/operational evidence table and English + Tanglish guidance); updated `docs/BLOCKCHAIN_INTEGRATION.md`, `docs/BLOCKCHAIN_ARCHITECTURE.md`, `docs/DASHBOARDS.md`, `docs/ADMINISTRATION.md`, `docs/ARCHITECTURE.md`, `docs/DATABASE_SCHEMA.md`, `README.md`, and `docs/PROGRESS.md`.
- **Automated & Regression Results:**
  - `tests/test_day16_blockchain_recording.py`: `5/5` comprehensive test methods passed (`24.120s`, covering full 2-batch + multi-herb + repeated-ingredient pipeline, QA rejection + privacy + v1.0 compat, strict 14-point receipt verification/reverts, idempotency/concurrency/client errors/reconciliation, and web suspension vs on-chain `revokeAccount`).
  - Full Python regression suite (`tests.test_day3_database` through `tests.test_day16_blockchain_recording`): `102/102` passed (`217.088s`).
  - `npx hardhat test`: `29 passing (3 solidity, 26 mocha)`. Total: **131 passing tests**.
- **Browser Testing & Screenshots (`docs/screenshots/day16/`):**
  - Verified live Chromium UI across Admin Console (`/admin/blockchain` + `Scan Chain Receipts`: `"Scanned 19 confirmed events: all receipts verified live on-chain."`, `/admin/blockchain/wallets`, `/admin/blockchain/events`, `/admin/blockchain/events/bad63586-bf5e-4fb1-86c6-41d2528a5b72`), non-admin `403` guard, Stakeholder Wallet Portal (`/wallet/`), and all 5 operational dashboards across `1440x900`, `1024x768`, `768x1024`, `390x844`, and `360x800` with `0` horizontal overflow, `0` unexpected console errors, zero leaked private keys, and zero wild coordinate leaks.
- **Known Limitations:** Formal data integrity verification UI/showcase (`Day 17`), tamper simulation demonstration suite (`Day 18`), QR code generation (`Day 19`), and public consumer portal (`Day 20`) remain scheduled for subsequent days; browser interactive signing requires an injected EIP-1193 provider (e.g., MetaMask).

## Day 17 — Blockchain Data Integrity & Lineage Verification (Completed)
- **Full Active Deployment Challenge Binding (`database/migrations/010_integrity_verification.sql`, `app/db.py`, `database/schema.sql`, `app/services/wallet_service.py`):**
  - Extended `wallet_challenges` with `deployment_block_hash` and `runtime_bytecode_hash`; updated `_resolve_active_chain_context`, `build_eip191_challenge_message`, and `verify_wallet_challenge` so EIP-191 ownership challenges bind to full active deployment identity (chain ID, contract address, deployment block hash, and runtime bytecode SHA-256) without invalidating historical records.
  - Added table #16 `integrity_verifications` for auditable read-only verification scan snapshots (`init-db` idempotent across 16 tables).
- **Central Read-Only Integrity Verification Service (`app/services/integrity_service.py`):**
  - Implemented read-only three-way verification comparing freshly reconstructed canonical SHA-256 digests (`Collection v1.0/v1.1`, `Custody v1.0`, `Processing v1.0`, `Quality v1.0/v1.1`, `Product v1.0`) against persisted `record_hash` + `blockchain_transactions.data_hash` AND independent smart-contract views (`getSupplyEvent`, mined receipt destination/signer/blockHash/calldata decode, `RecordHashAnchored`, and domain logs) without mutating stored hashes or creating blockchain transactions.
  - Added symlink/traversal-safe `verify_evidence_integrity` (`uploads/` SHA-256 bytes verification distinguishing `optional_absent`, `verified`, `evidence_missing`, and `evidence_mismatch`), complete herb batch chronological/custody/inventory checks (`verify_herb_batch_integrity`, separating MySQL `Decimal` stock accounting and QA verdicts from blockchain data integrity), and complete multi-ingredient finished product lineage verification (`verify_product_integrity`, deduplicating shared batches and preparing `sanitized_consumer_summary` for Day 20).
  - Implemented explicit classifications: `verified_match`, `integrity_mismatch`, `evidence_missing`, `evidence_mismatch`, `pending_anchor`, `blockchain_unavailable`, `deployment_mismatch`, `incomplete_lineage`, `reconciliation_required`, and `verification_error`.
- **Administrator Integrity Centre & Stakeholder Verification UI (`app/routes/admin.py`, `app/routes/integrity.py`, `app/routes/manufacturer.py`):**
  - Built `@admin_required` routes `/admin/integrity`, `/admin/integrity/events`, `/admin/integrity/events/<uuid>`, `/admin/integrity/batches/<batch_code>`, `/admin/integrity/products/<product_code>`, and CSRF-protected bounded scan `POST /admin/integrity/scan` (`limit <= 100`, audit-logging `INTEGRITY_SCAN_COMPLETED` / `INTEGRITY_MISMATCH_DETECTED` / `VERIFICATION_UNAVAILABLE`).
  - Registered `integrity_bp` (`/integrity/...`) with strict ownership ACLs (`403` for unrelated users), added **Verify Integrity** actions across Farmer batch detail, Custody transfer detail, Processor detail, QA report detail, and upgraded `manufacturer/detail.html` with live stage/inventory lineage badges.
- **Documentation Added/Updated:** Created `docs/INTEGRITY_VERIFICATION.md`; updated `docs/BLOCKCHAIN_INTEGRATION.md`, `docs/BLOCKCHAIN_RECORDING.md`, `docs/BLOCKCHAIN_ARCHITECTURE.md`, `docs/ARCHITECTURE.md`, `docs/DATABASE_SCHEMA.md`, `docs/DASHBOARDS.md`, `docs/PROGRESS.md`, and `README.md`.
- **Automated & Regression Results:**
  - `tests/test_day17_integrity.py`: `6/6` comprehensive test methods passed (`48+` scenarios covering `v1.0`/`v1.1` compatibility, three-way mismatch + double-rewrite detection, unsupported schema errors, changed/missing photo & certificate evidence + traversal blocking, RPC outage, wrong deployment/receipt/signer/UUID rejection, historical custody/processing preservation after subsequent transfers/QA, QA-failed verified integrity, inventory mismatch, RBAC/CSRF/`session_version`, full deployment challenge binding, and non-destructive check of all 19 retained demo anchors).
  - Adjusted `tests/test_day3_database.py` `EXPECTED_TABLES` for table #16 (`integrity_verifications`) and restored `Verified Match (v1.0)` local digest badge copy on `manufacturer/detail.html` to preserve Day 14 compatibility.
  - Full Python regression suite (`tests.test_day3_database` through `tests.test_day17_integrity`): `108/108` passed (`285.524s`).
  - `npx hardhat test`: `29 passing (3 solidity, 26 mocha)`. Total: **137 passing tests**.
- **Environment Recovery Note (Dec 7 & Dec 9 System Restarts):**
  - On Dec 7 (`16:32:43+05:30`), an infrastructure host restart stopped background daemons; Hardhat was restarted at `0x5FbDB2315678afecb367f032d93F642f64180aa3` (`deployment_id=31`, `deployment_block_hash=0x65b761e8d7f504714850337a057b4cccd4a56bbfd4ddc7823c3b7a5f90e4d17c`) and the 19 demo anchors were synced cleanly on that chain.
  - On Dec 9 (`04:04:42Z` / `09:47:31+05:30`), a second server restart stopped the ephemeral Hardhat node and Flask server while preserving MySQL `8.4.13` (`3307`). Disk inspection confirmed Hardhat holds zero on-disk chain database (`previous chain unrecoverable`). Following zero-overwrite recovery rules:
    1. Historical deployment `deployment_id=31` (`0x65b761e8...`) and all `19` historical `tx_hash`, `block_number`, `block_hash`, `deployment_block_hash`, `data_hash`, `record_hash`, inventory quantities, QA verdicts, and `3` local `uploads/` evidence files were preserved unmodified.
    2. A fresh **replacement deployment** was launched at `0x5FbDB2315678afecb367f032d93F642f64180aa3` (`deployment_block_hash=0xb5cde795aefa1ccecb8ef667af60f8f8f64dae6ec914bd8b769a93ba4e354ea6`, explicitly flagged `reset_detected=1` on `deployment_id=32`).
    3. `scan_confirmed_transactions_against_chain` marked all `19` historical records `reconciliation_required` (and `sync_user_onchain_role` marked the `5` demo stakeholder wallets `revoked_or_mismatched` on the replacement chain without deleting historical `onchain_role_tx_hash` references).
    4. Updated `app/services/integrity_service.py` so `reconciliation_required` rows continue reporting `reconciliation_required` when deployment block hashes drift, updated `tests/test_day17_integrity.py` `#48` to validate preserved local canonical digests/evidence/inventory alongside both `confirmed` and `reconciliation_required` states, and re-verified **`108/108`** Python (`241.398s`) + **`29`** Hardhat = **`137`** passing tests.
  - Following a subsequent server restart (`04:31:58Z` / `10:01:58+05:30`), verified MySQL `8.4.13` preservation, started fresh replacement Hardhat (`0xecbae4735aafef7bf230fbe90a1152b6257705f99429d670ed0b55c3c199fe8d`, `deployment_id=35`, `reset_detected=1`) and Flask (`200 /health`) daemons, preserved all `19` historical `reconciliation_required` transaction references (`with_hash=19`) and prior deployment history (`deployment_id=34`), confirmed `0` local/evidence mismatches on bounded scan, updated `app/contracts/deployment.json`, and re-verified **`108/108`** Python (`260.530s`) + **`29`** Hardhat = **`137`** passing tests cleanly.
- **Browser Testing & Screenshots (`docs/screenshots/day17/`):**
  - Verified live Chromium UI across Admin Integrity Centre (`/admin/integrity` + bounded scan `#ac697127` verifying `19/19` anchors), `/admin/integrity/events`, three-way event comparisons (`bad63586...`, QA COA `550e562a...`), Batch A (`35.000 - 20.000 = 15.000 kg`), Batch B (`20.000 - 5.000 = 15.000 kg`), Batch C (`Verified Match` + QA Verdict `Failed`), Product 1 & Product 2 repeated Batch A lineage, HTTP `403` isolation, all 5 stakeholder **Verify Integrity** flows, and `0` horizontal overflow across `1440x900`, `1024x768`, `768x1024`, `390x844`, and `360x800` with `0` console errors on normal pages.
- **Known Limitations:** Automated UI tamper-simulation demonstration (`Day 18`), QR code generation (`Day 19`), and public consumer portal (`Day 20`) remain scheduled; live browser interactive wallet popups require an external Chrome MetaMask extension rather than unlocked local JSON-RPC accounts.
- **Next Milestone:** Day 18 — Tamper Detection Simulation & Security Audit Demonstrations.

## Day 18 — Controlled Data Tampering Detection & Security Demonstration (Completed)
- **Isolated Tamper Guards & Self-Cleaning Synthetic Showcase (`app/services/tamper_demo_service.py`, `app/routes/admin.py`, `app/templates/admin/integrity_demonstration.html`):**
  - Added `assert_isolated_tamper_target()` (`TamperDemoGuardError`) rejecting any mutation against retained demonstration batches (`AT-HB-20261207-*`), finished products (`AT-PD-20261207-*`), or stakeholder accounts (`demo_*`).
  - Implemented `deploy_isolated_demo_contract()` and `run_synthetic_tamper_showcase()` (`GET /admin/integrity/demonstration` and CSRF-protected `POST /admin/integrity/demonstration/run`, `@admin_required`, logging `INTEGRITY_SYNTHETIC_DEMO_EXECUTED`), deploying a fresh disposable `AuraTraceRegistry` contract, executing all 7 before/during/restored proof scenarios (`verified_match`, direct SQL quantity alteration -> `integrity_mismatch`, double local hash rewrite caught by on-chain `getSupplyEvent()` -> `integrity_mismatch`, altered COA PDF -> `evidence_mismatch`, missing COA breaking product lineage -> `evidence_missing`, simulated RPC outage -> `blockchain_unavailable`, and clean restoration -> `verified_match`), and deleting all ephemeral synthetic rows and temp files in `finally` without touching `CONTRACT_ADDRESS` counters (`[0, 0, 0]`).
- **Integrity Alert Breakdown & Inventory / RPC Hardening (`app/services/integrity_service.py`, `app/templates/components/_integrity_event_panel.html`, `app/blockchain.py`):**
  - Added `build_integrity_guidance()` and upgraded `_integrity_event_panel.html` across both admin and stakeholder verification routes to explicitly answer *What Was Checked*, *What Failed / Findings*, *Original On-Chain Anchor Availability*, *Investigation Needed*, and *Live Verification vs Snapshot*, alongside accessible icons/badges and audit-boundary disclosure.
  - Hardened `_inventory_consistency_for_batch()` to also enforce `collection_records.collection_quantity == herb_batches.original_quantity`.
  - Updated `get_web3_client()` in `app/blockchain.py` to send `Connection: close`, eliminating transient Windows keep-alive socket resets (`WinError 10054`) against Hardhat RPC during long test suites.
- **Test Isolation & Historical Deployment Preservation (`tests/test_day4_web3.py`, `tests/test_day15_blockchain_integration.py`, `tests/test_day18_tamper_detection.py`):**
  - Refactored `tests/test_day4_web3.py` (`test_03_read_only_call_and_isolated_smoke_transaction`) onto a disposable contract deployment so smoke runs never increment `CONTRACT_ADDRESS` `getTotalCounts()`.
  - Fixed `tests/test_day15_blockchain_integration.py` `_cleanup_test_day15_data()` (`contract_address != ''` typo) so regression runs never purge historical deployment records (`deployment_id=37`, `38`).
  - Added `tests/test_day18_tamper_detection.py` (`8/8` passing: guard rejections + baseline multi-herb proof, 8 controlled SQL tamper scenarios + clean restores, three-way double-hash rewrite detection, photo/PDF COA evidence mismatches & traversal blocking, lineage & stock-accounting breaks across shared batches, RPC outage/wrong-chain/wrong-tx/signer checks, EIP-191 challenge expiry/replay & isolated contract revocation + Flask suspension, and HTTP RBAC/CSRF showcase verification).
- **Documentation Added/Updated:** Created `docs/TAMPER_DETECTION.md` (covering isolation rules, three-way proof, evidence/inventory nuances, restart recovery, and local Hardhat RAM vs MySQL persistence assessment); updated `docs/INTEGRITY_VERIFICATION.md`, `docs/BLOCKCHAIN_RECORDING.md`, `docs/BLOCKCHAIN_INTEGRATION.md`, `docs/BLOCKCHAIN_ARCHITECTURE.md`, `docs/ARCHITECTURE.md`, `docs/DASHBOARDS.md`, `README.md`, and `docs/PROGRESS.md`.
- **Automated & Regression Results:**
  - `.\venv\Scripts\python.exe -m unittest discover -s tests -p "test_day*.py" -v`: **`116/116` passed** (`340.074s`, `0` failed, `0` skipped, including `8/8` `test_day18_tamper_detection` tests).
  - `npx hardhat test`: **`29 passing` (`3 solidity, 26 mocha`)**. Total: **145 passing tests**.
- **Headless Playwright Verification & Screenshots (`docs/screenshots/day18/`):**
  - Verified live UI across Admin Integrity Centre (`/admin/integrity`), preserved historical `Reconciliation Required` audit breakdown, `/admin/integrity/demonstration` executing all 7 isolated scenarios, `/admin/audit-logs`, Farmer `403` guard & `/integrity/batches/AT-HB-20261207-761E48`, with `0` console errors, `0` page errors, `0` unexpected HTTP errors, and `0` horizontal overflow across `1440x900`, `1024x768`, `768x1024`, `390x844`, and `360x800`; archived **12** verified PNG screenshots in `docs/screenshots/day18/`.
- **Retained Record & Recovery Status:** Preserved all `3` retained batches (`AT-HB-20261207-761E48` `15.000 kg`, `AT-HB-20261207-F5DBAE` `15.000 kg`, `AT-HB-20261207-3F21E6` `8.000 kg qa_failed`), `2` retained products, all `19` historical `reconciliation_required` transactions, `3` private COA PDFs, historical deployment ID `37` (`0xecbae4...`), ID `38` (`0x2eb8ac...`), and active replacement deployment (`0xf9e305...`, block `#1`).
- **Known Limitations:** Local Hardhat node state lives in RAM (wipes across OS reboots until persisted/external institutional RPC in production); browser MetaMask extension popup clicking remains manual outside unlocked local accounts / programmatic signers; QR generation (`Day 19`) and public consumer portal (`Day 20`) remain scheduled next.
- **Next Milestone:** Day 19 — QR Code Generation & Physical Label Verification Export.

## Day 19 — Product QR Code Generation & Printable Packaging Labels (Completed)

- **Database Schema & Concurrency Hardening (`database/migrations/011_qr_codes_governance.sql`):**
  - Extended `qr_codes` cleanly via idempotent `init-db` (`Migration 011`) adding `qr_svg_path`, `image_sha256`, `svg_sha256`, `created_by_user_id`, `revoked_by_user_id`, `revoked_at`, `revocation_reason`, `replaced_by_qr_id`, foreign keys `fk_qr_created_by` / `fk_qr_revoked_by`, and a `VIRTUAL` generated uniqueness column `active_product_guard` (`UNIQUE KEY uq_qr_active_product`) enforcing one simultaneous active QR label per product at the database engine level while keeping unlimited historical revoked rows (`is_active = 0`).
- **Cryptographic Tokens, Trusted `PUBLIC_BASE_URL` & Pixel-Level QR Decoding (`app/services/qr_service.py`):**
  - Generated 96-bit random tokens matching `^ATQR-[A-F0-9]{24}$` bound strictly to validated `PUBLIC_BASE_URL` config (`get_validated_public_base_url`, requiring HTTPS outside localhost and ignoring untrusted HTTP `Host` / `X-Forwarded-Host` headers).
  - Rendered scannable `ERROR_CORRECT_M` PNG (`#0B2D1C` on `#FFFFFF`, `box_size=10`, `border=4`) and vector `SvgPathImage` SVG under private gitignored `uploads/qrcodes/` (`SAFE_QR_PATH_RE`, symlink rejection, SHA-256 verification, `Cache-Control: private, no-store`, `X-Content-Type-Options: nosniff`).
  - Implemented pure-Python ISO-18004 pixel decoder `decode_qr_png_bytes` + XML validator `verify_qr_svg_bytes` verifying every generated label decodes back verbatim to `verification_url` before persisting to MySQL.
- **Manufacturer Governance, Labels, Revocation, Public Landing & Admin Oversight:**
  - Activated `/manufacturer/qr` (`manufacturer/qr_directory.html`), `POST /manufacturer/products/<product_code>/qr/generate`, `POST /manufacturer/products/<product_code>/qr/revoke` (supporting `revoke_only` and atomic `replace`), clean `@media print` packaging label `/manufacturer/products/<product_code>/qr/label` (`manufacturer/qr_label.html`), and authorized `/qr/preview/<fmt>` & `/qr/download/<fmt>`.
  - Added `/verify/qr/<qr_token>` (`verify_qr_landing.html`) and `/verify?token=` redirect returning `200` with atomic `scan_count` increment on active tokens, `410` with revocation timestamp & reason on revoked tokens (zero increment), and `404` on invalid/missing tokens; leaks zero exact harvest GPS coords or private files and presents truthful `verify_product_integrity` status (never marking `reconciliation_required` or `deployment_mismatch` as confirmed).
  - Added read-only `@admin_required` `/admin/qr-codes` (`admin/qr_codes.html`) and integrated `QR Labels & Tokens` / `QR Monitoring` sidebar links across manufacturer & admin dashboards; updated `dashboard_service.py` & `manufacturing_service.py` to count/join active QR labels only.
- **Documentation & Tests (`tests/test_day19_qr.py`, `docs/QR_SYSTEM.md`):**
  - Created [QR_SYSTEM.md](file:///d:/PROJECTS/AURA%20TRACE/docs/QR_SYSTEM.md) and updated `DATABASE_SCHEMA.md`, `ARCHITECTURE.md`, `DASHBOARDS.md`, `MANUFACTURING.md`, and `README.md`.
  - Updated `tests/test_day5_frontend.py` to reflect Day 19 live `/verify` messaging (`Day 19 Live QR Resolution`).
  - Verified **`5/5`** tests in `tests/test_day19_qr.py`, **`121/121`** full Python regression tests (`test_day3` through `test_day19`, `335.355s`, `0` failed, `0` skipped), and **`29`** Hardhat tests (`3 solidity, 26 mocha`) = **`150`** total passing tests.
- **Playwright Chromium Live Verification & Preservation (`docs/screenshots/day19/`):**
  - Captured **12** verified PNG screenshots in `docs/screenshots/day19/` across Manufacturer QR Dashboard/Detail/Printable Label/Directory/Rotation History, Active Public Landing, HTTP `410` Revoked Page, Honest Reconciliation-Required Page, Admin QR Monitoring Console, and Tablet (`768x1024`) / Mobile (`360x800`) viewports, plus live browser PNG download pixel decoding, `0` console/page/HTTP errors, and `0` horizontal overflow across `1440x900`, `1024x768`, `768x1024`, `390x844`, and `360x800`.
  - Preserved all `3` retained herb batches, `2` retained products, `3` private COA PDFs, all `19` historical `reconciliation_required` records, and `[0, 0, 0]` active registry counts (`qr_codes` clean, `uploads/qrcodes/` empty after self-cleaning teardown).
- **Next Milestone:** Day 20 — Interactive Consumer Verification Portal, Timeline & Origin Map.

## Day 20 — Public Consumer Verification Portal, Interactive Timeline & Persistent Anvil Infrastructure (Completed)

- **Persistent Foundry Anvil Local Node & Lifecycle Hardening (`blockchain/scripts/*_anvil_primary.ps1`, `app/blockchain.py`, `AGENTS.md`):**
  - Installed official Foundry `v1.11.0` (`SHA-256` verified) and validated two consecutive graceful stop-and-restart cycles on isolated port `8546` (`chainId 31337`, `--state`, `--state-interval 2`, `--preserve-historical-states`), proving preservation of contract address, deployment block hash, bytecode hash, `7` supply chain transaction receipts, `22` historical event logs, and `verified_match` consumer integrity across restarts.
  - Migrated primary local development RPC (`127.0.0.1:8545`) to Foundry Anvil `v1.11.0` (`blockchain/anvil_state/primary_state.json`, gitignored) with fail-closed startup/restore scripts (`start_anvil_primary.ps1`, `stop_anvil_primary.ps1`, `backup_anvil_state.ps1`, `restore_anvil_state.ps1`), deployed replacement `AuraTraceRegistry` (`deploymentBlockHash = 0x64387bbf1200a5266458fe00d786c3eb8b2415e8ce4a6241e6edfe3170645a61`, `deployment_id = 52`), and fixed `get_web3_client()` in `app/blockchain.py` to preserve `Content-Type: application/json` alongside `Connection: close` using a `requests.Session()`.
- **Regression Test Isolation (`tests/blockchain_test_utils.py`, `tests/test_day3`–`test_day19`):**
  - Added `EphemeralAnvilNode` running ephemeral in-memory Anvil RPC instances on dynamic localhost ports so `test_day3_database`, `test_day4_web3`, and `test_day15`–`test_day20` never mutate primary `127.0.0.1:8545` blocks, counters, or `blockchain_deployments` active snapshots (`MAX(deployment_id)` stays constant at `52`).
- **Consumer Portal, Interactive 10-Stage Timeline, Quality Summary & Regional Origin Map (`app/services/consumer_portal_service.py`, `app/static/js/consumer_portal.js`, `app/templates/verify_qr_landing.html`):**
  - Upgraded `/verify` and `/verify/qr/<qr_token>` into an anonymous read-only portal with `PublicVerifyRateLimiter` (`429` throttling), strict allowlisted field serialization (zero GPS lat/lng projection, zero personal emails, zero private COA PDF links or internal lab remarks), recalled product alerts, HTTP `410` revoked label preservation without disclosing replacement tokens, and XSS-safe escaping.
  - Added interactive multi-ingredient switcher (`role="tablist"`) preserving per-batch provenance without merging unrelated histories, expandable 10-stage farm-to-shelf timeline matching `(entity_type, entity_id)` proofs (`Blockchain Verified`, `Pending Anchoring`, `Reconciliation Required`, or `Not Recorded`), laboratory QA summary with scope disclaimers, truthful blockchain state banners via `verify_product_integrity()`, and locally vendored Leaflet `1.9.4` + OpenStreetMap regional origin map restricted to curated `PUBLIC_REGION_CENTROIDS` (`maxZoom: 9`, `~22 km` wild-harvest protection buffers, textual offline fallback).
- **Automated Regression & Headless Playwright Verification (`tests/test_day20_consumer_portal.py`, `docs/screenshots/day20/`):**
  - `tests/test_day20_consumer_portal.py`: **`5/5` tests passed** covering all `25` consumer portal, timeline, privacy, tamper, outage, and isolation cases.
  - Updated `tests/test_day5_frontend.py` and `tests/test_day19_qr.py` for Day 20 portal & wild-harvest district privacy alignment.
  - Full Python regression suite (`test_day3` through `test_day20`): **`126/126` passed** (`478.147s`, `0` failed, `0` skipped).
  - `npx hardhat test`: **`29 passing`** (`3 solidity, 26 mocha`). Total: **`155` passing tests**.
  - Headless Playwright Chromium verified `0` runtime/app console errors, `0` page errors, `0` unexpected HTTP errors, `0` broken images, and `0` horizontal overflow across `1920x1080`, `1440x900`, `1024x768`, `768x1024`, `390x844`, and `360x800`, capturing **15** verified screenshots under `docs/screenshots/day20/`.
- **Documentation Added/Updated:** Created [CONSUMER_PORTAL.md](file:///d:/PROJECTS/AURA%20TRACE/docs/CONSUMER_PORTAL.md); updated `README.md`, `AGENTS.md`, `ARCHITECTURE.md`, `QR_SYSTEM.md`, `INTEGRITY_VERIFICATION.md`, `GEOLOCATION.md`, `BLOCKCHAIN_ARCHITECTURE.md`, and `PROGRESS.md`.
- **Preserved State & Pending Checks:** Preserved all `3` retained herb batches, `2` retained products, `3` private COA PDFs, `19` historical `reconciliation_required` records, and primary Anvil counts (`[0, 0, 0]`, block `#1`). Physical smartphone camera scanning over trusted HTTPS remains pending.
- **Next Milestone:** Day 21 — Final Supply Chain Integration & End-to-End Verification Audit.
