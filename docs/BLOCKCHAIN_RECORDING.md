# AURA TRACE — Actual On-Chain Supply Chain Event Recording & Verification (Day 16)

> **Concept (English + Tanglish):**  
> Day 16 moves AURA TRACE from transaction preparation into complete, verified end-to-end Ethereum blockchain anchoring on the local Hardhat network (`chainId: 31337`). Simple-ah sonna, ippo Farmer harvest registration-la irundhu Transporter handover, Processor yield tracking, Quality Inspector lab pass/fail, and Manufacturer multi-herb product creation varaikkum ella operational events-um genuine MetaMask/Web3 transactions moolama smart contract-la record aagudhu. Backend 14-point receipt verification check pannitu dhaan `confirmed` mark pannum — dummy hashes or unrelated contract receipts strictly rejected!

---

## 1. Active Network & Contract Deployment Identity

- **Network:** Local Hardhat JSON-RPC (`http://127.0.0.1:8545`, `chainId: 31337`)
- **Active Registry Contract (`app/contracts/deployment.json`):** `0x5FbDB2315678afecb367f032d93F642f64180aa3`
- **Deployment Block Hash:** `0x17f7a3bdfb47d233184289266d94ccb65a65ed9cd9ec43cfc757c9c301fb750b`
- **Runtime Bytecode SHA-256:** `fe3f287dc6c3c8206f753dc8f352311da1ffd56c3fa52756979ace0bdd7e7d8b`
- **Contract ABI SHA-256:** `c1dd9418d587fcb14aa19d0ea45741e74b1df815839b5334c992ae1579f2fa53`
- **Deployment Health:** Verified via `blockchain_deployments` (`reset_detected = 0`) and `/health`.
- **Challenge Binding Guard (`app/services/wallet_service.py`):** `verify_wallet_challenge` re-validates that the active `chain_id` and `contract_address` still match the values recorded when the EIP-191 challenge was issued (`HTTP 409` if the node reset or deployment changed).

---

## 2. Strict 14-Point Receipt & On-Chain State Verification

Every mined confirmation submitted through `/wallet/events/<uuid>/confirm` or `/admin/blockchain/events/<uuid>/confirm` passes through `_verify_mined_transaction_and_state` (`app/services/blockchain_service.py`) inside a `SELECT ... FOR UPDATE` database lock:

1. **Active Deployment Check:** Confirms the node is reachable, runtime bytecode matches, and no unacknowledged node reset occurred (`assert_blockchain_ready`).
2. **Valid 32-Byte Transaction Hash:** Normalizes and checks `0x` + 64 hex characters (`normalize_tx_hash`).
3. **Network Chain ID Verification:** Confirms `w3.eth.chain_id` matches the configured `CHAIN_ID` (`31337`).
4. **Mined Receipt Retrieval:** Fetches receipt via `w3.eth.get_transaction_receipt(tx_hash)` (`HTTP 409` if still pending/missing).
5. **Transaction Status Check:** Rejects any reverted transaction (`receipt["status"] != 1`).
6. **Transaction Object & Contract Destination Check:** Fetches `w3.eth.get_transaction(tx_hash)` and strictly asserts BOTH `tx["to"]` AND `receipt["to"]` equal the active `contract_address` (blocking receipts from unrelated contracts even if they share the same ABI event names).
7. **Live Block Hash Confirmation:** Reads `w3.eth.get_block(receipt["blockNumber"])["hash"]` and confirms it matches `receipt["blockHash"]`.
8. **Expected Signer Match:** Strictly requires `tx["from"]` to equal the normalized `expected_signer` (the historical operational actor or authorized admin for governance).
9. **Prepared Calldata Match:** Compares actual `tx["input"]` against the stored `unsigned_payload_json["data"]` produced by `prepare_blockchain_event_tx` (prevents calldata substitution).
10. **ABI Function & Argument Decode:** Decodes `tx["input"]` via `contract.decode_function_input(...)` and validates expected function name and primary identifiers (`batchId`/`productId`, `eventId`, `dataHash`, and `toCustodian` / `approved` / `sourceBatchIds`).
11. **Contract-Originated Anchor Event (`RecordHashAnchored`):** Uses `decode_registry_receipt` (`app/blockchain.py`) with emitting `"address"` verification so spoofed logs from alien contracts are ignored, requiring `RecordHashAnchored(entityId, eventId, dataHash)` matching `event_uuid` and `data_hash`.
12. **Domain-Specific Event Emission:** Requires the exact mapped domain Solidity log (`EVENT_EXPECTED_LOG_MAP`: `HerbBatchRegistered`, `CustodyTransferred`, `ProcessingRecorded`, `QualityInspected`, or `ProductRegistered`) emitted by the active contract.
13. **On-Chain State Read-Backs:** Queries read-only view functions on `AuraTraceRegistry.sol`:
    - `verifyEventHash(event_uuid, expected_bytes32) == True`
    - For batches: `getBatch(batch_code)` confirms `exists == True`, expected `currentCustodian`, and `qualityState` (`Pending`, `Approved`, or `Rejected`).
    - For products: `getProduct(product_code)` confirms `exists == True`, `manufacturer == expected_signer`, `dataHash`, and `getBatchProductIds(source_batch)` includes `product_code` for every ingredient batch.
