# AURA TRACE — Viva Voce & Evaluator Defense Bank (108 Questions)

**Project:** AURA TRACE — *From Roots to Remedies — Every Step, Verified.*  
**Institution:** Department of Artificial Intelligence and Data Science, V.S.B College of Engineering Technical Campus, Coimbatore  

> [!NOTE]
> Every question below includes a crisp, technically accurate **English Answer** for examiners and a **Tanglish Note** so presenters can explain every detail naturally during viva defense without memorizing stiff paragraphs.

---

## Category 1: Beginner Understanding (Q1–Q9)

### Q1. What is AURA TRACE in one clear sentence?
- **Answer:** AURA TRACE is a hybrid web-and-blockchain traceability platform that tracks Ayurvedic herbs from harvest to finished consumer formulations by combining a MySQL 8.4 operational database with immutable SHA-256 event hashes anchored on a Solidity smart contract (`AuraTraceRegistry`).
- **Tanglish:** *AURA TRACE-ngradhu oru herb-to-bottle traceability system — farm-la herb harvest pannadhu lendhu medicine bottle consumer scan panradhu varaikkum ovvoru step-um MySQL-la details-aavum, Blockchain-la SHA-256 proof-aavum tamper-proof-aa store aagum.*

### Q2. What exact real-world problem in the Ayurvedic supply chain does AURA TRACE solve?
- **Answer:** Traditional herbal supply chains rely on fragmented paper registers or editable centralized databases, making it difficult to detect herb substitution, undocumented blending, moisture/yield manipulation, or post-hoc record tampering once a product reaches consumers.
- **Tanglish:** *Paper records illana normal database-la yar venalum old data-va maathalaam. Adhunala fake herbs kalakkuradhu, quality report-a maathuradhu maari fraud nadakkum; adha prevent panni verifiable proof kudukkardhu dhaan AURA TRACE.*

### Q3. Why did you name the project "AURA TRACE" and use the tagline *"From Roots to Remedies — Every Step, Verified."*?
- **Answer:** "AURA" represents natural Ayurvedic botanical authenticity, while "TRACE" represents end-to-end cryptographic provenance; the tagline summarizes tracking raw roots and botanicals through processing, quality testing, and manufacturing into verified remedies.
- **Tanglish:** *Mooligai-yoda natural purity (AURA) + ovvoru stage tracking (TRACE); herb root-la start panni consumer kaila kedaikkura remedy varaikkum ella step-um verified-nu tagline solludhu.*

### Q4. Who are the six stakeholders in AURA TRACE and what does each role do?
- **Answer:** (1) `farmer_collector` registers raw herb batches with location and photos; (2) `transporter` manages physical handover and transit custody; (3) `processor` logs drying/grinding/extraction yield and moisture data; (4) `quality_inspector` submits laboratory tests and Pass/Fail certificates; (5) `manufacturer` formulates approved batches into finished products and generates QR labels; (6) `admin` approves accounts, authorizes blockchain wallets, and audits integrity.
- **Tanglish:** *6 roles irukku: Farmer herb collect pannuvaar, Transporter eduthuttu povaar, Processor dry/powder panni yield poduvaar, Quality Inspector lab test panni certificate upload pannuvaar, Manufacturer blend panni QR poduvaar, Admin ellarayum approve panni monitor pannuvaar.*

### Q5. Can a consumer verify a product without logging in?
- **Answer:** Yes. Public consumers scan a product QR token linking to `/verify/<token>`, which renders the complete verified supply-chain timeline, regional origin map (obfuscated for wild-harvest privacy), quality pass/fail status, and cryptographic match badge without requiring an account.
- **Tanglish:** *Aama, public consumers login panna vendam. QR code scan panna `/verify/<token>` page open aagi whole herb journey, district/taluk map, lab QA status ellam direct-aa kaattum.*

### Q6. Which 10 Ayurvedic herbs are supported in AURA TRACE?
- **Answer:** The `herbs` catalog includes 10 curated Ayurvedic botanical species: Ashwagandha (*Withania somnifera*), Tulsi (*Ocimum tenuiflorum*), Neem (*Azadirachta indica*), Turmeric (*Curcuma longa*), Amla (*Phyllanthus emblica*), Brahmi (*Bacopa monnieri*), Giloy (*Tinospora cordifolia*), Shatavari (*Asparagus racemosus*), Mulethi (*Glycyrrhiza glabra*), and Bhringraj (*Eclipta prostrata*).
- **Tanglish:** *Database `herbs` table-la Ashwagandha, Tulsi, Neem, Turmeric, Amla, Brahmi, Giloy, Shatavari, Mulethi, and Bhringraj-nu 10 official Ayurvedic herbs metadata-oda pre-loaded-aa irukku.*

### Q7. How does the workflow stop an unverified or contaminated herb batch from becoming a medicine?
- **Answer:** Both the Flask service layer (`manufacturing_service.py`) and the Solidity contract (`AuraTraceRegistry.sol`) enforce prerequisite lifecycle rules: a batch cannot be formulated into a product unless it is owned in `manufacturer` custody and has a passing `QualityState.Approved` inspection.
- **Tanglish:** *Lab test-la Fail aana batch-o illana test pannadha batch-o irundha, Flask code-um smart contract-um adha manufacturing-ku use panna allow pannaadhu.*

### Q8. What happens if a farmer harvests a rare herb from a wild forest? Is the exact spot shown to everyone?
- **Answer:** No. Under AURA TRACE's wild-harvest location privacy control, exact GPS coordinates are restricted to authorized internal actors while public consumer views generalize or obfuscate the coordinates to district/region-level markers on the Leaflet map to protect endangered wild habitats from over-harvesting.
- **Tanglish:** *Rare wild forest herb harvest panna exact GPS pin-point public-ku kaatta maattom. Poaching/over-harvesting thadukka regional/district area mattum dhaan consumer map-la kaattum.*

### Q9. What is the difference between off-chain data and on-chain data in this project?
- **Answer:** Detailed operational records, images, and PDF certificates live off-chain in MySQL 8.4 and private upload storage for speed, decimal precision, and privacy; only pseudonymous batch/product identifiers, stakeholder wallet addresses, role codes, event types, timestamps, and canonical SHA-256 fingerprint hashes live on-chain in `AuraTraceRegistry`.
- **Tanglish:** *Periya files, photos, lab PDF, personal details ellam MySQL & local storage (off-chain)-la irukkum. Blockchain (on-chain)-la adhu correct-aa illaya-nu check panra SHA-256 hash proof-um event IDs mattum dhaan pogum.*

---

## Category 2: Python & Flask (Q10–Q18)

### Q10. Why did you choose Flask instead of Django or FastAPI for AURA TRACE?
- **Answer:** Flask offers a lightweight, explicit modular Blueprint architecture without unnecessary ORM magic, giving us direct control over raw parameterized `mysql-connector-python` transactions, `SELECT ... FOR UPDATE` row locking, Web3.py lifecycle orchestration, and Jinja2 server-side rendering.
- **Tanglish:** *Flask simple-aa, lightweight-aa irukkum. Django maari heavy built-in ORM illadha naala namma direct MySQL SQL queries, row locks, and Web3 integration-a full control-oda clean-aa write panna mudinjadhu.*

### Q11. How is the Flask codebase organized using the Application Factory pattern?
- **Answer:** `app/__init__.py` defines `create_app()`, which loads `Config`, enforces strict production/test configuration validation, registers Jinja filters and security response headers, initializes the MySQL connection pool, wires request lifecycle teardown hooks, and registers 11 modular Blueprints (`main_bp`, `auth_bp`, `dashboard_bp`, `admin_bp`, `farmer_bp`, `integrity_bp`, `custody_bp`, `processor_bp`, `quality_bp`, `manufacturer_bp`, `wallet_bp`).
- **Tanglish:** *`create_app()` function valiya config load panni, DB pool setup panni, `auth`, `farmer`, `custody`, `quality`, `qr` maari ovvoru module-kkum separate Blueprint register panni clean architecture vechirukkom.*

### Q12. Why does the backend use Python's `Decimal` type instead of `float` for batch weights and moisture?
- **Answer:** IEEE-754 floating-point numbers introduce rounding drift (e.g., `0.1 + 0.2 != 0.3`), which breaks mass-balance checks and creates inconsistent SHA-256 JSON canonical payloads. Fixed-scale `Decimal` strings ensure exact arithmetic matching MySQL `DECIMAL(12,3)` columns across collection, processing, and formulation.
- **Tanglish:** *Float use panna chinna decimal rounding error varum (`0.1+0.2` issue), adhu SHA-256 hash-aye maathidum. Adhunala weight and moisture calculations-ku exact `Decimal` use panrom.*

### Q13. How does Flask manage MySQL connections safely under concurrent traffic?
- **Answer:** Implemented in Day 23 inside `app/db.py`, Flask maintains a reusable MySQL connection pool stored per-request in Flask `g` (`get_db_connection()`). A `@app.teardown_appcontext` handler guarantees every checked-out connection checks out cleanly, clears uncommitted state, and returns to the pool even if an exception occurs, preventing socket leaks.
- **Tanglish:** *Ovvoru request-kkum pudhu TCP connection open pannaama MySQL connection pool-la irundhu connection eduthu `g`-la vechittu, request mudinjadhum automatic-aa pool-ku thiruppi anuppiduvom — connection leak aagaadhu.*

