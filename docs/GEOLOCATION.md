# AURA TRACE — Geolocation Capture & Interactive Leaflet Mapping Architecture

## 1. Leaflet.js & OpenStreetMap Integration (`app/static/vendor/leaflet/`, `app/static/js/geolocation.js`)

- **Local Leaflet Assets:** Official Leaflet `1.9.4` CSS, JS, marker icons (`marker-icon.png`, `marker-icon-2x.png`, `marker-shadow.png`), and the BSD-2-Clause `LICENSE` are stored locally under `app/static/vendor/leaflet/`.
- **OpenStreetMap Tile Endpoint & Policy:** Maps fetch tiles dynamically from `https://tile.openstreetmap.org/{z}/{x}/{y}.png` with visible `© OpenStreetMap contributors` attribution. *(Offline-la tile bulk download panna maatom; tiles load aagala-na kooda manual coordinates type panni save panlam.)*
- **Network Fallback:** If OpenStreetMap tiles fail to load (`tileerror` event offline/blocked), a clear status banner informs the collector while manual coordinate inputs and registration continue working uninterrupted.

---

## 2. Browser Geolocation Workflow (`navigator.geolocation.getCurrentPosition`)

- **Explicit User Trigger Only:** Opening `/farmer/batches/new` never prompts for device location automatically. Location capture runs only when the collector clicks **Capture My Location** (`Capture Again`).
- **Options:** `enableHighAccuracy: true`, `timeout: 12000`, `maximumAge: 0`.
- **Handled Browser Error States:**
  1. Permission denied (`code = 1`)
  2. Position unavailable (`code = 2`, disabled location services/weak signal)
  3. Request timeout (`code = 3`)
  4. Unsupported browser (`!navigator.geolocation`)
  5. Insecure non-HTTPS/non-localhost browser context (`!window.isSecureContext`)
  6. Poor accuracy (`> 100` metres threshold warning with guidance to move outdoors or switch to manual)
  7. Tile network unavailability (`tileerror` alert)

---

## 3. GPS vs Manual Capture Semantics & Client Trust Boundary

- **`gps` (`Device-Captured Location`):** Assigned strictly to unedited coordinates returned by `navigator.geolocation.getCurrentPosition()`, accompanied by estimated browser accuracy (`location_accuracy_m`), device position timestamp (`location_captured_at`), and explicit checkbox confirmation (`confirm_gps_origin`) that the device is at the harvest origin.
- **`manual` (`Manual Location Entry`):** Assigned when typing coordinates, clicking on the map, dragging the marker, or editing previously captured GPS values.
- **Automatic Accuracy & Capture-Time Reset:** Any manual coordinate edit, map click, or marker drag immediately resets `location_capture_method` to `manual`, clears `location_accuracy_m`, clears `location_captured_at`, removes the Leaflet accuracy circle, and clears `confirm_gps_origin` — enforced on both client JS and server validation (`app/services/collection_service.py`).
- **Spoofing Disclaimer:** Browser-submitted coordinates and `gps` metadata originate from the client browser and are **not** independently verified physical presence proofs.

---

## 4. Collection Time vs Capture Time vs DB Registration Time

AURA TRACE stores three distinct UTC timestamps cleanly without overwriting one with another:
*(Herb paricha neram (`collection_date`), device GPS edutha neram (`location_captured_at`), database-la save panra neram (`created_at`) ellam thani-thaniya maintain panrom.)*

1. `collection_records.collection_date`: When the botanical harvest occurred.
2. `collection_records.location_captured_at`: Nullable UTC timestamp from browser `pos.timestamp` (only populated for `gps` submissions).
3. `collection_records.created_at`: Server-managed MySQL `TIMESTAMP` when registered.

---

## 5. Canonical SHA-256 Hash Versioning (`v1.0` vs `v1.1`)

- Historical `v1.0` records (`hash_schema_version = '1.0'`) continue verifying against the original schema without modifying stored hashes.
- Day 10+ records use `hash_schema_version = '1.1'` (`app/services/hashing.py`), adding immutable `location_accuracy_m`, `location_captured_at_utc`, and `notes` fields alongside `latitude`, `longitude`, `location_capture_method`, `collection_region`, and `photo_sha256` — using exact MySQL-persisted precision (`DECIMAL(10,7)`, `DECIMAL(10,2)`, `DECIMAL(12,3)`).
- `verify_persisted_collection_hash(...)` inspects `collection_records.hash_schema_version` to reconstruct either `v1.0` or `v1.1` identically.

---

## 6. Location Privacy & Collector Map Protection (`/farmer/locations`)

- Exact coordinates belong strictly to authorized collectors (`@role_required("farmer_collector")`, `collector_id == g.current_user['user_id']`). Public routes (`/`, `/verify`, `/health`) never expose collector coordinates, and exact wild-harvest coordinates are never stored on-chain.
- **Wild-Harvest Privacy Mode:** For `wild_harvested` species on `/farmer/batches/<batch_code>` and `/farmer/locations`, external OpenStreetMap tile requests are withheld behind an explicit `"Load Interactive Map"` consent gate by default to avoid transmitting sensitive wild habitat coordinates to external tile providers automatically.
- **Consumer Policy (Day 20):** Implemented in [CONSUMER_PORTAL.md](CONSUMER_PORTAL.md) — `/verify/qr/<qr_token>` never queries exact harvest lat/lng columns and plots only curated district-level `PUBLIC_REGION_CENTROIDS` with zoom capped (`maxZoom: 9`) and `~22 km` wild-harvest protection buffers.

---

## 7. Secure Mobile Testing & Simulated vs Physical GPS Honesty

- `navigator.geolocation` requires a secure browser context (`HTTPS` or `localhost`). Plain HTTP LAN IPs (e.g., `http://192.168.x.x:5000`) are blocked by mobile browsers; physical field phone testing requires TLS/HTTPS termination (local self-signed dev proxy or reverse tunnel) without exposing MySQL (`3307`), Hardhat (`8545`), or Flask debug mode publicly.
- Day 10 browser tests used Playwright `context.setGeolocation(...)` **simulated geolocation emulation** on desktop and responsive mobile viewports (`1440x900`, `1024x768`, `768x1024`, `390x844`, `360x800`). Physical hardware field GPS testing on a live smartphone over HTTPS remains unexecuted and clearly distinguished as pending.
