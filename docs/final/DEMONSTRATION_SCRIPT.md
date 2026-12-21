# AURA TRACE — Viva & Live Demonstration Scripts (Day 24)

Simple, natural spoken English scripts paired with Tanglish explanations in `[...]` for smooth project reviews and live viva demonstrations.

> **Important Guardrail:** Live demonstrations inspect existing retained synthetic records (`AT-PD-20261220-4C7170`, superseded `AT-PD-20261220-3C2BC3`, Day 16 batches `761E48`/`F5DBAE`/`3F21E6`) and run `/admin/integrity/demonstration` strictly on disposable isolated test fixtures — **without** creating extra primary Anvil transactions or altering operational records.

---

## Script 1 — Two-Minute Project Introduction

Good morning respected panel members. Our project is **AURA TRACE — Blockchain-Based Botanical Traceability of Ayurvedic Herbs**, with the tagline *"From Roots to Remedies — Every Step, Verified."*

In traditional Ayurvedic supply chains, consumers cannot verify where herbs were harvested, whether drying yields were genuine, or whether a batch actually passed heavy-metal and microbial laboratory testing. Storing heavy images or raw GPS coordinates directly on a blockchain is expensive and harms ecological privacy for wild-harvested medicinal plants.

To solve this, AURA TRACE uses a **two-layer architecture**. First, detailed supply-chain data, `Decimal` stock weights, geo-tagged origins, and private EXIF-stripped photographs or lab PDFs live securely in a **16-table MySQL 8.4 database**. Second, canonical **SHA-256 fingerprints** of every milestone are anchored onto a **Solidity smart contract (`AuraTraceRegistry`)** running on a persistent local **Foundry Anvil** Ethereum node, signed cleanly by each stakeholder's **MetaMask** wallet using **EIP-191** verification. Finally, manufacturers generate cryptographic QR labels (`ATQR-...`) so any consumer can scan and inspect a verified 10-stage timeline and protected district-level map without needing a login or crypto wallet. Across development, **171 automated tests pass**, and Day 23 optimization cut verification page load latency by **93.3%**.

*[Short Tanglish Summary: AURA TRACE oru hybrid traceability system — periya data, decimal stock, matrum private photos ellam MySQL 8.4 database-la irukkum; ovvoru stage-oda SHA-256 digital fingerprint mattum Solidity smart contract-la MetaMask sign pannithu store aagum. Adhanaala yaravadhu DB data mathinaalum udane tamper detect pannalam, consumer QR scan panni login illamaye history matrum safe district map-a paakalam.]*

---

## Script 2 — Five-Minute Technical Presentation Walkthrough

1. **Problem & Hybrid Design (1 min):**
   *"Why not store everything on Ethereum? Because storing tables, PDFs, and raw farm coordinates on-chain leaks farmer/wild-herb locations and creates high gas and query overhead. Instead, AURA TRACE keeps relational precision in MySQL 8.4 and anchors immutable 32-byte SHA-256 commitments on Solidity."*
   *[Full data blockchain-la potta privacy-um pogum, slow-um aagum. So relational data DB-la, proof fingerprint mattum chain-la.]*

2. **Six-Role Governance & Security Hardening (1 min):**
   *"Six roles operate with strict RBAC: Administrator, Farmer/Collector, Transporter, Processor, Quality Inspector, and Manufacturer. Passwords use salted `scrypt`, forms enforce CSRF, responses carry cryptographic nonced CSP headers, and suspending a user increments `session_version` so active cookies fail immediately. Each stakeholder proves wallet ownership via a 10-minute EIP-191 `personal_sign` challenge tied to the exact active `(chainId, contractAddress, deploymentBlockHash)`."*
   *[Ovvoru role-kum thani permission; user suspend panna `session_version` maaridum, udane logout aayidum. Server-la private key illama MetaMask-la user sign pannuvaanga.]*