### Q14. How do you enforce atomic multi-step writes in Python services?
- **Answer:** Multi-table operations—such as inserting a `herb_batches` row, its `collection_records` child row, a `blockchain_transactions` pending record, and an `audit_logs` entry—run inside one explicit DB transaction block (`conn.start_transaction()`), committing only if all inserts succeed and rolling back on any failure.
- **Tanglish:** *Batch create panradhu, audit log podradhu ellam ore transaction-la nadakkum; naduvula edhaavadhu fail aana `rollback()` panni half-baked data DB-la save aagama paathuppom.*

### Q15. How do Flask services prevent double-spending or concurrent over-allocation of a batch's remaining quantity?
- **Answer:** In `manufacturing_service.py`, reading available `remaining_quantity` executes `SELECT ... FOR UPDATE` inside a MySQL transaction, locking the `herb_batches` row until formulation deductions and product ingredient inserts commit.
- **Tanglish:** *Rendu manufacturers ore nerathula ore herb batch-a formulate panna try panna, `SELECT ... FOR UPDATE` row-a lock pannidum; onnu mudinja apram dhaan aduthadhu check panni deduct pannum.*

### Q16. What is the difference between synchronous request-scoped caching and cross-request caching in your Flask app?
- **Answer:** Blockchain integrity verification deduplication in Day 23 is strictly stored on Flask's `g` object (`g` lasts only for a single HTTP request). We explicitly avoid cross-request TTL caches for integrity badges so any database tampering or QR revocation is immediately detected on the very next HTTP request.
- **Tanglish:** *Ore page load-la same batch hash-a 5 thadava check pannaama irukka `g`-la request-scoped cache vechirukkom. Request mudinjadhum adhu clear aagidum, adhunala tampering nadandha next second-laye fresh-aa detect aagum.*

### Q17. Why did you add explicit Content Security Policy (`CSP`), `X-Frame-Options`, and trusted `Host` validation in Flask?
- **Answer:** Hardened in Day 22, these headers block inline script injection (XSS), clickjacking (`DENY`/`SAMEORIGIN`), and Host-header cache/URL poisoning, ensuring dynamically generated QR verification links strictly use validated `PUBLIC_BASE_URL` / trusted hosts.
- **Tanglish:** *XSS attack, iframe clickjacking, fake Host header vechu QR URL maathura attack-a thadukka Flask response-la CSP, X-Frame-Options, and Trusted Host validation add pannirukkom.*

### Q18. How do Jinja2 templates protect against Cross-Site Scripting (XSS)?
- **Answer:** Jinja2 autoescaping is enabled for HTML templates (`{{ value }}`), encoding HTML special characters safely, while interactive JavaScript assigns text via `textContent` instead of `innerHTML` for untrusted fields and validates coordinates/inputs before plotting Leaflet markers.
- **Tanglish:** *Jinja2 default-aa HTML characters-a escape pannidum, JS-la kooda untrusted input-ku `innerHTML` use pannaama `textContent` use panni XSS prevent panrom.*

---

## Category 3: MySQL & Database Design (Q19–Q27)

### Q19. How many tables and foreign keys exist in your `auratrace` database?
- **Answer:** The database contains **16 normalized InnoDB tables** linked by **28 foreign keys**, structured using migrations `001` through `012` without destructive drops to retained operational data.
- **Tanglish:** *`auratrace` database-la moththam 16 InnoDB tables-um 28 foreign keys-um `001` to `012` migrations valiya clean-aa build aagi irukku.*

### Q20. Can you name the core supply-chain lifecycle tables in order from farm to consumer?
- **Answer:** `users` & `herbs` -> `herb_batches` -> `collection_records` -> `custody_transfers` -> `processing_records` -> `quality_reports` -> `products` & `product_ingredients` -> `qr_codes`, supported cross-cuttingly by `wallet_challenges`, `wallet_governance_events`, `blockchain_deployments`, `blockchain_transactions`, `integrity_verifications`, and `audit_logs`.
- **Tanglish:** *`users`/`herbs`-la start aagi `herb_batches`, `collection_records`, `custody_transfers`, `processing_records`, `quality_reports`, `products`, `product_ingredients`, last-aa `qr_codes` varaikkum pogudhu; idhu koodave blockchain & audit tables irukku.*

### Q21. Why does AURA TRACE use `product_ingredients` as a junction table between `products` and `herb_batches`?
- **Answer:** An Ayurvedic formulation such as *Harmony Blend* combines multiple herbs (many-to-many relationship between products and batches), and one processed herb batch can also be allocated incrementally across multiple finished products. `product_ingredients` records exact `quantity_used_kg` and `percentage_share` per batch ingredient.
- **Tanglish:** *Oru medicine-la multiple herbs serkalaam, adhe maari oru periya herb batch-la irundhu konjam konjamaa multiple products pannaalam. Indha many-to-many split-um exact kg measurement-um `product_ingredients` table track pannudhu.*

### Q22. How does the schema prevent duplicate active QR codes for the same finished product at the database level?
- **Answer:** The `qr_codes` table enforces a generated virtual column paired with unique index `uq_qr_active_product`: only `is_active = 1` projects a non-NULL `product_id`, allowing multiple historical `is_active = 0` revoked labels per product while making two concurrent active QR codes structurally impossible in MySQL.
- **Tanglish:** *`qr_codes` table-la `uq_qr_active_product` unique constraint irukku; oru product-ku old revoked (`is_active=0`) QR codes neraiya irukkalaam, aana active-aa (`is_active=1`) ore oru QR mattum dhaan irukka mudiyum.*

### Q23. What did Migration `012` change, and how did you ensure it was safe for existing records?
- **Answer:** Migration `012` (Day 23) added **15 non-destructive, idempotent composite and covering indexes** across dashboards, batch queues, custody histories, and verification queries (e.g., filtering by status, owner, batch, or timestamp). It checks index existence before creation and modifies zero operational data rows.
- **Tanglish:** *Migration 012 dashboards speed-aaga 15 pudhu indexes add pannuchu; adhu existing data onnum touch pannaadha non-destructive script.*

### Q24. Why do `blockchain_deployments` and `blockchain_transactions` store deployment IDs instead of assuming one static contract forever?
- **Answer:** Local development networks or contract upgrades can produce different deployment block hashes and bytecode signatures across time. Storing `deployment_id` foreign keys distinguishes historical deployment records (like the 19 historical pre-Day-20 records referencing earlier snapshots) from active Persistent Anvil Deployment ID `52`, preventing silent misattribution.
- **Tanglish:** *Ovvoru deployment-kkum contract address & block hash metadata `blockchain_deployments`-la save panrom. Adhunala old server restart-la pona 19 historical txns-a pudhu Deployment ID 52 records kooda mix pannaama thaniya identify panna mudiyudhu.*

### Q25. What is stored in `audit_logs` and why is it separate from `blockchain_transactions`?
- **Answer:** `audit_logs` records all security-relevant off-chain actions—such as failed logins, admin user approvals, suspensions, wallet challenge verifications, QR revocations, and integrity scans—with actor ID, action type, timestamp, and metadata, whereas `blockchain_transactions` tracks the 7-state lifecycle of on-chain `AuraTraceRegistry` transactions.
- **Tanglish:** *Login fails, account suspension, QR revoke, admin approval maari security actions `audit_logs`-la irukkum; smart contract blockchain txns lifecycle mattum `blockchain_transactions`-la irukkum.*

### Q26. How did you isolate automated tests from damaging the real `auratrace` operational database?
- **Answer:** On Day 21 we created a dedicated `auratrace_test` schema with restricted `auratrace_test_user` privileges (no write access to `auratrace`) and implemented `assert_isolated_test_environment()` guards inside test runners that abort immediately if pointed at the operational schema or port `8545`.
- **Tanglish:** *Tests ellam `auratrace_test`-ngra separate DB-la dhaan odum. Guard function irukkuradhaala test code theriyaama kooda real `auratrace` DB-la write pannaadhu.*

### Q27. Why must MySQL `MySQL80` on port `3306` never be touched in this workspace?
- **Answer:** `MySQL80` on port `3306` is an unrelated host service already present on the development machine. AURA TRACE runs exclusively on the dedicated `MySQL84` instance on port `3307`, enforced across `.env`, `app/config.py`, and project rules.
- **Tanglish:** *Port `3306`-la machine-oda existing `MySQL80` service irukku; adha disturb pannaama project-ku thaniya `MySQL84` port `3307`-la setup panni use panrom.*

---

## Category 4: Blockchain Fundamentals (Q28–Q36)

