# AURA TRACE — Final Project Demonstration Guide (Day 21 Forward-Corrected Dataset)

## 1. Active Retained Synthetic Demonstration Dataset

Following the Day 21 Option 3 forward correction, the active retained demonstration product (**AURA TRACE Harmony Blend (Corrected)**) demonstrates the complete six-role supply chain from botanical collection through consumer QR provenance on persistent Foundry Anvil (`deployment_id = 52`):

- **Active Retained Product Name:** `AURA TRACE Harmony Blend (Corrected)` (`Powder`, `19.500 kg` output + `0.500 kg` formulation loss, `78 packs x 250.000 g`)
- **Active Product Code:** `AT-PD-20261220-4C7170` (`verified_match`, `1` active QR label)
- **Source Ingredient 1 (`Ashwagandha` — *Withania somnifera*):**
  - Batch Code: `AT-HB-20261220-81214F` (`Cultivated`)
  - Origin Region: `Erode Botanical Belt, Tamil Nadu` (~14 km public regional centroid)
  - Accounting: `40.000 kg` collected -> `17.500 kg` dried (`43.75%` yield, `58.50% -> 8.40%` moisture, dry-matter consistent) -> `12.000 kg` allocated (`60.00%` blend share) -> `5.500 kg` remaining stock
  - QA Report: `AT-QA-20261220-C27AF8` (`Passed`)
- **Source Ingredient 2 (`Tulsi` — *Ocimum tenuiflorum*):**
  - Batch Code: `AT-HB-20261220-0D4F6B` (`Wild Harvested` — ecological protection zone)
  - Origin Region: `Nilgiris District, Tamil Nadu` (~22 km protected regional centroid buffer)
  - Accounting: `25.000 kg` collected -> `13.000 kg` dried (`52.00%` yield, `52.00% -> 7.90%` moisture, dry-matter consistent) -> `8.000 kg` allocated (`40.00%` blend share) -> `5.000 kg` remaining stock
  - QA Report: `AT-QA-20261220-A470FC` (`Passed`)
- **Synthetic Stakeholder Identities (`day21_corr_*@auratrace.demo`):** Six dedicated accounts across `administrator`, `farmer_collector`, `transporter`, `processor`, `quality_inspector`, and `manufacturer`, each EIP-191 verified and authorized on-chain (`Role` 1–6).

### Superseded Dataset, On-Chain Counter Reconciliation (`[8, 42, 2]`), & Limitations
- **Superseded Synthetic Product (`AT-PD-20261220-3C2BC3`):** The initial Day 21 blend (`AT-HB-20261220-4587F0` & `AT-HB-20261220-B1E9FA`) passed cryptographic anchoring (`verified_match`), confirming that blockchain immutability preserves whatever records were anchored — including inputs entered before dry-matter validation existed. Rather than altering chain history, its QR label (`qr_id = 163`) was revoked (`HTTP 410`) via audited `revoke_product_qr()`, an immutable `PRODUCT_SUPERSEDED_CORRECTION` audit log was recorded, and all original database rows & 13 blockchain receipts remain preserved.
- **Reconciliation of `AuraTraceRegistry.getTotalCounts()` (`[8, 42, 2]` at Block `#157`):**
  - **Batches (`8`):** `4` orphaned synthetic batches from earlier aborted provisioning runs (`AT-HB-20261220-1D2D36`, `AT-HB-20261220-0356E1`, `AT-HB-20261220-685902`, `AT-HB-20261220-68085A` — intentionally unfabricated off-chain) + `2` superseded batches (`AT-HB-20261220-4587F0`, `AT-HB-20261220-B1E9FA`) + `2` corrected batches (`AT-HB-20261220-81214F`, `AT-HB-20261220-0D4F6B`).
  - **Operational Events (`42`):** `16` orphaned on-chain events from those aborted runs + `13` superseded events + `13` corrected events (blocks `#145`–`#157`).
  - **Products (`2`):** `1` superseded product (`AT-PD-20261220-3C2BC3`) + `1` corrected product (`AT-PD-20261220-4C7170`).
- **Synthetic Data & Physical Trust Boundary:** All organization names (`(Synthetic)`), manual regional coordinates, botanical photographs, and analytical laboratory values are strictly synthetic demonstration inputs. They are **not** real agricultural records, physically calibrated smartphone GPS measurements, clinical claims, or regulatory Certificates of Analysis. Cryptographic integrity (`verified_match`) proves digital consistency after anchoring, not real-world physical truth prior to entry.
- **Preserved Historical Records:** All earlier retained Day 16 demonstration batches (`AT-HB-20261207-761E48`, `AT-HB-20261207-F5DBAE`, `AT-HB-20261207-3F21E6`), Day 16 products (`AT-PD-20261207-B134E3`, `AT-PD-20261207-5F1DDA`), all `19` historical `reconciliation_required` blockchain records, and `3` historical private PDFs remain preserved untouched.
- **Tamper Protection:** `assert_isolated_tamper_target()` in `app/services/tamper_demo_service.py` explicitly blocks tamper simulation utilities from modifying any Day 16, Day 21 superseded, or Day 21 corrected retained demonstration accounts, batches, or products.