3. **Supply Chain Gates & Smart Contract Enforcement (1 min):**
   *"Raw herbs flow through atomic MySQL custody transfers (`FOR UPDATE` locking), whole-batch botanical processing with dry-matter balance checks, and a mandatory lab QA gate. In `AuraTraceRegistry.sol`, `registerProduct` blocks any batch whose `qualityState != QualityState.Approved` or whose `currentCustodian != msg.sender`. When Day 21 revealed synthetic dry-matter inconsistencies in an earlier blend (`3C2BC3`), we refused to rewrite chain history — instead we audited and revoked QR `163` (`HTTP 410`) and issued a corrected blend (`4C7170`)."*
   *[QA fail aana batch-a smart contract-e manufacture panna vidama thadukkum. History overwrite pannama forward correction follow pannirukkom.]*

4. **Integrity Verification & Consumer Portal (1 min):**
   *"Our Integrity Engine verifies three sources: freshly recomputed SHA-256, stored DB hashes, and on-chain `getSupplyEvent()` plus 14 receipt checks (destination contract, block hash, signer, decoded calldata, emitted events). Even if an attacker alters both the SQL row and local hash columns, the on-chain mismatch flags `integrity_mismatch`. Public QR verification hides exact GPS coordinates and displays district centroids (`~14 km` cultivated / `~22 km` wild-harvest buffers)."*
   *[DB row-um DB hash-um renduமே attacker mathinaalum, blockchain original hash kaatikoduthudum. Public portal-la exact GPS hide pannitu district circle mattum kaatuvom.]*

5. **Testing, Performance & Honest Scope (1 min):**
   *"All 171 automated tests (142 Python + 29 Hardhat) run strictly against isolated `auratrace_test` and ephemeral Anvil nodes. Day 23 pooling, 15 composite SQL indexes, RPC keep-alive deduplication, and 89.3% JPEG compression sped up consumer verification from `4.57 s` to `306.5 ms` and Integrity Centre from `7.30 s` to `618 ms`, with zero layout overflow across 6 viewports (`1920px` to `360px`). We also state honestly that digital hashes prove integrity after anchoring — not real-world lab accreditation or printed paper QR anti-cloning."*
   *[Ellaa 171 test-um test DB-la run aagudhu, main data touch pannala. Performance 14x faster aayiduchu, honest limitations-um clear-aa sollirukkom.]*

---

## Script 3 — Detailed Ten-Minute Live Demonstration Walkthrough

> **Pre-Check Before Presenting:** Ensure `start_anvil_primary.ps1` (`8545`, block `#157`) and `.\venv\Scripts\python.exe run.py` (`5000`) are running and `/health` shows `"status": "ok"`. Keep test logins ready locally (never print credentials on slides).

1. **Step 1 — Public Landing & Infrastructure Health (`0:00–1:00`):**
   - Open `http://127.0.0.1:5000/` and show the fast-loaded botanical hero, `Verify a Product` lookup bar, and 10-herb scope.
   - *[Ippo homepage paakureenga — hero image 89% optimize pannadhala instant-aa load aagudhu.]*

2. **Step 2 — Administrator Governance & Wallet Authorizations (`1:00–2:15`):**
   - Log in as Administrator (`/dashboard/admin`). Open `/admin/users` and `/admin/blockchain/wallets` showing `day21_corr_*` accounts approved (`role_authorized` across Roles `1`–`6`) and read-only audit logs (`/admin/audit-logs`).
   - *[Admin approvals, suspension `session_version` protection, matrum wallet role authorizations inga irukku.]*

3. **Step 3 — Farmer Herb Registration & Geolocation (`2:15–3:30`):**
   - Switch to Farmer workspace (`/farmer/batches`). Open **Ashwagandha** `AT-HB-20261220-81214F` (`40.000 kg`, cultivated, Erode) and **Tulsi** `AT-HB-20261220-0D4F6B` (`25.000 kg`, wild-harvested, Nilgiris), plus open `/farmer/batches/new` briefly to demonstrate live Leaflet map marker placement and GPS vs. Manual metadata distinction without submitting redundant writes.
   - *[Farmer collection-la cultivated vs wild_harvested option matrum GPS/manual map marker capture aagum; wild herbs-ku extra privacy mask irukku.]*