### Q28. Tough Evaluator Question: "Why couldn't you just use MySQL with user permissions and audit logs? Why add Blockchain at all?"
- **Answer:** In a centralized MySQL database, any database administrator, compromised server root user, or malicious insider with SQL write access can silently alter past harvest dates, lab fail results, or audit logs without leaving cryptographic proof of mutation. Anchoring canonical SHA-256 event digests to an append-only smart contract gives an independent external witness (`AuraTraceRegistry`) so any subsequent MySQL edit immediately breaks the three-way cryptographic comparison (`MySQL != Recomputed != Blockchain`).
- **Tanglish:** *Tough Question Answer: MySQL admin illana hacker DB-ku ulla poitta record-ayum audit log-ayum serthu maathalaam. Aana once SHA-256 hash blockchain-la ezhudhitta apram DB-la oru dot maathunaalum blockchain hash match aagaadhu — adhunala silent fraud panna mudiyadhu.*

### Q29. Why use a hybrid off-chain + on-chain architecture instead of storing everything on Ethereum?
- **Answer:** Storing photographs, PDF lab certificates, multi-line descriptive notes, and GPS privacy layers directly on-chain violates storage/gas scalability and leaks sensitive supplier metadata permanently on a public/shared ledger. Keeping rich operational records in MySQL + private disk while storing minimal identifiers and SHA-256 digests on-chain balances cost, privacy, query speed, and cryptographic verifiability.
- **Tanglish:** *Ella photo, PDF-ayum blockchain-la potta heavy gas cost aagum, plus private farm GPS ellam leak aagum. Adhunala details DB-la vechu proof hash mattum blockchain-la vekkirom.*

### Q30. What is the difference between a Hardhat transient node and Foundry Anvil in this project?
- **Answer:** Early project days used Hardhat Node, whose in-memory state was wiped whenever the Windows host restarted—causing the historical pre-Day-20 transactions to become `reconciliation_required`. On Day 20 we adopted **Foundry Anvil (`v1.11.0`)** with `--state`, `--state-interval 5`, and `--preserve-historical-states` stored in `blockchain/anvil_state/primary_state.json`, preserving blocks, receipts, logs, and contract storage cleanly across server restarts while keeping Hardhat for compilation and `npx hardhat test`.
- **Tanglish:** *Hardhat node restart panna memory erase aagi old txns missing aachhu. Adha solve panna Day 20-la Foundry Anvil `--state` persistence vechom — ippo server off panni on pannaalum block 157 & receipts appadiye irukkum.*

### Q31. What does Chain ID `31337` mean, and why does MetaMask care about it?
- **Answer:** `31337` is the standard EIP-155 chain identifier for local Hardhat/Anvil development networks. Checking `chainId === 31337` prevents replay attacks across Ethereum networks and lets our frontend + `wallet_web3.js` block accidental signing if a stakeholder's MetaMask is switched to Mainnet (`1`) or Sepolia (`11155111`).
- **Tanglish:** *`31337` namma local network ID. MetaMask vera network-la irundha signature accept pannaama thadukka `chainId 31337` check panrom.*

### Q32. Explain the 7-state blockchain transaction lifecycle tracked in `blockchain_transactions`.
- **Answer:** Transactions transition through explicit tracked `tx_status` enum states (`pending` -> `awaiting_signature` -> `submitted` -> `confirmed`, or `blocked_prerequisites`, `failed`, and `reconciliation_required` when prerequisites fail or deployment snapshots become unreachable), ensuring no UI falsely displays an unmined or stale transaction as confirmed.
- **Tanglish:** *Oru transaction prepare aanadhu lendhu MetaMask-la sign panni submit aagi receipt confirm aagura varaikkum ovvoru stage-um 7 statuses-aa track panrom; fail illa node change aana kooda clear-aa kaattum.*

### Q33. What are the 14-point receipt verification checks performed before marking a transaction `confirmed`?
- **Answer:** Rather than trusting a raw `tx_hash` string from browser JavaScript, `blockchain_service.py` queries the RPC node directly and verifies receipt existence, `status == 1`, contract `to` address match, expected sender (`from`) address matching the user's verified wallet, block availability, matching Solidity event emission (`HerbBatchRegistered`, `CustodyTransferred`, etc.), event batch/product ID, event SHA-256 fingerprint, event actor address, and deployment identity (`chainId`, contract code hash, deployment block hash).
- **Tanglish:** *Frontend anuppura `tx_hash`-a blind-aa nambaama backend RPC node-la receipt status, correct sender wallet, correct contract address, emitted event log, event-kulla irukkura hash ellathayum 14 checks panni dhaan `confirmed`-nu save pannudhu.*

### Q34. What does `getTotalCounts()` returning `[8, 42, 2]` on primary Anvil block `#157` represent?
- **Answer:** In `AuraTraceRegistry.sol`, `getTotalCounts()` returns `(batchIds.length, eventIds.length, productIds.length)` = **8 batches, 42 operational events, and 2 anchored products** on the active primary Anvil chain (covering Day 21 retained corrected records plus the documented superseded/orphaned synthetic Day 21 trial records, strictly separated from Day 16 historical records).
- **Tanglish:** *Primary Anvil block 157-la contract totals `[8, 42, 2]` — adhaavadhu 8 batches, 42 supply events, and 2 anchored products on-chain register aagi irukku.*

### Q35. Tough Evaluator Question: "Why do 19 earlier records in MySQL show `reconciliation_required` instead of all records showing `verified_match`?"
- **Answer:** Those 19 transactions were recorded during Days 16–18 against an ephemeral Hardhat node before Foundry Anvil state persistence existed; that node's memory disappeared after a host restart. Instead of dishonestly deleting database history or silently faking new anchors with altered timestamps, AURA TRACE enforces **deployment-identity integrity**: any transaction tied to an unreachable historical deployment is transparently flagged `reconciliation_required`, while newly anchored records on persistent Anvil Deployment ID `52` (e.g., corrected *Harmony Blend* `AT-PD-20261220-4C7170`) resolve as genuine `verified_match`.
- **Tanglish:** *Tough Question Answer: Day 16-18-la persistence illadha Hardhat node-la potta 19 txns host restart-la pochu. Adha fake-aa erase pannaama honest-aa `reconciliation_required`-nu vachittu, Day 20-la persistent Anvil setup panni pudhu Deployment ID 52 records-a 100% `verified_match`-aa prove pannirukkom.*

### Q36. Could AURA TRACE work on a public testnet like Sepolia or Polygon PoS without rewriting the architecture?
- **Answer:** Yes. Switching to Sepolia or Polygon requires updating `.env` RPC URL, `chainId`, funding stakeholder wallets with gas tokens, and deploying `AuraTraceRegistry.sol` with Hardhat—the Flask services, canonical SHA-256 hashing, EIP-191 verification, and event schemas remain identical.
- **Tanglish:** *Aama, architecture maaththa vendam; `.env`-la RPC URL, chainId maathi Sepolia/Polygon-la deploy panni wallets-ku test gas potta appadiye work aagum.*

---

## Category 5: Solidity & Smart Contracts (Q37–Q45)

### Q37. Which Solidity pragma/compiler version and custom errors are used in `AuraTraceRegistry.sol`?
- **Answer:** `AuraTraceRegistry.sol` declares `pragma solidity ^0.8.28;` and is compiled via `solc 0.8.39` (Hardhat 3 workspace) leveraging built-in overflow checking and gas-efficient custom errors such as `UnauthorizedAdmin()`, `UnauthorizedAccount()`, `UnauthorizedCustodian(address, address)`, `BatchNotQualityApproved(string)`, `DuplicateBatch(string)`, `DuplicateEvent(string)`, `DuplicateProduct(string)`, `BatchNotFound(string)`, and `InvalidHash()`.
- **Tanglish:** *Solidity `^0.8.28` (`solc 0.8.39`) use panrom; gas save panna custom revert errors (`UnauthorizedAdmin`, `UnauthorizedCustodian`, `BatchNotQualityApproved`, etc.) and overflow safety built-in-aa irukku.*

### Q38. How does `AuraTraceRegistry.sol` enforce Role-Based Access Control (RBAC) on-chain?
- **Answer:** The `admin` (deployer by default) registers and revokes stakeholder wallet addresses via `registerAccount(address account, Role role)` and `revokeAccount(address account)`. Write functions enforce modifiers like `onlyAuthorizedRole(Role requiredRole)` or `onlyAdmin` against `roles[msg.sender]`, rejecting unauthorized callers directly in EVM execution.
- **Tanglish:** *Smart contract-kulla `registerAccount` panni wallet address-ku role (FarmerCollector, Transporter, etc.) assign pannuvom; vera role-o unapproved wallet-o transaction panna contract direct-aa revert pannidum.*

### Q39. How does the smart contract enforce batch custody on-chain during transfers, processing, QA, and manufacturing?
- **Answer:** Each `HerbBatch` struct stores `currentCustodian` and `status` (`BatchStatus`). `recordCustodyTransfer` verifies `msg.sender` equals `currentCustodian` (otherwise reverting with `UnauthorizedCustodian`) and updates `currentCustodian` to `toActor`; `recordProcessing`, `recordQualityInspection`, and `registerProduct` enforce role authorization, custody continuity, and prerequisites (`QualityState.Approved` and `Role.Manufacturer` custody).
- **Tanglish:** *Oru batch ippo yaar custody-la (`currentCustodian`) irukko avanga wallet dhaan adutha handover/processing/manufacturing transaction sign panna mudiyum; vera aal sign panna EVM revert pannidum.*

