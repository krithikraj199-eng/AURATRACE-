# AURA TRACE — Performance Optimization & Benchmark Report (Day 23)

## 1. Benchmark Methodology & Environment

- **Date (UTC):** 2026-12-21
- **Environment:** Windows local host (12 logical CPUs), Python `3.11.9` virtual environment, MySQL `8.4.13` (`127.0.0.1:3307`), isolated test schema `auratrace_test` (`auratrace_test_user`), isolated ephemeral Foundry Anvil EVM nodes (`chainId 31337`), Flask `test_client()` and threaded Werkzeug WSGI server (`make_server`).
- **Operational Preservation:** No operational `auratrace` records, primary Anvil (`127.0.0.1:8545`) state, or MySQL 8.0 (`3306`) services were modified or benchmarked directly with synthetic mutations.
- **Synthetic Benchmark Dataset (`auratrace_test`):** 6 approved wallet-authorized stakeholder accounts across all roles, 4 full multi-stage herb batches (collection, 3-step custody handover, drying processing, QA inspection + PDF COA) + 2 collection-only batches, 2 manufactured multi-herb products (`2` ingredients each), and active QR tokens anchored on an ephemeral Anvil deployment.
- **Sample Size:** 2 warmup requests + `n = 15` timed requests per route (plus `EXPLAIN` plan capture and SQL/RPC per-request instrumentation). Security controls (CSRF, rate-limiting framework, full 3-way SHA-256 + on-chain receipt verification, host-header validation) remained active.

---

## 2. Before vs. After Route Benchmarks (`n = 15` Requests / Route)

| Route | Baseline Median (ms) | Optimized Median (ms) | Baseline p95 (ms) | Optimized p95 (ms) | Latency Reduction | Baseline SQL (cnt / ms) | Optimized SQL (cnt / ms) | Baseline RPC (cnt / ms) | Optimized RPC (cnt / ms) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `/` (Homepage) | 2.39 | 2.05 | 2.80 | 2.63 | -14.2% | 0 / 0.00 | 0 / 0.00 | 0 / 0.00 | 0 / 0.00 |
| `/login` | 2.84 | 2.30 | 3.69 | 2.96 | -19.0% | 0 / 0.00 | 0 / 0.00 | 0 / 0.00 | 0 / 0.00 |
| `/register` | 1.69 | 2.31 | 2.06 | 2.66 | ~neutral | 0 / 0.00 | 0 / 0.00 | 0 / 0.00 | 0 / 0.00 |
| `/verify` (Lookup) | 1.51 | 1.53 | 2.13 | 2.10 | ~neutral | 0 / 0.00 | 0 / 0.00 | 0 / 0.00 | 0 / 0.00 |
| `/verify/qr/<token>` | **4,567.97** | **306.52** | 4,728.85 | 404.79 | **-93.3% (14.9x)** | 153 / 2,700.89 | 83 / 26.49 | 198 / 1,470.89 | 98 / 143.26 |
| `/dashboard/farmer` | 162.17 | 7.31 | 186.10 | 9.21 | **-95.5% (22.2x)** | 8 / 151.69 | 8 / 2.59 | 0 / 0.00 | 0 / 0.00 |
| `/farmer/batches` | 84.60 | 5.04 | 122.07 | 5.56 | **-94.0% (16.8x)** | 5 / 85.27 | 5 / 1.44 | 0 / 0.00 | 0 / 0.00 |
| `/dashboard/transporter` | 115.45 | 5.65 | 131.66 | 8.26 | **-95.1% (20.4x)** | 6 / 110.92 | 6 / 1.90 | 0 / 0.00 | 0 / 0.00 |
| `/custody/transfers` | 63.57 | 5.02 | 87.79 | 5.48 | **-92.1% (12.7x)** | 3 / 60.79 | 3 / 1.52 | 0 / 0.00 | 0 / 0.00 |
| `/dashboard/processor` | 161.60 | 6.69 | 196.30 | 8.69 | **-95.9% (24.2x)** | 9 / 158.57 | 9 / 2.72 | 0 / 0.00 | 0 / 0.00 |
| `/processor/processing` | 58.63 | 4.02 | 77.24 | 4.58 | **-93.1% (14.6x)** | 3 / 53.87 | 3 / 0.95 | 0 / 0.00 | 0 / 0.00 |
| `/dashboard/quality-inspector` | 88.38 | 4.65 | 109.17 | 5.37 | **-94.7% (19.0x)** | 5 / 83.71 | 5 / 1.34 | 0 / 0.00 | 0 / 0.00 |
| `/quality/queue` | 54.00 | 3.75 | 80.67 | 4.33 | **-93.1% (14.4x)** | 3 / 53.66 | 3 / 1.05 | 0 / 0.00 | 0 / 0.00 |
| `/dashboard/manufacturer` | 210.10 | 8.80 | 230.74 | 10.83 | **-95.8% (23.9x)** | 11 / 198.47 | 10 / 3.30 | 0 / 0.00 | 0 / 0.00 |
| `/manufacturer/products` | 59.26 | 5.34 | 79.86 | 5.73 | **-91.0% (11.1x)** | 3 / 52.59 | 3 / 1.22 | 0 / 0.00 | 0 / 0.00 |
| `/manufacturer/qr` | 61.00 | 5.23 | 83.14 | 5.93 | **-91.4% (11.7x)** | 3 / 60.00 | 3 / 1.24 | 0 / 0.00 | 0 / 0.00 |
| `/dashboard/admin` | 419.41 | 28.23 | 470.08 | 46.87 | **-93.3% (14.9x)** | 20 / 364.61 | 20 / 5.58 | 5 / 51.60 | 4 / 13.54 |
| `/admin/integrity` | **7,300.69** | **617.92** | 7,777.77 | 652.36 | **-91.5% (11.8x)** | 233 / 4,037.52 | 157 / 48.26 | 342 / 2,710.68 | 203 / 285.24 |

