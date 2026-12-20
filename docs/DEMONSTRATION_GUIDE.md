# AURA TRACE — Final Project Demonstration Guide (Day 21 Dataset)

## 1. Synthetic Demonstration Dataset Overview

The retained Day 21 synthetic product (**AURA TRACE Harmony Blend**) demonstrates the complete six-role supply chain from botanical collection through consumer QR provenance on persistent Foundry Anvil (`deployment_id = 52`):

- **Product Name:** `AURA TRACE Harmony Blend` (`Powder`, `19.500 kg` output + `0.500 kg` formulation loss, `78 packs x 250.000 g`)
- **Product Code:** `AT-PD-20261220-3C2BC3`
- **Source Ingredient 1 (`Ashwagandha` — *Withania somnifera*):**
  - Batch Code: `AT-HB-20261220-4587F0` (`Cultivated`)
  - Origin Region: `Erode Botanical Belt, Tamil Nadu` (~14 km public regional centroid)
  - Accounting: `40.000 kg` collected -> `32.000 kg` dried (`80.00%` yield) -> `12.000 kg` allocated (`60.00%` blend share) -> `20.000 kg` remaining stock
  - QA Report: `AT-QA-20261220-6AC1BC` (`Passed`)
- **Source Ingredient 2 (`Tulsi` — *Ocimum tenuiflorum*):**
  - Batch Code: `AT-HB-20261220-B1E9FA` (`Wild Harvested` — ecological protection zone)
  - Origin Region: `Nilgiris District, Tamil Nadu` (~22 km protected regional centroid buffer)
  - Accounting: `25.000 kg` collected -> `20.000 kg` cleaned (`80.00%` yield) -> `8.000 kg` allocated (`40.00%` blend share) -> `12.000 kg` remaining stock
  - QA Report: `AT-QA-20261220-CBF646` (`Passed`)
- **Synthetic Stakeholder Identities (`day21_*@auratrace.demo`):** Six dedicated accounts across `administrator`, `farmer_collector`, `transporter`, `processor`, `quality_inspector`, and `manufacturer`, each EIP-191 verified and authorized on-chain (`Role` 1–6).

### Synthetic Data & Limitations Disclosure
- All organization names (`(Synthetic)`), manual regional coordinates, botanical photographs, and analytical laboratory values are strictly synthetic demonstration inputs.
- They are **not** real agricultural records, physically calibrated smartphone GPS measurements, clinical claims, or regulatory Certificates of Analysis.
- **Preserved Historical Records:** All earlier retained Day 16 demonstration batches (`AT-HB-20261207-761E48`, `AT-HB-20261207-F5DBAE`, `AT-HB-20261207-3F21E6`), Day 16 products (`AT-PD-20261207-B134E3`, `AT-PD-20261207-5F1DDA`), all `19` historical `reconciliation_required` blockchain records, and `3` historical private PDFs remain preserved untouched.
- **Tamper Protection:** `assert_isolated_tamper_target()` in `app/services/tamper_demo_service.py` explicitly blocks tamper simulation utilities from modifying any Day 16 or Day 21 retained demonstration accounts, batches, or products.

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

1. **Administrator Governance (`/dashboard/admin`):** Inspect approved `day21_*` accounts (`/admin/users`), verify `getAccountRole` authorization on `/admin/blockchain/wallets`, inspect all `13` confirmed Day 21 operational anchors on `/admin/integrity/events`, and inspect `AT-PD-20261220-3C2BC3` three-way product verification (`/integrity/products/AT-PD-20261220-3C2BC3`).
2. **Stakeholder Dashboards (`/dashboard/farmer`, `transporter`, `processor`, `quality-inspector`, `manufacturer`):** Demonstrate role-isolated views, exact Decimal stock (`20.000 kg` and `12.000 kg` remaining after blend allocation), and printable QR packaging governance.
3. **Consumer Provenance Portal (`/verify`):** Look up `AT-PD-20261220-3C2BC3` via its active QR verification route (kept private locally) to demonstrate the synthetic data notice, `Blockchain Integrity Verified` status, Ashwagandha vs. Tulsi switcher, expandable 10-stage chronological timeline, laboratory metrics summary, and protected ~14 km / ~22 km regional map centroids.

---

## 4. Persistent Restart Acceptance Verification

During Day 21 verification, the primary Foundry Anvil process holding `AT-PD-20261220-3C2BC3` was gracefully stopped (`stop_anvil_primary.ps1`, `9,145,878`-byte state snapshot backed up with SHA-256 `7f46872e114892a2fcc161c9b6f9765325b7ddffcfdef18c58f9e42f2881a81b`) and restarted from `primary_state.json` without `-Bootstrap` or contract redeployment. Post-restart validation confirmed identical `contract_address` (`0x5FbDB2315678afecb367f032d93F642f64180aa3`), identical `deployment_block_hash` (`0x64387bbf1200a5266458fe00d786c3eb8b2415e8ce4a6241e6edfe3170645a61`), identical `block_number` (`132`), identical `getTotalCounts()` (`[6, 29, 1]`), `13/13` matching receipts and decoded event logs, `MAX(deployment_id) = 52` (`8` snapshots unchanged), active decoded QR label, and `verified_match` product integrity.