14. **Pre-Commit Canonical Hash & Evidence Gate:** Preserves existing pre-submission `verify_event_record_integrity` verification (`v1.0` and `v1.1` schemas preserved without mutation) and chronological prerequisites (`evaluate_event_prerequisites`).

---

## 3. Idempotency, Concurrency, Client Errors & Reconciliation

- **Row Locking & Idempotent Re-Confirmation:** `prepare_blockchain_event_tx`, `_finalize_confirmed_receipt`, and `submit_or_confirm_blockchain_event` acquire `SELECT ... FOR UPDATE` on the target `blockchain_transactions` row. Re-submitting the **exact same confirmed `tx_hash`** returns cleanly (`already_confirmed: True`, `HTTP 200`) rather than failing or duplicating writes; submitting a **different** `tx_hash` for an already-confirmed event is strictly rejected (`HTTP 409`).
- **EIP-1193 Client Wallet Error Handling (`/wallet/events/<uuid>/client-error` & `/admin/blockchain/events/<uuid>/client-error`):**
  - **User Rejected Signature (`code 4001`):** Treated as a harmless cancellation (`tx_status = 'awaiting_signature'`, preserving prepared state for clean retry). *(User MetaMask-la Reject press panna `failed` aagama cleanly `awaiting_signature`-la irukkum.)*
  - **Other RPC / Signing Errors:** Persists sanitized diagnostic error context without exposing secrets or raw payloads, keeping safe retry available once prerequisites remain satisfied.
- **Chain Reconciliation & Full Receipt Audit (`reconcile_blockchain_event` & `scan_confirmed_transactions_against_chain`):**
  - Recovers `submitted`, `failed`, or `reconciliation_required` rows when an already-mined valid `tx_hash` passes all 14 receipt/state checks.
  - Admin **Scan Chain Receipts** (`POST /admin/blockchain/scan-receipts`) audits confirmed records scoped strictly to the active `contract_address` against the live blockchain node, flagging missing receipts, hash mismatches, or node resets as `reconciliation_required`.

---

## 4. Web Suspension vs On-Chain Revocation

- Suspending a stakeholder web account via `suspend_stakeholder` immediately terminates Flask web access (`session_version` bump + `is_active = 0`) and marks any authorized wallet as `revocation_pending` inside the same database transaction.
- Administrators complete smart-contract revocation from `/admin/blockchain/wallets` via `revokeAccount(walletAddress)` (`POST /admin/blockchain/wallets/<id>/revoke` + `/governance/<gov_uuid>/confirm`).
- Live `getAccountRole(wallet)` returns `Role.None` (`authorized = False`) immediately, preventing future on-chain submissions while **preserving all historical confirmed events** (`verifyEventHash` remains `True`).

---

## 5. Dashboard & UI Enhancements (Days 16)

