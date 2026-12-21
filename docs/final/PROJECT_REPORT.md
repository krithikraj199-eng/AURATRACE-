# AURA TRACE — Blockchain-Based Botanical Traceability of Ayurvedic Herbs

**Tagline:** *From Roots to Remedies — Every Step, Verified.*

---

## PRELIMINARY PAGES

### Title Page

**AURA TRACE — BLOCKCHAIN-BASED BOTANICAL TRACEABILITY OF AYURVEDIC HERBS**

*A Project Report Submitted in Partial Fulfillment of the Requirements for the Award of the Degree of*  
**BACHELOR OF TECHNOLOGY IN ARTIFICIAL INTELLIGENCE AND DATA SCIENCE**

Submitted by:  
- **[Student Name 1]** — Register No: **[Roll Number 1]**  
- **[Student Name 2 — If Team / Omit if Individual]** — Register No: **[Roll Number 2]**  

Under the Guidance of:  
**[Guide Name], [Guide Designation]**  
Department of Artificial Intelligence and Data Science  

**V.S.B College of Engineering Technical Campus, Coimbatore**  
Academic Year: **[Academic Year, e.g., 2026–2027]**

---

### Certificate (Placeholder)

> *Institutional Certificate Template Placeholder*  
> Certified that this project work titled **"AURA TRACE — Blockchain-Based Botanical Traceability of Ayurvedic Herbs"** is the bonafide work of **[Student Name(s) & Roll Number(s)]**, who carried out the project under my supervision at the Department of Artificial Intelligence and Data Science, V.S.B College of Engineering Technical Campus, Coimbatore during **[Academic Year]**.
>
> **Signature of the Guide:** ______________________ &nbsp;&nbsp;&nbsp;&nbsp; **Signature of the Head of Department:** ______________________  
> **[Guide Name, Designation]** &nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp; **[HOD Name, Designation]**

---

### Declaration (Placeholder)

> We / I hereby declare that the project report entitled **"AURA TRACE — Blockchain-Based Botanical Traceability of Ayurvedic Herbs"** submitted to **V.S.B College of Engineering Technical Campus, Coimbatore**, is a record of original work executed under the guidance of **[Guide Name, Designation]** and has not been submitted elsewhere for the award of any other degree or diploma.
>
> **Place:** Coimbatore &nbsp;&nbsp;&nbsp;&nbsp; **Date:** **[Submission Date]** &nbsp;&nbsp;&nbsp;&nbsp; **Signature(s):** **[Student Signature(s)]**

---

### Acknowledgement

We / I express sincere gratitude to the Management, Principal, Head of the Department of Artificial Intelligence and Data Science, and our Project Guide **[Guide Name, Designation]** at **V.S.B College of Engineering Technical Campus, Coimbatore**, for their continuous guidance, critical feedback, and academic support throughout this 24-day engineering development lifecycle. We also acknowledge the open-source communities maintaining Python, Flask, MySQL, Solidity, Hardhat, Foundry, Web3.py, Leaflet.js, and OpenStreetMap.

---

### Abstract

Ayurvedic medicinal formulations depend heavily on botanical identity, harvest origin, moisture-controlled post-harvest processing, and contaminant-free raw materials. Conventional supply chains rely on fragmented paper ledgers or centralized spreadsheets that are susceptible to silent retroactive edits, substitution or adulteration during transport, loss of wild-harvest ecological privacy if raw GPS coordinates are published openly, and unverified packaging claims at the consumer point of sale.

**AURA TRACE** (*From Roots to Remedies — Every Step, Verified*) implements a hybrid off-chain and on-chain traceability platform designed around a dual-layer trust architecture. High-volume relational records, decimal batch inventory (`Decimal` precision in kilograms/grams/tonnes), geo-tagged coordinates (with GPS vs. manual provenance), two-party custody transitions, processing dry-matter yields, and EXIF-stripped photographs or PDF laboratory Certificates of Analysis are persisted securely off-chain in a normalized 16-table **MySQL 8.4** InnoDB schema (`auratrace`), while private evidence remains isolated outside public web directories (`uploads/`). Canonical versioned **SHA-256** (`256`-bit) event digests (`Collection v1.0/v1.1`, `Custody v1.0`, `Processing v1.0`, `Quality v1.0/v1.1`, and `Product v1.0`) are anchored onto the **Solidity** `AuraTraceRegistry` smart contract (`0.8.28+` / `solc 0.8.39`) running on persistent **Foundry Anvil** (`chainId 31337`), signed non-custodially by stakeholder **MetaMask** wallets verified via **EIP-191** challenges. Quality inspection gates enforce on-chain blocking of rejected (`qa_failed`) or non-custodial herb batches prior to multi-herb manufacturing. Cryptographically random product QR labels (`ATQR-...`) drive an unauthenticated, privacy-preserving consumer verification portal backed by live three-way SHA-256 comparison, 14-point receipt inspection, expandable 10-stage timelines, and Leaflet/OpenStreetMap district centroids (~14 km cultivated / ~22 km wild-harvest buffers). Automated verification achieved **`171/171` passing tests** (`142` Python tests on isolated `auratrace_test` + `29` Hardhat contract tests), latency reductions of **91.5%–95.9%** via MySQL connection pooling, Composite Migration `012` indexes, Web3 keep-alive reuse, and **89.3%** botanical image compression, alongside live isolated MetaMask transaction confirmation and USB-forwarded Android browser geolocation (`±32 m`) and QR camera scanning.

