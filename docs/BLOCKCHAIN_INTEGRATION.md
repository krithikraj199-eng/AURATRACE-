# AURA TRACE — Flask-to-Blockchain Integration & Stakeholder Wallet Governance (Day 15)

> **Concept (English + Tanglish):**  
> Day 15 connects our Flask/MySQL supply chain backend directly with the `AuraTraceRegistry.sol` Ethereum smart contract. Simple-ah sonna, ippo ovvoru approved stakeholder-um avunga own Ethereum wallet-ku EIP-191 signature moolama ownership prove pannalam (`personal_sign`), adhukkapram Admin explicit-ah `registerAccount` panni role kudupaaru! Private keys eppovume server-la save panna maattom; ella events-um dependency order, SHA-256 integrity, and historical actor attribution check pannitu dhaan on-chain anchor aagum.

---

## 1. Three-Layer Security Separation

AURA TRACE strictly enforces three independent authorization layers so web access never silently grants blockchain authority:

| Layer | Governed State | Mechanism | Private Keys on Server? |
| :--- | :--- | :--- | :--- |
| **1. Platform Web Access** | `users.approval_status = 'approved'` & `is_active = 1` | Admin web review (`approve_stakeholder`) | Never |
| **2. Wallet Ownership Proof** | `users.wallet_ownership_verified = 1`, `wallet_governance_state = 'ownership_verified'` | 10-min one-time EIP-191 `personal_sign` (`verify_wallet_challenge`) | Never |
| **3. Smart Contract Role Authorization** | `users.onchain_role_authorized = 1`, `wallet_governance_state = 'role_authorized'` | Explicit Admin `registerAccount(wallet, role)` / `revokeAccount(wallet)` | Never |

- **Wallet State Lifecycle:** `unlinked` &rarr; `linked_unverified` &rarr; `ownership_verified` &rarr; `role_pending` &rarr; `role_authorized` (or `revocation_pending` on account suspension &rarr; `revoked_or_mismatched`).
- **Automatic Suspension Flag:** When an Admin suspends a stakeholder in `admin_service.py::suspend_stakeholder`, any on-chain authorized wallet automatically transitions to `revocation_pending` inside the same atomic SQL transaction (`mark_revocation_pending_on_suspend_tx`) so unresolved on-chain revocation stays clearly visible until `revokeAccount` is confirmed.

---

## 2. Smart Contract Compatibility Updates (`AuraTraceRegistry.sol`)

Day 14 identified on-chain compatibility gaps that Day 15 resolves cleanly in `blockchain/contracts/AuraTraceRegistry.sol` while preserving all read verification endpoints:

1. **Strict Manufacturer Custody Check in `registerProduct`:** Added `if (batch.currentCustodian != msg.sender) revert UnauthorizedCustodian(msg.sender, batch.currentCustodian);` per source ingredient batch.
2. **Repeated Partial-Batch Reuse & Reverse Lineage:** Added `mapping(bytes32 => string[]) private batchProductIds`, event `BatchAllocatedToProduct`, and `getBatchProductIds(string batchId)`. Multiple finished products (`PROD-PART-A`, `PROD-PART-B`) can legally anchor from remaining approved quantity of the same batch while MySQL `herb_batches.remaining_quantity` remains the authoritative decimal ledger.

---

## 3. Database Migration (`009_blockchain_integration.sql`)

Applied idempotently via `flask --app run.py init-db` (`app/db.py`, synced to `database/schema.sql`):

- **`users` Extensions:** `wallet_ownership_verified`, `wallet_verified_at`, `wallet_governance_state`, `onchain_role_name`, `onchain_role_authorized`, `onchain_role_tx_hash`, `onchain_role_block_number`, `onchain_role_synced_at`, `wallet_notes`, and `UNIQUE KEY uq_users_wallet_address (wallet_address)`.
- **`wallet_challenges`:** Stores unpredictable cryptographic nonces (`secrets.token_hex(24)`), EIP-191 canonical challenge text bound to `(user_id, wallet_address, chain_id, contract_address)`, `10m` expiry (`expires_at`), single-use `status` (`pending`, `verified`, `expired`, `cancelled`), and `signature_sha256` (zero raw keys).
- **`blockchain_deployments`:** Tracks verified contract address, chain ID, `deployment_block_hash`, `runtime_bytecode_hash`, `abi_sha256`, and `reset_detected` alerts when Hardhat restarts or contract state changes.
- **`wallet_governance_events`:** Immutable audit history of wallet links, verifications, `registerAccount` / `revokeAccount` submissions, confirmations, unlinks, and role mismatches.
- **`blockchain_transactions` Lifecycle Extension:** Widened `tx_status` to `('pending', 'blocked_prerequisites', 'awaiting_signature', 'submitted', 'confirmed', 'failed', 'reconciliation_required')` plus `target_function`, `signer_user_id`, `signer_address`, `unsigned_payload_json`, `integrity_verified`, `block_hash`, `gas_used`, `nonce_used`, `receipt_json`, `chain_id`, `deployment_block_hash`, `submitted_at`, `reconciled_at`, and `retry_count`.

