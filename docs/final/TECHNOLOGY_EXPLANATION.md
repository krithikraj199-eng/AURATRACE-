# AURA TRACE — Technology Stack Explanation & Study Guide (Day 24)

Clear explanation of all 17 technologies used in **AURA TRACE** — why each tool was selected, its exact responsibility in the project, how it connects with other layers, plus simple Tanglish study notes for viva & presentation review.

---

## 1. Python 3.11 (`.\venv\Scripts\python.exe`)
- **Why Selected:** Mature cryptography, web, and database libraries (`Flask`, `Web3.py`, `Decimal`, `hashlib`, `Pillow`, `qrcode`) with strict type precision for weight accounting.
- **Role & Connections:** Runs all server-side business logic, canonical SHA-256 serialization (`hashing.py`), upload sanitization, database migrations, and Web3 RPC orchestration inside an isolated `venv`.
- **Tanglish Note:** *(Backend full-aa Python 3.11 dhaan run pannudhu — batch calculation-ku exact `Decimal` precision, SHA-256 hashing, image cleaning ellame idhula dhaan nadakkudhu.)*

## 2. Flask 3.1 (`app/__init__.py`, `app/routes/`)
- **Why Selected:** Lightweight, modular micro-framework ideal for clean custom SQL + Web3 architecture without hidden ORM overhead.
- **Role & Connections:** Routes HTTP requests across 11 Blueprints (`main`, `auth`, `dashboard`, `admin`, `farmer`, `custody`, `processor`, `quality`, `manufacturer`, `wallet`, `integrity`), enforces `@app.before_request` host/session checks, nonced CSP headers, and cleans up pooled connections in `@app.teardown_request`.
- **Tanglish Note:** *(Web server routing ellam Flask paakudhu — yaaru login pannirukka, role correct-aa, CSRF token irukka nu ella gatekeeping-um Flask dhaan handle pannudhu.)*

## 3. Jinja2 Templates (`app/templates/`)
- **Why Selected:** Built into Flask with automatic HTML contextual escaping to block stored/reflected XSS by default.
- **Role & Connections:** Renders reusable layouts (`base.html`, `dashboard/layout.html`, role workspaces), status pill macros (`components/macros.html`, `dashboard_macros.html`), nonced inline scripts (`nonce="{{ csp_nonce }}"`), and public consumer portal views.
- **Tanglish Note:** *(Server side-la HTML pages safe-aa generate panna Jinja2 use pandrom — automatic HTML escaping irukkaradhala XSS script attacks block aayidum.)*

## 4. Bootstrap 5 (Vendored Locally in `app/static/vendor/bootstrap/`)
- **Why Selected:** Responsive mobile-first 12-column grid, accessible modals/alerts/tables, and zero external CDN failure risk offline.
- **Role & Connections:** Powers responsive layout from `360px` smartphones to `1920px` desktops alongside custom botanical theme tokens (`auratrace.css`: Deep Forest `#0B2D1C`, Warm Ivory `#F7F7E9`, Muted Gold `#BFA36A`).
- **Tanglish Note:** *(Mobile, tablet, laptop ellathulayum website neat-aa align aaga Bootstrap 5 grid offline vendor file-aa use pannirukkom.)*

## 5. JavaScript (`app/static/js/`)
- **Why Selected:** Native browser interactivity for MetaMask wallet signing, geolocation capture, and accessible tab/timeline controls without heavy frontend build frameworks.
- **Role & Connections:** `auratrace.js` handles icons, password toggles, reduced-motion reveals, and CSP-safe print buttons; `geolocation.js` captures browser GPS & Leaflet markers; `wallet_web3.js` orchestrates EIP-191 signatures & MetaMask transactions; `consumer_portal.js` runs ARIA keyboard tabs & regional origin map popups.
- **Tanglish Note:** *(Browser side-la MetaMask popup open panna, GPS latitude/longitude edukka, timeline open/close panna pure JavaScript use pandrom — React maari extra framework theva illa.)*