---

### Table of Contents

1. **Chapter 1 — Introduction**
2. **Chapter 2 — Literature Survey**
3. **Chapter 3 — System Analysis**
4. **Chapter 4 — System Design**
5. **Chapter 5 — Implementation**
6. **Chapter 6 — Testing and Results**
7. **Chapter 7 — Conclusion and Future Enhancements**
8. **References & Appendices**

---

### List of Figures (Mermaid Diagrams in [docs/final/diagrams/README.md](diagrams/README.md))

- **Figure 4.1:** Overall Hybrid Off-Chain / On-Chain System Architecture (`Diagram 01`)
- **Figure 4.2:** Stakeholder Use Case Diagram (`Diagram 02`)
- **Figure 4.3:** Complete 16-Table MySQL Entity-Relationship Diagram (`Diagram 03`)
- **Figure 4.4:** Level 0 & Level 1 Data Flow Diagrams (`Diagram 04`)
- **Figure 4.5:** Farm-to-Consumer Supply-Chain State Machine (`Diagram 05`)
- **Figure 5.1:** EIP-191 Wallet Ownership Verification Sequence (`Diagram 06`)
- **Figure 5.2:** Non-Custodial Blockchain Transaction Anchoring & 14-Point Receipt Sequence (`Diagram 07`)
- **Figure 5.3:** Consumer QR Resolution & Privacy-Protected Map Sequence (`Diagram 08`)
- **Figure 5.4:** Three-Way SHA-256 Tampering Detection Flow (`Diagram 09`)
- **Figure 6.1:** Persistent Primary Anvil vs. Isolated Testing Sandbox Architecture (`Diagram 10`)

---

### List of Tables

- **Table 2.1:** Literature Survey Comparison & Identified Research Gaps
- **Table 3.1:** Functional Requirements Summary Across Six Stakeholders & Consumers
- **Table 4.1:** Summary of the 16 Normalized MySQL 8.4 Tables (`auratrace`)
- **Table 4.2:** Canonical SHA-256 Event Schema Versions
- **Table 6.1:** Automated Regression Test Breakdown (`142` Python + `29` Hardhat = `171` Tests)
- **Table 6.2:** Before-vs-After Benchmark Latency & Query Reductions (Day 23)
- **Table 6.3:** Six-Viewport Playwright Responsive & Accessibility Audit Summary

---

### List of Abbreviations

| Abbreviation | Full Form |
|---|---|
| **ABI** | Application Binary Interface |
| **ADB** | Android Debug Bridge |
| **COA** | Certificate of Analysis |
| **CSP** | Content Security Policy |
| **CSRF** | Cross-Site Request Forgery |
| **DDL / DML** | Data Definition Language / Data Manipulation Language |
| **EIP** | Ethereum Improvement Proposal |
| **EVM** | Ethereum Virtual Machine |
| **EXIF** | Exchangeable Image File Format |
| **GACP** | Good Agricultural and Collection Practices |
| **GIS / GPS** | Geographic Information System / Global Positioning System |
| **HTTP / HTTPS** | Hypertext Transfer Protocol / Secure |
| **IDOR** | Insecure Direct Object Reference |
| **JSON-RPC** | JavaScript Object Notation Remote Procedure Call |
| **KPI** | Key Performance Indicator |
| **QA** | Quality Assurance / Quality Inspection |
| **QR** | Quick Response (ISO/IEC 18004) |
| **RBAC** | Role-Based Access Control |
| **SHA-256** | Secure Hash Algorithm 256-bit (NIST FIPS 180-4) |
| **WCAG** | Web Content Accessibility Guidelines |
| **WSGI** | Web Server Gateway Interface |

---

## CHAPTER 1 — INTRODUCTION

### 1.1 Background of Ayurvedic Herb Traceability
Medicinal plants form the biological foundation of classical Ayurvedic therapeutics. Potency, safety, and phytochemical composition vary significantly with harvesting season, agro-climatic region, harvesting method (cultivated vs. wild-harvested), drying moisture curves, heavy-metal contamination exposure, and storage conditions. As emphasized by the **World Health Organization (WHO) Guidelines on Good Agricultural and Collection Practices (GACP) for Medicinal Plants (2003)**, reliable botanical identification, geographic origin recording, clean post-harvest handling, and documented quality records across every handoff are critical for medicinal plant safety and ecological sustainability.