4. **Step 4 — Two-Party Custody Transfer & Transportation (`3:30–4:30`):**
   - Open `/custody/transfers` showing sequential verified handoffs (`Farmer -> Transporter -> Processor -> Manufacturer`) with two-party acceptance timestamps and zero bypassed stages.
   - *[Oru stage-la irundhu adutha stage-ku sender dispatch panni receiver accept panna mattum dhaan custody maarum.]*

5. **Step 5 — Botanical Processing & Laboratory QA Gate (`4:30–5:45`):**
   - Show Processing Record (`40.000 kg -> 17.500 kg` drying, `58.50% -> 8.40%` moisture, dry-matter consistent) and QA Inspection (`AT-QA-20261220-C27AF8` passed with protected PDF COA, plus Day 16 rejected Brahmi `AT-HB-20261207-3F21E6` `qa_failed` permanently blocked from manufacturing).
   - *[Drying-la moisture balance check aagum. QA passed aana batch mattum dhaan manufacturing-ku pogum; failed batch block aayidum.]*

6. **Step 6 — Multi-Herb Manufacturing & QR Governance (`5:45–7:00`):**
   - Open Manufacturer product detail for **AURA TRACE Harmony Blend (Corrected)** (`AT-PD-20261220-4C7170`: `12.000 kg` Ashwagandha + `8.000 kg` Tulsi = `19.500 kg` powder + `0.500 kg` loss, leaving `5.500 kg` and `5.000 kg` stock).
   - Open `/manufacturer/qr` and printable label view (`/manufacturer/products/AT-PD-20261220-4C7170/qr/label`), showing single active QR `164` alongside revoked superseded QR `163` (`AT-PD-20261220-3C2BC3`).
   - *[Rendu herb batches mix panni product create pannirukkom; exact remaining stock balance maintain aagudhu. Old faulty blend QR revoke panni record-a preserve pannittom.]*

7. **Step 7 — Consumer Portal & Privacy-Protected Origin Map (`7:00–8:30`):**
   - Open active verification page for `AT-PD-20261220-4C7170` in a clean/incognito tab (demonstrating **zero login / zero MetaMask needed**). Switch between `Ashwagandha` and `Tulsi` tabs, expand 10-stage timeline steps, point out **Synthetic Demonstration Data Notice**, `Blockchain Integrity Verified`, QA summary, and ~14 km / ~22 km Leaflet regional map circles (never raw GPS!). Also visit revoked QR `163` to demonstrate `HTTP 410 Revoked`.
   - *[Consumer scan panna udane login illama 10 stages, QA verdict, matrum exact GPS illadha district map kaatum. Revoke aana QR-ku 410 Revoked kaatidum.]*

8. **Step 8 — Controlled Tampering Showcase & Integrity Centre (`8:30–10:00`):**
   - Return to Admin -> `/admin/integrity` (`deployment_id = 52`, block `#157`, `19` historical `reconciliation_required` preserved honestly).
   - Open `/admin/integrity/demonstration` and run the **Isolated Tamper Showcase** (e.g., *Double-Hash Rewrite*): explain how the isolated script deploys a disposable test contract, anchors `40.000 kg`, edits MySQL + local hashes to `99.000 kg`, and triggers immediate `integrity_mismatch` detection (`recomputed == stored DB != on-chain`), then cleans up test artifacts leaving primary `getTotalCounts() = [8, 42, 2]` completely untouched.
   - *[Tamper showcase live-aa run panni kaatuvom — isolated sandbox-laye DB record + local hash rendum mathinaalum smart contract original fingerprint mismatch-a immediate-aa pudichu kaatidum, main blockchain touch aagadhu.]*