## 6. MySQL 8.4 LTS (`auratrace` on `127.0.0.1:3307`)
- **Why Selected:** ACID-compliant relational InnoDB storage supporting exact `DECIMAL(12,3)`, row-level `FOR UPDATE` concurrency locking, foreign keys, and virtual generated uniqueness columns (`active_product_guard`).
- **Role & Connections:** Stores all 16 normalized tables (`auratrace` operational + `auratrace_test` isolated testing) queried cleanly via `MySQLConnectionPool` (`app/db.py`) across Migrations `001`–`012`. Pre-existing `MySQL80` (`3306`) stays completely untouched.
- **Tanglish Note:** *(Periya records, decimal stock weights, custody lockings, audit logs ellam MySQL 8.4 database port 3307-la ACID safe-aa store aagudhu.)*

## 7. Solidity (`blockchain/contracts/AuraTraceRegistry.sol`)
- **Why Selected:** Industry-standard smart-contract language for Ethereum-compatible immutable state machines and role-gated event logs.
- **Role & Connections:** Compiles via `solc 0.8.39` into ABI/bytecode, enforcing `Role` permissions, custody ownership (`currentCustodian == msg.sender`), quality approval gates (`QualityState.Approved`) before manufacturing, `bytes32` SHA-256 storage, and `RecordHashAnchored` events.
- **Tanglish Note:** *(Blockchain rules-a enforce panna Solidity contract eludhirukkom — failed batch-a manufacturer use panna koodadhu, data hash tamper panna mudiyadhu nu code-laye lock potturukkom.)*

## 8. Hardhat 3 (`blockchain/`)
- **Why Selected:** Reliable compilation, TypeScript deployment scripting (`scripts/deploy.ts`), ABI/artifact generation, and fast automated smart-contract unit testing.
- **Role & Connections:** Compiles `AuraTraceRegistry.sol`, runs 29 Solidity + Mocha unit tests (`npx hardhat test`), and deploys verified contract instances onto persistent Anvil (`deployment.json` + `deployment_id = 52`).
- **Tanglish Note:** *(Smart contract compile panna, test panna, aprom blockchain-la deploy panna Hardhat developer toolkit use aagudhu.)*

## 9. Foundry Anvil `v1.11.0` (`127.0.0.1:8545`)
- **Why Selected:** Fast local Ethereum node supporting periodic on-disk ledger persistence (`--state`, `--state-interval 5`, `--preserve-historical-states`), solving ephemeral memory loss across PC restarts.
- **Role & Connections:** Hosts primary `chainId 31337` state in `blockchain/anvil_state/primary_state.json` (plus `EphemeralAnvilNode` instances during automated tests).
- **Tanglish Note:** *(Hardhat node restart panna data poidum; adha prevent panna Foundry Anvil persistent storage-oda local Ethereum blockchain run pandrom.)*

## 10. Web3.py `8.0.0` (`app/blockchain.py`, `app/services/blockchain_service.py`, `integrity_service.py`)
- **Why Selected:** Official Python Ethereum library enabling contract ABI encoding, transaction simulation (`.call()` + `estimate_gas()`), EIP-191 signature recovery (`eth_account`), and receipt/log decoding.
- **Role & Connections:** Bridges Flask services with Anvil over HTTP keep-alive JSON-RPC sessions, performing 14-point receipt verification and read-only three-way hash auditing.
- **Tanglish Note:** *(Python backend-kum Anvil Ethereum node-kum naduvula bridge maari Web3.py work aagudhu — transaction build panna, receipt & logs verify panna idhudhaan key.)*

## 11. MetaMask Browser Extension (`wallet_web3.js`)
- **Why Selected:** Standard non-custodial Ethereum browser wallet allowing stakeholders to approve challenges and sign transactions client-side.
- **Role & Connections:** Executes `personal_sign` for EIP-191 ownership checks and `eth_sendTransaction` with chain-ID guard (`31337`) so Flask **never handles private keys**. Consumers do **not** need MetaMask.
- **Tanglish Note:** *(Server-la user private key save pannama, stakeholder browser-laye MetaMask valiya safe-aa sign panni blockchain transaction anuppuvaanga.)*