### 1.2 Traditional Supply-Chain Challenges
Traditional herb procurement typically passes through raw collectors, local aggregators, transport carriers, drying/processing units, analytical testing laboratories, and multi-herb formulation manufacturers before reaching retail consumers. Paper registers and disconnected local spreadsheets create structural blind spots:
1. **Silent Retrospective Alteration:** A centralized database administrator or intermediate actor can modify weights, dates, or failed lab verdicts retroactively without leaving detectable cryptographic proof.
2. **Double-Write Ambiguity Without External Anchors:** Even when local hashes are stored inside the same database, a compromised SQL account can overwrite both the operational record and its stored hash simultaneously.
3. **Uncontrolled Stock Accounting:** Without atomic custody locking and dry-matter mass-balance checks, batch weights can be over-allocated across multiple products or silently inflated during drying.
4. **Ecological & Personal Privacy Conflicts:** Publishing raw farm or wild-harvest coordinates (`latitude`, `longitude`) exposes endangered wild medicinal plant micro-habitats to over-harvesting and compromises farmer privacy, whereas concealing all region metadata reduces consumer trust.
5. **Lack of Consumer Proof:** Printed labels rarely enable anonymous, login-free verification linking final products back to individual botanical ingredient histories and quality gates.

### 1.3 Project Motivation
Engineering a trustworthy botanical traceability system requires pairing relational database expressiveness with verifiable smart-contract immutability while remaining cost-free, accessible offline on commodity development hardware, and truthful about physical-versus-digital trust boundaries.

### 1.4 Problem Statement
How can an academic, open-stack web application track Ayurvedic herbs from farm or wild collection through multi-party custody transfers, processing, quality inspection, and multi-herb manufacturing while detecting database tampering, enforcing lab-clearance manufacturing gates, safeguarding wild-harvest GPS coordinates, and delivering fast, accessible consumer QR provenance verification?

### 1.5 Objectives
1. Implement strict role-based stakeholder governance (Administrator approval, `scrypt` authentication, CSRF, nonce CSP, `session_version` revocation, and EIP-191 MetaMask wallet verification).
2. Model an end-to-end 16-table MySQL 8.4 InnoDB relational schema enforcing exact `Decimal` inventory accounting, dry-matter consistency checks, and EXIF-stripped private file containment.
3. Anchor versioned canonical SHA-256 event digests onto an immutable Solidity contract (`AuraTraceRegistry.sol`) enforcing stakeholder roles, custodian continuity, quality clearance before manufacturing, and append-only corrections.
4. Implement read-only three-way SHA-256 integrity auditing (`Recomputed` vs. `Stored DB` vs. `On-Chain` + private evidence file bytes) capable of defeating double-hash database rewrites.
5. Deliver a public login-free consumer QR portal (`ATQR-...`) displaying ingredient timelines, QA summaries, and privacy-buffered regional maps, validated across automated tests, live devices, 6 responsive viewports, and performance benchmarks.

### 1.6 Scope
AURA TRACE is a full-stack academic software engineering prototype scoped to localhost execution (`127.0.0.1:5000`, MySQL `8.4` on `3307`, persistent Foundry Anvil on `8545`, chain ID `31337`). It explicitly keeps hardware GPS calibration, commercial laboratory assays, physical paper packaging print durability, antivirus scanning, and public Ethereum mainnet deployment outside active runtime scope while cleanly documenting production migration requirements.

---

## CHAPTER 2 — LITERATURE SURVEY

### 2.1 Research Context
Supply-chain transparency has evolved from paper batch cards and siloed ERP tables toward hybrid decentralized architectures. Storing raw images, sensor logs, and relational joins directly inside Ethereum storage is prohibitively expensive and lacks relational query ergonomics; modern academic literature addresses this via dual-layer storage combining off-chain persistence with on-chain cryptographic commitments and QR consumer interfaces.

### 2.2 Summary of Reviewed Peer-Reviewed Literature & Technical Standards

