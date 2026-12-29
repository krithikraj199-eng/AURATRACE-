"""MySQL 8.4 database connection, transaction, and schema helpers for AURA TRACE."""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
from pathlib import Path
import re
import threading
from typing import Any

import certifi
import mysql.connector
from flask import current_app, g, has_app_context, has_request_context
from mysql.connector import Error, PoolError
from mysql.connector.pooling import MySQLConnectionPool

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_MIGRATION_PATH = BASE_DIR / "database" / "migrations" / "001_initial_schema.sql"
MIGRATION_002_PATH = BASE_DIR / "database" / "migrations" / "002_user_approval_status.sql"
MIGRATION_003_PATH = BASE_DIR / "database" / "migrations" / "003_user_session_version.sql"
MIGRATION_004_PATH = BASE_DIR / "database" / "migrations" / "004_collection_location_metadata.sql"
MIGRATION_005_PATH = BASE_DIR / "database" / "migrations" / "005_custody_transfer_governance.sql"
MIGRATION_006_PATH = BASE_DIR / "database" / "migrations" / "006_processing_governance.sql"
MIGRATION_007_PATH = BASE_DIR / "database" / "migrations" / "007_quality_inspection_governance.sql"
MIGRATION_008_PATH = BASE_DIR / "database" / "migrations" / "008_manufacturing_governance.sql"
MIGRATION_009_PATH = BASE_DIR / "database" / "migrations" / "009_blockchain_integration.sql"
MIGRATION_010_PATH = BASE_DIR / "database" / "migrations" / "010_integrity_verification.sql"
MIGRATION_011_PATH = BASE_DIR / "database" / "migrations" / "011_qr_codes_governance.sql"
MIGRATION_012_PATH = BASE_DIR / "database" / "migrations" / "012_performance_indexes.sql"

_MYSQL_IDENTIFIER_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
_RESERVED_MYSQL_SCHEMAS = frozenset({"mysql", "information_schema", "performance_schema", "sys"})
_LOCAL_DB_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "0.0.0.0"})

_POOL_LOCK = threading.Lock()
_CONNECTION_POOLS: dict[tuple[Any, ...], MySQLConnectionPool] = {}


class DatabaseError(Exception):
    """Domain wrapper for database failures without leaking credentials."""


def validate_mysql_identifier(name: str | None, label: str = "database") -> str:
    """Validate a safe unquoted MySQL schema identifier and block system schemas."""
    cleaned = (name or "").strip()
    if not _MYSQL_IDENTIFIER_RE.match(cleaned):
        raise DatabaseError(f"Invalid MySQL {label} identifier.")
    if cleaned.lower() in _RESERVED_MYSQL_SCHEMAS:
        raise DatabaseError(f"Refusing reserved system schema {cleaned!r} for {label}.")
    return cleaned


def _pool_params() -> tuple[dict[str, Any], tuple[Any, ...]]:
    host = str(current_app.config["MYSQL_HOST"]).strip()
    port = int(current_app.config["MYSQL_PORT"])
    database = validate_mysql_identifier(str(current_app.config["MYSQL_DATABASE"]), "MYSQL_DATABASE")
    user = str(current_app.config["MYSQL_USER"]).strip()
    password = str(current_app.config["MYSQL_PASSWORD"])
    if not host or not (1 <= port <= 65535) or not user:
        raise DatabaseError("Incomplete MySQL host, port, or user configuration.")

    ssl_ca = str(current_app.config.get("MYSQL_SSL_CA") or "").strip()
    ssl_required = bool(current_app.config.get("MYSQL_SSL_REQUIRED", False))
    ssl_verify_identity = bool(current_app.config.get("MYSQL_SSL_VERIFY_IDENTITY", True))
    is_remote_prod = host.lower() not in _LOCAL_DB_HOSTS and not current_app.testing and not current_app.debug

    if is_remote_prod:
        if not ssl_required:
            raise DatabaseError("Remote production MySQL connections require verified TLS.")
        if not ssl_verify_identity:
            raise DatabaseError("Remote production MySQL connections require MYSQL_SSL_VERIFY_IDENTITY=True.")

    cfg: dict[str, Any] = {
        "host": host,
        "port": port,
        "database": database,
        "user": user,
        "password": password,
        "connection_timeout": 5,
    }

    effective_ca = ""
    if ssl_ca:
        ca_path = Path(ssl_ca)
        if not ca_path.is_file():
            raise DatabaseError(f"MySQL TLS CA certificate file not found: {ssl_ca}")
        effective_ca = str(ca_path.resolve())
    elif ssl_required or is_remote_prod:
        effective_ca = str(Path(certifi.where()).resolve())

    if effective_ca:
        cfg["ssl_disabled"] = False
        cfg["ssl_ca"] = effective_ca
        cfg["ssl_verify_cert"] = True
        cfg["ssl_verify_identity"] = True if is_remote_prod else ssl_verify_identity

    key = (host, port, database, user, password, effective_ca, bool(effective_ca), cfg.get("ssl_verify_identity", ssl_verify_identity))
    return cfg, key


