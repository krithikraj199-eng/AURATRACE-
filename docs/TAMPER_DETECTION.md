# AURA TRACE — Day 18: Controlled Data Tampering Detection & Security Demonstration

**Scope:** Isolated tamper-detection demonstrations, three-way local double-hash rewrite proof, supporting evidence audit checks, multi-ingredient lineage & inventory consistency checks, network/transaction failure classification, isolated smart-contract smoke testing, and local restart/durability recovery documentation. *(No QR code generation [Day 19] or public consumer portal [Day 20] was implemented in Day 18.)*

*(Simple English with Tanglish explanation: Off-chain MySQL database-la record-a direct-aa edit pannaalum — even database-la irukkura rendu hash-aiyum attacker mathi eludhinaalum — smart contract-la save aana SHA-256 fingerprint mathama irukkum, adhanaala immediate-aa tampering pudichidalam!)*

---

## 1. Isolation Architecture & Retained Data Safeguards

AURA TRACE enforces strict target separation between genuine retained demonstration data and Day 18 tampering demonstrations:

- **Guard Helper ([tamper_demo_service.py](file:///d:/PROJECTS/AURA%20TRACE/app/services/tamper_demo_service.py)):** `assert_isolated_tamper_target()` validates database scope (`auratrace` / `auratrace_test`), requires either `TESTING=True` or explicit synthetic prefixes (`iso_day18_` / `test_day18_`), and raises `TamperDemoGuardError` if any mutation helper targets retained demonstration batches (`AT-HB-20261207-*`), finished products (`AT-PD-20261207-*`), or stakeholder accounts (`demo_*`).
- **Isolated Contract Deployment (`deploy_isolated_demo_contract`):** Every synthetic demonstration and `tests/test_day4_web3.py` smoke transaction deploys a fresh, disposable `AuraTraceRegistry` instance rather than writing test transactions onto the active application registry (`CONTRACT_ADDRESS`).
- **Zero Production Tamper Endpoints:** No endpoint exists to alter operational MySQL tables or overwrite historical hashes. `GET /admin/integrity/demonstration` and `POST /admin/integrity/demonstration/run` (`@admin_required`, CSRF-protected) execute only on ephemeral prefixed synthetic records (`iso_day18_*`), clean up every synthetic SQL row and temporary upload file in `finally`, and leave `getTotalCounts()` on the primary contract untouched.

---

## 2. Three-Way Hash Proof & Double-Hash Rewrite Demonstration

Local database hashing alone (`collection_records.record_hash == blockchain_transactions.data_hash`) cannot stop an attacker with SQL privileges who alters **both** the operational row and both local hash columns.

AURA TRACE defeats this attack with three-way comparison ([integrity_service.py](file:///d:/PROJECTS/AURA%20TRACE/app/services/integrity_service.py)):
1. **Recalculated Canonical SHA-256:** Deterministically recomputed from persisted operational SQL columns and protected file bytes using historical schema rules (`Collection v1.0/v1.1`, `Custody v1.0`, `Processing v1.0`, `Quality v1.0/v1.1`, `Product v1.0`).
2. **Local Stored Digests:** Operational `record_hash` + `blockchain_transactions.data_hash`.
3. **Independent On-Chain Digest:** Retrieved directly from `AuraTraceRegistry.getSupplyEvent(eventUuid)` alongside receipt status, block hash, destination address, calldata decoding, `RecordHashAnchored` + domain logs, and historical signer attribution.

When an attacker updates both local hashes to match a fabricated harvest quantity (`40.000 kg -> 99.000 kg`), `operational_matches_recomputed` and `queue_matches_operational` become `True`, yet `onchain_matches_recomputed` remains `False` and verification immediately classifies the event as **`integrity_mismatch`**. *(Local DB-la irukkura ella hash-um mathinaalum, blockchain-la save aana original hash unmaiya kaatidum.)*

---

## 3. Supporting Evidence & Inventory Accounting Rules

- **Supporting File Integrity (`verify_evidence_integrity`):**
  - `processing_records.photo_sha256`, `quality_reports.certificate_sha256`, and `products.photo_sha256` detect altered disk bytes cleanly as **`evidence_mismatch`** and missing/unreadable/traversal paths as **`evidence_missing`**.
  - `collection_records` embeds `photo_sha256` directly inside the canonical collection payload (`record_hash`) without a separate disk-digest column; altering collection photo bytes changes the recalculated canonical SHA-256 and yields **`integrity_mismatch`**.
  - Traversal patterns (`../.env`), non-file paths, or symlink escapes under `uploads/` are blocked cleanly before reading bytes.
- **Inventory Consistency (`_inventory_consistency_for_batch`):**
  - Uses exact `Decimal` arithmetic verifying both `collection_records.collection_quantity == herb_batches.original_quantity` and `processed_quantity - SUM(product_ingredients.quantity_used) == remaining_quantity`.
  - Reported independently inside `inventory_consistency` so accounting drift is never conflated with smart-contract digest authenticity (MySQL remains the authoritative exact decimal stock ledger).

---

## 4. Network Outage vs. Deployment Mismatch vs. Tampering

The Integrity Alert Breakdown (`build_integrity_guidance` rendered in [_integrity_event_panel.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/components/_integrity_event_panel.html) and [integrity_demonstration.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/admin/integrity_demonstration.html)) explicitly answers five questions with accessible icons and text badges:
1. **What Was Checked:** Canonical SHA-256, stored digests, file bytes (when present), and Hardhat receipt/contract state.
2. **What Failed / Findings:** Exact failing check names or status reason.
3. **Original Anchor Availability:** Live active contract match vs. preserved pre-tamper anchor vs. node offline vs. post-restart `reconciliation_required`.
4. **Investigation Status:** Distinguishes **`Immediate Integrity Investigation Required`** (`integrity_mismatch` / `evidence_mismatch`) from **`Restore Ethereum RPC Node & Re-Verify`** (`blockchain_unavailable`) and **`Chain Reconciliation Needed (Post-Restart)`** (`reconciliation_required`).
5. **Verification Source & Honest Scope Boundary:** Distinguishes `Live Read-Only Verification` vs. `Earlier Persisted Audit Snapshot`, and explicitly notes that hash verification proves *what* changed after anchoring rather than *which database account* edited SQL rows directly.

---

## 5. Local Node Restart Recovery & Persistent Ledger Assessment

### Safe Local Recovery Procedure
When `npx hardhat node` restarts in memory during development:
1. **Do NOT overwrite historical `tx_hash` references or re-anchor retained events automatically** from current MySQL values (which could silently bless altered SQL rows!).
2. Mark historical unfindable anchors on the prior ephemeral chain as `reconciliation_required` (preserving `tx_hash`, `block_number`, `block_hash`, and `blockchain_deployments` deployment history).
3. Start Hardhat (`127.0.0.1:8545`, chain `31337`), deploy a clearly labelled **replacement deployment** via `blockchain/scripts/deploy.ts`, update `.env` `CONTRACT_ADDRESS`, record the new active row in `blockchain_deployments`, and restart Flask.
4. Confirm `/health` reports `contract_deployed: true` and `/admin/blockchain` / `/admin/integrity` distinguish preserved historical `reconciliation_required` rows from newly anchored replacement-deployment records.

### Persistence & Production Architecture Note
- **MySQL 8.4 (`127.0.0.1:3307`)** persists all operational rows, canonical hashes, and `audit_logs` across reboots on disk (InnoDB). *(True out-of-band immutability of `audit_logs` depends on MySQL user privileges blocking `UPDATE`/`DELETE` on `audit_logs` for the runtime DB user in production.)*
- **Local Hardhat Node (`127.0.0.1:8545`)** keeps blocks **in RAM only**; any OS restart wipes on-chain contract storage unless running a persistent node database or an institutional permissioned / persistent L1/L2 RPC node in deployment.

---

## 6. Automated Test Coverage ([test_day18_tamper_detection.py](file:///d:/PROJECTS/AURA%20TRACE/tests/test_day18_tamper_detection.py) & [test_day4_web3.py](file:///d:/PROJECTS/AURA%20TRACE/tests/test_day4_web3.py))

- `tests/test_day4_web3.py`: Refactored `test_03_read_only_call_and_isolated_smoke_transaction` to deploy a fresh disposable `AuraTraceRegistry` instance before running `registerAccount` + `registerHerbBatch`, ensuring regression runs leave `CONTRACT_ADDRESS` `getTotalCounts()` unchanged.
- `tests/test_day18_tamper_detection.py` (`Day18TamperDetectionTests` — 8 isolated tests):
  1. Target guard blocking `AT-HB-20261207-*`, `AT-PD-20261207-*`, `demo_*` + baseline multi-herb verification.
  2. Controlled SQL tamper & clean restore across collection quantity, coordinates, timestamps, custody handover, processing method/output, QA findings/verdict, product metadata, and ingredient allocation.
  3. Local double-hash rewrite attack caught by independent on-chain `getSupplyEvent()` digest.
  4. Supporting file evidence (`collection`, `processing`, `quality` COA PDF, `product` photo, missing COA, optional absent photo, and path traversal).
  5. Multi-ingredient lineage breaks (`from_user_id` continuity, `processing_id` FK mismatch, remaining stock accounting drift, shared source batch propagation across two finished products).
  6. Blockchain unavailability (`blockchain_unavailable`), deployment mismatch / wrong chain ID (`deployment_mismatch`), unrelated valid `tx_hash`, missing receipt (`reconciliation_required`), and signer/block mismatch.
  7. EIP-191 challenge bad-signer rejection, single-use replay rejection, expired challenge rejection, isolated contract role revocation, and Flask account suspension blocking login.
  8. Admin RBAC (`403` for Farmer), `/admin/integrity/demonstration` live showcase execution, and zero mutation verified on primary `getTotalCounts()` and retained `AT-HB-20261207-*` / `AT-PD-20261207-*` database rows.