| Ref | Authors / Body & Year | Title / Focus | Key Mechanism & Strength | Gap / Relevance to AURA TRACE |
|---|---|---|---|---|
| [1] | Uniyal, Singh, & Dinesh G. (2024), *IEEE ISCS* (`10.1109/ISCS61804.2024.10581263`) | *Leveraging Deep Learning and Blockchain for Enhanced Transparency and Traceability in the Indian Herbal Product Supply Chain* | Combines botanical classification with blockchain transparency for Indian medicinal herbs. | Highlights domain-specific vulnerability of Indian herbal chains to adulteration; motivates AURA TRACE's explicit lab QA gate and multi-herb lineage tracking without heavy AI compute overhead. |
| [2] | Yao & Zhang (2022), *Sensors* (`10.3390/s22093388`) | *Improving Agricultural Product Traceability Using Blockchain* | Uses Ethereum smart contracts with a dual-storage model (on-chain hashes + off-chain payload storage) and cryptographic primitives. | Demonstrates viability of dual-storage scalability; leaves relational multi-ingredient decimal stock accounting and double-hash tamper comparison underexplored. |
| [3] | Prashar, Jha, Jha, Lee, & Joshi (2020), *Sustainability* (`10.3390/su12083497`) | *Blockchain-Based Traceability and Visibility for Agricultural Products: A Decentralized Way of Ensuring Food Safety in India* | Models Indian agricultural stakeholders coordinating through Ethereum smart contracts with off-chain file hashing and decentralized auditability. | Establishes India-relevant agricultural stakeholder modeling; AURA TRACE extends this with wild-harvest coordinate redaction and mandatory non-bypassable QA inspection gates before manufacturing. |
| [4] | WHO (2003) | *WHO Guidelines on Good Agricultural and Collection Practices (GACP) for Medicinal Plants* | Defines botanical origin, drying, harvest method, and contamination record principles. | Informs field-level distinction between `cultivated` and `wild_harvested` batches, moisture/ash metrics, and ecological habitat protection. |
| [5] | Swende & Johnson (2016/2021), Ethereum EIP-191 | *Signed Data Standard (`personal_sign`)* | Standardizes human-readable prefixed off-chain Ethereum message signing. | Enables AURA TRACE's replay-resistant EIP-191 wallet ownership challenges bound to `(chain_id, contract_address, deployment_block_hash)` with zero private key storage on Flask. |

---

## CHAPTER 3 — SYSTEM ANALYSIS

### 3.1 Existing System & Limitations
Conventional herbal supply chains rely on manual registers or centralized single-tenant databases. Key limitations include lack of non-repudiable custody handoffs, absence of programmatic quality locks prior to blending, vulnerability to SQL-level record tampering, uncontrolled decimal mass losses during drying, and either over-exposure of harvest GPS coordinates or zero visibility for end consumers.

### 3.2 Proposed System
**AURA TRACE** introduces a layered, fail-closed hybrid architecture:
- **Off-Chain Relational Layer (`auratrace` on MySQL 8.4):** Normalized 16-table schema maintaining multi-role workflows, `FOR UPDATE` row locking, `Decimal(12,3)` stock ledgers, private uploads, and audit trails.
- **Canonical Hashing & Blockchain Layer (`AuraTraceRegistry.sol` on Anvil):** Versioned deterministic SHA-256 digests (`v1.0`/`v1.1`) anchored by verified stakeholder MetaMask wallets using pre-simulated unsigned transactions and strict 14-point receipt verification.
- **Privacy & Verification Layer:** Read-only three-way hash auditing (`verify_product_integrity`) paired with public QR resolution (`ATQR-...`) that strips coordinates and sensitive PII into coarse regional centroids.

### 3.3 Functional & Non-Functional Requirements

| Category | Core Implemented Requirements |
|---|---|
| **Functional** | 6 stakeholder roles (`administrator`, `farmer_collector`, `transporter`, `processor`, `quality_inspector`, `manufacturer`); curated 10-herb catalog; GPS/manual collection registration; 3-stage two-party custody (initiate/accept/dispute/cancel); whole-batch processing with solids-conserving dry-matter validation; pass/fail lab QA reports blocking failed batches; multi-herb product manufacturing; EIP-191 wallet linking & admin role sync; 14-point tx confirmation; 3-way tamper detection + isolated showcase; PNG/SVG QR generation, ISO-18004 pixel decoding, revocation (`HTTP 410`), and login-free consumer portal. |
| **Security & Non-Functional** | `scrypt` password hashing, `session_version` revocation, `Flask-WTF` CSRF, per-request nonce CSP (`script-src 'self' 'nonce-...'`), trusted `Host` & `PUBLIC_BASE_URL` validation, sliding-window rate limiters, 8 MiB request limit, Pillow EXIF-stripping & PDF `/JavaScript` blocking, connection pooling (`MySQLConnectionPool`), responsive UI (`360px`–`1920px`), and WCAG 2.2 AA accessibility patterns. |

### 3.4 Hardware & Software Requirements
- **Development Host Hardware Verified:** Windows PC with 12 logical CPUs (`8+ GB RAM` recommended; Chromium headless browser & local EVM node supported cleanly), optional Android smartphone over USB ADB for live camera QR and GPS checks.
- **Software Stack:** Python `3.11.9`, Flask `3.1.3`, MySQL `8.4.13` LTS (port `3307`), Node.js `v24.13.0`, Hardhat `3.24.0`, Solidity `0.8.39`, Foundry Anvil `v1.11.0`, Web3.py `8.0.0`, Pillow `13.0.0`, `qrcode 8.2`, Bootstrap `5`, Leaflet `1.9.4`, MetaMask, Git/GitHub, and Playwright Chromium.

