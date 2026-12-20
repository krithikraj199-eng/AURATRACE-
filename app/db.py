"""MySQL 8.4 database connection, transaction, and schema helpers for AURA TRACE."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Any

import mysql.connector
from flask import current_app, has_app_context
from mysql.connector import Error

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


class DatabaseError(Exception):
    """Domain wrapper for database failures without leaking credentials."""


def get_db_connection(autocommit: bool = False):
    """Create and return a MySQL 8.4 connection using app configuration."""
    return mysql.connector.connect(
        host=current_app.config["MYSQL_HOST"],
        port=current_app.config["MYSQL_PORT"],
        database=current_app.config["MYSQL_DATABASE"],
        user=current_app.config["MYSQL_USER"],
        password=current_app.config["MYSQL_PASSWORD"],
        autocommit=autocommit,
        connection_timeout=5,
    )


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
    try:
        conn = get_db_connection(autocommit=True)
        cursor = conn.cursor(dictionary=True)
        cursor.execute(query, params)
        return cursor.fetchone()
    except Error as exc:
        raise DatabaseError(str(exc)) from exc
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None and conn.is_connected():
            conn.close()


def fetch_all(query: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    """Execute a parameterized SELECT query and return all matching row dicts."""
    conn = None
    cursor = None
    try:
        conn = get_db_connection(autocommit=True)
        cursor = conn.cursor(dictionary=True)
        cursor.execute(query, params)
        return cursor.fetchall()
    except Error as exc:
        raise DatabaseError(str(exc)) from exc
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None and conn.is_connected():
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


def init_database_schema(sql_file_path: Path | None = None, *, allow_test_db: bool = False) -> list[str]:
    """Safely apply idempotent schema DDL to `auratrace` (or `auratrace_test` when test-authorized) on MySQL 8.4:3307."""
    target_path = sql_file_path or DEFAULT_MIGRATION_PATH
    if not target_path.exists():
        raise DatabaseError(f"Migration SQL file not found: {target_path}")

    statements = _split_sql_statements(target_path.read_text(encoding="utf-8"))
    for stmt in statements:
        upper = stmt.upper()
        if "DROP DATABASE" in upper or "DROP TABLE" in upper or "TRUNCATE " in upper:
            raise DatabaseError("Refusing destructive SQL statement during schema initialization.")

    with db_transaction(dictionary=False) as (_, cursor):
        cursor.execute("SELECT DATABASE(), VERSION(), @@port")
        db_name, version, port = cursor.fetchone()
        testing_flag = allow_test_db or (has_app_context() and bool(current_app.config.get("TESTING")))
        allowed_dbs = ("auratrace", "auratrace_test") if testing_flag else ("auratrace",)
        if db_name not in allowed_dbs or int(port) != 3307 or not str(version).startswith("8.4"):
            raise DatabaseError(
                f"Target verification failed: db={db_name}, version={version}, port={port}"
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