### Q40. How does `AuraTraceRegistry.sol` balance `string` readability with `bytes32` gas efficiency?
- **Answer:** `AuraTraceRegistry.sol` maps string identifiers via deterministic `keccak256` keys (`mapping(bytes32 => HerbBatch)`, etc.) for O(1) slot lookup, indexes event IDs/batch IDs cleanly in emitted logs, and stores fixed-size `bytes32` digests (`initialHash`, `latestHash`, `dataHash`, `previousHash`) directly in single 256-bit EVM storage slots.
- **Tanglish:** *Hashes (`dataHash`, `latestHash`) fixed 32-byte `bytes32` slots-la save panrom, batch/event IDs-ku `keccak256` `bytes32` mapping key use panni fast lookup + clean event logs edukkrom.*

### Q41. What happens when multiple products reuse the same processed herb batch in `registerProduct(...)`?
- **Answer:** Refined in Day 15, `registerProduct(productId, eventId, sourceBatchIds[], dataHash)` verifies that every ingredient `batchId` exists, holds `QualityState.Approved`, and matches `batch.currentCustodian == msg.sender`, then appends the `productId` to `batchProductIds[bKey]` without locking out subsequent allocations—while MySQL maintains exact `Decimal` `remaining_quantity`.
- **Tanglish:** *Ore quality-approved herb batch-la irundhu multiple finished products create panna smart contract allow pannudhu; exact kg balance calculation MySQL-la track aagudhu.*

### Q42. What does `appendCorrectionEvent(...)` in `AuraTraceRegistry.sol` do?
- **Answer:** Added to support transparent forward governance without erasing immutable history, `appendCorrectionEvent(batchId, eventId, correctedEventId, newDataHash, reason)` lets the `currentCustodian` or `Role.Administrator` append an `EventType.CorrectionAppended` record linked to an existing batch and target event ID, demonstrating that mistakes are corrected *forward* rather than rewritten retroactively.
- **Tanglish:** *Blockchain-la old record delete panna mudiyadhu, adhunala error/update irundha `appendCorrectionEvent` valiya pudhu correction record mela append panrom.*

### Q43. How does `AuraTraceRegistry.sol` prevent replay or duplicate submission of the same supply-chain event?
- **Answer:** Every registered `batchId`, `eventId`, and `productId` sets `exists = true` inside mappings (`batches`, `eventsById`, `products`); trying to submit an already existing key reverts immediately with `DuplicateBatch`, `DuplicateEvent`, or `DuplicateProduct`.
- **Tanglish:** *Ore batch ID, event UUID, illana product ID rendu thadava blockchain-la submit panna `exists == true` check panni contract revert pannidum.*

### Q44. Which Solidity functions can anyone call for free without spending gas?
- **Answer:** All `view` read functions—`getBatch`, `getBatchEventIds`, `getBatchEventCount`, `getBatchProductIds`, `getSupplyEvent`, `getProduct`, `verifyBatchLatestHash`, `verifyEventHash`, `verifyProductHash`, and `getTotalCounts`—read state locally via `eth_call` with zero gas cost.
- **Tanglish:** *`view` functions (`getBatch`, `verifyProductHash`, `getTotalCounts` ellam) state-a read mattum panradhaala ethuvume gas cost illama call pannalaam.*

### Q45. How are Solidity contract functions verified automatically before integrating with Python?
- **Answer:** Inside `blockchain/`, **29 Hardhat automated TypeScript unit tests** (`npx hardhat test`) test deployment, role authorization/revocation, valid lifecycle progression, custody/QA revert conditions, repeated ingredient batches, correction events, and read verification helpers in isolated EVM runs.
- **Tanglish:** *Python connect panradhukku munnaadiye `blockchain/`-la 29 Hardhat automated tests eluthi ovvoru contract rule-um revert check-um verify pannirukkom.*

---

## Category 6: MetaMask & Wallet Signing (Q46–Q54)

### Q46. Why must stakeholders link and verify a wallet using EIP-191 instead of just typing their wallet address into a profile form?
- **Answer:** Anyone can copy-paste another person's public `0x...` address from an explorer. By issuing a server-generated single-use nonce challenge and verifying an EIP-191 `personal_sign` cryptographic signature against that address (`wallet_service.py`), AURA TRACE mathematically proves the logged-in user controls the corresponding private key.
- **Tanglish:** *Yaar venalum innoruththaroda public `0x` wallet address copy panni paste pannalaam. Adhunala server oru one-time challenge kuduthu MetaMask-la signature podavechu verify panni dhaan private key ownership confirm panrom.*

### Q47. Does the Flask backend or MySQL database ever store a stakeholder's MetaMask private key or seed phrase?
- **Answer:** Never. Only the public `0x...` Ethereum address and verification audit metadata are stored in MySQL (`users`, `wallet_challenges`, `wallet_governance_events`). All signatures and transaction approvals execute locally inside the user's browser MetaMask extension.
- **Tanglish:** *Illave illa! Private key-o 12-word seed phrase-o enga DB/backend-la save aagadhu. Public address mattum DB-la irukkum; sign ellam user browser MetaMask-la dhaan nadakkum.*

### Q48. Walk through what happens when a stakeholder signs a batch transaction in MetaMask.
- **Answer:** First, Flask creates the MySQL operational record and prepares the exact ABI-encoded transaction calldata + gas parameters via Web3.py. Next, `wallet_web3.js` checks that MetaMask matches `chainId 31337` and the user's verified `wallet_address`, triggers `eth_sendTransaction`, receives the `tx_hash`, and submits it to Flask for 14-point on-chain receipt reconciliation.
- **Tanglish:** *Backend exact transaction calldata ready panni kuduthudum; user browser-la `wallet_web3.js` network/wallet check panni MetaMask popup open pannum. Sign panni submit aanadhum `tx_hash` backend-ku poi 14-point receipt verification mudinjadhum confirmed aagum.*

### Q49. What did your live physical MetaMask test on Day 22 verify?
- **Answer:** Using an isolated test environment (`auratrace_test`, port `5050`, isolated Anvil `8546`), farmer `mm_farmer@synthetic.local` (`user_id = 1657`) completed real EIP-191 ownership verification (`challenge_id = 255`), received admin `registerAccount()` authorization, signed batch `AT-HB-20261221-CC0F97` in MetaMask (`block #5`, `580,182` gas), emitted `HerbBatchRegistered`, passed wrong-network rejection testing, and achieved `verified_match` integrity.
- **Tanglish:** *Day 22-la real MetaMask extension vechu EIP-191 ownership verify panni, admin role approve panni, pudhu batch-a MetaMask popup-la sign panni block #5-la mine panni `verified_match` eduthom.*

### Q50. What protects against replay attacks on wallet ownership verification (`wallet_challenges`)?
- **Answer:** Each `wallet_challenges` record contains a cryptographically random nonce, user ID binding, expiry timestamp, and single-use `status` transition (`pending` -> `verified`/`expired`), preventing reuse of captured historical signatures.
- **Tanglish:** *Ovvoru wallet challenge-layum fresh random nonce, expiry time, and one-time use status irukkuradhaala old signature-a thiruppi use panna mudiyadhu.*

### Q51. Why must the Admin approve wallet roles both in MySQL (`admin_approval_status`) and on-chain (`registerAccount`)?
- **Answer:** MySQL approval grants off-chain web dashboard session access, while on-chain `registerAccount()` authorizes the stakeholder's public address in `AuraTraceRegistry` storage. Keeping both enforced guarantees that neither a rogue database flag nor an unapproved blockchain wallet can bypass governance.
- **Tanglish:** *MySQL approval web dashboard login-ku; smart contract `registerAccount` blockchain write permission-ku. Rendu pakkamum check irukkuradhaala oru layer bypass pannaalum innoru layer block pannidum.*

### Q52. What happens if a suspended user's wallet was previously registered on-chain?
- **Answer:** Off-chain `session_version` revocation immediately invalidates active Flask cookies, and the admin executes `revokeAccount(walletAddress)` on `AuraTraceRegistry.sol`, permanently disabling that wallet from calling future on-chain write methods while preserving older historical event attribution.
- **Tanglish:** *User suspend aana session version increment aagi website-la kick out aagiduvaanga, plus blockchain-la `revokeAccount` call panni andha wallet thiruppi write panna mudiyama thadukkalaam.*

### Q53. Why did `wallet_web3.js` reject a transaction if the user switched MetaMask to another network?
- **Answer:** Before invoking wallet signing, `wallet_web3.js` verifies `eth_chainId === '0x7a69'` (`31337`), preventing users from accidentally submitting local calldata to a live or wrong Ethereum chain.
- **Tanglish:** *Signing start panradhukku munnaadiye MetaMask `chainId 31337`-la dhaan irukka-nu JS check pannum; vera network irundha warning kaatti sign panna vidaadhu.*