def _get_pool(cfg: dict[str, Any], key: tuple[Any, ...]) -> MySQLConnectionPool:
    with _POOL_LOCK:
        pool = _CONNECTION_POOLS.get(key)
        if pool is None:
            pool_hash = hashlib.sha256("|".join(map(str, key)).encode("utf-8")).hexdigest()[:10]
            pool = MySQLConnectionPool(
                pool_name=f"aura_{pool_hash}",
                pool_size=int(current_app.config.get("MYSQL_POOL_SIZE", 12)),
                pool_reset_session=True,
                **cfg,
            )
            _CONNECTION_POOLS[key] = pool
        return pool


def _apply_autocommit(conn, autocommit: bool) -> None:
    """Ensure C-extension PooledMySQLConnection actually updates MySQL server @@autocommit."""
    target = getattr(conn, "_cnx", conn)
    if target is not conn:
        target.autocommit = autocommit
    conn.autocommit = autocommit


def get_db_connection(autocommit: bool = False):
    """Borrow a pooled MySQL 8.4 connection on a fresh transaction snapshot (fallback on burst exhaustion)."""
    cfg, key = _pool_params()
    conn = None
    try:
        pool = _get_pool(cfg, key)
        conn = pool.get_connection()
        if not conn.is_connected():
            conn.reconnect(attempts=1, delay=0)
        conn.rollback()
        _apply_autocommit(conn, autocommit)
        return conn
    except PoolError:
        return mysql.connector.connect(**cfg, autocommit=autocommit)


def _get_request_read_connection():
    """Reuse a single autocommit read connection per HTTP request to avoid repeated handshakes."""
    if not has_request_context():
        return get_db_connection(autocommit=True), False
    conn = getattr(g, "_aura_db_read_conn", None)
    if conn is not None:
        try:
            if conn.is_connected():
                return conn, True
        except Error:
            pass
    conn = get_db_connection(autocommit=True)
    g._aura_db_read_conn = conn
    return conn, True


def close_request_db_connection(_exc=None) -> None:
    """Return any request-scoped read connection to its MySQL pool cleanly."""
    conn = getattr(g, "_aura_db_read_conn", None)
    if conn is not None:
        g._aura_db_read_conn = None
        try:
            if conn.is_connected():
                conn.close()
        except Error:
            pass


@contextmanager
def db_transaction(dictionary: bool = True):
    """Yield (conn, cursor) inside an atomic transaction with automatic rollback."""
    conn = None
    cursor = None
    try:
        conn = get_db_connection(autocommit=False)
        cursor = conn.cursor(dictionary=dictionary)
        yield conn, cursor
        conn.commit()
        if has_request_context():
            read_conn = getattr(g, "_aura_db_read_conn", None)
            if read_conn is not None:
                try:
                    read_conn.commit()
                except Error:
                    close_request_db_connection()
    except Error as exc:
        if conn is not None and conn.is_connected():
            conn.rollback()
        raise DatabaseError(str(exc)) from exc
    except Exception:
        if conn is not None and conn.is_connected():
            conn.rollback()
        raise
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None and conn.is_connected():
            conn.close()