### 3.5 Feasibility Analysis
- **Technical Feasibility:** Proven by complete implementation across 52 source/test/doc components and `171/171` passing automated tests.
- **Operational Feasibility:** Role-tailored dashboards simplify multi-actor handoffs; non-technical consumers require no login, crypto wallet, or gas fees to scan product QR codes.
- **Economic Feasibility:** Entirely zero-cost local open-source stack (`Anvil`, `MySQL`, `Flask`, `OpenStreetMap`) avoiding public mainnet gas fees and paid API subscriptions during development and academic evaluation.

---

## CHAPTER 4 — SYSTEM DESIGN

### 4.1 Overall Architecture & Stakeholder Roles
The application follows a clean four-layer architecture (Diagram 01): Presentation (Jinja2 + Bootstrap + Leaflet + MetaMask JS), Application (Flask Blueprints & Domain Services), Off-Chain Persistence (`auratrace` + `uploads/`), and On-Chain Registry (`AuraTraceRegistry.sol`). Six authenticated roles collaborate cleanly: Administrator (approvals, wallet role authorization, read-only monitoring, Integrity Centre), Farmer/Collector, Transporter, Processor, Quality Inspector, and Manufacturer — plus anonymous Public Consumers.

### 4.2 Database Schema (16 Normalized InnoDB Tables)
All 16 tables in `auratrace` (`001`–`012` migrations) enforce foreign-key referential integrity (`28` foreign keys) and composite indexes (Diagram 03):
1. `users` (`25` cols): Identity, `scrypt` `password_hash`, `approval_status`, `is_active`, `session_version`, `wallet_address`, `wallet_governance_state`, `onchain_role_authorized`.
2. `herbs` (`9` cols): Curated botanical catalog (`10` species with `botanical_name` unique index).
3. `herb_batches` (`12` cols): Authoritative `Decimal` quantities (`original_quantity`, `processed_quantity`, `remaining_quantity`), `current_custodian_id`, `batch_status` (`collected`, `in_transit`, `processing`, `qa_pending`, `qa_passed`, `qa_failed`, `manufactured`).
4. `collection_records` (`19` cols): Harvest type, GPS/manual capture metadata, `record_hash`, `hash_schema_version`.
5. `custody_transfers` (`26` cols): Two-party stage (`collection_to_transport`, `transport_to_processor`, `processor_to_manufacturer`), `transfer_status` (`initiated`, `in_transit`, `received`, `disputed`, `cancelled`), handover location, `record_hash`.
6. `processing_records` (`24` cols): Whole-batch input/output weights, dry-matter moisture percentages, yield, `photo_sha256`, `record_hash`.
7. `quality_reports` (`24` cols): Analytical metrics (`moisture_pct`, `ash_content_pct`, `heavy_metals_ppm`, `foreign_matter_pct`, pesticide/microbial/botanical pass flags), `overall_status`, `certificate_sha256`, `record_hash`.
8. `products` (`29` cols): Multi-herb formulated products, output/package counts, `product_status`, `photo_sha256`, `record_hash`.
9. `product_ingredients` (`10` cols): Batch-to-product `quantity_used`, `percentage_share`, exact `processing_id` & `quality_report_id` foreign keys.
10. `qr_codes` (`19` cols): Unique `qr_token`, PNG/SVG paths & SHA-256 digests, revocation audit fields, `scan_count`, and virtual unique `active_product_guard`.
11. `blockchain_transactions` (`30` cols): Seven-state queue (`pending`, `blocked_prerequisites`, `awaiting_signature`, `submitted`, `confirmed`, `failed`, `reconciliation_required`), `data_hash`, `tx_hash`, `deployment_block_hash`.
12. `blockchain_deployments` (`17` cols): Active & historical deployment identity snapshots (`chain_id`, `contract_address`, `deployment_block_hash`, `runtime_bytecode_hash`, `abi_sha256`).
13. `wallet_challenges` (`17` cols): Replay-resistant EIP-191 nonces and expiration timestamps.
14. `wallet_governance_events` (`15` cols): Audited wallet link, verify, role authorization, sync, and revocation ledger.
15. `integrity_verifications` (`19` cols): Bounded integrity audit scan snapshots (`verification_uuid`, counts, `summary_json`).
16. `audit_logs` (`8` cols): Platform-wide operational & security event log.

### 4.3 Smart Contract Architecture (`AuraTraceRegistry.sol`)
Deployed via Hardhat (`deploy.ts`) on Anvil (`chainId 31337`), `AuraTraceRegistry.sol` implements:
- **Enums & Role Guards:** `Role` (`None..Manufacturer`), `onlyAdmin`, `onlyAuthorizedRole`, `onlyAuthorized`.
- **Write Functions:** `registerAccount`, `revokeAccount`, `registerHerbBatch`, `recordCustodyTransfer`, `recordProcessing`, `recordQualityInspection`, `registerProduct` (verifies `currentCustodian == msg.sender`, `QualityState.Approved`, and duplicate-batch checks while supporting repeated partial-batch allocations off-chain), and `appendCorrectionEvent` (immutable append-only corrections).
- **Read Functions & Events:** `getAccountRole`, `getBatch`, `getBatchEventIds`, `getBatchProductIds`, `getSupplyEvent`, `getProduct`, `verifyEventHash`, `verifyProductHash`, `getTotalCounts`, emitting `RecordHashAnchored` alongside domain events.

