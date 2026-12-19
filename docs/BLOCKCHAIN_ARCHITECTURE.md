# AURA TRACE — Blockchain Architecture (`AuraTraceRegistry.sol`)

## 1. Overview & Design Philosophy

`AuraTraceRegistry.sol` is the tamper-evident Solidity smart contract deployed on the persistent local Foundry Anvil `v1.11.0` Ethereum node (`chainId = 31337`, `http://127.0.0.1:8545`, state persisted privately via `--state` / `--preserve-historical-states`) with Hardhat 3 used for compilation, deployment scripts, and automated contract tests.
*(Idhu AURA TRACE-oda tamper-proof ledger: supply-chain event proof & SHA-256 hashes mattum blockchain-la store pannuvom; periya data ellam MySQL-la irukkum.)*

- **On-chain (Blockchain):** Unique batch/event/product identifiers, actor wallet addresses & roles, state transitions, quality approval status, timestamps, and `bytes32` SHA-256 record fingerprints.
- **Off-chain (MySQL 8.4):** Passwords, personal contact details, sensitive wild-harvest GPS coordinates, photos, detailed inventory stock numbers, and full laboratory reports.
- **No tokens / NFTs / DeFi:** Pure enterprise supply-chain traceability registry without unnecessary cryptocurrency complexity.

---

## 2. Roles & Access Control

Contract `Role` enum mirrors the 6 operational roles in MySQL `users.role`:

Role | Permissions
---|---
`Administrator` (1) | Register and revoke authorized stakeholder wallet addresses (`registerAccount`, `revokeAccount`) and append audit corrections if needed.
`FarmerCollector` (2) | Register new herb batches (`registerHerbBatch`), transfer batches while holding custody.
`Transporter` (3) | Receive and forward custody (`recordCustodyTransfer`) while holding custody.
`Processor` (4) | Record processing steps (`recordProcessing`) and transfer custody while holding custody.
`QualityInspector` (5) | Approve or reject batches (`recordQualityInspection`).
`Manufacturer` (6) | Register finished products referencing quality-approved source batches (`registerProduct`).
Public Consumer | **No registration required.** Anyone can call all `view` verification and history retrieval functions.

### Active MySQL-to-Blockchain Account Governance (Implemented Day 15)
- Platform web approval (`users.approval_status = 'approved'`) and on-chain authorization remain strictly separated: stakeholders link and verify their own Ethereum wallet via 10-minute one-time EIP-191 `personal_sign` challenges at `/wallet`, and Administrators explicitly govern `registerAccount` / `revokeAccount` via `/admin/blockchain/wallets`.
- Pre-submission verification (`app/services/blockchain_service.py`) recomputes canonical SHA-256 and private evidence file digests, checks dependency ordering and historical actor attribution, simulates contract execution, decodes emitted receipts, and provides reconciliation recovery (`reconcile_blockchain_event`). See [BLOCKCHAIN_INTEGRATION.md](BLOCKCHAIN_INTEGRATION.md).

---

## 3. Supply Chain State Transitions & Corrections

```text
[Collected] --(CustodyTransferred)--> [InTransit] --(recordProcessing)--> [Processing]
     \                                                                       /
      +-------------------(recordQualityInspection)-------------------------+
                                       |
                        +--------------+--------------+
                        v                             v
              QualityState.Approved         QualityState.Rejected
                        |                     (Blocked from processing
                        v                      & manufacturing)
             [Manufactured] (supports multiple approved source batches)
```

- **Custody Rule:** Only `batch.currentCustodian` can call `recordCustodyTransfer`, and `toCustodian` must be an active authorized account (`!= address(0)` and `!= msg.sender`).
- **Quality Gate:** `registerProduct` checks every `sourceBatchId` in `sourceBatchIds[]` and reverts (`BatchNotQualityApproved`) if any batch is `Pending` or `Rejected`.
- **Append-Only Corrections (No Silent Overwrites):** Historical `SupplyEvent` entries are immutable. Legitimate data corrections use `appendCorrectionEvent(batchId, eventId, correctedEventId, newDataHash, reason)`, which preserves the original event intact and appends a new linked correction event.
- **Stock Disclaimer:** Detailed physical weights (`original_quantity`, `processed_quantity`, `remaining_quantity`) remain in MySQL 8.4; the blockchain validates state transitions and integrity hashes rather than physical stock balances.

---

## 4. Contract Functions & Events

### Write Functions (State-Changing)
- `registerAccount(address account, Role role)` — Admin registers/authorizes an actor wallet.
- `revokeAccount(address account)` — Admin revokes authorization (blocks revoking primary admin).
- `registerHerbBatch(batchId, eventId, herbCode, dataHash)` — Collector creates batch + initial event.
- `recordCustodyTransfer(batchId, eventId, toCustodian, dataHash, note)` — Current custodian hands off custody.
- `recordProcessing(batchId, eventId, processType, dataHash, note)` — Custodian `Processor` records processing.
- `recordQualityInspection(batchId, eventId, approved, dataHash, note)` — `QualityInspector` records pass/fail.
- `registerProduct(productId, eventId, sourceBatchIds[], dataHash)` — `Manufacturer` links 1+ approved batches.
- `appendCorrectionEvent(batchId, eventId, correctedEventId, newDataHash, reason)` — Appends an immutable correction.

### Read-Only Public Verification Functions (`view`)
- `getAccountRole(address account)`
- `getBatch(string batchId)`
- `getBatchEventIds(string batchId)` & `getBatchEventCount(string batchId)`
- `getSupplyEvent(string eventId)` *(named `getSupplyEvent` to avoid `ethers` v6 `.getEvent()` helper collision)*
- `getProduct(string productId)` & `getBatchProductIds(string batchId)`
- `verifyBatchLatestHash(string batchId, bytes32 candidateHash)`
- `verifyEventHash(string eventId, bytes32 candidateHash)`
- `verifyProductHash(string productId, bytes32 candidateHash)`
- `getTotalCounts()`