def fetch_one(query: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
    """Execute a parameterized SELECT query and return a single row dict or None."""
    conn = None
    cursor = None
    pooled_req = False
    try:
        conn, pooled_req = _get_request_read_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute(query, params)
        return cursor.fetchone()
    except Error as exc:
        if pooled_req:
            close_request_db_connection()
        raise DatabaseError(str(exc)) from exc
    finally:
        if cursor is not None:
            cursor.close()
        if not pooled_req and conn is not None and conn.is_connected():
            conn.close()


def fetch_all(query: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    """Execute a parameterized SELECT query and return all matching row dicts."""
    conn = None
    cursor = None
    pooled_req = False
    try:
        conn, pooled_req = _get_request_read_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute(query, params)
        return cursor.fetchall()
    except Error as exc:
        if pooled_req:
            close_request_db_connection()
        raise DatabaseError(str(exc)) from exc
    finally:
        if cursor is not None:
            cursor.close()
        if not pooled_req and conn is not None and conn.is_connected():
            conn.close()


def execute_statement(query: str, params: tuple[Any, ...] = ()) -> int:
    """Execute a single parameterized DML statement inside a transaction and return lastrowid."""
    with db_transaction(dictionary=False) as (_, cursor):
        cursor.execute(query, params)
        return cursor.lastrowid


def _split_sql_statements(sql_text: str) -> list[str]:
    """Split a SQL script into non-empty statements, stripping '--' line comments."""
    cleaned_lines = [
        line for line in sql_text.splitlines() if not line.lstrip().startswith("--")
    ]
    raw_sql = "\n".join(cleaned_lines)
    return [stmt.strip() for stmt in raw_sql.split(";") if stmt.strip()]


def init_database_schema(
    sql_file_path: Path | None = None,
    *,
    allow_test_db: bool = False,
    authorize_production_migration: bool = False,
    expected_database: str | None = None,
    allow_primary_local: bool = False,
) -> list[str]:
    """Safely apply idempotent DDL/migrations to a pre-provisioned, explicitly validated MySQL 8.4 database."""
    target_path = sql_file_path or DEFAULT_MIGRATION_PATH
    if not target_path.exists():
        raise DatabaseError(f"Migration SQL file not found: {target_path}")

    statements = _split_sql_statements(target_path.read_text(encoding="utf-8"))
    for stmt in statements:
        upper = stmt.upper()
        if (
            "CREATE DATABASE" in upper
            or "DROP DATABASE" in upper
            or "DROP TABLE" in upper
            or "TRUNCATE " in upper
            or re.match(r"^\s*USE\s+", stmt, re.IGNORECASE | re.MULTILINE)
        ):
            raise DatabaseError("Refusing database-level or destructive SQL statement during schema initialization.")

    configured_db = validate_mysql_identifier(
        str(current_app.config.get("MYSQL_DATABASE") or ""),
        "MYSQL_DATABASE",
    )
    configured_port = int(current_app.config.get("MYSQL_PORT") or 0)
    expected_server_port_cfg = int(current_app.config.get("MYSQL_EXPECTED_SERVER_PORT") or 0)
    configured_host = str(current_app.config.get("MYSQL_HOST") or "").strip().lower()
    if not (1 <= configured_port <= 65535):
        raise DatabaseError(f"Invalid configured MYSQL_PORT: {configured_port}")
    if expected_server_port_cfg and not (1 <= expected_server_port_cfg <= 65535):
        raise DatabaseError(f"Invalid configured MYSQL_EXPECTED_SERVER_PORT: {expected_server_port_cfg}")

    testing_flag = allow_test_db or (has_app_context() and bool(current_app.config.get("TESTING")))
    if testing_flag:
        if (
            configured_db != "auratrace_test"
            or configured_port != 3307
            or (expected_server_port_cfg and expected_server_port_cfg != 3307)
            or configured_host not in _LOCAL_DB_HOSTS
        ):
            raise DatabaseError(
                f"Test schema initialization strictly requires local 127.0.0.1:3307 auratrace_test "
                f"(got host={configured_host}, port={configured_port}, db={configured_db})."
            )
        expected_backend_port = 3307
    else:
        if configured_db.lower() == "auratrace_test":
            raise DatabaseError("Refusing non-test schema migration against test database 'auratrace_test'.")
        expected_clean = validate_mysql_identifier(expected_database, "expected_database") if expected_database else ""
        if not authorize_production_migration or expected_clean != configured_db:
            raise DatabaseError(
                "Explicit authorization and matching expected_database are required before initializing or migrating a non-test database."
            )
        if configured_host in _LOCAL_DB_HOSTS and expected_server_port_cfg and expected_server_port_cfg != configured_port:
            raise DatabaseError(
                "Provider port mapping (MYSQL_EXPECTED_SERVER_PORT != MYSQL_PORT) is only supported for non-local managed endpoints."
            )
        if (
            configured_db.lower() == "auratrace"
            and configured_host in _LOCAL_DB_HOSTS
            and configured_port == 3307
            and not allow_primary_local
        ):
            raise DatabaseError(
                "Refusing migration of primary local operational 'auratrace' database without explicit allow_primary_local=True."
            )
        expected_backend_port = expected_server_port_cfg or configured_port

    with db_transaction(dictionary=False) as (_, cursor):
        cursor.execute("SELECT DATABASE(), VERSION(), @@port")
        db_name, version, port = cursor.fetchone()
        if db_name != configured_db or int(port) != expected_backend_port or not str(version).startswith("8.4"):
            raise DatabaseError(
                f"Target verification failed: db={db_name} (expected {configured_db}), "
                f"version={version} (expected 8.4.x), server_port={port} (expected {expected_backend_port})"
            )
        if (
            not testing_flag
            and configured_db.lower() == "auratrace"
            and configured_host in _LOCAL_DB_HOSTS
            and int(port) == 3307
            and not allow_primary_local
        ):
            raise DatabaseError(
                "Refusing migration of primary local operational 'auratrace' (server @@port=3307) without explicit allow_primary_local=True."
            )

        for stmt in statements:
            cursor.execute(stmt)

        # Apply versioned Migration 002 safely if `approval_status` column is not yet present
        if sql_file_path is None and MIGRATION_002_PATH.exists():
            cursor.execute(
                """
                SELECT COUNT(*)
                FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE()
                  AND TABLE_NAME = 'users'
                  AND COLUMN_NAME = 'approval_status'
                """
            )
            has_approval_col = cursor.fetchone()[0] > 0
            if not has_approval_col:
                for mig_stmt in _split_sql_statements(
                    MIGRATION_002_PATH.read_text(encoding="utf-8")
                ):
                    upper_mig = mig_stmt.upper()
                    if "DROP DATABASE" in upper_mig or "DROP TABLE" in upper_mig or "TRUNCATE " in upper_mig:
                        raise DatabaseError("Refusing destructive SQL statement in migration 002.")
                    cursor.execute(mig_stmt)

        # Apply versioned Migration 003 safely if `session_version` column is not yet present
        if sql_file_path is None and MIGRATION_003_PATH.exists():
            cursor.execute(
                """
                SELECT COUNT(*)
                FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE()
                  AND TABLE_NAME = 'users'
                  AND COLUMN_NAME = 'session_version'
                """
            )
            has_session_ver = cursor.fetchone()[0] > 0
            if not has_session_ver:
                for mig_stmt in _split_sql_statements(
                    MIGRATION_003_PATH.read_text(encoding="utf-8")
                ):
                    upper_mig = mig_stmt.upper()
                    if "DROP DATABASE" in upper_mig or "DROP TABLE" in upper_mig or "TRUNCATE " in upper_mig:
                        raise DatabaseError("Refusing destructive SQL statement in migration 003.")
                    cursor.execute(mig_stmt)

        # Apply versioned Migration 004 safely if `location_captured_at` column is not yet present
        if sql_file_path is None and MIGRATION_004_PATH.exists():
            cursor.execute(
                """
                SELECT COUNT(*)
                FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE()
                  AND TABLE_NAME = 'collection_records'
                  AND COLUMN_NAME = 'location_captured_at'
                """
            )
            has_loc_captured = cursor.fetchone()[0] > 0
            if not has_loc_captured:
                for mig_stmt in _split_sql_statements(
                    MIGRATION_004_PATH.read_text(encoding="utf-8")
                ):
                    upper_mig = mig_stmt.upper()
                    if "DROP DATABASE" in upper_mig or "DROP TABLE" in upper_mig or "TRUNCATE " in upper_mig:
                        raise DatabaseError("Refusing destructive SQL statement in migration 004.")
                    cursor.execute(mig_stmt)

        # Apply versioned Migration 005 safely if `event_uuid` column is not yet present on custody_transfers
        if sql_file_path is None and MIGRATION_005_PATH.exists():
            cursor.execute(
                """
                SELECT COUNT(*)
                FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE()
                  AND TABLE_NAME = 'custody_transfers'
                  AND COLUMN_NAME = 'event_uuid'
                """
            )
            has_transfer_uuid = cursor.fetchone()[0] > 0
            if not has_transfer_uuid:
                for mig_stmt in _split_sql_statements(
                    MIGRATION_005_PATH.read_text(encoding="utf-8")
                ):
                    upper_mig = mig_stmt.upper()
                    if "DROP DATABASE" in upper_mig or "DROP TABLE" in upper_mig or "TRUNCATE " in upper_mig:
                        raise DatabaseError("Refusing destructive SQL statement in migration 005.")
                    cursor.execute(mig_stmt)

        # Apply versioned Migration 006 safely if `event_uuid` column is not yet present on processing_records
        if sql_file_path is None and MIGRATION_006_PATH.exists():
            cursor.execute(
                """
                SELECT COUNT(*)
                FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE()
                  AND TABLE_NAME = 'processing_records'
                  AND COLUMN_NAME = 'event_uuid'
                """
            )
            has_proc_uuid = cursor.fetchone()[0] > 0
            if not has_proc_uuid:
                for mig_stmt in _split_sql_statements(
                    MIGRATION_006_PATH.read_text(encoding="utf-8")
                ):
                    upper_mig = mig_stmt.upper()
                    if "DROP DATABASE" in upper_mig or "DROP TABLE" in upper_mig or "TRUNCATE " in upper_mig:
                        raise DatabaseError("Refusing destructive SQL statement in migration 006.")
                    cursor.execute(mig_stmt)

        # Apply versioned Migration 007 safely if `event_uuid` column is not yet present on quality_reports
        if sql_file_path is None and MIGRATION_007_PATH.exists():
            cursor.execute(
                """
                SELECT COUNT(*)
                FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE()
                  AND TABLE_NAME = 'quality_reports'
                  AND COLUMN_NAME = 'event_uuid'
                """
            )
            has_qa_uuid = cursor.fetchone()[0] > 0
            if not has_qa_uuid:
                for mig_stmt in _split_sql_statements(
                    MIGRATION_007_PATH.read_text(encoding="utf-8")
                ):
                    upper_mig = mig_stmt.upper()
                    if "DROP DATABASE" in upper_mig or "DROP TABLE" in upper_mig or "TRUNCATE " in upper_mig:
                        raise DatabaseError("Refusing destructive SQL statement in migration 007.")
                    cursor.execute(mig_stmt)

        # Apply versioned Migration 008 safely if `event_uuid` column is not yet present on products
        if sql_file_path is None and MIGRATION_008_PATH.exists():
            cursor.execute(
                """
                SELECT COUNT(*)
                FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE()
                  AND TABLE_NAME = 'products'
                  AND COLUMN_NAME = 'event_uuid'
                """
            )
            has_prod_uuid = cursor.fetchone()[0] > 0
            if not has_prod_uuid:
                for mig_stmt in _split_sql_statements(
                    MIGRATION_008_PATH.read_text(encoding="utf-8")
                ):
                    upper_mig = mig_stmt.upper()
                    if "DROP DATABASE" in upper_mig or "DROP TABLE" in upper_mig or "TRUNCATE " in upper_mig:
                        raise DatabaseError("Refusing destructive SQL statement in migration 008.")
                    cursor.execute(mig_stmt)

        # Apply versioned Migration 009 safely if `wallet_governance_state` column is not yet present on users
        if sql_file_path is None and MIGRATION_009_PATH.exists():
            cursor.execute(
                """
                SELECT COUNT(*)
                FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE()
                  AND TABLE_NAME = 'users'
                  AND COLUMN_NAME = 'wallet_governance_state'
                """
            )
            has_wallet_gov = cursor.fetchone()[0] > 0
            if not has_wallet_gov:
                for mig_stmt in _split_sql_statements(
                    MIGRATION_009_PATH.read_text(encoding="utf-8")
                ):
                    upper_mig = mig_stmt.upper()
                    if "DROP DATABASE" in upper_mig or "DROP TABLE" in upper_mig or "TRUNCATE " in upper_mig:
                        raise DatabaseError("Refusing destructive SQL statement in migration 009.")
                    cursor.execute(mig_stmt)

        # Apply versioned Migration 010 safely if `integrity_verifications` or `wallet_challenges.deployment_block_hash` missing
        if sql_file_path is None and MIGRATION_010_PATH.exists():
            cursor.execute(
                """
                SELECT COUNT(*)
                FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE()
                  AND TABLE_NAME = 'wallet_challenges'
                  AND COLUMN_NAME = 'deployment_block_hash'
                """
            )
            has_chal_dep = cursor.fetchone()[0] > 0
            cursor.execute(
                """
                SELECT COUNT(*)
                FROM information_schema.TABLES
                WHERE TABLE_SCHEMA = DATABASE()
                  AND TABLE_NAME = 'integrity_verifications'
                """
            )
            has_iv_table = cursor.fetchone()[0] > 0
            if not (has_chal_dep and has_iv_table):
                for mig_stmt in _split_sql_statements(
                    MIGRATION_010_PATH.read_text(encoding="utf-8")
                ):
                    upper_mig = mig_stmt.upper()
                    if "DROP DATABASE" in upper_mig or "DROP TABLE" in upper_mig or "TRUNCATE " in upper_mig:
                        raise DatabaseError("Refusing destructive SQL statement in migration 010.")
                    stmt_up = upper_mig.strip()
                    if stmt_up.startswith("ALTER TABLE") and has_chal_dep:
                        continue
                    if stmt_up.startswith("CREATE TABLE") and has_iv_table:
                        continue
                    cursor.execute(mig_stmt)

        # Apply versioned Migration 011 safely if `active_product_guard` is not yet present on qr_codes
        if sql_file_path is None and MIGRATION_011_PATH.exists():
            cursor.execute(
                """
                SELECT COUNT(*)
                FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE()
                  AND TABLE_NAME = 'qr_codes'
                  AND COLUMN_NAME = 'active_product_guard'
                """
            )
            has_qr_gov = cursor.fetchone()[0] > 0
            if not has_qr_gov:
                for mig_stmt in _split_sql_statements(
                    MIGRATION_011_PATH.read_text(encoding="utf-8")
                ):
                    upper_mig = mig_stmt.upper()
                    if "DROP DATABASE" in upper_mig or "DROP TABLE" in upper_mig or "TRUNCATE " in upper_mig:
                        raise DatabaseError("Refusing destructive SQL statement in migration 011.")
                    cursor.execute(mig_stmt)

        # Apply versioned Migration 012 composite performance indexes idempotently
        if sql_file_path is None and MIGRATION_012_PATH.exists():
            cursor.execute(
                """
                SELECT DISTINCT TABLE_NAME, INDEX_NAME
                FROM information_schema.STATISTICS
                WHERE TABLE_SCHEMA = DATABASE()
                """
            )
            existing_indexes = {(str(r[0]).lower(), str(r[1]).lower()) for r in cursor.fetchall()}
            for mig_stmt in _split_sql_statements(MIGRATION_012_PATH.read_text(encoding="utf-8")):
                upper_mig = mig_stmt.upper()
                if "DROP DATABASE" in upper_mig or "DROP TABLE" in upper_mig or "TRUNCATE " in upper_mig:
                    raise DatabaseError("Refusing destructive SQL statement in migration 012.")
                parts = mig_stmt.split()
                if len(parts) >= 5 and parts[0].upper() == "CREATE" and parts[1].upper() == "INDEX":
                    idx_name = parts[2].strip("`").lower()
                    tbl_name = parts[4].split("(")[0].strip("`").lower()
                    if (tbl_name, idx_name) in existing_indexes:
                        continue
                    cursor.execute(mig_stmt)
                    existing_indexes.add((tbl_name, idx_name))

        cursor.execute("SHOW TABLES")
        tables = sorted(row[0] for row in cursor.fetchall())
    return tables


def check_db_health():
    """Verify MySQL connectivity and return status metadata without exposing secrets."""
    conn = None
    try:
        conn = get_db_connection(autocommit=True)
        cursor = conn.cursor()
        cursor.execute("SELECT VERSION(), DATABASE()")
        version, db_name = cursor.fetchone()
        cursor.close()
        return {
            "connected": True,
            "version": version,
            "database": db_name,
            "port": current_app.config["MYSQL_PORT"],
        }
    except Error as exc:
        return {
            "connected": False,
            "error": str(exc),
            "port": current_app.config["MYSQL_PORT"],
        }
    finally:
        if conn is not None and conn.is_connected():
            conn.close()