### 4.4 Canonical Hashing & Location Privacy Model
- Canonical JSON/string serialization enforces strict `Decimal` scale (`0.000` / `0.00`) and UTC timestamps (`v1.0`/`v1.1`). Collection `v1.1` incorporates `photo_sha256` and capture method inside the hashed payload; Quality `v1.1` incorporates lab `certificate_sha256`.
- `collection_records.latitude` / `longitude` remain strictly restricted to authenticated owning stakeholders and authorized admins. Public endpoints (`consumer_portal_service.py`) **never query exact coordinate columns**; `sanitize_public_region()` strips coordinate-like substrings and maps textual districts to documented macro-centroids (`~14 km` cultivated / `~22 km` wild-harvest protection buffers).

---

## CHAPTER 5 — IMPLEMENTATION

1. **User Registration & Authentication (`auth.py`, `validators.py`):** Public registration blocks self-signup as `administrator`, stores salted `scrypt` password digests (`min 8 chars`, mixed complexity), validates safe internal `next` redirects, rotates session state on login via `session.clear()`, and verifies `is_active`, `approval_status == 'approved'`, and `session_version` on every request (`@app.before_request`).
2. **Administrator Approval (`admin.py`, `admin_service.py`):** Approves, rejects, suspends, or reactivates stakeholders with mandatory reasons, increments `session_version` on suspension to invalidate active sessions immediately, and prevents last-admin self-suspension.
3. **Herbal Collection (`farmer.py`, `collection_service.py`, `catalog_service.py`):** Registers batches against the 10-herb catalog (`AT-HB-YYYYMMDD-XXXXXX`) inside atomic `db_transaction()`, embedding EXIF-stripped JPEG hashes inside SHA-256 `v1.1`.
4. **Device Geolocation (`geolocation.js`):** Captures browser GPS coordinates with reported accuracy metres or supports manual Leaflet marker placement (clearing GPS accuracy when manually adjusted).
5. **Custody Transfer (`custody.py`, `custody_service.py`):** Enforces two-party handoffs (`collection_to_transport` -> `transport_to_processor` -> `processor_to_manufacturer`) using consistent ascending `FOR UPDATE` row locks across `herb_batches` and `custody_transfers` (`received`, `disputed`, `cancelled`).
6. **Transportation (`dashboard_service.py`, `custody.py`):** Provides incoming dispatch queues, vehicle/checkpoint logs, and processor delivery actions for transporters.
7. **Botanical Processing (`processor.py`, `processing_service.py`):** Restricts processing to the receiving processor (`whole-batch` once per batch, updating status to `qa_pending`), computing weight reduction and yield percentage while preserving `original_quantity` and enforcing solids-conserving dry-matter mass-balance validation (`tolerance 2.5%` where moisture metrics exist).
8. **Laboratory Quality Inspection (`quality.py`, `quality_service.py`):** Evaluates `qa_pending` batches with analytical fields, PDF COA hardening (stripping/rejecting active PDF directives like `/JavaScript`, `/AA`, `/Launch`), pass/fail screening consistency, and `qa_passed` vs. `qa_failed` gating.
9. **Product Manufacturing (`manufacturer.py`, `manufacturing_service.py`):** Restricts formulation exclusively to `qa_passed` batches currently held in manufacturer custody, supports multi-herb & repeated partial-batch allocations (`Decimal` arithmetic), preserves exact `processing_id` & `quality_report_id` foreign keys, and blocks `qa_failed` batches.
10. **Wallet Ownership Verification (`wallet.py`, `wallet_service.py`, `wallet_web3.js`):** Issues 10-minute expiring EIP-191 nonces tied to active deployment identity, verifies `Account.recover_message()`, enforces `wallet_rate_limiter`, and tracks `wallet_governance_state`.
11. **Blockchain Transaction Anchoring (`blockchain_service.py`, `blockchain.py`):** Validates local 3-way consistency + upstream on-chain stage dependencies before building `.call()`-simulated unsigned calldata (`zero` private keys server-side); confirms mined tx hashes via strict 14-point receipt inspection (status, destination `to`, blockHash match, historical signer, decoded calldata, emitted `RecordHashAnchored` & domain logs, `getSupplyEvent()` digest).
12. **Integrity Verification (`integrity.py`, `integrity_service.py`):** Admin Integrity Centre (`/admin/integrity`) and ownership-gated stakeholder verification routes classify outcomes into 9 truthful statuses (`verified_match`, `integrity_mismatch`, `evidence_missing`, `evidence_mismatch`, `pending_anchor`, `blockchain_unavailable`, `deployment_mismatch`, `incomplete_lineage`, `reconciliation_required`) without conflating QA verdict with cryptographic integrity.
13. **Tampering Detection (`tamper_demo_service.py`):** Isolated Admin Tamper Showcase (`/admin/integrity/demonstration`) runs 7 live scenarios (including double-hash SQL rewrite) solely on disposable prefixed test data and disposable EVM deployments, guarded by `assert_isolated_tamper_target()`.
14. **QR Generation (`qr_service.py`, `manufacturer.py`):** Issues unique `ATQR-...` tokens bound strictly to trusted `PUBLIC_BASE_URL`, stores PNG/SVG privately under `uploads/qrcodes/`, decodes generated PNG pixels directly to verify ISO-18004 URL fidelity, enforces single-active-QR uniqueness via `uq_qr_active_product`, and supports atomic revocation/replacement.
15. **Consumer Verification Portal (`main.py`, `consumer_portal_service.py`, `consumer_portal.js`):** Serves anonymous product lookups (`/verify/qr/<token>`), `HTTP 410` on revoked labels, recall warnings, multi-ingredient ARIA tabs, expandable 10-stage timelines, QA summaries, and Leaflet district centroids.
16. **Security Hardening (`__init__.py`, `config.py`, `rate_limit.py`):** Nonce CSP, `X-Frame-Options: DENY`, `nosniff`, host-header validation, `8 MiB` upload cap, `ProductionConfig` fail-closed startup guards, and sliding-window throttling.
17. **Performance Optimization (`db.py`, `012_performance_indexes.sql`, `blockchain.py`, `app/static/images/`):** MySQL connection pooling + request read reuse, 15 composite SQL indexes, request-local Web3 keep-alive & deduping, single-pass portal verification, `89.3%` JPEG optimization, lazy loading, and WCAG 2.2 AA contrast/motion/keyboard upgrades.

