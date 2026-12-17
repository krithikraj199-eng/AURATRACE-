# AURA TRACE — Day 19: Product QR Code Generation & Printable Packaging Labels

**Scope:** Product-specific cryptographic QR code generation (`PNG` + `SVG`), pure-Python pixel-level QR decoding validation, trusted `PUBLIC_BASE_URL` enforcement, database concurrency guard (`uq_qr_active_product`), atomic revocation & replacement, print-ready packaging labels, basic public verification landing (`/verify/qr/<qr_token>`), and read-only Administrator QR monitoring. *(Full interactive consumer timeline and district Leaflet map remain scoped to **Day 20**.)*

*(Simple English with Tanglish explanation: Oru finished product-ku oru active QR token (`ATQR-...`) mattum dhaan generate aagum, adhu PNG & SVG render panni decode verify panni safe `uploads/qrcodes/` folder-la store aagum. Manufacturer revoke pannina udane old QR public scan-la HTTP 410 Revoked nu kaatidum, real GPS/private certificates public-ku kaatadhu.)*

---

## 1. Database Schema & Concurrency Guard (`Migration 011_qr_codes_governance.sql`)

Table `qr_codes` is extended safely via [011_qr_codes_governance.sql](file:///d:/PROJECTS/AURA%20TRACE/database/migrations/011_qr_codes_governance.sql) and [schema.sql](file:///d:/PROJECTS/AURA%20TRACE/database/schema.sql):

- **Added Governance Columns:** `qr_svg_path`, `image_sha256`, `svg_sha256`, `created_by_user_id`, `revoked_by_user_id`, `revoked_at`, `revocation_reason`, `replaced_by_qr_id`.
- **Engine-Level Single-Active-QR Uniqueness:** Virtual generated column `active_product_guard` (`CASE WHEN is_active = 1 THEN product_id ELSE NULL END`) indexed by `UNIQUE KEY uq_qr_active_product` prevents concurrent threads from ever issuing two simultaneous active QR labels for one finished product, while allowing unlimited historical revoked rows (`is_active = 0`).

---

## 2. Cryptographic Tokens, `PUBLIC_BASE_URL` Security & Decoding Verification

- **Token Format ([qr_service.py](file:///d:/PROJECTS/AURA%20TRACE/app/services/qr_service.py)):** 96-bit cryptographically random hex identifier `ATQR-<24 UPPERCASE HEX>` (`QR_TOKEN_RE`), avoiding sequential IDs, product DB IDs, or private GPS/user fields.
- **Trusted Origin (`get_validated_public_base_url`):** Loaded strictly from `PUBLIC_BASE_URL` in [config.py](file:///d:/PROJECTS/AURA%20TRACE/app/config.py) (`http://127.0.0.1:5000` local default; HTTPS mandatory for non-localhost domains; credentials/query/fragments blocked). HTTP `Host` and `X-Forwarded-Host` request headers are **never** used to construct QR URLs.
- **Private Storage Containment (`uploads/qrcodes/`):** PNG (`10x` modules `#0B2D1C` on `#FFFFFF`, `ERROR_CORRECT_M`, `border=4`) and vector `SvgPathImage` files are stored strictly under gitignored `uploads/qrcodes/` (outside `app/static/`), preventing unauthenticated filename guessing or stale static caching after revocation. Every serve verifies `SAFE_QR_PATH_RE`, symlink safety, and disk SHA-256 digests (`X-Content-Type-Options: nosniff`, `Cache-Control: private, no-store`).
- **Genuine Pixel-Level Decoding (`decode_qr_png_bytes`):** Right after generating each PNG and SVG, the backend independently parses finder patterns, format/mask info, de-interleaves RS data blocks across byte/alphanumeric/numeric ISO-18004 segments directly from PNG pixels, and asserts the decoded string matches `verification_url` verbatim alongside SVG XML validation (`verify_qr_svg_bytes`).

---

## 3. Manufacturer Governance, Labels, Public Resolution & Admin Oversight

- **Manufacturer Routes ([manufacturer.py](file:///d:/PROJECTS/AURA%20TRACE/app/routes/manufacturer.py), `@role_required("manufacturer")` / read-only admin where permitted):**
  - `GET /manufacturer/qr` — Searchable/filterable QR label directory (`all`, `active`, `revoked`, `missing`).
  - `POST /manufacturer/products/<product_code>/qr/generate` — Atomically creates the single active PNG+SVG label (requires approved owning manufacturer, non-rejected/recalled product, and `>= 1` QA-passed linked ingredient; logs `QR_CODE_GENERATED`).
  - `POST /manufacturer/products/<product_code>/qr/revoke` — Requires `5–255` char reason; supports `revoke_only` or atomic `replace` linking `replaced_by_qr_id` and logging `QR_CODE_REVOKED` / `QR_CODE_REPLACED`.
  - `GET /manufacturer/products/<product_code>/qr/label` — Clean `@media print` packaging label card ([qr_label.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/manufacturer/qr_label.html)).
  - `GET /manufacturer/products/<product_code>/qr/preview/<fmt>` & `download/<fmt>` — Validated `png` or `svg` inline preview and attachment export.
- **Public Verification Landing ([main.py](file:///d:/PROJECTS/AURA%20TRACE/app/routes/main.py), [verify_qr_landing.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/verify_qr_landing.html)):**
  - `GET /verify/qr/<qr_token>` & `GET /verify?token=...` redirect cleanly without authentication.
  - Active tokens increment `scan_count` atomically, display product specifications, regional harvest districts (zero GPS lat/lng coordinates or private files), and **truthful blockchain status** via `verify_product_integrity` (`reconciliation_required` is explicitly reported as *"Historical Anchor Recorded — Chain Reconciliation Required"*, never falsely marked confirmed).
  - Revoked tokens return HTTP `410` with revocation timestamp & reason without incrementing `scan_count`; unknown/malformed tokens return HTTP `404`.
- **Administrator Oversight ([admin.py](file:///d:/PROJECTS/AURA%20TRACE/app/routes/admin.py), [admin/qr_codes.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/admin/qr_codes.html)):**
  - `GET /admin/qr-codes` (`@admin_required`) provides read-only KPIs and searchable monitoring across active and revoked QR labels without allowing admin overreach onto manufacturer label mutations.