### Q54. Why must `blockchain_transactions` store both `signer_wallet_address` and the off-chain `actor_user_id`?
- **Answer:** Storing both links the human accountable stakeholder account in MySQL to the exact cryptographic EOA key that signed the Ethereum transaction, creating an unambiguous attribution trail for audits.
- **Tanglish:** *Yaar off-chain login panni submit pannanga + entha wallet key blockchain-la sign pannuchu — rendu link-um record-la irundha accountability clean-aa irukkum.*

---

## Category 7: SHA-256 & Data Integrity (Q55–Q63)

### Q55. What is canonical SHA-256 hashing (`app/services/hashing.py`) and why can't you hash a regular Python `dict` directly?
- **Answer:** Python dictionaries or whitespace variations can serialize keys in different orders or float formats (`10.5` vs `10.500`), changing the SHA-256 digest completely even when meanings match. Canonical hashing normalizes field names, fixed-scale decimals, ISO timestamps, sorted arrays, `sort_keys=True`, and compact JSON (`separators=(',', ':')`) before computing SHA-256.
- **Tanglish:** *Normal dict serialize panna space-o key order-o decimal zero-o (`10.5` vs `10.500`) maaruna kooda SHA-256 full-aa maaridum. Adhunala fields-a sorted fixed format-la canonical JSON aakki hash podrom.*

### Q56. Explain the three-way cryptographic integrity verification performed by `integrity_service.py`.
- **Answer:** During verification, AURA TRACE compares three independent sources: **(1) Stored MySQL fingerprint** (`*_hash` column), **(2) Live Recomputed SHA-256** freshly calculated from current MySQL operational row values + supporting file SHA-256 digests, and **(3) On-chain `bytes32` hash** read directly from `AuraTraceRegistry`. All three must match `verified_match`; any mismatch triggers a clear tamper classification (`tamper_detected`, `evidence_mismatch`, `evidence_missing`, etc.).
- **Tanglish:** *3-way check: DB-la save aana hash == current DB values-la irundhu ippo fresh-aa podura hash == Blockchain contract-la lock aana hash. Indha moonum match aana mattum dhaan `verified_match`; onnu maarunaalum tampering catch aagidum.*

### Q57. How does AURA TRACE detect if someone replaces a farmer's herb photo or a lab PDF certificate on disk without touching MySQL text columns?
- **Answer:** Supporting files are hashed at upload time (`photo_sha256` / `certificate_sha256`), and that file digest is embedded inside the canonical event payload before anchoring on-chain. During integrity verification, `integrity_service.py` re-reads the physical file on disk, recomputes its SHA-256, and catches byte modifications (`evidence_mismatch`) or deletion (`evidence_missing`).
- **Tanglish:** *Photo illa Lab PDF upload pannumbodhe adhodha SHA-256 hash-a canonical JSON-kulla serthu blockchain-la pottuduvom. Later file edit/delete panna disk hash maaridum — udane `evidence_mismatch` / `evidence_missing` varum.*

### Q58. Why are schema versions (`1.0`, `1.1`) tracked alongside stored fingerprints?
- **Answer:** As requirements evolved (e.g., adding wild-harvest privacy/photo fields in Day 9–10 v1.1), existing historical batches hashed under v1.0 still need exact deterministic recomputation. Versioned canonical builders ensure legacy and modern events compute accurately without invalidating older records.
- **Tanglish:** *Pudhu fields add pannumbodhu old events verification break aagama irukka `schema_version` (`1.0`, `1.1`) save panni respective builder valiya verify panrom.*

### Q59. What happened during your Day 21 Forward Correction, and how do you explain "cryptographic integrity vs. physical data validity"?
- **Answer:** Cryptographic integrity (`verified_match`) proves that numbers have not been altered since blockchain anchoring—even if unrealistic synthetic moisture/yield inputs were originally entered. After discovering an early synthetic mass-balance mismatch on Day 21, we added server-side dry-matter mass-balance checks (`drying` method validation), revoked the earlier synthetic QR with an audit reason, appended transparency records, and produced a physically consistent retained *Harmony Blend* (`AT-PD-20261220-4C7170`).
- **Tanglish:** *Blockchain hash match aaguradhu "data upload pannadhukku apram maaraala"-nu mattum dhaan prove pannum; input-e thappa irundha adha physical validation dhaan check pannum. Adha Day 21-la kandupudichu server dry-matter mass-balance rule add panni corrected product create pannom.*

### Q60. What tamper scenarios are demonstrated in the `/admin/integrity/demonstration` Integrity Showcase?
- **Answer:** Using strictly isolated temporary fixtures protected by `assert_isolated_tamper_target()`, the showcase demonstrates 7 tamper/failure states: database field tampering, stored-hash corruption, dual DB+hash tampering, supporting evidence mismatch, missing evidence file, incomplete product lineage, and blockchain unavailability / `reconciliation_required`.
- **Tanglish:** *Isolated sandbox-la real data touch pannaama DB value maathuradhu, file edit/delete panradhu, incomplete lineage maari 7 tampering cases live-aa prove panni kaattuvom.*

### Q61. Why can't an attacker who has MySQL write access bypass integrity checks by updating BOTH the batch quantity AND the stored `collection_hash` column in MySQL?
- **Answer:** Even if an attacker edits both MySQL values and the local stored hash column so they match each other, the third leg—the immutable on-chain `bytes32` digest stored in `AuraTraceRegistry`—still holds the original hash and immediately flags a mismatch (`tamper_detected`).
- **Tanglish:** *Hacker DB value-ayum DB hash-ayum rendu serthu maathunaalum blockchain-la irukkura original hash-a maatha mudiyadhu — adhunala mismatch confirm-aa pidippom.*

### Q62. Does batch lineage integrity also inspect parent herb batches when verifying a finished product?
- **Answer:** Yes. Verifying a finished product recursively walks every `product_ingredients` batch and every linked lifecycle event (`Collection`, `CustodyTransfer`, `Processing`, `QualityInspection`, `ProductFormulation`) so tampering with a single raw-herb collection event causes the final product verification to fail.
- **Tanglish:** *Final medicine verify pannumbodhu adha product table mattum illa, adhu use panna ella herb batches-oda farm collection, transport, processing, lab QA events ellame clean-aa irundha dhaan full Verified varum.*

### Q63. How does `upload_security.py` compute and bind file evidence safely?
- **Answer:** It enforces MIME/extension allowlists (`JPG/PNG/WEBP` photos, `PDF` certificates), reads magic header bytes, caps file sizes, stores files with sanitized UUID filenames outside public static directories (`uploads/`), and returns exact SHA-256 checksums for canonical hashing.
- **Tanglish:** *Allowed file types mattum magic byte check panni, size limit paathu, public web folder-ku veliya random UUID name-la save panni adhodha SHA-256 hash compute pannudhu.*

---

## Category 8: GPS & Location Privacy (Q64–Q72)

### Q64. How does AURA TRACE capture geographic harvest coordinates?
- **Answer:** On the farmer collection form (`app/static/js/geolocation.js`), farmers can trigger the browser Geolocation API (`navigator.geolocation.getCurrentPosition`) to capture live GPS coordinates plus estimated accuracy in metres, or manually click/drag a marker on an interactive Leaflet 1.9.4 + OpenStreetMap map if GPS is weak.
- **Tanglish:** *Farmer browser GPS button click panni live lat/lon + accuracy meter edukkalaam, illana Leaflet map-la manual-aa correct location pin panlaam.*

### Q65. What happened during your physical smartphone GPS test on Day 22?
- **Answer:** Testing via a real Android Chrome browser tunneled over USB (`adb reverse tcp:5050 tcp:5050`) on the isolated server captured live device coordinates with an estimated accuracy of **±32 metres**, displayed the map marker cleanly, cleared device accuracy automatically when moved manually, and refrained from submitting or storing personal coordinates.
- **Tanglish:** *Day 22-la real Android phone-la USB port forwarding valiya live browser GPS capture test panni ±32m accuracy check pannom; privacy-kaaga real home coordinates DB-la save pannaama verify mattum pannom.*

### Q66. Why does manual marker movement clear the recorded `gps_accuracy_meters` value?
- **Answer:** Reporting hardware GPS accuracy (`±32 m`) for a manually dragged pin would misrepresent precision. Clearing device accuracy when the user moves the marker maintains truthful metadata provenance.
- **Tanglish:** *Phone GPS kudutha meter accuracy, user kaiyaala map pin move pannuna apram valid illa — adhunala pin move panna udane accuracy field clear panniduvom.*

### Q67. Explain how Wild-Harvest Privacy works in AURA TRACE.
- **Answer:** Medicinal species vulnerable to poaching or ecological depletion can carry `is_wild_harvest` / `location_privacy_level` rules (`exact_private` vs `regional_only`). Exact latitude/longitude values remain protected off-public views, while the public consumer verification map (`/verify/<token>`) renders generalized district/region polygons or coarse approximate coordinates.
- **Tanglish:** *Rare medicinal plant wild-la edutha, exact spot public-ku kaattaama regional/district circle mattum map-la kaatti wild biodiversity-a protect panrom.*