### Solidity Events
- `AccountAuthorizationUpdated`
- `HerbBatchRegistered`
- `CustodyTransferred`
- `ProcessingRecorded`
- `QualityInspected`
- `ProductRegistered`
- `RecordHashAnchored`

---

## 5. Canonical SHA-256 Hashing & Integrity Strategy

> **SHA-256 vs Keccak-256:** Python computes record fingerprints using **SHA-256** (`hashlib.sha256(...).digest()`, 32 bytes stored in Solidity `bytes32`). Solidity uses Ethereum's **Keccak-256** internally only for string-to-mapping key hashing (`keccak256(bytes(id))`). These are distinct cryptographic hash functions and are never mixed. *(Python-la create panra SHA-256 fingerprint-ah exact 32 bytes-ah `bytes32`-la store panrom; Solidity mapping keys-ku mattum Keccak-256 use aagum.)*

### Canonical Serialization Rules (`app/services/hashing.py` & Future Solidity Integration)
1. **Encoding & Version:** Supports collection canonical versions `"1.0"` & `"1.1"` (`collection_records.hash_schema_version`), Day 11 custody transfer version `"1.0"` (`custody_transfers.hash_schema_version`, `event_type = "CUSTODY_TRANSFERRED"`), Day 12 processing version `"1.0"` (`processing_records.hash_schema_version`, `event_type = "PROCESSING_RECORDED"`), Day 13–14 quality inspection versions `"1.0"` & `"1.1"` (`quality_reports.hash_schema_version`, `event_type = "QUALITY_INSPECTED"`), and Day 14 finished product manufacturing version `"1.0"` (`products.hash_schema_version`, `event_type = "PRODUCT_MANUFACTURED"`), using strict UTF-8 compact JSON serialized with sorted keys (`json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)`).
2. **Field Ordering & Pending Orchestration:** Guaranteed by `sort_keys=True` across top-level keys (`actor_id`, `batch_code`, `event_type`, `event_uuid`, `payload`, `schema_version`, `timestamp_utc`) and nested payload keys (including sorted-by-`(batch_id, batch_code)` `ingredients[]` arrays on `PRODUCT_MANUFACTURED`). Custody, processing, quality inspection, and manufactured product records queue `pending` `blockchain_transactions` entries until Day 15–16 stakeholder wallet mapping and ordered on-chain execution (**Collection &rarr; Custody &rarr; Processing &rarr; Quality Inspection &rarr; Manufacturer Custody &rarr; Product Registration**). Note that `AuraTraceRegistry.sol::registerProduct` enforces multi-batch `QualityState.Approved` and unique `sourceBatchIds[]`, while fine-grained `remaining_quantity` stock balances and `current_custodian_id` checks remain enforced in MySQL 8.4.
3. **Decimal Quantities & Coordinates:** Formatted as fixed decimal strings (`"50.000"` for `DECIMAL(12, 3)` quantities; `"11.6854000"` for `DECIMAL(10, 7)` coordinates, never IEEE floats).
4. **Timestamps:** UTC ISO-8601 ending in `Z` (e.g., `"2026-12-06T09:30:00Z"`).
5. **Event Identifiers:** UUIDv4 string (`blockchain_transactions.event_uuid`) matching `eventId` on-chain (`pending` until authorized wallet submission in Days 15–16).
6. **File Hash References:** Sanitized EXIF-stripped collection photographs are hashed off-chain (`photo_sha256` hex string included in canonical JSON) rather than storing images on-chain.

---

## 6. Commands & Local Node Restart Procedure

All Hardhat commands run inside `D:\PROJECTS\AURA TRACE\blockchain`:

- **Compile contracts:** `npx hardhat compile`
- **Run smart contract tests:** `npx hardhat test`
- **Start local Ethereum node (port 8545):** `npx hardhat node --port 8545`
- **Deploy to localhost:** `npx hardhat run scripts/deploy.ts --network localhost`

### Handling Local Hardhat Node Restarts & Stale Addresses
- Hardhat's local node (`127.0.0.1:8545`) keeps state **in memory**. Restarting it resets the chain back to block `0` and wipes deployed contracts. *(Hardhat node restart panna in-memory blockchain reset aagidum, adhanaala contract thirumba deploy pannanum.)*
- **Stale Address Detection:** `app/blockchain.py` (`verify_contract_bytecode` and `check_blockchain_health`) calls `w3.eth.get_code(CONTRACT_ADDRESS)`. If `len(code) == 0`, `/health` and `get_registry_contract()` immediately report `contract_deployed: False` instead of silently calling an empty address.
- **Repeatable Redeployment:**
  1. Start `npx hardhat node --port 8545`.
  2. Run `npx hardhat run scripts/deploy.ts --network localhost`.
  3. Update `CONTRACT_ADDRESS` in `.env` with the newly printed address (keeping `app/contracts/AuraTraceRegistry.abi.json` and `app/contracts/deployment.json` synced).
  4. Verify `GET /health` shows `contract_deployed: true` and `/admin/blockchain` shows `reset_detected: false`. See [BLOCKCHAIN_RECORDING.md](BLOCKCHAIN_RECORDING.md), [INTEGRITY_VERIFICATION.md](INTEGRITY_VERIFICATION.md), and [TAMPER_DETECTION.md](TAMPER_DETECTION.md) for verified Day 16–18 on-chain recording, three-way integrity verification, counter isolation, and post-restart recovery rules.
