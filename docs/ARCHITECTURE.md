# AURA TRACE — System Architecture

## High-Level Layers

1. **Presentation Layer (Jinja2 + Bootstrap + Leaflet.js):**
   - Server-rendered HTML5/CSS3/JS pages served by Flask.
   - Interactive harvest & supply chain maps rendered with locally vendored Leaflet.js `1.9.4` (`app/static/vendor/leaflet/`) and OpenStreetMap raster tiles (`app/static/js/geolocation.js` & `app/static/js/consumer_portal.js`) with wild-harvest privacy controls. See [GEOLOCATION.md](GEOLOCATION.md) and [CONSUMER_PORTAL.md](CONSUMER_PORTAL.md).
   - Public consumer verification portal (`/verify/qr/<qr_token>`) accessed without login, featuring multi-herb tabs, 10-stage timeline, QA summaries, and privacy-protected district maps.

2. **Application Layer (Flask + Python 3.11):**
   - Modular Blueprints in `app/routes/` (`main.py`, `auth.py`, `dashboard.py`, `admin.py`, `farmer.py`, `custody.py`, `processor.py`, `quality.py`, `manufacturer.py`, `wallet.py`, `integrity.py`), authentication guards in `app/auth/`, botanical catalog, canonical hashing, photo/certificate sanitization, collection, custody transfer, processing, quality inspection, manufacturing, dashboard, admin governance, wallet governance (`wallet_service.py`), blockchain integration (`blockchain_service.py`), read-only integrity verification (`integrity_service.py`), isolated synthetic tamper showcase (`tamper_demo_service.py`), QR code governance (`qr_service.py`), and consumer verification portal (`consumer_portal_service.py`) services in `app/services/`, and data-access modules in `app/models/`.
   - Security controls: `Flask-WTF` CSRF protection, `scrypt` password hashing, HttpOnly/SameSite session cookies re-validated against MySQL `is_active`, `approval_status`, and `session_version` on every request, sliding-window login rate limiting, EXIF-stripped/PDF-hardened private upload containment (`uploads/collections/`, `uploads/processing/`, `uploads/certificates/`, `uploads/products/`, `uploads/qrcodes/`), consistent ascending `FOR UPDATE` multi-row locking, EIP-191 `personal_sign` wallet ownership verification tied to active `(chain_id, contract_address)` with zero server private key storage, 14-point mined receipt verification, and role-based access control decorators (`@login_required`, `@role_required`, `@admin_required`). See [AUTHENTICATION.md](AUTHENTICATION.md), [ADMINISTRATION.md](ADMINISTRATION.md), [HERB_COLLECTION.md](HERB_COLLECTION.md), [CUSTODY_TRANSFER.md](CUSTODY_TRANSFER.md), [PROCESSING.md](PROCESSING.md), [QUALITY_INSPECTION.md](QUALITY_INSPECTION.md), [MANUFACTURING.md](MANUFACTURING.md), [BLOCKCHAIN_INTEGRATION.md](BLOCKCHAIN_INTEGRATION.md), [BLOCKCHAIN_RECORDING.md](BLOCKCHAIN_RECORDING.md), and [QR_SYSTEM.md](QR_SYSTEM.md).
   - `app/db.py` manages transactional, parameterized MySQL 8.4 queries (`127.0.0.1:3307`).
   - `app/blockchain.py` loads `app/contracts/AuraTraceRegistry.abi.json` and `app/contracts/deployment.json`, verifies EIP-191 signatures via `eth_account`, simulates/decodes contract calls, checks runtime bytecode SHA-256 hashes, and communicates with the local Hardhat JSON-RPC node (`127.0.0.1:8545`) via `Web3.py`.
   - `qrcode` generates scannable PNG & vector SVG verification codes stored privately under `uploads/qrcodes/` (`QR_SYSTEM.md`) and served via access-controlled Flask preview/download routes bound to `PUBLIC_BASE_URL`.

3. **Persistence Layer (MySQL 8.4 LTS):**
   - Normalized InnoDB schema (`auratrace` on `127.0.0.1:3307`, 12 core supply-chain tables plus Day 15–17 governance & verification tables `wallet_challenges`, `blockchain_deployments`, `wallet_governance_events`, and `integrity_verifications`) storing users, herbs, raw batches, GPS harvest records, custody transfers, processing logs, quality reports, multi-batch products, pending/confirmed blockchain tx logs, wallet challenges/governance events, verification scan snapshots, QR codes, and audit logs.

4. **Blockchain Layer (Solidity + Hardhat 3 + Persistent Foundry Anvil):**
   - `blockchain/contracts/AuraTraceRegistry.sol` compiled with `solc 0.8.39` via Hardhat 3 (`deploy.ts` & Mocha/Solidity test suite) and served on persistent local Foundry Anvil `v1.11.0` (`127.0.0.1:8545`, `chainId: 31337`, `--state` / `--preserve-historical-states`).
   - Enforces role-based authorization, custody checks, quality-approval gating for manufacturing, multi-batch product provenance, append-only corrections, and `bytes32` SHA-256 fingerprint verification.
   - See [BLOCKCHAIN_ARCHITECTURE.md](BLOCKCHAIN_ARCHITECTURE.md) for detailed contract design.