- **Benchmark Suite CPU Time:** `89.875 s` (baseline) down to `20.234 s` (optimized), matching total wall clock reduction from ~`4m 00s` to `26s`.

---

## 3. Root Causes Identified & Implemented Optimizations

1. **MySQL 8.4 Connection Pooling & Request-Scoped Read Reuse (`app/db.py`, `app/__init__.py`):**
   - *Before:* Every `fetch_one()`, `fetch_all()`, and `db_transaction()` opened and closed a fresh TCP connection + MySQL authentication handshake (~`17–18 ms` overhead per query -> `2.70 s` on `/verify/qr/<token>`, `4.04 s` on `/admin/integrity`).
   - *Optimization:* Added thread-safe `MySQLConnectionPool` (`pool_size=12`, `pool_reset_session=True`, clean `rollback()` on borrow to prevent stale InnoDB `REPEATABLE READ` snapshots) plus request-scoped read connection reuse on `flask.g._aura_db_read_conn` closed reliably in `@app.teardown_appcontext`.
   - *Observed Impact:* SQL phase dropped from `2,700.89 ms` to `26.49 ms` on consumer verification and from `4,037.52 ms` to `48.26 ms` on Integrity Centre.

2. **Elimination of Duplicate Product Verification on Consumer Portal (`app/services/qr_service.py`, `app/services/consumer_portal_service.py`, `app/routes/main.py`):**
   - *Before:* `/verify/qr/<token>` called `resolve_public_qr_token()` (which ran full `verify_product_integrity()`), discarded the report, and then called `build_public_consumer_portal_payload()` which ran `verify_product_integrity()` a **second time** and re-read laboratory PDFs from disk to recompute SHA-256 digests.
   - *Optimization:* Added optional `include_integrity_report=True` passthrough used by `/verify/qr/<token>` and reused the already-computed stage-5 evidence verification result, reducing portal SQL queries (`153 -> 83`) and RPC calls (`198 -> 98`) cleanly without weakening any check.

