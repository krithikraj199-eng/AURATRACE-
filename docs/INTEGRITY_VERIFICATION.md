# AURA TRACE — Blockchain Data Integrity & Lineage Verification (Day 17)

> **Concept (English + Tanglish):**  
> Day 17 gives AURA TRACE a read-only **Three-Way Integrity Verification Engine** ([integrity_service.py](file:///d:/PROJECTS/AURA%20TRACE/app/services/integrity_service.py)). Simple-ah sonna, oru event database-la `confirmed` nu status irundha mattum podhadhu — adha nambaama, ippo namma backend live-ah: **(1)** database-la irukura operational fields + disk evidence bytes vechu fresh SHA-256 re-calculate pannum, **(2)** saved local `record_hash` & `data_hash`-oda compare pannum, apram **(3)** Ethereum smart contract `getSupplyEvent(event_uuid)` + receipt logs-la irukura original immutable hash-oda independently match panni verify pannum! Adhoda multi-ingredient product lineage, inventory balance, and lab QA verdicts ellam clear-ah thani thaniya kaatum.

---

## 1. Central Read-Only Integrity Architecture

- **Service Module:** [app/services/integrity_service.py](file:///d:/PROJECTS/AURA%20TRACE/app/services/integrity_service.py) — performs read-only verification against MySQL 8.4, disk files under `uploads/`, and Web3.py contract views (`verify_operational_event_integrity`, `verify_evidence_integrity`, `verify_herb_batch_integrity`, `verify_product_integrity`, `run_admin_integrity_scan`). Never creates blockchain transactions, never mutates operational hashes, never consumes inventory, and never alters QA verdicts.
- **Database Migration (`010_integrity_verification.sql`):**
  - Extended `wallet_challenges` with `deployment_block_hash` and `runtime_bytecode_hash` so newly issued EIP-191 ownership challenges in [wallet_service.py](file:///d:/PROJECTS/AURA%20TRACE/app/services/wallet_service.py) bind to the full active deployment identity (blocking verification if a local Hardhat node restarts/redeploys even at the same address & chain ID), while preserving all prior historical challenges and records.
  - Added `integrity_verifications` (table #16) to store bounded administrative verification scan summaries separately from immutable operational tables and `blockchain_transactions`. Note: live detail endpoints always evaluate fresh state rather than displaying stale cached results as live.

---

## 2. Canonical Hash Version Compatibility & Three-Way Comparison

All historical schema versions are preserved identically without silent migration:
- **Collection (`BATCH_REGISTERED`):** `v1.0` and `v1.1` (`collection_records.hash_schema_version`)
- **Custody Transfer (`CUSTODY_TRANSFERRED`):** `v1.0` (`custody_transfers.hash_schema_version`)
- **Botanical Processing (`PROCESSING_RECORDED`):** `v1.0` (`processing_records.hash_schema_version`)
- **Laboratory Quality (`QUALITY_INSPECTED`):** `v1.0` and `v1.1` (`quality_reports.hash_schema_version`)
- **Finished Product (`PRODUCT_MANUFACTURED`):** `v1.0` (`products.hash_schema_version`)

Unknown or unsupported schema versions return `verification_error` rather than guessing.

### Three-Way Fingerprint Verification
For every operational event, three independent fingerprints are compared:
1. **Recalculated SHA-256 Digest:** Rebuilt strictly from persisted MySQL operational columns and disk evidence bytes using [hashing.py](file:///d:/PROJECTS/AURA%20TRACE/app/services/hashing.py).
2. **Stored Local Digests:** `record_hash` on the operational record + `data_hash` on `blockchain_transactions`.
3. **Independent On-Chain Proof:** Read via `getSupplyEvent(event_uuid)` alongside mined receipt validation (`receipt["status"] == 1`, contract `to` address, `live_block["hash"]`, historical signer `tx["from"]`, decoded `tx["input"]` calldata, contract-emitted `RecordHashAnchored`, and the expected domain event).

Even if both an operational row and `blockchain_transactions.data_hash` are altered locally to agree with each other, step 3 detects the tampering against the immutable on-chain digest (`integrity_mismatch`). Mismatched local hashes are never overwritten to fabricate a match.

---

## 3. Historical Event Verification & Contract Counter Semantics

- **Historical Events Do Not Compare Against `batch.latestHash`:** In `AuraTraceRegistry.sol`, `batches[key].latestHash` advances whenever custody transfers, processing, or QA inspections occur. Therefore, historical event checks validate strictly against `eventsById[_key(eventId)]` (`getSupplyEvent`), receipt logs, historical custodian/actor (`tx.from`), and monotonic `(block_number, transaction_index)` ordering — ensuring earlier `BATCH_REGISTERED` or `CUSTODY_TRANSFERRED` proofs stay `verified_match` permanently even after custody moves forward or a batch later fails QA.
- **Exact Semantics of `getTotalCounts()` vs Retained Demonstration Data:**
  - `totalBatches` increments by `+1` on every `registerHerbBatch(...)`. On the live Hardhat node (`0x5FbDB2315678afecb367f032d93F642f64180aa3`), it counts the `3` retained Day 16 demonstration herb batches **plus** smoke-test batches (`WEB3-DEMO-*`) created when `tests/test_day4_web3.py` executes against the live node.
  - `totalEvents` counts every anchored batch event (`HerbBatchRegistered` + `CustodyTransferred` + `ProcessingRecorded` + `QualityInspected` = `17` demo batch events + `WEB3-DEMO-*` events) **plus** every `registerProduct(...)` event (`+2`). Role governance calls (`registerAccount`, `revokeAccount`) emit `AccountAuthorizationUpdated` and do **not** increment `totalEvents`.
  - `totalProducts` counts `registerProduct(...)` calls (`2`: `AT-PD-20261207-B134E3` and `AT-PD-20261207-5F1DDA`), matching MySQL 1:1.

---

## 4. Supporting Evidence & Inventory Consistency

- **Protected File Evidence (`verify_evidence_integrity`):**
  - Rejects relative path traversal and symlink escapes outside `uploads/` (`evidence_missing`).
  - Re-hashes final file bytes on disk (`SHA-256`) and distinguishes: `optional_absent` (valid absence of optional photo / v1.0 QA doc), `verified` (present & matching), `evidence_missing` (required `v1.1` COA or referenced file missing/unreadable), and `evidence_mismatch` (disk bytes altered).
- **Inventory Consistency Check (Separate from Blockchain Proof):**
  - Uses exact `Decimal` arithmetic (`processed_quantity - SUM(product_ingredients.quantity_used) == remaining_quantity`):
    - **Batch A (`AT-HB-20261207-761E48`):** `35.000 kg - 20.000 kg = 15.000 kg` remaining.
    - **Batch B (`AT-HB-20261207-F5DBAE`):** `20.000 kg - 5.000 kg = 15.000 kg` remaining.
  - Explicitly notes MySQL 8.4 as the authoritative decimal stock ledger (Solidity validates quality clearance and manufacturer custody rather than exact decimal subtraction).
- **Quality Verdict vs Data Integrity:**
  - **Batch C (`AT-HB-20261207-3F21E6`)** is QA-failed (`qa_failed`) yet passes three-way data integrity (`verified_match`) because its rejected laboratory record and canonical SHA-256 fingerprint match its on-chain anchor faithfully without unlocking manufacturing. *(Data integrity na record tamper aagama irukkardhu; QA verdict passed/failed-ah adhu mathadhu.)*

---

## 5. Verification Result Classifications

| Status Code | Meaning |
| :--- | :--- |
| `verified_match` | Recalculated SHA-256, stored hashes, required evidence, and on-chain proofs match. |
| `integrity_mismatch` | Local record, queue hash, calldata, signer, or on-chain digest failed verification. |
| `evidence_missing` | Expected photograph or required laboratory certificate missing, unreadable, or unsafe path. |
| `evidence_mismatch` | Supporting file bytes differ from stored SHA-256 digest. |
| `pending_anchor` | Valid local data awaiting wallet signature / block confirmation (`pending`, `blocked_prerequisites`, `awaiting_signature`, `submitted`). |
| `blockchain_unavailable` | Ethereum RPC unreachable or timed out (never claims on-chain verification). |
| `deployment_mismatch` | Chain ID, contract address, deployment block hash, or runtime bytecode mismatches. |
| `incomplete_lineage` | Required stage missing, custody gap, chronological order issue, or ingredient lineage failure. |
| `reconciliation_required` | DB expects confirmation, but receipt is missing on the active blockchain node. |
| `verification_error` | Operational record missing or unsupported canonical schema version. |

---

## 6. Administrator Integrity Centre & Stakeholder Access Control

- **Administrator Routes ([app/routes/admin.py](file:///d:/PROJECTS/AURA%20TRACE/app/routes/admin.py), `@admin_required`):**
  - `GET /admin/integrity` — Overview KPIs, active deployment identity, product/batch quick proofs, and scan history.
  - `GET /admin/integrity/events` — Bounded paginated live event verification (`search`, `event_type`, `tx_status`).
  - `GET /admin/integrity/events/<event_uuid>` — Full three-way fingerprint report & individual check breakdown.
  - `GET /admin/integrity/batches/<batch_code>` & `GET /admin/integrity/products/<product_code>` — Full lineage & inventory reports.
  - `POST /admin/integrity/scan` — CSRF-protected bounded scan (`max 100` events) logging `INTEGRITY_SCAN_COMPLETED`, `INTEGRITY_MISMATCH_DETECTED`, or `VERIFICATION_UNAVAILABLE`.
- **Stakeholder Routes ([app/routes/integrity.py](file:///d:/PROJECTS/AURA%20TRACE/app/routes/integrity.py), `@login_required`):**
  - Ownership-restricted `Verify Integrity` endpoints: `/integrity/batches/<batch_code>`, `/integrity/transfers/<transfer_id>`, `/integrity/processing/<record_id>`, `/integrity/quality/<report_id>`, `/integrity/products/<product_code>`, and `/integrity/events/<event_uuid>`. Non-owners receive HTTP `403`.
  - Sanitized consumer verification summary (`sanitized_consumer_summary`) prepared on `verify_product_integrity` without exposing wild coordinates or personal contact details, ready for Day 20.

---

## 7. Network Failure Handling, Hardhat Restarts & Day 18 Scope

- RPC outages return `blockchain_unavailable` cleanly while still presenting local three-way & evidence diagnostics. Node resets or redeployments return `deployment_mismatch` / `reconciliation_required` without altering original `tx_hash` references.
- **Note on MetaMask Signing:** Interactive EIP-191/transaction flows in this workspace run automated tests and local Hardhat unlocked JSON-RPC accounts; manual MetaMask Chrome extension popup clicks on hardware browsers remain a manual browser-extension workflow.
- **Day 18 Extension ([TAMPER_DETECTION.md](TAMPER_DETECTION.md)):** Implemented structured five-part **Integrity Audit Breakdown** cards (`build_integrity_guidance`), strengthened `_inventory_consistency_for_batch` to check `collection_records.collection_quantity == herb_batches.original_quantity`, isolated `tests/test_day4_web3.py` smoke testing onto disposable contracts, added strictly guarded synthetic showcase routes (`/admin/integrity/demonstration`, `POST /admin/integrity/demonstration/run`), and added isolated tamper-detection regression tests ([test_day18_tamper_detection.py](file:///d:/PROJECTS/AURA%20TRACE/tests/test_day18_tamper_detection.py)). QR generation remains scheduled for **Day 19** and the public consumer portal for **Day 20**.
