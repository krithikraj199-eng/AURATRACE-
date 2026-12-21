# AURA TRACE — Technical & Architecture Diagrams (Day 24)

Editable Mermaid diagrams matching the actual implemented **AURA TRACE** system (`app/`, `database/`, `blockchain/`):

1. [01 — Overall System Architecture](#1-overall-system-architecture)
2. [02 — Stakeholder Use Case Diagram](#2-stakeholder-use-case-diagram)
3. [03 — Entity-Relationship Diagram (All 16 MySQL Tables)](#3-entity-relationship-diagram-all-16-mysql-tables)
4. [04 — Level 0 & Level 1 Data Flow Diagrams](#4-level-0--level-1-data-flow-diagrams)
5. [05 — Farm-to-Consumer Supply Chain Workflow](#5-farm-to-consumer-supply-chain-workflow)
6. [06 — Wallet Ownership Verification Sequence (EIP-191)](#6-wallet-ownership-verification-sequence-eip-191)
7. [07 — Blockchain Transaction Anchoring Sequence](#7-blockchain-transaction-anchoring-sequence)
8. [08 — Consumer QR Verification Sequence](#8-consumer-qr-verification-sequence)
9. [09 — Three-Way SHA-256 Integrity Verification Flow](#9-three-way-sha-256-integrity-verification-flow)
10. [10 — Persistent Primary Anvil & Isolated Test Infrastructure](#10-persistent-primary-anvil--isolated-test-infrastructure)

---

## 1. Overall System Architecture

```mermaid
flowchart TD
    subgraph Client["Presentation & Browser Layer"]
        B["Web / Mobile Browser (Bootstrap 5, Leaflet 1.9.4, QR View)"]
        MM["MetaMask Extension (EIP-191 Signer & Tx Broadcaster)"]
    end

    subgraph App["Application Layer (Python 3.11 / Flask 3.1)"]
        R["Blueprints: main, auth, dashboard, admin, farmer, custody, processor, quality, manufacturer, wallet, integrity"]
        S["Domain Services: collection, custody, processing, quality, manufacturing, wallet, blockchain, integrity, qr, consumer_portal, tamper_demo"]
        SEC["Security & Perf: Nonce CSP, CSRFProtect, TrustedHosts, RateLimiter, Pillow/PDF Sanitizer, MySQLConnectionPool, Keep-Alive Web3"]
    end

    subgraph Persist["Off-Chain Persistence & Private Files"]
        DB[("MySQL 8.4 LTS (127.0.0.1:3307) — auratrace (16 Tables, Migrations 001-012)")]
        UP["Private File Vault (uploads/collections, processing, certificates, products, qrcodes)"]
    end

    subgraph Chain["On-Chain Proof Layer"]
        AN["Persistent Foundry Anvil v1.11.0 (127.0.0.1:8545, chainId 31337, --state primary_state.json)"]
        SC["AuraTraceRegistry.sol (Solc 0.8.39 via Hardhat 3) — SHA-256 bytes32 Anchors & Role Governance"]
    end

    B -->|"HTTPS / Loopback HTTP + CSRF + Session Cookie"| R
    MM <-->|"JSON-RPC Sign / SendRawTx"| B
    R --> S
    S --> SEC
    SEC -->|"Parameterized SQL (Pooled)"| DB
    SEC -->|"EXIF-Stripped / Digest-Checked I/O"| UP
    S <-->|"Web3.py Read / Build Tx / Verify Receipt"| AN
    AN --> SC
```

---

## 2. Stakeholder Use Case Diagram

```mermaid
flowchart LR
    ADM["Administrator"]
    FRM["Farmer / Collector"]
    TRN["Transporter"]
    PRC["Processor"]
    QAI["Quality Inspector"]
    MFG["Manufacturer"]
    CON["Public Consumer"]

    UC1(["Register & Login (scrypt + RBAC)"])
    UC2(["Approve / Suspend Stakeholders & Authorize Wallets"])
    UC3(["Register Herb Batch & Geo-Tag Origin"])
    UC4(["Initiate / Accept / Dispute Custody Transfer"])
    UC5(["Record Botanical Processing & Dry-Matter Yield"])
    UC6(["Submit Lab QA Report & Private COA PDF"])
    UC7(["Formulate Multi-Herb Product & Issue/Revoke QR"])
    UC8(["Sign EIP-191 Challenge & Anchor Events via MetaMask"])
    UC9(["Inspect Three-Way Integrity & Run Isolated Tamper Showcase"])
    UC10(["Scan QR & View Provenance Timeline + Origin Map (No Login)"])

    ADM --- UC1
    ADM --- UC2
    ADM --- UC9
    FRM --- UC1
    FRM --- UC3
    FRM --- UC4
    FRM --- UC8
    TRN --- UC1
    TRN --- UC4
    TRN --- UC8
    PRC --- UC1
    PRC --- UC4
    PRC --- UC5
    PRC --- UC8
    QAI --- UC1
    QAI --- UC6
    QAI --- UC8
    MFG --- UC1
    MFG --- UC4
    MFG --- UC7
    MFG --- UC8
    CON --- UC10
```

---

## 3. Entity-Relationship Diagram (All 16 MySQL Tables)

```mermaid
erDiagram
    users ||--o{ users : "approved_by"
    users ||--o{ audit_logs : "actor_user_id"
    users ||--o{ wallet_challenges : "user_id"
    users ||--o{ wallet_governance_events : "user_id / actor_admin_id"
    users ||--o{ blockchain_transactions : "signer_user_id"
    users ||--o{ integrity_verifications : "actor_user_id"
    users ||--o{ herb_batches : "collector_id / current_custodian_id"
    herbs ||--o{ herb_batches : "herb_id"

    herb_batches ||--o{ collection_records : "batch_id"
    herb_batches ||--o{ custody_transfers : "batch_id"
    herb_batches ||--o{ processing_records : "batch_id"
    herb_batches ||--o{ quality_reports : "batch_id"
    herb_batches ||--o{ product_ingredients : "batch_id"

    users ||--o{ collection_records : "collector_id"
    users ||--o{ custody_transfers : "from_user_id / to_user_id / decided_by"
    users ||--o{ processing_records : "processor_id"
    users ||--o{ quality_reports : "inspector_id"
    users ||--o{ products : "manufacturer_id"

    products ||--o{ product_ingredients : "product_id"
    processing_records ||--o{ product_ingredients : "processing_id"
    quality_reports ||--o{ product_ingredients : "quality_report_id"
    products ||--o{ qr_codes : "product_id"
    users ||--o{ qr_codes : "created_by_user_id / revoked_by_user_id"

    users {
        bigint user_id PK
        varchar email UK
        enum role
        enum approval_status
        tinyint is_active
        int session_version
        varchar wallet_address UK
        enum wallet_governance_state
    }
    herbs {
        bigint herb_id PK
        varchar herb_name
        varchar botanical_name UK
        varchar ayurvedic_part
        varchar standard_unit
    }
    herb_batches {
        bigint batch_id PK
        varchar batch_code UK
        bigint herb_id FK
        bigint collector_id FK
        bigint current_custodian_id FK
        decimal original_quantity
        decimal processed_quantity
        decimal remaining_quantity
        enum batch_status
    }
    collection_records {
        bigint collection_id PK
        bigint batch_id FK
        bigint collector_id FK
        enum collection_type
        enum location_capture_method
        decimal latitude
        decimal longitude
        char record_hash
        varchar hash_schema_version
    }
    custody_transfers {
        bigint transfer_id PK
        bigint batch_id FK
        char event_uuid UK
        bigint from_user_id FK
        bigint to_user_id FK
        enum transfer_stage
        enum transfer_status
        char record_hash
    }
    processing_records {
        bigint processing_id PK
        bigint batch_id FK
        char event_uuid UK
        bigint processor_id FK
        varchar process_type
        decimal input_quantity
        decimal output_quantity
        decimal yield_pct
        char photo_sha256
        char record_hash
    }
    quality_reports {
        bigint report_id PK
        bigint batch_id FK
        char event_uuid UK
        bigint inspector_id FK
        varchar report_code UK
        enum overall_status
        char certificate_sha256
        char record_hash
    }
    products {
        bigint product_id PK
        varchar product_code UK
        char event_uuid UK
        bigint manufacturer_id FK
        decimal output_quantity
        enum product_status
        char photo_sha256
        char record_hash
    }
    product_ingredients {
        bigint ingredient_id PK
        bigint product_id FK
        bigint batch_id FK
        decimal quantity_used
        bigint processing_id FK
        bigint quality_report_id FK
    }
    qr_codes {
        bigint qr_id PK
        bigint product_id FK
        varchar qr_token UK
        tinyint is_active
        bigint active_product_guard UK
        bigint scan_count
    }
    blockchain_transactions {
        bigint tx_record_id PK
        char event_uuid UK
        varchar entity_type
        bigint entity_id
        varchar batch_code
        char data_hash
        char tx_hash UK
        enum tx_status
        char deployment_block_hash
    }
    blockchain_deployments {
        bigint deployment_id PK
        bigint chain_id
        varchar contract_address
        char deployment_block_hash
        char runtime_bytecode_hash
        tinyint is_active
    }
    wallet_challenges {
        bigint challenge_id PK
        char challenge_uuid UK
        bigint user_id FK
        varchar wallet_address
        varchar nonce UK
        enum status
    }
    wallet_governance_events {
        bigint governance_event_id PK
        char event_uuid UK
        bigint user_id FK
        enum action_type
        bigint actor_admin_id FK
        char tx_hash
    }
    integrity_verifications {
        bigint verification_id PK
        char verification_uuid UK
        enum scope_type
        bigint actor_user_id FK
        varchar overall_status
    }
    audit_logs {
        bigint audit_id PK
        bigint actor_user_id FK
        varchar action
        varchar entity_type
        bigint entity_id
    }
```

---

## 4. Level 0 & Level 1 Data Flow Diagrams

### Level 0 (Context Diagram)

```mermaid
flowchart LR
    STK["Supply-Chain Stakeholders (Collector, Transporter, Processor, QA, Manufacturer)"] -->|"Batch, Location, Custody, Yield, Lab & Formulation Inputs"| SYS(("0.0 AURA TRACE Platform"))
    ADM["Administrator"] -->|"Approvals, Wallet Governance, Integrity Scan Requests"| SYS
    CON["Public Consumer"] -->|"QR Token Lookup (No Login)"| SYS
    SYS -->|"Role Dashboards, Custody Receipts, Labels, Integrity Reports"| STK
    SYS -->|"Audit Trails, Governance Consoles & Alerts"| ADM
    SYS -->|"Provenance Timeline, QA Summary & Protected District Map"| CON
    SYS <-->|"SHA-256 Digest Anchoring & Read-Only Receipt Checks"| EVM["AuraTraceRegistry Smart Contract (Anvil)"]
```

### Level 1 (Core Subsystem Data Flows)

```mermaid
flowchart TD
    IN1["Stakeholder Form + Photo/PDF"] --> P1["1.0 Auth & RBAC Gate"]
    P1 --> P2["2.0 Operational Workflow & Hashing Engine"]
    P2 -->|"Atomic Record + Canonical SHA-256 v1.0/v1.1"| D1[("MySQL Operational Tables")]
    P2 -->|"EXIF-Stripped Image / PDF COA"| D2[("Private uploads Vault")]
    P2 -->|"Pending Event Entry (event_uuid + data_hash)"| D3[("blockchain_transactions Queue")]
    D3 --> P3["3.0 Wallet & Web3 Anchoring Gateway"]
    P3 <-->|"Unsigned Calldata / Mined 14-Point Receipt"| SC["AuraTraceRegistry.sol"]
    D1 --> P4["4.0 Integrity & Consumer QR Engine"]
    D2 --> P4
    D3 --> P4
    SC --> P4
    P4 -->|"PNG/SVG Label & Portal Payload"| OUT1["QR Verification & Integrity Console"]
```

---

## 5. Farm-to-Consumer Supply Chain Workflow

```mermaid
flowchart LR
    S1["1. Collector Registers Herb Batch + GPS/Manual Location -> collected"] --> S2["2. Collector Dispatches Custody to Transporter"]
    S2 --> S3["3. Transporter Accepts Custody -> in_transit"]
    S3 --> S4["4. Transporter Delivers to Processor"]
    S4 --> S5["5. Processor Records Cleaning/Drying & Dry-Matter Yield -> qa_pending"]
    S5 --> S6{"6. Quality Inspector Evaluation"}
    S6 -->|"Passed + COA PDF"| S7["7. qa_passed -> Transfer to Manufacturer"]
    S6 -->|"Failed + Remarks"| S8["qa_failed (Blocked from Manufacturing)"]
    S7 --> S9["8. Manufacturer Formulates Multi-Herb Product (Decimal Stock Deduction)"]
    S9 --> S10["9. Generate Active Product QR (ATQR-...) + Consumer Verification Portal"]
```

---

## 6. Wallet Ownership Verification Sequence (EIP-191)

```mermaid
sequenceDiagram
    actor U as Stakeholder
    participant F as Flask (/wallet)
    participant DB as MySQL (wallet_challenges, users)
    participant MM as MetaMask (Browser)

    U->>F: POST /wallet/challenge (wallet_address, CSRF)
    F->>DB: Query active deployment identity + create nonce/expiry (10 min TTL)
    DB-->>F: Challenge message bound to (chain_id, contract_address, deployment_block_hash)
    F-->>U: Return challenge_uuid + challenge_message
    U->>MM: personal_sign(challenge_message)
    MM-->>U: EIP-191 signature_hex
    U->>F: POST /wallet/verify (challenge_uuid, signature_hex)
    F->>F: Account.recover_message() == wallet_address?
    F->>DB: Mark challenge verified + update users.wallet_governance_state='ownership_verified' + audit_log
    F-->>U: Ownership verified (ready for Admin on-chain role grant)
```

---

## 7. Blockchain Transaction Anchoring Sequence

```mermaid
sequenceDiagram
    actor S as Approved Stakeholder
    participant F as Flask (/wallet/events/uuid/prepare)
    participant W3 as Web3.py + Anvil
    participant SC as AuraTraceRegistry.sol
    participant MM as MetaMask

    S->>F: POST /prepare (event_uuid, CSRF)
    F->>F: Check ownership, on-chain role, local 3-way hash & upstream dependency chain
    F->>W3: .call() simulation + estimate_gas() + nonce("pending")
    W3-->>F: Validated unsigned calldata (zero private keys on server)
    F-->>S: Return unsigned transaction JSON + expected chainId
    S->>MM: Check active wallet & chainId == 31337, then confirm tx
    MM->>SC: Send signed raw transaction
    SC-->>MM: Emit domain event + RecordHashAnchored(entityId, eventId, dataHash)
    S->>F: POST /confirm (tx_hash)
    F->>W3: Verify receipt (14 checks: status=1, to=contract, signer, calldata, logs, getSupplyEvent)
    F->>SC: Update MySQL blockchain_transactions -> confirmed + block_number + gas_used
```

---

## 8. Consumer QR Verification Sequence

```mermaid
sequenceDiagram
    actor C as Public Consumer (No Login)
    participant R as Flask (/verify/qr/ATQR-...)
    participant QR as qr_service + MySQL
    participant IV as integrity_service + Anvil

    C->>R: GET /verify/qr/ATQR-...
    R->>R: Enforce sliding-window rate limit (PUBLIC_VERIFY_MAX_ATTEMPTS)
    R->>QR: Validate QR_TOKEN_RE + query qr_codes JOIN products
    alt Token unknown/invalid
        QR-->>C: HTTP 404 (Not Found)
    else qr_codes.is_active == 0
        QR-->>C: HTTP 410 (Revoked QR + Reason, scan_count unchanged)
    else qr_codes.is_active == 1
        QR->>QR: Atomic UPDATE scan_count = scan_count + 1
        QR->>IV: verify_product_integrity(product_code, deploy_ctx)
        IV-->>QR: Honest status (verified_match / integrity_mismatch / pending_anchor / reconciliation_required / unavailable)
        QR->>R: Strip GPS coords, emails, notes, raw paths; map district centroids (~14 km / ~22 km)
        R-->>C: HTTP 200 HTML5 Consumer Portal + Multi-Herb Tabs + Leaflet Regional Map
    end
```

---

## 9. Three-Way SHA-256 Integrity Verification Flow

```mermaid
flowchart TD
    START["Inspect Event (event_uuid)"] --> REC["1. Reconstruct Canonical String from Current MySQL Columns + Protected Upload Bytes"]
    REC -->|"SHA-256"| H1["Digest A: Freshly Recomputed Hash"]
    START --> H2["Digest B: Stored operational record_hash & blockchain_transactions.data_hash"]
    START --> RPC{"Active Anvil RPC & Deployment Identity Match?"}
    RPC -->|"Offline"| OUT_UNAV["Status: blockchain_unavailable"]
    RPC -->|"Chain/Contract/Block Hash Mismatch"| OUT_DEP["Status: deployment_mismatch / reconciliation_required"]
    RPC -->|"Live & Matching"| ONC["Verify tx.to, receipt.status==1, blockHash, signer, decoded calldata, emitted logs & getSupplyEvent()"]
    ONC --> H3["Digest C: Immutable On-Chain bytes32 Hash"]
    H1 --> CMP{"A == B == C AND Evidence SHA-256 Matches?"}
    H2 --> CMP
    H3 --> CMP
    CMP -->|"All Equal + Valid"| OK["Status: verified_match"]
    CMP -->|"Upload Missing / Altered"| EVMIS["Status: evidence_missing / evidence_mismatch"]
    CMP -->|"Hash Divergence (Even After Double-Hash DB Rewrite)"| TAMPER["Status: integrity_mismatch"]
```

---

## 10. Persistent Primary Anvil & Isolated Test Infrastructure

```mermaid
flowchart TD
    subgraph OP["Operational Localhost Environment (Preserved Untouched)"]
        F1["Flask App (127.0.0.1:5000)"] --> DB1[("MySQL 8.4 (3307) — auratrace (auratrace_user)")]
        F1 --> UP1["Private uploads/ & app/contracts/deployment.json (ID 52)"]
        F1 --> AN1["Persistent Anvil Primary (127.0.0.1:8545, primary_state.json, Block #157)"]
    end

    subgraph ISO["Automated Testing & Security Sandbox (Fail-Closed Guards)"]
        G["tests/test_isolation.py — assert_isolated_test_environment()"]
        T["pytest / unittest (test_day3..test_day23) + Playwright"] --> G
        G -->|"Blocks auratrace, root, :8545, live uploads"| DB2[("MySQL 8.4 (3307) — auratrace_test (auratrace_test_user)")]
        G --> TMP["Ephemeral tempfile Temp Dirs (Test Uploads + Test deployment.json)"]
        G --> AN2["EphemeralAnvilNode (Random Port 127.0.0.1:xxxxx, In-Memory)"]
    end

    EX["Separate Pre-Existing Service: MySQL80 (3306) — Completely Untouched"]
```
