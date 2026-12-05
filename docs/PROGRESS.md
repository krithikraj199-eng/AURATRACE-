# AURA TRACE — Progress Log

## Day 1 — Environment Inspection (Completed)
- Verified Windows 11 workspace at `D:\PROJECTS\AURA TRACE`.
- Verified Python `3.11.9`, Node.js `v24.13.0`, npm `11.6.2`, Git `2.55.0.windows.3`.
- Identified dual MySQL setup (`MySQL80` on `3306`, `MySQL84` on `3307`); selected MySQL 8.4 LTS on port `3307` for AURA TRACE.

## Day 2 — Project Initialization & Verification (Completed)
- Verified project Python 3.11 `venv` interpreter (`D:\PROJECTS\AURA TRACE\venv\Scripts\python.exe`, `Python 3.11.9`).
- Verified installed packages: `Flask==3.1.3`, `web3==8.0.0`, `qrcode==8.2`, `pillow==13.0.0`, `mysql-connector-python==26.10.0`, `python-dotenv==1.2.4`.
- Verified Git exclusions via `git check-ignore -v`: `.env`, `venv/`, and `blockchain/node_modules/` are ignored.
- Verified Hardhat 3 (`3.24.0`, `solc 0.8.39`, `5 passing`) and live Hardhat RPC (`127.0.0.1:8545`, `chain_id: 31337`).
- Configured MySQL 8.4 (`127.0.0.1:3307`) database `auratrace` (`8.4.13`) and `auratrace_user` (`localhost` and `127.0.0.1`) with `caching_sha2_password` preserved.
- Verified Flask live HTTP server: `GET /` -> `200`, `GET /health` -> `200 OK` (`mysql.connected: true`, `blockchain.connected: true`).

## Day 3 — Database Schema Design & Python Data Layer (Completed)
- **Completed Tasks:**
  - Designed and applied normalized 12-table InnoDB schema (`users`, `herbs`, `herb_batches`, `collection_records`, `custody_transfers`, `processing_records`, `quality_reports`, `products`, `product_ingredients`, `blockchain_transactions`, `qr_codes`, `audit_logs`) on MySQL 8.4 (`127.0.0.1:3307`, `auratrace`).
  - Built repeatable non-destructive schema initialization (`flask --app run.py init-db` and `python -m database.init_db`).
  - Built transactional, parameterized Python data-access layer in `app/db.py` and `app/models/`.
  - Excluded temporary `fix_mysql.py` via `.gitignore` after verifying zero embedded credentials.
- **Files Created:** `database/migrations/001_initial_schema.sql`, `database/init_db.py`, `app/models/__init__.py`, `app/models/users.py`, `app/models/herbs.py`, `app/models/supply_chain.py`, `app/models/products.py`, `app/models/blockchain_records.py`, `tests/test_day3_database.py`.
- **Files Modified:** `database/schema.sql`, `app/db.py`, `app/__init__.py`, `.gitignore`, `docs/DATABASE_SCHEMA.md`, `docs/PROGRESS.md`.
- **Tests Performed & Actual Results:**
  - `flask --app run.py init-db` and `python -m database.init_db`: both initialized 12 tables idempotently (`exit code 0`).
  - SQL inspection: 12 InnoDB tables (`utf8mb4_unicode_ci`), 17 foreign keys, 22 check constraints, 9 unique constraints, 0 leftover test rows.
  - `.\venv\Scripts\python.exe -m unittest -v tests.test_day3_database`: `Ran 6 tests in 12.890s - OK` (DB connection, all 12 tables, PK/FK/unique/CHECK quantity constraints, role enum & hashed passwords, multi-batch product ingredients, transaction rollback, repeatable init, Flask `/` `200`, and `/health` `200 OK`).
- **GitHub Integration (Day 3 Checkpoint):**
  - Connected local Git repository (`origin` -> `https://github.com/krithikraj199-eng/AURATRACE-.git`, primary branch `main`).
  - Hardened `.gitignore` and documented permanent GitHub push workflow, conventional commits, and safety rules in `AGENTS.md`.
- **Pending Issues:** None. (`MySQL80` on `3306` untouched.)
- **Next Milestone:** Day 4 — Smart contract design (`AuraTraceRegistry.sol`), compilation, unit tests, and local deployment script (awaiting user approval).
