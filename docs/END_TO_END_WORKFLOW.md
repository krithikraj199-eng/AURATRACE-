# AURA TRACE — End-to-End Botanical Supply Chain Workflow

## 1. Architectural Summary

AURA TRACE enforces a sequential, permissioned **six-role Ayurvedic botanical provenance workflow** backed by **MySQL 8.4 LTS (`auratrace` on `127.0.0.1:3307`)**, **Python 3.11 + Flask**, **Solidity `AuraTraceRegistry` on Foundry Anvil `v1.11.0` (`127.0.0.1:8545`, `chainId 31337`)**, **Leaflet 1.9.4 + OpenStreetMap**, and **ISO-18004 PNG/SVG QR labels**.

Operational storage, exact fixed-precision inventory (`Decimal(12,3)`), and access-controlled evidence reside off-chain in MySQL and private `uploads/`, while canonical SHA-256 event hashes, custody ownership transitions, and product allocation lineage anchor on-chain via authorized EIP-191 verified wallets.

---

## 2. Stage-by-Stage Operational Lifecycle

1. **Governance & Identity Onboarding (Administrator)**
   - Stakeholders self-register via `POST /register` (always entering `approval_status = 'pending'`; administrator self-signup is strictly blocked with `403`).
   - Administrators approve pending accounts via `POST /admin/users/<id>/approve`.
   - Approved users bind Ethereum wallets via 10-minute replay-safe EIP-191 challenges (`POST /wallet/challenge` -> `POST /wallet/verify`) locked to the active contract address, chain ID, deployment block hash, and runtime bytecode hash.
   - An on-chain `Role.Administrator` executes `registerAccount(wallet, roleEnum)` before operational anchoring is permitted.

2. **Botanical Harvest & Geo-Tagged Registration (`farmer_collector`)**
   - Cultivator registers a unique batch (`AT-HB-YYYYMMDD-XXXXXX`) via `POST /farmer/batches/new` referencing the curated 10-herb catalog (`herbs`), collection type (`cultivated` or `wild_harvested`), region, coordinates, and optional EXIF-stripped JPEG/PNG photograph (`uploads/collections/`).
   - Computes canonical Collection SHA-256 (`v1.1`), queues a `BATCH_REGISTERED` record in `blockchain_transactions`, and anchors via `registerHerbBatch`.

3. **Two-Party Custody Handovers (`farmer_collector -> transporter -> processor -> manufacturer`)**
   - Transfers follow strict server-controlled state transitions (`pending` -> `received` / `disputed` / `cancelled`).
   - Only the current custodian can dispatch (`POST /custody/transfers/new`), and custody advances **only** after the intended active recipient accepts (`POST /custody/transfers/<id>/accept`).
   - Anchored via `recordCustodyTransfer`.

4. **Whole-Batch Botanical Processing (`processor`)**
   - Once accepted by the processor, the batch undergoes allowlisted whole-batch processing (`drying`, `cleaning`, `sorting`, `grinding`, `cutting`, `powdering`, `extraction`, `other`) via `POST /processor/processing/new`.
   - Enforces Decimal mass-balance rules (`output_quantity <= input_quantity`), calculates yield percentage, records moisture data and optional processing photograph, transitions batch status to `qa_pending`, and anchors `recordProcessing`.

5. **Laboratory Quality Inspection (`quality_inspector`)**
   - Quality inspectors inspect `qa_pending` batches via `POST /quality/reports/new`, recording specification references, acceptance criteria, moisture, total ash, heavy metals, foreign matter, pesticide/microbial/identity screenings, and a mandatory sanitized COA PDF/image (`uploads/certificates/`).
   - Valid `passed` reports unlock `qa_passed` eligibility for manufacturing; `failed` reports transition to `qa_failed` and permanently block manufacturing allocation.
   - Anchored via `recordQualityInspection`.

6. **Multi-Herb Formulation & Manufacturing (`manufacturer`)**
   - Manufacturers accept `qa_passed` batches (`Processor -> Manufacturer` transfer, preserving `qa_passed`) and create multi-ingredient finished products (`AT-PD-YYYYMMDD-XXXXXX`) via `POST /manufacturer/products/new`.
   - Allocates exact Decimal quantities across one or more verified source batches (`product_ingredients`), validates mass balance (`output_quantity + loss <= total_input`), preserves remaining stock for repeated multi-product batch allocations, and anchors `registerProduct`.

7. **QR Label Lifecycle & Consumer Provenance (`manufacturer` -> Public Consumer)**
   - Manufacturer generates at most **one** active cryptographic token (`ATQR-<24 hex>`) bound to `PUBLIC_BASE_URL` via `POST /manufacturer/products/<product_code>/qr/generate`.
   - PNG & SVG labels are pixel-decoded/XML-verified before persistence and enforced unique in MySQL via virtual uniqueness guard `active_product_guard`.
   - Anonymous consumers visit `/verify/qr/<token>` to inspect product specs, per-ingredient expandable 10-stage farm-to-shelf timelines, district-level Leaflet regional origin maps (wild-harvest buffered to ~22 km; exact coordinates withheld), laboratory metric summaries, and truthful read-only three-way blockchain integrity status (`verify_product_integrity`).

---

## 3. Truthful Verification Boundaries

- **Three-Way Cryptographic Check:** Recalculates canonical SHA-256 directly from live persisted operational rows and private files on disk, compares against stored `record_hash` and `blockchain_transactions.data_hash`, and verifies receipt, block hash, calldata, and decoded event logs on `AuraTraceRegistry`.
- **Informational Stages:** Non-anchored timeline steps (such as *Geo-Tagged Origin Recording* and *QR Label Generation*) display `Off-Chain Informational` / `Off-Chain Label` status rather than green blockchain verification badges.
- **Physical Trust Boundary:** Digital ledger and hash verification prove digital record and uploaded evidence consistency after anchoring; they do not independently certify physical possession, crop species DNA, GPS sensor truth, or commercial medical efficacy.
