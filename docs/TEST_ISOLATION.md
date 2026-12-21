# AURA TRACE — Test Isolation Architecture (Day 21)

## 1. Objectives

Day 21 eliminates the remaining shared-database coupling so automated tests **never** touch:
- Operational MySQL schema `auratrace` (or `auratrace_user`)
- Primary persistent Foundry Anvil node on `127.0.0.1:8545`
- Operational upload storage under `uploads/`
- Operational deployment metadata at `app/contracts/deployment.json`

---

## 2. Database Isolation (`auratrace_test`)

- **Schema:** Dedicated `auratrace_test` schema on MySQL `8.4` (`127.0.0.1:3307`).
- **Restricted Account:** Dedicated `auratrace_test_user@127.0.0.1` granted **only** `SELECT, INSERT, UPDATE, DELETE, CREATE, DROP, REFERENCES, INDEX, ALTER` scoped strictly to `` `auratrace_test`.* `` — zero privileges on `auratrace.*`, `*.*`, or `MySQL80` (`3306`).
- **Configuration (`app/config.py`):** `TestConfig` reads `TEST_MYSQL_HOST`, `TEST_MYSQL_PORT`, `TEST_MYSQL_DATABASE`, `TEST_MYSQL_USER`, and `TEST_MYSQL_PASSWORD` from local `.env` (gitignored), sets `TESTING = True`, and clears operational `CONTRACT_ADDRESS` while setting default `ETH_RPC_URL` to sentinel `http://127.0.0.1:18545`.
- **Migration Safety (`app/db.py`):** `init_database_schema(..., allow_test_db=...)` verifies `@@port == 3307`, MySQL `8.4`, allows `auratrace_test` only when `allow_test_db=True` or `TESTING=True`, checks `TABLE_SCHEMA = DATABASE()`, and refuses destructive `DROP DATABASE` / `DROP TABLE` / `TRUNCATE`.

---

## 3. Fail-Closed Guards (`tests/test_isolation.py`)

Every test suite in `tests/test_day*.py` constructs its Flask app via `create_isolated_test_app()`, which executes `assert_isolated_test_environment()` before initializing schemas or connections and raises `TestIsolationError` if:
1. `MYSQL_DATABASE` is empty, equals `"auratrace"`, or is anything other than `"auratrace_test"`.
2. `MYSQL_PORT` is not `3307`.
3. `MYSQL_USER` is empty, equals operational `Config.MYSQL_USER` (`"auratrace_user"`), or `"root"`.
4. `TEST_MYSQL_PASSWORD` is missing.
5. `UPLOADS_ROOT` is unset or resolves inside operational `uploads/` (each test app allocates a dedicated temporary folder via `tempfile.mkdtemp()` and cleans up via `cleanup_isolated_test_app()` and `atexit`).
6. `DEPLOYMENT_META_PATH` points to `app/contracts/deployment.json` instead of a temporary path.
7. `ETH_RPC_URL` targets `:8545` when `require_isolated_rpc=True`.

Dynamic upload/deployment resolution is honored cleanly across `app/blockchain.py` (`get_deployment_meta_path()`), `app/services/upload_security.py` (`get_uploads_root()`), `app/services/qr_service.py` (`get_qr_root()`), `app/services/blockchain_service.py`, `app/services/integrity_service.py`, and `app/services/tamper_demo_service.py`.

---

## 4. Blockchain Test Isolation (`tests/blockchain_test_utils.py`)

- `EphemeralAnvilNode` starts isolated in-memory Anvil RPC nodes on free ephemeral loopback ports (`127.0.0.1:<port>`), keeping primary `127.0.0.1:8545` `block_number`, `getTotalCounts()`, and `blockchain_deployments` (`max_id = 52`) untouched.
- `Day21EndToEndTests` additionally spawns an isolated persisted Anvil node in `tempfile.mkdtemp()` (`--dump-state`, `--load-state`, `--state-interval 1`, `--preserve-historical-states`) on a dynamic free port to verify real process restart persistence end-to-end without touching `blockchain/anvil_state/primary_state.json`.
- `Day22SecurityHardeningTests` (`tests/test_day22_security.py`) clears both `login_rate_limiter` and `wallet_rate_limiter` in `cleanup_isolated_test_app()`, verifies `assert_isolated_test_environment()` fail-closed behavior across DB/user/RPC/upload/manifest guards, and validates Anvil startup script missing/truncated/corrupt state checks exclusively on copied temporary directories (`18549`).
