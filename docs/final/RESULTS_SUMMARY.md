# AURA TRACE — Verified Results & Metrics Summary (Day 24 Baseline)

All figures below are verified directly against codebase artifacts (`auratrace`, `auratrace_test`, primary Foundry Anvil `127.0.0.1:8545`, `tests/test_day*.py`, `blockchain/test/`, and Day 21–23 verification logs) as of commit `75792fe06218111cb2169a251f34eb17e0136d6a`.

---

## 1. System Implementation Scale

- **MySQL 8.4 Schema:** `16` normalized InnoDB tables across versioned idempotent Migrations `001`–`012` (`28` foreign keys, `15` composite performance indexes added in Migration `012`).
- **Smart Contract (`AuraTraceRegistry.sol`):** Compiled via `solc 0.8.39` (Hardhat `3.24.0`), runtime bytecode `11,394` bytes (`sha256: fe3f287dc6c3c8206f753dc8f352311da1ffd56c3fa52756979ace0bdd7e7d8b`), supporting 6 roles (`Administrator`, `FarmerCollector`, `Transporter`, `Processor`, `QualityInspector`, `Manufacturer`), 7 event types, and append-only corrections.
- **Supply-Chain Modules:** 17 functional components spanning `scrypt` authentication, admin approval, herb catalog (`10` curated botanicals), geo-tagged collection, 3-stage two-party custody, botanical processing with dry-matter balance validation, laboratory QA gate with PDF COAs, multi-herb product formulation, EIP-191 wallet verification, 14-point receipt verification, three-way integrity verification, isolated tamper simulation, QR PNG/SVG generation with ISO-18004 pixel decoding, and public consumer portal.

---

## 2. Automated Test Suite Results (`171 / 171` Passing)

| Suite | Environment Target | Tests Passed | Failed | Skipped | Duration |
|---|---|---:|---:|---:|---|
| Python Regression (`test_day3`–`test_day23`) | Isolated `auratrace_test` + `EphemeralAnvilNode` + temp dirs | **142** | 0 | 0 | `227.497 s` |
| Smart Contract Tests (`npx hardhat test`) | Isolated Hardhat EVM (`3` Solidity Foundry + `26` Mocha) | **29** | 0 | 0 | `667 ms` (Mocha) |
| **Combined Total** | Isolated test infrastructure | **171** | **0** | **0** | — |

### Per-Module Python Test Counts (`142` Total)
- `test_day3_database`: `6` | `test_day4_web3`: `3` | `test_day5_frontend`: `6` | `test_day6_auth`: `22` | `test_day7_dashboards`: `10` | `test_day8_admin`: `8` | `test_day9_collection`: `8` | `test_day10_geolocation`: `4` | `test_day11_custody`: `7` | `test_day12_processing`: `5` | `test_day13_quality`: `6` | `test_day14_manufacturing`: `6` | `test_day15_blockchain_integration`: `6` | `test_day16_blockchain_recording`: `5` | `test_day17_integrity`: `6` | `test_day18_tamper_detection`: `8` | `test_day19_qr`: `5` | `test_day20_consumer_portal`: `5` | `test_day21_end_to_end`: `2` | `test_day22_security`: `9` | `test_day23_performance`: `5`

---

## 3. Manual Device, Wallet & Persistence Verification Results

- **MetaMask Live Verification (Isolated `127.0.0.1:5050` + Anvil `8546`):**
  - EIP-191 ownership signed (`challenge_id = 255`, `audit_id = 4921`) for `0xA0097cC90bB70b7bfd8CC739656EECBac2cbbe8c`.
  - On-chain `registerAccount()` (`Role = 2`, block `#4`), wrong-network guard checked (`client-error` `HTTP 200`), and batch `AT-HB-20261221-CC0F97` confirmed via live MetaMask tx (block `#5`, `580,182` gas, Stage 1 `14/14` integrity checks `verified_match`).
- **Physical Android Verification via USB `adb reverse tcp:5050 tcp:5050` (Isolated):**
  - Browser geolocation captured at **`±32 metres`** estimated accuracy; manual marker reset cleared accuracy; personal GPS coordinates were not saved.
  - Camera scanned screen-displayed QR for synthetic `AT-PD-20261221-2FF638` (`HTTP 200`, `scan_count = 5`, `verified_match`). Printed physical packaging labels were not tested.
- **Persistent Primary Anvil Acceptance (`127.0.0.1:8545`, `deployment_id = 52`):**
  - Survived stop/restart restoration on `primary_state.json` preserving contract `0x5FbDB2315678afecb367f032d93F642f64180aa3`, deployment block hash `0x64387bbf1200a5266458fe00d786c3eb8b2415e8ce4a6241e6edfe3170645a61`, block `#157`, counts `[8, 42, 2]`, and corrected Harmony Blend `AT-PD-20261220-4C7170` (`verified_match`).

---

## 4. Before-vs-After Performance & Accessibility Results (Day 23)

- **Benchmark Latency (`n = 15` / route on `auratrace_test` + Ephemeral Anvil):**
  - `/verify/qr/<token>`: `4,567.97 ms -> 306.52 ms` median (`p95: 4,728.85 -> 404.79 ms`, **-93.3% / 14.9x faster**); SQL `153 -> 83` (`2,700.89 -> 26.49 ms`); RPC `198 -> 98` (`1,470.89 -> 143.26 ms`).
  - `/admin/integrity`: `7,300.69 ms -> 617.92 ms` median (`p95: 7,777.77 -> 652.36 ms`, **-91.5% / 11.8x faster**); SQL `233 -> 157` (`4,037.52 -> 48.26 ms`); RPC `342 -> 203` (`2,710.68 -> 285.24 ms`).
  - Stakeholder Dashboards (`/dashboard/*`): `88.38–419.41 ms -> 4.65–28.23 ms` median (**14.9x–24.2x faster**).
- **Static Botanical Image Compression:** `6,200,747 B -> 663,898 B` (**89.3% byte savings** across 8 JPEGs).
- **Bounded Isolated Concurrency Load (`auratrace_test`):** `40/40` HTTP `200` on `/` (`8` workers, `96.02 req/s`); `24/24` HTTP `200` on `/verify/qr/<token>` (`6` workers, `3.15 req/s`, rate-limit override used strictly during latency measurement and restored/tested down to `5` returning `HTTP 429`).
- **6-Viewport Playwright Audit (`1920x1080` to `360x800`):** `0` horizontal overflow, `0` broken/missing-alt images, `0` unlabeled inputs, `0` console errors, `0` failed requests; `Tab` skip-link focus, `ArrowRight` tab switching, and `prefers-reduced-motion: reduce` verified.

---

## 5. Preserved Operational State (`auratrace` & `:8545`)

- **Retained Demonstration Product:** `AT-PD-20261220-4C7170` (*AURA TRACE Harmony Blend (Corrected)*, `verified_match`, active QR `164`; formulated from Ashwagandha `AT-HB-20261220-81214F` `12.000 kg` + Tulsi `AT-HB-20261220-0D4F6B` `8.000 kg`).
- **Superseded & Historical Preservation:** Initial blend `AT-PD-20261220-3C2BC3` (`qr_id = 163`, `is_active = 0` revoked `HTTP 410`), `19` historical `reconciliation_required` records, `8` deployment snapshots, `7` herb batches, `4` products, `63` wallet governance events, `362` audit logs, `7` private laboratory PDFs, and `4` private collection photographs remain intact.