---

## 2. Safe Startup & Shutdown Procedures (Windows)

### Step 1 — Verify MySQL 8.4 LTS
- Confirm Windows service `MySQL84` is running on `127.0.0.1:3307` (database `auratrace`).
- **Never** alter, stop, or use `MySQL80` on port `3306`.

### Step 2 — Start Persistent Foundry Anvil RPC (Without Bootstrap)
```powershell
powershell -ExecutionPolicy Bypass -File "blockchain\scripts\start_anvil_primary.ps1"
```
- Loads saved ledger state from gitignored `blockchain/anvil_state/primary_state.json`.
- Fails closed if `.initialized` exists while `primary_state.json` is missing or corrupted — **never** pass `-Bootstrap` unless intentionally creating a new empty local chain after backup.

### Step 3 — Start Flask Web Application
```powershell
.\venv\Scripts\python.exe run.py
```
- Verify `http://127.0.0.1:5000/health` returns `"status": "ok"`, `mysql.database = "auratrace"`, and `blockchain.connected = true`.

### Step 4 — Create Backups & Safe Shutdown
```powershell
powershell -ExecutionPolicy Bypass -File "blockchain\scripts\backup_anvil_state.ps1"
powershell -ExecutionPolicy Bypass -File "blockchain\scripts\stop_anvil_primary.ps1"
```
- Never commit `backups/`, `uploads/`, `.env`, or `blockchain/anvil_state/` files to Git.

---

## 3. Live Walkthrough Steps (Security-Safe)

1. **Administrator Governance (`/dashboard/admin`):** Inspect approved `day21_corr_*` accounts (`/admin/users`), verify `getAccountRole` authorization on `/admin/blockchain/wallets`, inspect all confirmed Day 21 operational anchors on `/admin/integrity/events`, and inspect `AT-PD-20261220-4C7170` three-way product verification (`/integrity/products/AT-PD-20261220-4C7170`), alongside preserved superseded audit/revocation history for `AT-PD-20261220-3C2BC3`.
2. **Stakeholder Dashboards (`/dashboard/farmer`, `transporter`, `processor`, `quality-inspector`, `manufacturer`):** Demonstrate role-isolated views, exact Decimal stock (`5.500 kg` Ashwagandha and `5.000 kg` Tulsi remaining after blend allocation), and printable QR packaging governance.
3. **Consumer Provenance Portal (`/verify`):** Look up `AT-PD-20261220-4C7170` via its active QR verification route (kept private locally) to demonstrate the synthetic data notice, `Blockchain Integrity Verified` status, Ashwagandha vs. Tulsi switcher, expandable 10-stage chronological timeline, laboratory metrics summary, and protected ~14 km / ~22 km regional map centroids (and verify revoked `AT-PD-20261220-3C2BC3` QR returns `HTTP 410`).

---

## 4. Persistent Restart Acceptance Verification

During Day 21 Option 3 verification, the primary Foundry Anvil process holding both the superseded records and `AT-PD-20261220-4C7170` was backed up (`12,746,485`-byte state snapshot with SHA-256 `722d26cfed092a1190798775fa04f233f09dd25a181ec03345d80db0cc33facb`), gracefully stopped (`stop_anvil_primary.ps1`), and restarted from `primary_state.json` without `-Bootstrap` or contract redeployment. Post-restart validation confirmed identical `contract_address` (`0x5FbDB2315678afecb367f032d93F642f64180aa3`), identical `deployment_block_hash` (`0x64387bbf1200a5266458fe00d786c3eb8b2415e8ce4a6241e6edfe3170645a61`), identical `block_number` (`157`), identical `getTotalCounts()` (`[8, 42, 2]`), `13/13` matching corrected operational receipts and decoded event logs, `MAX(deployment_id) = 52` (`8` snapshots unchanged), active decoded QR label, and `verified_match` product integrity.

---

## 5. Day 22 Hardened Demonstration Guardrails & Device Testing
- Run [`SECURITY_AUDIT.md`](SECURITY_AUDIT.md) controls in place: strict nonce-based CSP, `TRUSTED_HOSTS` validation, HTTP `400`/`403`/`404`/`413`/`429`/`500` clean error handling, `ProductionConfig` fail-closed guards, and pre-Day22 verified backup checkpoint inside `backups/day22_pre_audit_checkpoint/`.
- For manual browser MetaMask or physical smartphone QR/GPS testing, follow the isolated step-by-step architecture in [`DEVICE_TESTING_GUIDE.md`](DEVICE_TESTING_GUIDE.md) and **never** expose operational MySQL, Anvil `8545`, or Flask debug mode over Wi-Fi/internet.