---

## CHAPTER 6 — TESTING AND RESULTS

### 6.1 Isolated Test Infrastructure (`tests/test_isolation.py`, `tests/blockchain_test_utils.py`)
Every automated Python test executes strictly against isolated `auratrace_test` (`auratrace_test_user`), `EphemeralAnvilNode`, and `tempfile` directories via `assert_isolated_test_environment()` fail-closed guards — ensuring operational `auratrace`, private uploads, `deployment.json`, and primary Anvil `:8545` are never mutated.

### 6.2 Automated Software & Contract Test Results (`171 / 171` Passing)
- **Full Python Regression Suite (`test_day3`–`test_day23`):** **`142/142` passed** in `227.497 s` (`0` failed, `0` skipped) covering schema DDL, authentication/CSRF/session revocation (`22` tests), dashboards (`10`), admin (`8`), collection & EXIF stripping (`8`), geolocation (`4`), custody concurrency (`7`), processing & dry-matter balance (`5`), QA (`6`), manufacturing (`6`), blockchain integration (`6`), 14-point recording (`5`), integrity (`6`), tamper showcase (`8`), QR generation/revocation (`5`), consumer portal (`5`), end-to-end Anvil restart (`2`), Day 22 security hardening (`9`), and Day 23 optimization/accessibility (`5`).
- **Hardhat Contract Suite (`npx hardhat test`):** **`29/29` passed** (`3` Solidity Foundry fuzz/unit tests + `26` Mocha tests).

### 6.3 Manual Device, Wallet & Persistence Results (Strictly Isolated)
- **MetaMask Live Transaction:** EIP-191 verified (`challenge_id = 255`), role granted (`block #4`), wrong-network guard verified, and batch `AT-HB-20261221-CC0F97` anchored on `127.0.0.1:8546` (`block #5`, `580,182` gas, `verified_match`).
- **Physical Android Smartphone (USB `adb reverse tcp:5050 tcp:5050`):** Captured live browser geolocation at **`±32 m`** accuracy (without persisting coordinates) and scanned screen QR for synthetic product `AT-PD-20261221-2FF638` (`HTTP 200`, `verified_match`). Printed physical labels were not tested.
- **Persistent Primary Anvil (`127.0.0.1:8545`):** Survived graceful restart retaining `deployment_id = 52`, block `#157`, `[8, 42, 2]`, and corrected Harmony Blend `AT-PD-20261220-4C7170` (`verified_match`).

### 6.4 Performance Benchmarks & Six-Viewport Accessibility Audit (Day 23)
Measured on `auratrace_test` (`n = 15`/route, full tables in [PERFORMANCE_REPORT.md](../PERFORMANCE_REPORT.md)):
- `/verify/qr/<token>` latency dropped **`4,567.97 ms -> 306.52 ms`** (`-93.3%`, `14.9x` faster; SQL `153 -> 83`, RPC `198 -> 98`).
- `/admin/integrity` latency dropped **`7,300.69 ms -> 617.92 ms`** (`-91.5%`, `11.8x` faster; SQL `233 -> 157`, RPC `342 -> 203`).
- Stakeholder dashboards improved **`14.9x–24.2x`** (`88.38–419.41 ms -> 4.65–28.23 ms`).
- Six-viewport Chromium audit (`1920x1080`, `1440x900`, `1024x768`, `768x1024`, `390x844`, `360x800`) confirmed `0` horizontal overflow, `0` console/network errors, `0` unlabeled controls, and keyboard tab/reduced-motion behavior ([ACCESSIBILITY_REPORT.md](../ACCESSIBILITY_REPORT.md)).