3. **Request-Local Ephemeral RPC Deduplication & Keep-Alive Sessions (`app/blockchain.py`, `app/services/integrity_service.py`):**
   - *Before:* `get_web3_client()` forced `Connection: close` on every RPC call, `load_registry_abi()` / `compute_abi_sha256()` / `load_deployment_metadata()` repeatedly parsed and hashed JSON files from disk, `get_code` ran twice per health/context check, and Integrity Centre re-verified the same event UUIDs across event table + product lineage scan.
   - *Optimization:* Added `flask.g._aura_web3_clients` keep-alive `requests.Session` (closed automatically at `@app.teardown_appcontext`), file-`mtime_ns`-keyed ABI/metadata caches, single-`get_code` checks, and request-local in-memory lookup dictionaries inside `deploy_ctx` (`_ev_cache`, `_batch_cache`, `_block_cache`, `_receipt_cache`, `_tx_cache`) that **never persist across HTTP requests** (zero risk of hiding database tampering, revoked QRs, deployment mismatch, or offline Anvil state).

4. **SQL Query Tuning & Idempotent Migration `012` (`database/migrations/012_performance_indexes.sql`, `app/services/dashboard_service.py`):**
   - *Schema Upgrade:* Created 15 non-destructive composite indexes across `blockchain_transactions`, `audit_logs`, `herb_batches`, `custody_transfers`, `processing_records`, `quality_reports`, `qr_codes`, and `users`, applied idempotently via `information_schema.STATISTICS` checks and validated first on `auratrace_test`.
   - *EXPLAIN Evidence:* `blockchain_transactions_filter` improved from `idx_btx_status` (`filtered: 10.0`, 29 rows) to `idx_btx_status_type_id` (`ref: const,const`, `filtered: 100.0`); `herb_batches_collector_created` eliminated `Using filesort` (`Backward index scan` on `idx_hb_collector_created_id`).
   - *Query Consolidation:* Replaced 3 correlated per-row `blockchain_transactions` subqueries on Farmer Dashboard with 1 joined latest-record lookup and combined Manufacturer held-stock count + unit summary queries (`11 -> 10`).

5. **Frontend Botanical Asset Compression & HTTP Caching (`app/static/images/`, `app/templates/index.html`, `app/__init__.py`):**
   - Re-encoded and resized all 8 JPEG assets using progressive `4:2:0` JPEG optimization (originals backed up privately under `backups/day23_orig_images/`):
     - `hero-capsule.jpg`: `757,343 B -> 138,891 B` (`-81.7%`, `1376x768`)
     - `hero-botanical.jpg`: `798,414 B -> 148,772 B` (`-81.4%`, `1279x714`)
     - `about-herbs.jpg`: `854,845 B -> 100,926 B` (`-88.2%`, `960x644`)
     - 5 herb catalog square cards (`herb-*.jpg`, `640x640`): `3,790,145 B -> 275,309 B` combined (`-92.7%`)
     - **Total image payload saved:** `6,200,747 B -> 663,898 B` (**89.3% smaller**).
   - Added explicit `width`/`height`, `decoding="async"`, `fetchpriority="high"` on primary hero (eager), `loading="lazy"` on below-the-fold images, and `SEND_FILE_MAX_AGE_DEFAULT = 3600` (`no-store` preserved for authenticated HTML responses; `no-cache` observed when `DEBUG=True`).

---

## 4. Bounded Concurrent Load Testing (`auratrace_test` + Ephemeral Anvil)

| Scenario | Workers | Total Requests | HTTP Status Counts | 500 Errors | Throughput (req/s) | Median (ms) | p95 (ms) |
|---|---:|---:|---|---:|---:|---:|---:|
| Public Homepage (`GET /`) | 8 | 40 | `200`: 40 | 0 | 96.02 | 37.89 | 266.30 |
| Consumer Portal (`GET /verify/qr/<token>`) | 6 | 24 | `200`: 24 | 0 | 3.15 | 1,899.00 | 2,015.52 |

- **Rate Limiter Verification:** Under burst limit `PUBLIC_VERIFY_MAX_ATTEMPTS = 5`, sequential probe returned `[200, 200, 200, 200, 200, 429, 429]` (`HTTP 429` active).
- **Process Resource Delta:** `+10.406 s` Python CPU across 64 concurrent benchmark requests with zero pool deadlocks or failed requests.
