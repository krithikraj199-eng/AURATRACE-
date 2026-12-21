# AURA TRACE — Physical Device, MetaMask & Geolocation Verification Guide (Day 22)

## 1. Local MetaMask Verification (Completed on Isolated Environment — 2026-12-21)

*Verified live with Chrome MetaMask browser extension against isolated `127.0.0.1:5050` (`auratrace_test`) and isolated Anvil `127.0.0.1:8546` (`Chain ID 31337`, isolated contract `0xe7f1725E7734CE288F8367e1Bb143E90bb3F0512`). Automated `eth_account` regression checks remain documented separately.*

### Verified Test Evidence
- **Stakeholder Account (`auratrace_test`):** `mm_farmer@synthetic.local` (`user_id = 1657`, `farmer_collector`), approved in isolation (`audit_id = 4918`).
- **Wallet Address:** `0xA0097cC90bB70b7bfd8CC739656EECBac2cbbe8c` (funded with valueless local Anvil `8546` test ETH only; zero private keys or seed phrases shared).
- **EIP-191 Ownership Signing:** Manual MetaMask `personal_sign` verified challenge `c132de3b-1c23-4be7-ab73-a6cdf60eddfb` (`challenge_id = 255`), recording `challenge_verified` (`governance_event_id = 546`) and `WALLET_OWNERSHIP_VERIFIED` (`audit_id = 4921`).
- **Admin On-Chain Role Authorization:** `AuraTraceRegistry.registerAccount()` confirmed in isolated block `#4` (`tx_hash = 0x4b15086727015aee8ee1f4d6fd99d216811664faefdae736c0553f87b95e10ca`, `AccountAuthorizationUpdated` `role = 2`, `getAccountRole` `is_authorized = true`).
- **Network Mismatch Protection:** During wrong-network testing, `wallet_web3.js` rejected submission cleanly before signing and logged `POST /wallet/events/c55aa490-efb4-4653-a17d-3f00cce04b49/client-error` (`HTTP 200`, `16:17:34`, `16:17:39`, `16:17:47`) without corrupting queue state.
- **Manual MetaMask Transaction Signing & Three-Way Integrity:**
  - **Batch / Event:** `AT-HB-20261221-CC0F97` (`10.000 kg`, Ashwagandha, *Coimbatore - synthetic test farm*, `collected`) / `event_uuid = c55aa490-efb4-4653-a17d-3f00cce04b49`.
  - **Receipt:** `tx_hash = 0x56510f037135355be7af050cbc4a5519991a889d27963d363ec0db94677f383d`, `status = 1`, `block_number = 5`, `gas_used = 580182`, `from = 0xA0097cC90bB70b7bfd8CC739656EECBac2cbbe8c`, `to = 0xe7f1725E7734CE288F8367e1Bb143E90bb3F0512`.
  - **Logs & Hashes:** Emitted `RecordHashAnchored` (`logIndex 0`) and `HerbBatchRegistered` (`logIndex 1`, `herbCode = ASHWAGANDHA`); recomputed canonical SHA-256 (`1.1`), `collection_records.record_hash`, `blockchain_transactions.data_hash`, and on-chain `getSupplyEvent()` matched identically (`689225d47700a57e07767078199f1333e30d5c11aa75dbbb9fd466abb277115d`).
  - **Integrity Status:** `verify_operational_event_integrity()` & Stage 1 Collection passed `verified_match` (`14/14` checks `true`, `onchain_custody_match = true`, `inventory_consistency = true`). Whole-batch `verify_herb_batch_integrity()` reports `incomplete_lineage` strictly because Stages 2–5 (custody transfers, processing, QA) were not executed on this single-stage collection batch.
  - **Primary Preservation:** Confirmed primary Anvil (`127.0.0.1:8545`) remained at `block_number = 157`, `[8, 42, 2]`, with zero modifications to `auratrace` MySQL.

**Current Status:** Completed manually on isolated MetaMask test environment (`auratrace_test` + Anvil `8546`).

---

---

## 2. Physical Smartphone Verification via Isolated ADB USB Port Forwarding (Completed — 2026-12-21)

Rather than opening LAN Wi-Fi ports, altering firewall rules, or installing custom TLS CA certificates, physical Android device testing executed cleanly over **USB-only `adb reverse tcp:5050 tcp:5050`** targeting an isolated loopback test instance (`127.0.0.1:5050`, `auratrace_test`, isolated Anvil `127.0.0.1:8546`). Chrome treats `http://127.0.0.1:5050` as a secure loopback origin for `navigator.geolocation`.

### A. Android Browser Geolocation & Manual Fallback (Completed)
- **Observed Capture:** Device browser granted geolocation permission and captured live physical location with reported estimated accuracy **`±32 metres`**, plotting the Leaflet marker accurately.
- **Manual Fallback & Privacy Guard:** Manually moving the map marker cleared the browser-reported device accuracy metadata as designed.
- **Data Privacy:** Personal GPS coordinates were **not** submitted or persisted in `auratrace` or `auratrace_test`, and no device coordinates, serial numbers, or personal details are archived in Git.

### B. Physical Camera QR Scanning & USB Transport Stability (Completed)
- **Isolated Test Product:** `AT-PD-20261221-2FF638` (`AURA TRACE Mobile QR Test Blend (BF782F)`, Ashwagandha batch `AT-HB-20261221-001C93`, end-to-end lineage anchored on `8546`, `verify_product_integrity == "verified_match"`).
- **USB Transport Instability Root Cause & Repair:** Initial scan failed with Chrome unreachable because Android USB transport re-enumeration cleared ephemeral `adb reverse` listeners on the phone's `adbd` session while `adb.exe` remained active (zero requests reached Flask). Re-applying `adb reverse tcp:5050 tcp:5050` alongside a temporary `3`-second reverse keepalive watchdog restored `UsbFfs tcp:5050 tcp:5050` cleanly; the watchdog was terminated immediately after verification completed.
- **Verified Scan Outcome:** Scanning the laptop screen QR image with the physical Android camera opened `http://127.0.0.1:5050/verify/qr/...` (`HTTP 200`, `qr_id = 66`, `is_active = 1`, `scan_count = 5`, `consumer_portal.js` & Leaflet assets `200`/`304`), displaying **`Blockchain Integrity Verified`** (`verified_match`). Raw QR tokens and device identifiers are excluded from documentation.
- **Scope Boundary:** Physical camera scanning verified screen-displayed QR labels over USB reverse forwarding; **physical printed paper/packaging label durability and ink contrast were not tested**.

### C. Current Device Verification Status
- **Manual MetaMask Verification:** **Completed cleanly** (`auratrace_test` + isolated Anvil `8546`, network mismatch protection & receipt verified).
- **Physical Smartphone Geolocation & Manual Fallback:** **Completed cleanly** (`±32 m` browser accuracy, marker fallback verified; personal coordinates never saved).
- **Physical Smartphone Camera QR Scan:** **Completed cleanly** (`AT-PD-20261221-2FF638` verified `HTTP 200` / `verified_match` via USB `adb reverse`; printed packaging not tested).