---

## 4. Event Mapping, Privacy & Integrity (`app/services/blockchain_service.py`)

| Operational Event (`blockchain_transactions.event_type`) | Smart Contract Call | Historical Responsible Signer | Privacy Filter (Never Sent On-Chain) |
| :--- | :--- | :--- | :--- |
| `BATCH_REGISTERED` | `registerHerbBatch` | `collection_records.collector_id` | GPS lat/lng, farmer contact details, local image paths |
| `CUSTODY_TRANSFERRED` | `recordCustodyTransfer` | `custody_transfers.from_user_id` | Vehicle plate, handover GPS coords, remarks/phone |
| `PROCESSING_RECORDED` | `recordProcessing` | `processing_records.processor_id` | Facility remarks, photos, moisture percentages |
| `QUALITY_INSPECTED` | `recordQualityInspection` | `quality_reports.inspector_id` | Individual lab numeric readings & private PDF paths |
| `PRODUCT_MANUFACTURED` | `registerProduct` | `products.manufacturer_id` | Detailed formulation notes, package counts, photo paths |

### Pre-Submission Integrity & Dependency Gates
1. **Re-Hash & Disk Evidence Check (`verify_event_record_integrity`):** Reconstructs canonical JSON (`app/services/hashing.py`) and checks any linked file under `uploads/` (`photo_path` / `certificate_path` SHA-256). Any mismatch immediately blocks anchoring (`failed`) **without overwriting** stored hashes.
2. **Chronological & Custody Dependencies (`evaluate_event_prerequisites`):** Verifies prior batch events are `confirmed` in order (`BATCH_REGISTERED` &rarr; `CUSTODY_TRANSFERRED` &rarr; `PROCESSING_RECORDED` &rarr; `QUALITY_INSPECTED` &rarr; `PRODUCT_MANUFACTURED`), checks live `getBatch(...).currentCustodian` & `qualityState`, and verifies active verified wallets for both initiator and recipient.
3. **Simulation & Reconciliation (`prepare_blockchain_event_tx`, `submit_or_confirm_blockchain_event`, `reconcile_blockchain_event`):** Simulates via `.call({"from": signer})` + `.estimate_gas` before returning JSON-safe `unsigned_tx` for EIP-1193 browser signing (`app/static/js/wallet_web3.js`) or pre-signed raw tx broadcast. If confirmation is interrupted after broadcast, `reconcile_blockchain_event` checks `tx_hash` receipts and `verifyEventHash(eventUuid, dataHash)` so already-mined events recover cleanly to `confirmed` without duplicate submission.

---

## 5. Stakeholder & Administrator Endpoints

- **Stakeholder Wallet Portal (`app/routes/wallet.py`, `@login_required`):**
  - `GET /wallet` — View bound wallet state, active challenge, on-chain role status, governance history, and personal event queue.
  - `POST /wallet/challenge` — Bind checksummed wallet (rejecting zero/invalid/duplicate addresses) and issue 10-minute challenge.
  - `POST /wallet/verify` — Verify EIP-191 signature (`MetaMask` `personal_sign` or manual hex input).
  - `POST /wallet/sync` & `POST /wallet/unlink` — Read live `getAccountRole` or unlink wallet safely.
  - `POST /wallet/events/<event_uuid>/prepare` & `POST /wallet/events/<event_uuid>/confirm` — Prepare and anchor events assigned to the logged-in historical signer.
- **Administrator Governance Console (`app/routes/admin.py`, `@admin_required`):**
  - `GET /admin/blockchain` — Deployment verification identity, reset alerts, wallet counts, and event pipeline counts.
  - `GET /admin/blockchain/wallets` — Filterable stakeholder wallet governance queue, `Sync`, `Authorize (MetaMask)`, and `Revoke (MetaMask)`.
  - `POST /admin/blockchain/wallets/<id>/authorize`, `/revoke`, `/sync`, and `POST /admin/blockchain/governance/<gov_uuid>/confirm`.
  - `GET /admin/blockchain/events` & `GET /admin/blockchain/events/<event_uuid>` — Inspect integrity/dependency blockers, simulate, prepare, confirm, or reconcile (extended in Day 16 with `Scan Chain Receipts` and unified search/status chips).
  - See [BLOCKCHAIN_RECORDING.md](BLOCKCHAIN_RECORDING.md) for the Day 16 14-point receipt verification, client error handling, reconciliation, and end-to-end live transaction evidence.
  - See [INTEGRITY_VERIFICATION.md](INTEGRITY_VERIFICATION.md) and [TAMPER_DETECTION.md](TAMPER_DETECTION.md) for Day 17–18 three-way SHA-256 verification, full deployment-bound EIP-191 challenges (`deployment_block_hash`, `runtime_bytecode_hash`), product lineage verification, and isolated tamper-detection testing.