### Q68. Why did you choose Leaflet 1.9.4 and OpenStreetMap instead of Google Maps API?
- **Answer:** Leaflet 1.9.4 + OpenStreetMap is free, open-source, self-hostable without billing keys or vendor lock-in, works smoothly across desktop and mobile viewports, and satisfies the project's no-paid-API rule—while properly attributing Leaflet (BSD-2-Clause) and OpenStreetMap contributors (`© OpenStreetMap`).
- **Tanglish:** *Google Maps-ku billing card / paid API key venum; Leaflet + OpenStreetMap free open-source, fast-aa load aagum, and project rules-ku 100% fit aagudhu.*

### Q69. Are Leaflets' JS/CSS libraries loaded from third-party CDNs or hosted locally?
- **Answer:** Leaflet 1.9.4 assets and attribution/license notices are vendored locally inside `app/static/vendor/leaflet/` (alongside strict CSP controls), ensuring reliable rendering, subresource consistency, and full license compliance.
- **Tanglish:** *Third-party CDN down aana kooda map work aaga + CSP policy clean-aa irukka Leaflet files local `static/vendor/leaflet/` folder-laye license notice-oda vechirukkom.*

### Q70. What validation prevents impossible coordinates (e.g., latitude 999 or string injection) from reaching the database?
- **Answer:** Both frontend form constraints and backend validators in `collection_service.py` reject non-numeric inputs and enforce valid WGS-84 bounds (`-90 <= latitude <= 90`, `-180 <= longitude <= 180`).
- **Tanglish:** *Frontend and backend rendulayum latitude `-90 to +90` and longitude `-180 to +180` range check panni wrong/garbage values reject panrom.*

### Q71. How does the Consumer Portal display geographic traceability without leaking private coordinates?
- **Answer:** The portal draws regional origin markers and supply-chain journey waypoints using privacy-filtered location summaries (`state`, `district`, `region`, and generalized coordinates when privacy rules apply), honoring wild-harvest protections.
- **Tanglish:** *Consumer map-la origin state/district region and verified hubs mattum generalized-aa kaattum; sensitive farm pin public-la expose aagaadhu.*

### Q72. What honest limitation exists regarding smartphone GPS validation in AURA TRACE?
- **Answer:** While physical browser geolocation was verified via USB reverse forwarding on an Android phone (`±32 m`), outdoor field trials across rural farms and printed adhesive label scanning over varying lighting conditions remain pending as future work.
- **Tanglish:** *Phone GPS & camera QR screen-la test panni pass aagiduchu, aana real remote villages network & printed medicine bottle stickers-oda field testing future enhancement-aa honest-aa note pannirukkom.*

---

## Category 9: QR Codes (Q73–Q81)

### Q73. How are QR verification tokens generated so an attacker cannot guess valid product URLs sequentially?
- **Answer:** Instead of auto-increment integer IDs like `/verify/1`, `/verify/2`, `qr_service.py` generates high-entropy cryptographically random tokens (`secrets.token_urlsafe`), preventing enumeration of internal inventory.
- **Tanglish:** *`/verify/1`, `/verify/2`-nu sequential ID potta yar venalum guess panni ellam paakkalaam. Adhunala `secrets.token_urlsafe` random token generate panrom.*

### Q74. Why do generated QR codes use Python `qrcode` supporting both PNG and SVG formats?
- **Answer:** PNG exports serve quick raster inspection, on-screen verification, and automated Python PNG decoding validation, while vector SVG outputs scale cleanly without pixelation for commercial packaging labels and printable HTML/PDF label templates.
- **Tanglish:** *PNG screen inspection & QR decoder test-ku useful; vector SVG bottle labels-la entha size-la print pannaalum blur aagama sharp-aa irukka use panrom.*

### Q75. How did you programmatically prove that generated QR images are actually decodable?
- **Answer:** Day 19 automated tests run a real decoder (`cv2.QRCodeDetector` / QR decode pass) directly on the generated PNG byte output and verify the decoded URL matches `PUBLIC_BASE_URL + "/verify/" + qr_token`.
- **Tanglish:** *QR PNG create pannadhum summa file save aacha-nu paakkaama code valiya real QR decoder pottu scan panni exact URL thiruppi varudha-nu test panrom.*

### Q76. Why is `PUBLIC_BASE_URL` configuration critical for QR security?
- **Answer:** If a Flask app constructs QR URLs dynamically from HTTP `request.host`, a Host-header poisoning attack could trick the generator into embedding an attacker's phishing domain inside packaging labels. Pinning QR URLs to validated `PUBLIC_BASE_URL` guarantees trusted origins.
- **Tanglish:** *`request.host` use panna hacker Host header maathi QR-kulla avanga fake website link poda mudiyum; adhunala trusted `PUBLIC_BASE_URL` config-la fix pannirukkom.*

### Q77. What happens when an active QR code is revoked and replaced?
- **Answer:** Revocation updates `is_active = 0`, records the revocation timestamp, actor, and mandatory reason in `qr_codes` + `audit_logs`, and leaves the historical record preserved. Public requests to a revoked token return **HTTP `410 Gone`** with a clear revocation warning page. A replacement token can then be issued safely under the single-active-QR constraint.
- **Tanglish:** *QR revoke aana udane `is_active = 0` aagi `410 Gone` page kaattum ("this QR is revoked") with reason; old history delete aagadhu, venumna pudhu active QR generate pannikalaam.*

### Q78. What happens if someone queries a completely fake or malformed QR token?
- **Answer:** Unknown or invalid tokens return an unambiguous unverified / HTTP `404` notice without leaking internal database existence counts or stack traces, and repeated brute-force token probing is throttled by rate limiting.
- **Tanglish:** *Thappana illa fake QR token scan panna clear-aa "Invalid/Not Found" notice kaattum, database errors-o details-o veliya varadhu, plus rate limiter brute-force thadukkum.*

### Q79. Describe what happened during your physical smartphone camera QR scan test (Day 22) and the technical bug you resolved.
- **Answer:** When scanning the synthetic QR (`http://127.0.0.1:5050/verify/...`) displayed on the laptop via an Android phone camera over `adb reverse`, initial scans failed intermittently because Windows ADB reverse port mappings dropped when the device paused. Investigating `adb.exe reverse` drops and running a reliable USB reverse bridge restored connectivity, allowing the Android camera scan to open `AT-PD-20261221-2FF638` with `HTTP 200`, `verified_match`, and incremented `scan_count`.
- **Tanglish:** *Phone camera scan pannumbodhu USB ADB reverse mapping drop aanadhaala site open aagala; adha diagnose panni USB reverse forwarding restore pannadhum phone browser-la `HTTP 200`-oda full verified product page open aachu.*

### Q80. Tough Evaluator Question: "Suppose an authentic bottle's genuine QR code is photocopied and stuck onto 500 fake bottles. Can AURA TRACE detect that?"
- **Answer:** Pure passive QR codes prove the *underlying batch record is genuine*, not physical anti-tamper uniqueness unless serialized per unit or scanned with anomaly telemetry. AURA TRACE mitigates cloning signals by tracking `scan_count`, last scan timestamps, and supporting per-label **QR revocation (`HTTP 410`)** + anomaly monitoring, while documenting serialized NFC/per-bottle cryptographic scratch-off codes as a natural physical anti-counterfeiting extension.
- **Tanglish:** *Tough Question Answer: Oru real bottle QR-a copy panni 500 fake bottle-la ottuna, QR scan panni original record paakalaam; adha pidikka `scan_count` spike tracking + admin instant `QR Revoke (410 Gone)` vechirukkom, future-la per-bottle scratch-off PIN illa NFC add panna full physical anti-clone kedaikkum.*

### Q81. How are QR scan counts protected from fake inflation while still letting real scans work?
- **Answer:** Public `/verify/<token>` endpoints apply rate limiting (`5` requests per burst window in the current limiter setup) while atomically incrementing `scan_count` and updating `last_scanned_at` for valid active tokens; rate-limited bursts return HTTP `429` safely without disabling limiter rules.
- **Tanglish:** *Valid QR scan panna `scan_count` increment aagum; same IP-la irundhu spam/flood pannuna rate limiter `429 Too Many Requests` pottu stop pannidum.*

---

## Category 10: Authentication & Security (Q82–Q90)

### Q82. How are user passwords stored, and what protects login endpoints from brute-force attacks?
- **Answer:** Passwords are hashed using Werkzeug's salted strong cryptographic password hashing (`scrypt` / `pbkdf2` via `generate_password_hash` / `check_password_hash`), never plaintext or unsalted MD5/SHA-1. Login routes enforce server-side failed-attempt rate limiting and generic error messages so attackers cannot enumerate valid emails.
- **Tanglish:** *Passwords plain text-aa illaama salted strong hash-aa save aagudhu. Login page-la thappa try pannite irundha rate limit block pannidum, plus "email irukka illaya"-nu hint kooda error message-la varadhu.*