- **Stakeholder Wallet Portal ([wallet/index.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/wallet/index.html)) & [wallet_web3.js](file:///d:/PROJECTS/AURA%20TRACE/app/static/js/wallet_web3.js):**
  - Displays personal event anchor queue with canonical SHA-256 integrity pills, dependency blocker details, prepared calldata badges, confirmed `tx_hash` & `block_number`, disabled signing actions when blocked, `accountsChanged`/`chainChanged` listeners, and MetaMask `4001` cancellation handling.
- **Admin Governance & Diagnostics ([admin/blockchain_overview.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/admin/blockchain_overview.html), [admin/blockchain_events.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/admin/blockchain_events.html)):**
  - Added unified `search` across `batch_code`, `event_uuid`, and `tx_hash`, quick-filter status chips across all lifecycle states, pagination, and one-click `Scan Chain Receipts`.
- **5 Operational Role Dashboards ([dashboard_macros.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/components/dashboard_macros.html), [dashboard_service.py](file:///d:/PROJECTS/AURA%20TRACE/app/services/dashboard_service.py)):**
  - Upgraded `tx_status_pill(tx_status, tx_hash=None, block_number=None)` and surfaced live confirmed transaction hashes and block numbers across Farmer (`farmer.html`), Transporter (`transporter.html`), Processor (`processor.html`), Quality Inspector (`quality_inspector.html`), and Manufacturer (`manufacturer.html`).

---

## 6. Retained Live Demonstration Supply Chain & Transaction Evidence

Zero private keys are stored anywhere in the project or database. All 6 demonstration accounts (`demo_*@auratrace.demo`) use unlocked Hardhat local RPC dev accounts (`accounts[0..5]`), completed EIP-191 ownership challenges, and were explicitly authorized on `0x5FbDB2315678afecb367f032d93F642f64180aa3`.

### A. On-Chain Role Governance Authorizations (`registerAccount`)

| Stakeholder Role | Wallet Address | Tx Hash | Block |
| :--- | :--- | :--- | :--- |
| `farmer_collector` | `0x70997970C51812dc3A010C7d01b50e0d17dc79C8` | `0x72f960c1f76aa9e676dc416a282da42316bf3a71cdbfcdd14d25eb9cbd67b347` | `226` |
| `transporter` | `0x3C44CdDdB6a900fa2b585dd299e03d12FA4293BC` | `0x22329a79a4cf700c8a31ef5319553886fb0f8ae15d477a6d6a708b3731c1861a` | `227` |
| `processor` | `0x90F79bf6EB2c4f870365E785982E1f101E93b906` | `0xa84e69cc527f7e80054aebc02ac0f1374b1f454e9e2cf4b137e6f938b77138a8` | `228` |
| `quality_inspector` | `0x15d34AAf54267DB7D7c367839AAf71A00a2C6A65` | `0x8093239883062e7d84d38951868f7c0f20302026061d1bacf8933ed093cfb276` | `229` |
| `manufacturer` | `0x9965507D1a55bcC2695C58ba16FB37d819B0A4dc` | `0x53870bde36ceda231b709445a71fe6e06c215bbfb21f32eb78bcd267c498c044` | `230` |

### B. 19 Confirmed Operational Supply Chain Anchors (`blocks 231..249`)

- **Batch A (`AT-HB-20261207-761E48`, Ashwagandha):** `50.000 kg` harvested &rarr; `35.000 kg` processed &rarr; `qa_passed` &rarr; `15.000 kg` remaining after 10 kg in Product 1 + 10 kg repeated use in Product 2.
- **Batch B (`AT-HB-20261207-F5DBAE`, Tulsi):** `25.000 kg` harvested &rarr; `20.000 kg` processed &rarr; `qa_passed` &rarr; `15.000 kg` remaining after 5 kg in Product 1.
- **Batch C (`AT-HB-20261207-3F21E6`, Brahmi):** `10.000 kg` harvested &rarr; `8.000 kg` processed &rarr; `qa_failed` (on-chain `QualityState.Rejected`, excluded from manufacturing; `8.000 kg` remaining).
- **Product 1 (`AT-PD-20261207-B134E3`):** 10 kg Batch A + 5 kg Batch B &rarr; `14.500 kg` output (`0.500 kg` loss).
- **Product 2 (`AT-PD-20261207-5F1DDA`):** Repeated 10 kg Batch A allocation &rarr; `9.800 kg` output (`0.200 kg` loss); `getBatchProductIds("AT-HB-20261207-761E48")` returns `["AT-PD-20261207-B134E3", "AT-PD-20261207-5F1DDA"]`.

| # | Event Type | Entity Code | Event UUID | Signer | Tx Hash | Block |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `BATCH_REGISTERED` | `AT-HB-20261207-761E48` | `b07d7fcd-2e28-4467-8ad8-ec679ae2be99` | `0x7099...79C8` | `0x22cb034f2582cb9bb506fc32441f84170b9b282c65dd745dd2ebb897630b74fb` | `231` |
| 2 | `CUSTODY_TRANSFERRED` | `AT-HB-20261207-761E48` | `2d02aa8a-88ff-483f-965f-68b04f6a8dae` | `0x7099...79C8` | `0xc299612f4bec7da05a30958565e4acd660b70ef64d4d3a90dabda4cd568fe433` | `232` |
| 3 | `CUSTODY_TRANSFERRED` | `AT-HB-20261207-761E48` | `095e7474-efd0-43e5-8a6a-024d908679c9` | `0x3C44...93BC` | `0x939002f113a71932842229ea8c9f4be5920cd9ac6d70feab7f40dc56577117c4` | `233` |
| 4 | `PROCESSING_RECORDED` | `AT-HB-20261207-761E48` | `1654cd1f-e10b-471c-9f8d-aa5bb2815506` | `0x90F7...b906` | `0xea418abffb297346500a0f26ac57f545861c0f001da7e72cec4d2f441131af72` | `234` |
| 5 | `QUALITY_INSPECTED` | `AT-HB-20261207-761E48` | `550e562a-91bc-456b-8954-237b4fb9cc87` | `0x15d3...6A65` | `0xfeee735e20156a76ce0b195231569b992da5731f7854bfd1b2ff46d3af5c9450` | `235` |
| 6 | `CUSTODY_TRANSFERRED` | `AT-HB-20261207-761E48` | `4204a941-ac74-4dab-a093-060c71399f30` | `0x90F7...b906` | `0x331c05bda5a4ce4e5a5b658b327516ff80935c9266157257cabd730aa41f8d7a` | `236` |
| 7 | `BATCH_REGISTERED` | `AT-HB-20261207-F5DBAE` | `5e514470-0d34-4e25-89bf-74bd989fb371` | `0x7099...79C8` | `0x1ac64b0f0e86386dfb87a992f412b48eab9bd56caaea54980d76e71261a437d1` | `237` |
| 8 | `CUSTODY_TRANSFERRED` | `AT-HB-20261207-F5DBAE` | `2f92f7de-cac9-467d-a6aa-b8ab92f69a4b` | `0x7099...79C8` | `0x2be4f13625ff02b53c68aa55e4484bac9d627fd5948803fb06877797a8a44985` | `238` |
| 9 | `CUSTODY_TRANSFERRED` | `AT-HB-20261207-F5DBAE` | `2ebd1be9-63ce-41d1-ba37-8533c3f53989` | `0x3C44...93BC` | `0x410fc394ec1eaf6b3f6fd550d552a5510c75567ee50e2dda458436df4d781d91` | `239` |
| 10 | `PROCESSING_RECORDED` | `AT-HB-20261207-F5DBAE` | `87063ee1-a0fe-45c1-89d7-124515f1802f` | `0x90F7...b906` | `0x641ff4a1eb94d516f3dd6aa3cdbf952edaf58d5d8d73b10d1665dbec3b69f803` | `240` |
| 11 | `QUALITY_INSPECTED` | `AT-HB-20261207-F5DBAE` | `9878c3c6-4431-43b1-950f-53b59ea4eee9` | `0x15d3...6A65` | `0xa3fd52be8f221a1ef279ae5563ccae2c5220c01fa47ec8e2beadf2bea9aa6cba` | `241` |
| 12 | `CUSTODY_TRANSFERRED` | `AT-HB-20261207-F5DBAE` | `94835721-3299-45f7-a7e7-51ce050e7c37` | `0x90F7...b906` | `0x3ef024a17afe44a7e618a34d2b63e7c2fb6e4f0d4cb519dbc7a6f1d0307841ac` | `242` |
| 13 | `BATCH_REGISTERED` | `AT-HB-20261207-3F21E6` | `1dc606a3-d5f2-4ca3-a37b-4084adc91254` | `0x7099...79C8` | `0x20c6b7ac790c4382c32362f2bb7a22796392f177e468c270be426d9526b8ce08` | `243` |
| 14 | `CUSTODY_TRANSFERRED` | `AT-HB-20261207-3F21E6` | `4e938e90-d38c-492f-b9ca-f7e4a6306cee` | `0x7099...79C8` | `0x27e375432774bbb20767683ad1f52954573c5d4ec17a4199c532a3eda547c599` | `244` |
| 15 | `CUSTODY_TRANSFERRED` | `AT-HB-20261207-3F21E6` | `5b7bf0c8-8e9c-44fd-896c-4737b0b57278` | `0x3C44...93BC` | `0x21f47ff218a862c7991cfb2dfb589897300d1ed1623ef10d59069c59680300c5` | `245` |
| 16 | `PROCESSING_RECORDED` | `AT-HB-20261207-3F21E6` | `af6105cc-0ffa-4aae-bcc0-c451623410ac` | `0x90F7...b906` | `0x05cc26391b65a02b5d7fad5f93a3422e2884f059742dbff01ac62ae7e1e7e186` | `246` |
| 17 | `QUALITY_INSPECTED` | `AT-HB-20261207-3F21E6` | `20d0e721-432d-4c6d-a037-ac409dbcb381` | `0x15d3...6A65` | `0x1810da2303231564888da0a0b1823c6017e4ba8f29b7526831c03245022f4c0e` | `247` |
| 18 | `PRODUCT_MANUFACTURED` | `AT-PD-20261207-B134E3` | `bad63586-bf5e-4fb1-86c6-41d2528a5b72` | `0x9965...A4dc` | `0x122889b0543f3d02d1bc0a9e246ac76c34ea7d3640de35fa6bdb7a58027f231c` | `248` |
| 19 | `PRODUCT_MANUFACTURED` | `AT-PD-20261207-5F1DDA` | `62072101-9453-4382-8994-ace2d0b0937a` | `0x9965...A4dc` | `0x6e02529352030e40eac65d8086e2d1e5de335531ef7d4d37f0f0aad7fef1a20f` | `249` |

---

## 7. Security & Hardhat Node Restart Recovery

- **No Keys Stored:** Private keys remain exclusively inside the user's browser wallet (or external client signer); MySQL and Flask store only checksummed public wallet addresses and challenge hashes.
- **Evidence Privacy:** GPS coordinates, wild-harvest exact coordinates, contact details, laboratory test metrics, and private `uploads/` files never appear inside smart contract arguments or events.
- **Hardhat Restart Procedure:** Local Hardhat nodes keep chain state in memory. After any restart of `npx hardhat node --port 8545`, redeploy via `npx hardhat run scripts/deploy.ts --network localhost`, update `.env` `CONTRACT_ADDRESS` if needed, restart Flask, and check `/admin/blockchain` and `/admin/integrity` so deployment reset alerts and contract bytecode hashes stay synchronized without overwriting historical `tx_hash` references. See [INTEGRITY_VERIFICATION.md](INTEGRITY_VERIFICATION.md) and [TAMPER_DETECTION.md](TAMPER_DETECTION.md) for Day 17–18 three-way verification, isolated tamper demonstrations, and post-restart recovery rules.