---

## CHAPTER 7 — CONCLUSION AND FUTURE ENHANCEMENTS

### 7.1 Achieved Objectives & Contributions
AURA TRACE fulfills all architectural objectives: uniting normalized relational stock precision (`Decimal` mass-balance and custody locks) with tamper-evident Solidity commitments, non-custodial EIP-191/MetaMask signing, wild-harvest ecological coordinate protection, responsive accessible UX, and an honest cryptographic audit engine validated by `171` automated tests and live device exercises.

### 7.2 Honest Scope Boundaries & Technical Limitations
- **Cryptographic vs. Physical Truth:** Blockchain integrity proves records have not changed *after* anchoring; it cannot independently verify physical botanical identity, uncalibrated user inputs prior to entry, or printed paper QR label cloning (`authenticity_disclaimer`).
- **Synthetic & Historical Scope:** Current retained records (`AT-PD-20261220-4C7170`, superseded `3C2BC3`, Day 16 products) use clearly labeled synthetic inputs; `19` historical pre-Anvil records remain truthfully marked `reconciliation_required` rather than fabricated.
- **Localhost Execution:** Anvil (`8545`), single-process Werkzeug dev server, in-memory rate limiters, and manual database backups suit academic review rather than public cloud production ([DEPLOYMENT_READINESS.md](../DEPLOYMENT_READINESS.md)).

### 7.3 Future Enhancements
1. **Production WSGI & Shared Caching:** Deploy behind Nginx/Caddy TLS termination with Gunicorn/Waitress workers, Redis-backed distributed rate limiting, and managed consortium EVM infrastructure.
2. **Accredited Lab API & Hardware Signatures:** Integrate signed digital Certificates of Analysis from accredited laboratories and hardware GPS/IoT logger attestations.
3. **Antivirus Scanning & Printed Label Serialization:** Add ClamAV upload scanning and physical printed packaging contrast/durability validation in pilot field trials.

---

## REFERENCES & APPENDICES

### Verified References
1. P. Uniyal, C. Singh, and Dinesh G., *"Leveraging Deep Learning and Blockchain for Enhanced Transparency and Traceability in the Indian Herbal Product Supply Chain,"* 2024 International Conference on Intelligent Systems for Cybersecurity (ISCS), 2024, DOI: `10.1109/ISCS61804.2024.10581263`.
2. Q. Yao and H. Zhang, *"Improving Agricultural Product Traceability Using Blockchain,"* Sensors, vol. 22, no. 9, 2022, DOI: `10.3390/s22093388`.
3. D. Prashar, N. Jha, S. Jha, Y. Lee, and G. P. Joshi, *"Blockchain-Based Traceability and Visibility for Agricultural Products: A Decentralized Way of Ensuring Food Safety in India,"* Sustainability, vol. 12, no. 8, 2020, DOI: `10.3390/su12083497`.
4. World Health Organization (WHO), *"WHO Guidelines on Good Agricultural and Collection Practices (GACP) for Medicinal Plants,"* Geneva, 2003.
5. M. H. Swende and N. Johnson, *"EIP-191: Signed Data Standard,"* Ethereum Improvement Proposals, 2016 (Final 2021).
6. National Institute of Standards and Technology (NIST), *"Secure Hash Standard (SHS),"* FIPS PUB 180-4; W3C, *"Web Content Accessibility Guidelines (WCAG) 2.2"*; OWASP Foundation, *"OWASP Top 10:2021"*.
7. Project Repository: `https://github.com/krithikraj199-eng/AURATRACE-.git`

### Appendix A — Quick Execution Guide
```powershell
# 1. Start persistent primary Foundry Anvil (without -Bootstrap once initialized)
powershell -ExecutionPolicy Bypass -File "blockchain\scripts\start_anvil_primary.ps1"

# 2. Initialize / verify idempotent MySQL 8.4 schema (port 3307) & botanical catalog
.\venv\Scripts\flask.exe --app run.py init-db
.\venv\Scripts\flask.exe --app run.py seed-herbs

# 3. Run Flask server & verify health
.\venv\Scripts\python.exe run.py
# Visit http://127.0.0.1:5000/health

# 4. Run full isolated automated suites (auratrace_test + EphemeralAnvilNode + Hardhat)
.\venv\Scripts\python.exe -m unittest discover -s tests -p "test_day*.py" -v
Push-Location blockchain; npx hardhat test; Pop-Location
```