### Q83. What is `session_version` revocation and why is it better than simple logout?
- **Answer:** Standard cookie deletion only logs out the browser that clicked "Logout"—if an admin suspends an employee whose session cookie was stolen elsewhere, that attacker could stay logged in until cookie expiry. Storing `session_version` on the `users` table and embedding it inside signed session cookies forces `before_request` checks to invalidate *every* active browser session instantly when the admin increments `session_version` upon suspension.
- **Tanglish:** *User-a admin suspend panna avanga vera phone/laptop-la login panni irundhaalum udane veliya poganum — cookie-la `session_version` check panni DB version mismatch aana udane ella active sessions-um cut aagidum.*

### Q84. How does AURA TRACE prevent Session Fixation and Cross-Site Request Forgery (CSRF)?
- **Answer:** Upon successful authentication, the session state is cleared and rotated (`session.clear()`) before assigning authenticated claims, defeating session fixation. Every state-changing `POST` route validates a cryptographic per-session CSRF token injected into forms and headers (`X-CSRFToken`), rejecting forged cross-site requests with `HTTP 403`.
- **Tanglish:** *Login aanadhum `session.clear()` panni fresh session create panradhaala session fixation varadhu; ovvoru form & JS POST request-kkum hidden CSRF token verify panradhaala cross-site fake requests block aagum.*

### Q85. How do you protect against Insecure Direct Object Reference (IDOR) across stakeholder dashboards?
- **Answer:** Route decorators verify role membership, and service queries scope operational actions by `owner_user_id` / custody ownership (`farmer_id`, `current_custodian_id`, etc.). For instance, Farmer A attempting to submit a custody transfer or view/modify Farmer B's private collection batch gets `403`/`404` authorization denial.
- **Tanglish:** *URL-la ID maathi Farmer A innoru Farmer B-oda batch details edit/transfer panna try panna, backend role + owner ID check panni `403` reject pannidum.*

### Q86. How are Open Redirects prevented on `?next=` login parameters?
- **Answer:** Post-login redirects parse target URLs carefully, verifying matching scheme/netloc or relative path safety (`is_safe_redirect_url`), stripping protocol-relative (`//evil.com`) or external URLs before redirecting.
- **Tanglish:** *Login page `?next=https://evil.com` maari external link potta check panni ignore pannidum; local safe paths mattum allow pannum.*

### Q87. Why are uploaded collection photos and lab PDFs NOT placed under `app/static/`?
- **Answer:** Anything inside `app/static/` is directly downloadable by unauthenticated users if they guess a path. Private evidence files are written outside `static/` into protected storage and served strictly through authenticated, role/ownership-authorized Flask download routes.
- **Tanglish:** *`static/` folder-la potta link therinjadhum yar venalum direct-aa download pannalaam. Adhunala private photos & lab PDFs-a secure private folder-la vechu authenticated authorized routes valiya mattum serve panrom.*

### Q88. Summarize the Day 22 Security Audit findings (`SEC-01` to `SEC-07`) and your current dependency audit status.
- **Answer:** Day 22 hardened cookie flags (`HttpOnly`, `SameSite=Lax`, conditional `Secure`), CSRF/trusted-host/CSP enforcement, private upload path sanitization, session-version rotation, and upload verification checks (`SEC-01`–`SEC-07`). Honestly documenting limitations: `npm audit --omit=dev` shows **0 runtime vulnerabilities**, while `npm audit` flags **20 devDependency-only advisories** inside Hardhat 3 tooling, and Python `pip-audit` requires online vulnerability DB access that was offline in this sandbox.
- **Tanglish:** *Day 22 audit-la cookies, CSP, CSRF, private uploads ellam harden pannom. Honest status: Node runtime dependencies 0 bugs, dev-only Hardhat packages-la 20 advisories irukku; `pip-audit` offline environment-la online DB check panna pending-aa irukku.*

### Q89. How are secrets kept out of GitHub in AURA TRACE?
- **Answer:** `.gitignore` strictly excludes `.env`, `backups/`, `uploads/`, `blockchain/anvil_state/`, `venv/`, `node_modules/`, and logs. Before every commit/push, automated secret scans verify zero credentials, private keys, mnemonics, or raw operational QR tokens appear in tracked files or screenshots.
- **Tanglish:** *`.env`, passwords, private keys, backups, uploads, Anvil state ellam `.gitignore`-la irukku; push panradhukku munnaadi automated secret scan panni verify panrom.*

### Q90. Why are all automated security tests strictly blocked from targeting `auratrace`?
- **Answer:** Security tests execute destructive invalid inputs, rate-limit exhaustions, and intentional DB tampering simulations. Running them against the real database would corrupt retained operational evidence—hence `assert_isolated_test_environment()` restricts them exclusively to `auratrace_test` + ephemeral Anvil nodes.
- **Tanglish:** *Security test-la intentional-aa wrong inputs, lockouts, tampering pannuvom — adhu live database-a damage pannaama irukka test guard checks strict-aa `auratrace_test` mattum allow pannudhu.*

---

## Category 11: Testing & Performance (Q91–Q99)

### Q91. How many automated tests exist in AURA TRACE and how are they run?
- **Answer:** The project has **171 verified passing automated tests**: **142 Python integration/security/unit tests** (`tests/test_day3*.py` through `tests/test_day23*.py` executed against isolated `auratrace_test` + ephemeral Anvil) and **29 Solidity Hardhat tests** (`npx hardhat test`).
- **Tanglish:** *Moththam **171 automated tests** pass aagi irukku — `142` Python backend/security/integration tests + `29` Hardhat Solidity contract tests.*

### Q92. What optimization bottlenecks did you find in Day 23 benchmarking, and how did you fix them?
- **Answer:** Profiling identified three bottlenecks: (1) per-request MySQL TCP/auth handshake overhead, (2) missing composite indexes on dashboard/event queries causing full-table scans, and (3) duplicate Web3/JSON-RPC calls verifying the same deployment identity or batch hashes multiple times per HTTP page load. Day 23 introduced MySQL connection pooling in `app/db.py`, 15 non-destructive indexes via Migration `012`, and request-scoped Flask `g` deduplication in `blockchain_service.py` & `integrity_service.py`.
- **Tanglish:** *Ovvoru request-kkum pudhu DB connect panradhu, SQL indexes illadhadhu, ore page-la duplicate RPC calls ponadhu dhaan main bottleneck. Pooling + 15 indexes + request-scoped RPC deduplication pottu speed increase pannom.*

### Q93. Quote actual measured before-and-after Day 23 latency improvements.
- **Answer:** On `n = 15` measured iterations per route in `auratrace_test` + ephemeral Anvil: **Public Verification (`/verify/qr/<token>`)** improved median latency from **4,567.97 ms to 306.52 ms (-93.3% / 14.9x faster)** and p95 from `4,728.85 ms` to `404.79 ms`; **Admin Integrity (`/admin/integrity`)** dropped from **7,300.69 ms to 617.92 ms (-91.5% / 11.8x faster, p95: `7,777.77 -> 652.36 ms`)**; and **Stakeholder Dashboards (`/dashboard/*`)** dropped from **88.38–419.41 ms down to 4.65–28.23 ms (14.9x–24.2x faster)**.
- **Tanglish:** *Measured result (`auratrace_test`): Consumer QR page `4,567.97 ms`-la irundhu `306.52 ms`-ku (~14.9x faster), Integrity Centre `7,300.69 ms`-la irundhu `617.92 ms`-ku (~11.8x faster), dashboards `14.9x–24.2x` faster aachu.*

### Q94. How did you verify concurrency safely on `/` and `/verify/qr/<token>` in Day 23?
- **Answer:** Bounded isolated load tests on `auratrace_test` achieved **40/40 HTTP `200`** on `/` (`8` workers, `96.02 req/s`, `0` errors) and **24/24 HTTP `200`** on `/verify/qr/<token>` (`6` workers, `3.15 req/s`, `0` errors — using a temporary test-only rate-limit override strictly for latency measurement, while production limiter tests restored and confirmed `HTTP 429` enforcement beyond 5 burst requests).
- **Tanglish:** *Homepage 40 concurrent hits (`96.02 req/s`) + QR portal 24 concurrent hits (`3.15 req/s`) ellame 0 errors-oda pass aachu; production rate limit (`429`) test panniyum intact-aa confirm pannom.*

### Q95. What responsive viewports were verified across your Day 23 browser audit?
- **Answer:** Headless Playwright Chromium checks verified layouts across desktop (**1920×1080**, **1440×900**, **1024×768**), tablet (**768×1024**), and mobile (**390×844**, **360×800**) with `0` horizontal overflow, `0` broken/missing-alt images, `0` unlabeled controls, and `0` console or failed network errors.
- **Tanglish:** *Desktop (1920, 1440, 1024), Tablet (768), and Mobile (390, 360) ellathulayum Playwright browser vechu overflow illama clean layout & console zero errors verify pannirukkom.*

