# AURA TRACE — Day 20: Public Consumer Verification Portal, Interactive Timeline & Regional Origin Map

**Scope:** Public read-only consumer verification portal (`/verify` & `/verify/qr/<qr_token>`), multi-ingredient herb batch switcher, expandable 10-stage chronological supply-chain timeline, privacy-preserving Leaflet `1.9.4` regional origin map, consumer laboratory QA summary, truthful blockchain verification states, and persistent Foundry Anvil (`v1.11.0`) local development chain governance.

*(Simple English with Tanglish explanation: Endha login or MetaMask wallet-um illama, consumer package QR token scan pannumbodhu adha product details, ovvoru mooligai-oda 10-stage farm-to-shelf journey, laboratory quality verdict, approximate district map (real harvest GPS coordinates kaatama!), and honest blockchain integrity status ellaame oru azhagana page-la paarkalaam.)*

---

## 1. Public Consumer Verification Workflow

- **Anonymous Entry Points ([main.py](file:///d:/PROJECTS/AURA%20TRACE/app/routes/main.py)):**
  - `GET /verify` — Token lookup landing page; submitting `?token=ATQR-...` validates cleanly and redirects (`302`) to `GET /verify/qr/<qr_token>` without incrementing scan counts twice.
  - `GET /verify/qr/<qr_token>` — Single-request verification portal guarded by `PublicVerifyRateLimiter` (`429` throttling against enumeration abuse).
- **Supported Verification States:**
  - **Active (`200`):** Increments `scan_count` once atomically, renders allowed product specs, multi-herb timeline, QA summary, regional map, and live blockchain verification status.
  - **Recalled (`200`):** Prominent danger banner (*"Manufacturer Product Recall Active"*), suppressing any active green verified token badge.
  - **Revoked (`410`):** Displays UTC revocation timestamp, reason, and whether superseded — strictly omits replacement tokens and never increments `scan_count`.
  - **Invalid / Unknown (`404`):** Clean generic format/not-found feedback with strict HTML escaping (XSS-safe).

---

## 2. Ingredient Lineage & 10-Stage Interactive Timeline ([consumer_portal_service.py](file:///d:/PROJECTS/AURA%20TRACE/app/services/consumer_portal_service.py))

Multi-herb products render separate interactive tabs (`role="tablist"`) per source batch in `product_ingredients` so unrelated herb histories are never merged:
1. **Herb Collection** (`collection_records`)
2. **Geo-Tagged Origin Recording** (`sanitize_public_region`)
3. **Farmer-to-Transporter Custody** (`custody_transfers`)
4. **Transporter-to-Processor Custody** (`custody_transfers`)
5. **Botanical Processing** (`processing_records`)
6. **Laboratory Quality Inspection** (`quality_reports`)
7. **Manufacturer Custody** (`custody_transfers`)
8. **Ayurvedic Formulation** (`products` & allocation share)
9. **Blockchain Recording** (`verify_product_integrity`)
10. **QR Label Generation** (`qr_codes`)

Stage proofs are matched strictly by persisted `(entity_type, entity_id)` against `verify_product_integrity()` results: verified anchors show `Blockchain Verified`, unmined anchors show `Pending Anchoring`, missing stages are honestly marked `Not Recorded`, and mismatched/unavailable proofs surface `integrity_mismatch` / `Chain Unavailable` / `Reconciliation Required`.

---

## 3. Privacy-Preserving Regional Origin Map ([consumer_portal.js](file:///d:/PROJECTS/AURA%20TRACE/app/static/js/consumer_portal.js))

- **Zero GPS Projection:** `consumer_portal_service.py` never selects `latitude`, `longitude`, `transfer_latitude`, or `transfer_longitude` from MySQL, and strips coordinate-like patterns from region text (`sanitize_public_region`).
- **Curated District Centroids:** Only approved district/macro-region coordinates in `PUBLIC_REGION_CENTROIDS` are plotted with Leaflet `1.9.4` + OpenStreetMap (`© OpenStreetMap contributors`, map zoom capped `minZoom: 4` / `maxZoom: 9` so street tiles are never queried).
- **Wild-Harvest Ecological Protection:** `wild_harvested` species coarsen to district/macro-region names and render a wide translucent `~22 km` ecological buffer circle (vs `~14 km` cultivated district buffer). Unrecognized regions render `mappable: false` with a readable textual fallback instead of fabricating map pins. If OSM tiles fail offline (`tileerror`), a clear warning appears while the textual region summary stays readable.

---

## 4. Laboratory Quality, QR & Blockchain Scope Limitations

- **Quality Summary Disclaimers:** Public views show laboratory organization, specification ref, acceptance criteria, verdict, evidence digest pass/mismatch badge, and allowable numeric metrics ONLY — never private COA PDF paths, download routes, inspector personal names/emails, or internal lab remarks. A recorded pass does **not** guarantee therapeutic effectiveness, regulatory approval, or consumer safety.
- **QR Authenticity Limitations:** A valid QR links to recorded database software records and is **not** counterfeit-proof physical packaging.
- **Blockchain Scope & Persistence Limitations:** Verification (`verify_product_integrity`) confirms consistency of persisted digital fields and file digests against available on-chain hashes/receipts, not botanical species authenticity or physical custody. All historical Day 16–18 records (`19` rows) remain honestly classified as `reconciliation_required` rather than re-anchored onto the new persistent Foundry Anvil (`v1.11.0`) node (`127.0.0.1:8545`).

---

## 5. Persistent Foundry Anvil Setup & Test Isolation

- **Persistent Primary Development RPC (`127.0.0.1:8545`):** Runs Foundry `anvil v1.11.0` with `--state`, `--state-interval 5`, and `--preserve-historical-states` stored privately in gitignored `blockchain/anvil_state/primary_state.json`. Managed safely via `blockchain/scripts/start_anvil_primary.ps1` (fail-closed if established state is missing/corrupt), `stop_anvil_primary.ps1`, `backup_anvil_state.ps1`, and `restore_anvil_state.ps1`. Hardhat `3.24.0` remains active for Solidity compilation, `scripts/deploy.ts`, and unit/Mocha tests.
- **Regression & Database Isolation ([TEST_ISOLATION.md](file:///d:/PROJECTS/AURA%20TRACE/docs/TEST_ISOLATION.md)):** As of Day 21, automated regression tests (`test_day3`–`test_day21`) also enforce strict MySQL separation onto a dedicated `auratrace_test` schema (`auratrace_test_user` via `TEST_MYSQL_*`), isolated temporary upload directories, isolated temporary `deployment.json` paths, and ephemeral Anvil instances — producing zero writes to operational `auratrace`, `uploads/`, `app/contracts/deployment.json`, or `127.0.0.1:8545`.
- **Day 21 Consumer Portal Refinements:** Informational non-anchored stages (Stage 2 Geo-Tagged Origin Recording and Stage 10 QR Label Generation) display `Off-Chain Informational` / `Off-Chain Label` badges (`presence_state = 'recorded'`) rather than `verified` green badges, and synthetic demonstration products automatically render a prominent **Synthetic Demonstration Data Notice**.

- **Day 22 Portal Security Hardening ([SECURITY_AUDIT.md](SECURITY_AUDIT.md), [DEVICE_TESTING_GUIDE.md](DEVICE_TESTING_GUIDE.md)):** Added strict nonce-based CSP (`script-src 'self' 'nonce-...'`) compatible with Leaflet & OpenStreetMap tiles, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `TRUSTED_HOSTS` + `X-Forwarded-Host` rejection (`400`), `HTTP 413`/`429` error handling, and clean inline handler removal (`[data-print-label]`).

---

## 6. Physical Smartphone Verification (Completed via Isolated USB Reverse Forwarding)

1. Physical smartphone testing used **USB-only `adb reverse tcp:5050 tcp:5050`** targeting an isolated loopback test instance (`127.0.0.1:5050`, `auratrace_test`, isolated Anvil `8546`), keeping LAN access disabled, firewall rules untouched, and MySQL / primary Anvil (`8545`) / `/admin/*` strictly unexposed.
2. Verified live Android browser geolocation capture (`±32 m` estimated accuracy, manual marker fallback clearing device accuracy, personal GPS never persisted) and physical camera QR scanning of screen-displayed synthetic product `AT-PD-20261221-2FF638` (`HTTP 200`, `verified_match`). Physical printed paper packaging labels remain untested. See [DEVICE_TESTING_GUIDE.md](DEVICE_TESTING_GUIDE.md).