## 12. SHA-256 (`app/services/hashing.py`, NIST FIPS 180-4)
- **Why Selected:** Collision-resistant 256-bit cryptographic digest mapping cleanly to Solidity `bytes32` without storing personal data or large JSON blobs on-chain.
- **Role & Connections:** Deterministic canonical serialization hashes each stage (`Collection v1.0/v1.1`, `Custody v1.0`, `Processing v1.0`, `Quality v1.0/v1.1`, `Product v1.0`) plus photo/PDF bytes (`photo_sha256`, `certificate_sha256`) for three-way verification.
- **Tanglish Note:** *(Record-oda ellame oru 64-char SHA-256 fingerprint-aa maathi on-chain save pandrom — oru single letter mathinaalum full fingerprint-e maaridum.)*

## 13. Leaflet.js `1.9.4` (Vendored Locally in `app/static/vendor/leaflet/`)
- **Why Selected:** Lightweight, mobile-friendly open-source mapping library free of API keys or vendor lock-in.
- **Role & Connections:** Renders interactive pin drop & GPS markers (`geolocation.js`) during collection registration and displays privacy-buffered (~14 km / ~22 km) regional origin circles (`consumer_portal.js`) on the consumer portal.
- **Tanglish Note:** *(Google Maps API key illama map display panna Leaflet.js use pannirukkom — harvest panra place select panna & consumer-ku region kaata help pannudhu.)*

## 14. OpenStreetMap Raster Tiles (`tile.openstreetmap.org`)
- **Why Selected:** Free, open community map tiles permitted cleanly via CSP `img-src` alongside offline textual fallback warnings.
- **Role & Connections:** Supplies geographic map tiles beneath Leaflet markers/circles, with attribution (`© OpenStreetMap contributors`) and locally packaged `LICENSE` notice.
- **Tanglish Note:** *(Paid map service thevai illama OpenStreetMap tiles use pandrom — internet illanaalum text region fallback card neat-aa kaatidum.)*

## 15. QR Code Generation (`qrcode 8.2` + ISO/IEC 18004 Pixel Decoder in `qr_service.py`)
- **Why Selected:** Pure-Python generation of print-ready crisp PNG and vector SVG QR labels containing `ATQR-...` verification links bound to `PUBLIC_BASE_URL`.
- **Role & Connections:** Stores files privately in `uploads/qrcodes/`, decodes generated PNG pixels natively to guarantee scan validity, enforces single-active-QR uniqueness (`uq_qr_active_product`), and drives consumer verification (`/verify/qr/<token>`).
- **Tanglish Note:** *(Ovvoru product-kum unique QR code PNG & SVG-aa generate panni, adha pixel level-la decode panni check pannittu dhaan print label-ku kodukkurom.)*

## 16. Git & GitHub
- **Why Selected:** Clean versioned checkpoints across 24 development days, Conventional Commits audit history, and remote synchronization (`AURATRACE-`).
- **Role & Connections:** `.gitignore` and push workflow checks exclude `.env`, `backups/`, `uploads/`, `blockchain/anvil_state/`, and `venv/` cleanly while keeping source, migrations, tests, and docs tracked.
- **Tanglish Note:** *(Ovvoru day progress-um safely save panna, secrets leak aagama remote GitHub-la maintain panna Git workflow follow pandrom.)*

## 17. Playwright (Headless Chromium)
- **Why Selected:** Automated real-browser DOM, layout overflow, console CSP error, ARIA keyboard, reduced-motion, and multi-viewport screenshot testing (`1920x1080` down to `360x800`).
- **Role & Connections:** Runs exclusively against isolated Flask test servers and `auratrace_test` to validate responsive design, accessibility compliance indicators, and visual quality without modifying personal Chrome profiles.
- **Tanglish Note:** *(Desktop, tablet, mobile screen sizes ellathulayum UI udayaama irukka, console errors illaya nu check panna headless Playwright Chromium use pandrom.)*