### Q96. Why must tests spin up an `EphemeralAnvilNode` instead of connecting to port `8545`?
- **Answer:** Port `8545` hosts the preserved primary persistent Anvil node (`deployment_id = 52`, block `157`, `[8, 42, 2]`). Spawning ephemeral Anvil instances on alternate ports inside tests guarantees clean initial chain state, deterministic parallel-safe tests, and zero pollution of demonstration blocks.
- **Tanglish:** *Port `8545` namma main preserved demonstration chain; test ellam temporary separate Anvil port-la run aana dhaan main blockchain counts `[8, 42, 2]` corrupt aagaama irukkum.*

### Q97. Why do you state "WCAG AA practices applied" rather than claiming "officially certified WCAG AA compliance"?
- **Answer:** AURA TRACE implements concrete accessibility improvements—visible keyboard focus rings (`:focus-visible`), semantic HTML landmarks, ARIA labels, icon+text status badges (never color-only), and legible contrast—which have been browser-verified, whereas formal certification requires an accredited third-party accessibility audit across screen-reader combinations.
- **Tanglish:** *Focus rings, labels, screen-reader friendly structure ellam add panni browser check pannirukkom, aana third-party official audit pannadha naala honest-aa "WCAG AA practices implemented"-nu solrom.*

### Q98. How did you verify static asset caching and asset optimization in Day 23?
- **Answer:** Day 23 compressed all 8 botanical JPEGs cleanly (`6,200,747 B -> 663,898 B`, **89.3% byte savings**), added explicit `width`/`height`, `decoding="async"`, `fetchpriority="high"` on the hero banner, and configured `SEND_FILE_MAX_AGE_DEFAULT = 3600` alongside locally vendored Leaflet/Bootstrap assets with zero third-party CDN bloat.
- **Tanglish:** *8 botanical JPEGs `6.20 MB`-la irundhu `663 KB`-aa (`89.3%` reduction) optimize panni `SEND_FILE_MAX_AGE_DEFAULT = 3600` cache headers vechu fast-aa load aagura maari tune pannirukkom.*

### Q99. What happens if the MySQL connection pool is temporarily exhausted under high concurrency?
- **Answer:** `app/db.py` handles pool exhaustion safely without corrupting request context state—unacquired requests fail gracefully or wait cleanly rather than leaking half-open global connections across threads.
- **Tanglish:** *Pool full aanaalum oru user transaction innoru user request kooda mix aagama clean error handling panrom.*

---

## Category 12: Limitations & Future Development (Q100–Q108)

### Q100. Tough Evaluator Question: "What if a dishonest farmer mixes grass with Ashwagandha BEFORE clicking 'Register Batch'? Can blockchain detect fake physical input?" ("Garbage In, Garbage Out")
- **Answer:** **No pure software or blockchain system can verify physical botanical identity from the air before digitization** (the classic Oracle / "Garbage-In, Garbage-Out" limitation). AURA TRACE solves accountability and downstream detection: the farmer's signed photograph, GPS capture, and wallet address are permanently attributed on-chain, and subsequent independent laboratory testing (`quality_inspector` + uploaded PDF certificate + moisture/mass-balance checks) intercepts adulterated material before manufacturing—leaving non-repudiable attribution on who supplied the failed batch.
- **Tanglish:** *Tough Question Answer: Sensor illaama raw-aa herb kulla enna irukku-nu software-aala guess panna mudiyadhu (Garbage-In, Garbage-Out limit). Aana AURA TRACE-la farmer photo+GPS+wallet sign permanently lock aagidum; apram independent Lab Inspector test panni adulterated-na Fail panniduvaar, appo yaar thappu pannanga-nu 100% proof irukkum.*

### Q101. What happens in AURA TRACE if the local Anvil RPC node temporarily goes offline while Flask is running?
- **Answer:** Flask operational pages remain readable from MySQL, write anchoring fails cleanly with explicit `reconciliation_required` / RPC-unavailable handling rather than crashing or hanging indefinitely (bounded Web3 timeouts), and the Integrity Centre + Consumer Portal truthfully display a *"Blockchain RPC Unavailable / Verification Unavailable"* notice rather than fabricating a verified badge.
- **Tanglish:** *Anvil offline aana Flask crash aagadhu; verification page honest-aa "Blockchain temporarily unavailable — cannot verify right now"-nu warn pannum, fake green tick kaattaadhu.*

### Q102. Explain the current scalability bounds of running Flask + MySQL + local single-node Anvil on one Windows machine.
- **Answer:** Running threaded Flask dev server + single local Anvil state file (`15.8 ms` consumer reads) validates academic full-stack feasibility well, but production multi-state deployments require WSGI workers (Gunicorn/Waitress behind Nginx TLS), replicated MySQL storage, multi-validator or Layer-2 EVM networks, and encrypted cloud KMS/hardware wallets instead of one local node.
- **Tanglish:** *Laptop demo-ku threaded Flask + single Anvil super-aa work aagudhu; aana real nationwide production-ku Nginx + WSGI multi-workers + MySQL replicas + multi-node EVM/L2 network venum.*

### Q103. Why didn't you test printed adhesive packaging labels on real medicine bottles yet?
- **Answer:** Day 22 physically verified a live Android camera scan of our scannable QR displayed on screen through USB reverse forwarding (`HTTP 200`, `AT-PD-20261221-2FF638`). Printed sticker curvature, ink contrast under retail store lighting, and public HTTPS domain scanning remain unexecuted physical field steps and are explicitly recorded as pending.
- **Tanglish:** *Screen-la kaattina QR-a phone camera scan panni test panninom; real bottle-la print panni otti curved surface & lighting testing future work-aa honest-aa note pannirukkom.*

### Q104. How do you explain the two historical limitations documented transparently in your reports: (a) 19 historical transactions and (b) synthetic trials?
- **Answer:** (a) 19 early Days 16–18 transactions were mined on pre-persistence Hardhat memory, so they honestly remain `reconciliation_required` while Deployment ID `52` hosts live persistent Anvil verification; (b) All datasets in AURA TRACE (including *Harmony Blend* `AT-PD-20261220-4C7170`, moisture/yield trials, and Android `±32 m` demo scans) are synthetic academic demonstrations rather than real commercial batches.
- **Tanglish:** *Rendu honest disclosures: (1) Old Hardhat memory restart-la pona 19 txns `reconciliation_required`-aa irukku; (2) Ella batches, lab reports, and GPS demos project evaluation-kaana synthetic test records dhaan, real commercial medicine illa.*

### Q105. What automated tools or hardware could upgrade AURA TRACE in Phase 2 / Future Work?
- **Answer:** Future upgrades include: (1) IoT cold-chain / humidity telemetry loggers automatically signing transit readings, (2) AI-assisted herb leaf/root image classification integrated at collection time to flag visual adulteration before submission, (3) tamper-evident NFC / serialized scratch-off unit QR tags, and (4) AYUSH / WHO-GACP automated regulatory PDF export bridges.
- **Tanglish:** *Future scope: Transport temperature/humidity IoT sensors, AI herb photo recognition, bottle-by-bottle NFC/scratch-off anti-clone tags, and automatic AYUSH regulatory reports.*

### Q106. If an auditor asks why `auratrace` shows `16` tables and `[8, 42, 2]` contract counts instead of `0` empty tables, how do you justify the retained baseline?
- **Answer:** The retained dataset in `auratrace` and Deployment ID `52` provides reproducible live demonstration evidence—covering 7 herb batches, 4 products, corrected `AT-PD-20261220-4C7170` (`verified_match`), revoked QR `163`, active QR `164`, and preserved historical audit history—while every automated test runs safely in `auratrace_test`.
- **Tanglish:** *Evaluator viva live demo kaatta `auratrace` + Anvil Deployment 52-la clean verified data (`[8, 42, 2]`, `AT-PD-20261220-4C7170`) preserve panni vechirukkom; automated tests ellaam isolated `auratrace_test`-la odum.*

### Q107. Why do `pip-audit` checks show as offline-pending in your Day 22 security report?
- **Answer:** Package vulnerability databases (PyPI / OSV advisories) require live outbound package-advisory lookups. In our locked sandbox security test window, `npm audit --omit=dev` ran cleanly offline (`0` runtime vulnerabilities), whereas live `pip-audit` resolution against external advisory feeds was documented honestly as pending online execution.
- **Tanglish:** *`npm audit` local lockfile check panni `0` runtime issues verify panniduchu; Python `pip-audit`-ku online advisory API venum, adha honest-aa pending-nu report pannirukkom.*

### Q108. What single engineering takeaway best defines AURA TRACE after 24 days of development?
- **Answer:** AURA TRACE proves that **trustworthy traceability is never "just adding blockchain"**—it demands atomic relational database engineering, canonical deterministic serialization, three-way cryptographic verification, transparent failure reporting (`reconciliation_required` instead of silent rewrites), strict test isolation, and defense-in-depth application security working seamlessly together.
- **Tanglish:** *Periya lesson enna-na blockchain mattum podhaadhu — clean MySQL locking, deterministic SHA-256 hashing, honest failure badges, strict security & test isolation ellam serndhaal dhaan unmaiyaana reliable system kedaikkum.*
