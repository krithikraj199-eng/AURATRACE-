"""Day 24.3: Safe Cloud MySQL Portability, TLS Verification & Migration Authorization Tests."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import certifi

from app import create_app
from app.config import Config, ProductionConfig, TestConfig, validate_production_configuration
from app.db import (
    DatabaseError,
    _pool_params,
    init_database_schema,
    validate_mysql_identifier,
)
from tests.test_day24_wsgi import _valid_prod_env


class _FakeCloudCursor:
    """In-memory mock MySQL 8.4 cursor tracking executed DDL and simulating stateful migrations."""

    def __init__(self, db_name: str, version: str, port: int) -> None:
        self.db_name = db_name
        self.version = version
        self.port = port
        self.executed_sql: list[str] = []
        self.tables: set[str] = set()
        self.columns: dict[str, set[str]] = {}
        self.indexes: set[tuple[str, str]] = set()
        self._next_result: list[tuple] = []

    def execute(self, sql: str, _params=None) -> None:
        self.executed_sql.append(sql)
        clean = " ".join(sql.strip().split())
        upper = clean.upper()

        if upper.startswith("SELECT DATABASE(), VERSION(), @@PORT"):
            self._next_result = [(self.db_name, self.version, self.port)]
            return

        if "FROM INFORMATION_SCHEMA.COLUMNS" in upper:
            tbl = clean.split("TABLE_NAME = '", 1)[1].split("'", 1)[0]
            col = clean.split("COLUMN_NAME = '", 1)[1].split("'", 1)[0]
            count = 1 if col in self.columns.get(tbl, set()) else 0
            self._next_result = [(count,)]
            return

        if "FROM INFORMATION_SCHEMA.TABLES" in upper:
            tbl = clean.split("TABLE_NAME = '", 1)[1].split("'", 1)[0]
            count = 1 if tbl in self.tables else 0
            self._next_result = [(count,)]
            return

        if "FROM INFORMATION_SCHEMA.STATISTICS" in upper:
            self._next_result = sorted(self.indexes)
            return

        if upper.startswith("SHOW TABLES"):
            self._next_result = [(t,) for t in sorted(self.tables)]
            return

        if upper.startswith("CREATE TABLE"):
            tbl = clean.split("`")[1]
            self.tables.add(tbl)
            cols = self.columns.setdefault(tbl, set())
            # Minimal heuristic for mocked schema checks
            if tbl == "users":
                cols.update({"user_id", "full_name", "email", "role", "password_hash", "is_active"})
            elif tbl == "collection_records":
                cols.update({"collection_id", "batch_id"})
            elif tbl == "custody_transfers":
                cols.add("transfer_id")
            elif tbl == "processing_records":
                cols.add("processing_id")
            elif tbl == "quality_reports":
                cols.add("quality_id")
            elif tbl == "products":
                cols.add("product_id")
            elif tbl == "wallet_challenges":
                cols.add("challenge_id")
            elif tbl == "qr_codes":
                cols.add("qr_id")
            return

        if upper.startswith("ALTER TABLE"):
            tbl = clean.split("`")[1]
            cols = self.columns.setdefault(tbl, set())
            for marker in ("ADD COLUMN `",):
                pos = 0
                while True:
                    idx = clean.find(marker, pos)
                    if idx == -1:
                        break
                    start = idx + len(marker)
                    end = clean.find("`", start)
                    if end != -1:
                        cols.add(clean[start:end])
                    pos = start
            return

        if upper.startswith("CREATE INDEX"):
            parts = clean.split()
            idx_name = parts[2].strip("`").lower()
            tbl_name = parts[4].split("(")[0].strip("`").lower()
            self.indexes.add((tbl_name, idx_name))

    def fetchone(self):
        return self._next_result[0] if self._next_result else None

    def fetchall(self):
        return list(self._next_result)

    def close(self) -> None:
        pass


class _FakeCloudConnection:
    def __init__(self, cursor: _FakeCloudCursor) -> None:
        self._cursor = cursor
        self.committed = 0
        self.rolled_back = 0

    def is_connected(self) -> bool:
        return True

    def cursor(self, dictionary: bool = False):
        return self._cursor

    def commit(self) -> None:
        self.committed += 1

    def rollback(self) -> None:
        self.rolled_back += 1

    def close(self) -> None:
        pass


class Day24CloudMySQLPortabilityTests(unittest.TestCase):
    """Verify configurable MySQL hosts/ports/DBs, verified TLS, identifier checks, and migration guards."""

    def test_01_cloud_host_ports_3306_and_custom_25060_with_verified_tls(self) -> None:
        with tempfile.NamedTemporaryFile(suffix=".pem", delete=False) as tf:
            tf.write(b"-----BEGIN CERTIFICATE-----\nMIIFakeTestCA\n-----END CERTIFICATE-----\n")
            ca_path = tf.name

        try:
            for port_str, db_name, ssl_ca in (
                ("3306", "auratrace_prod", ca_path),
                ("25060", "custom_cloud_schema_01", ""),
            ):
                with self.subTest(port=port_str, db=db_name, explicit_ca=bool(ssl_ca)):
                    env = _valid_prod_env()
                    env.update(
                        {
                            "MYSQL_HOST": "mysql84.cloud.example.org",
                            "MYSQL_PORT": port_str,
                            "MYSQL_DATABASE": db_name,
                            "MYSQL_USER": "aura_least_priv",
                            "MYSQL_SSL_CA": ssl_ca,
                        }
                    )
                    cfg_cls = ProductionConfig.from_env(env)
                    validate_production_configuration(cfg_cls)
                    prod_app = create_app(cfg_cls)

                    with prod_app.app_context():
                        conn_cfg, _key = _pool_params()
                        self.assertEqual(conn_cfg["host"], "mysql84.cloud.example.org")
                        self.assertEqual(conn_cfg["port"], int(port_str))
                        self.assertEqual(conn_cfg["database"], db_name)
                        self.assertFalse(conn_cfg["ssl_disabled"])
                        self.assertTrue(conn_cfg["ssl_verify_cert"])
                        self.assertTrue(conn_cfg["ssl_verify_identity"])
                        expected_ca = str(Path(ssl_ca or certifi.where()).resolve())
                        self.assertEqual(conn_cfg["ssl_ca"], expected_ca)
        finally:
            Path(ca_path).unlink(missing_ok=True)

    def test_02_tls_disable_workarounds_and_missing_ca_rejected(self) -> None:
        for patch_env in (
            {"MYSQL_HOST": "mysql84.cloud.example.org", "MYSQL_PORT": "3306", "MYSQL_SSL_DISABLED": "1"},
            {"MYSQL_HOST": "mysql84.cloud.example.org", "MYSQL_PORT": "3306", "MYSQL_SSL_VERIFY_CERT": "0"},
            {"MYSQL_HOST": "mysql84.cloud.example.org", "MYSQL_PORT": "3306", "MYSQL_SSL_VERIFY_IDENTITY": "0"},
            {"MYSQL_HOST": "mysql84.cloud.example.org", "MYSQL_PORT": "3306", "MYSQL_SSL_REQUIRED": "0"},
            {"MYSQL_HOST": "mysql84.cloud.example.org", "MYSQL_PORT": "3306", "MYSQL_SSL_CA": "Z:/missing/ca-bundle.pem"},
        ):
            with self.subTest(patch=patch_env):
                env = _valid_prod_env()
                env.update(patch_env)
                cfg_cls = ProductionConfig.from_env(env)
                with self.assertRaises(RuntimeError):
                    validate_production_configuration(cfg_cls)

        # Direct subclass/config tampering disabling identity or TLS on remote host must fail in BOTH validator & _pool_params
        env = _valid_prod_env()
        env.update({"MYSQL_HOST": "mysql84.cloud.example.org", "MYSQL_PORT": "3306"})
        base_cfg = ProductionConfig.from_env(env)

        class _NoIdentityRemote(base_cfg):
            MYSQL_SSL_VERIFY_IDENTITY = False

        class _NoTlsRemote(base_cfg):
            MYSQL_SSL_REQUIRED = False

        for bad_cls in (_NoIdentityRemote, _NoTlsRemote):
            with self.assertRaises(RuntimeError):
                validate_production_configuration(bad_cls)
            bad_app = create_app(bad_cls)
            with bad_app.app_context():
                with self.assertRaises(DatabaseError):
                    _pool_params()

    def test_03_identifier_validation_rejects_injection_and_system_schemas(self) -> None:
        self.assertEqual(validate_mysql_identifier("auratrace_prod_2026"), "auratrace_prod_2026")
        for bad_name in (
            "",
            "123starts_digit",
            "auratrace; DROP TABLE users",
            "aura-trace",
            "`auratrace`",
            "mysql",
            "information_schema",
            "performance_schema",
            "sys",
        ):
            with self.subTest(bad_name=bad_name):
                with self.assertRaises(DatabaseError):
                    validate_mysql_identifier(bad_name)

    def test_04_pre_provisioned_cloud_schema_init_and_idempotency_without_create_database(self) -> None:
        env = _valid_prod_env()
        env.update(
            {
                "MYSQL_HOST": "mysql84.cloud.example.org",
                "MYSQL_PORT": "3306",
                "MYSQL_DATABASE": "cloud_preprovisioned_db",
                "MYSQL_USER": "aura_migrator",
            }
        )
        cfg_cls = ProductionConfig.from_env(env)
        validate_production_configuration(cfg_cls)
        prod_app = create_app(cfg_cls)

        fake_cursor = _FakeCloudCursor("cloud_preprovisioned_db", "8.4.13", 3306)
        fake_conn = _FakeCloudConnection(fake_cursor)

        with prod_app.app_context(), patch("app.db.get_db_connection", return_value=fake_conn):
            tables_first = init_database_schema(
                authorize_production_migration=True,
                expected_database="cloud_preprovisioned_db",
            )
            ddl_count_after_first = len(fake_cursor.executed_sql)
            tables_second = init_database_schema(
                authorize_production_migration=True,
                expected_database="cloud_preprovisioned_db",
            )

        self.assertEqual(tables_first, tables_second)
        self.assertEqual(len(tables_first), 16)
        self.assertEqual(fake_conn.committed, 2)
        self.assertGreater(ddl_count_after_first, 15)
        for sql in fake_cursor.executed_sql:
            up = sql.upper()
            self.assertNotIn("CREATE DATABASE", up)
            self.assertFalse(up.lstrip().startswith("USE "))
        # Second pass skipped already-applied ALTER/CREATE INDEX statements safely
        second_pass_sql = fake_cursor.executed_sql[ddl_count_after_first:]
        self.assertFalse(any(s.strip().upper().startswith("ALTER TABLE") for s in second_pass_sql))
        self.assertFalse(any(s.strip().upper().startswith("CREATE INDEX") for s in second_pass_sql))

    def test_05_incorrect_targets_unauthorized_and_non_84_rejected(self) -> None:
        env = _valid_prod_env()
        env.update(
            {
                "MYSQL_HOST": "mysql84.cloud.example.org",
                "MYSQL_PORT": "3306",
                "MYSQL_DATABASE": "cloud_preprovisioned_db",
                "MYSQL_USER": "aura_migrator",
            }
        )
        prod_app = create_app(ProductionConfig.from_env(env))

        with prod_app.app_context():
            # Missing explicit production authorization or mismatched target name
            with self.assertRaises(DatabaseError):
                init_database_schema()
            with self.assertRaises(DatabaseError):
                init_database_schema(authorize_production_migration=True, expected_database="wrong_db")

            # Cannot migrate remote cloud DB under test flag
            with self.assertRaises(DatabaseError):
                init_database_schema(allow_test_db=True)

            # Reject MySQL 8.0, port mismatch, and server database mismatch
            for db_ret, ver_ret, port_ret in (
                ("cloud_preprovisioned_db", "8.0.40", 3306),
                ("cloud_preprovisioned_db", "8.4.13", 3307),
                ("different_db", "8.4.13", 3306),
            ):
                cur = _FakeCloudCursor(db_ret, ver_ret, port_ret)
                conn = _FakeCloudConnection(cur)
                with patch("app.db.get_db_connection", return_value=conn):
                    with self.assertRaises(DatabaseError):
                        init_database_schema(
                            authorize_production_migration=True,
                            expected_database="cloud_preprovisioned_db",
                        )

        # Primary local 127.0.0.1:3307/auratrace cannot migrate without allow_primary_local=True
        local_dev_app = create_app(Config)
        with local_dev_app.app_context():
            with self.assertRaises(DatabaseError):
                init_database_schema(authorize_production_migration=True, expected_database="auratrace")

    def test_06_sql_use_or_create_database_script_refused(self) -> None:
        with tempfile.NamedTemporaryFile(mode="w", suffix=".sql", delete=False, encoding="utf-8") as tf:
            tf.write("USE auratrace;\nCREATE TABLE IF NOT EXISTS dummy (id INT PRIMARY KEY);\n")
            bad_sql = Path(tf.name)
        try:
            env = _valid_prod_env()
            prod_app = create_app(ProductionConfig.from_env(env))
            with prod_app.app_context():
                with self.assertRaises(DatabaseError):
                    init_database_schema(
                        sql_file_path=bad_sql,
                        authorize_production_migration=True,
                        expected_database="auratrace_test",
                    )
        finally:
            bad_sql.unlink(missing_ok=True)

    def test_07_local_dev_and_test_configs_preserved(self) -> None:
        self.assertEqual(Config.MYSQL_HOST, "127.0.0.1")
        self.assertEqual(Config.MYSQL_PORT, 3307)
        self.assertEqual(Config.MYSQL_DATABASE, "auratrace")
        self.assertEqual(TestConfig.MYSQL_PORT, 3307)
        self.assertEqual(TestConfig.MYSQL_DATABASE, "auratrace_test")

    def test_08_managed_proxy_port_mapping_requires_explicit_config_and_keeps_local_strict(self) -> None:
        # 1. Without explicit MYSQL_EXPECTED_SERVER_PORT, external 25060 vs backend @@port=3306 is rejected fail-closed
        env_unmapped = _valid_prod_env()
        env_unmapped.update(
            {
                "MYSQL_HOST": "proxy-mysql.cloud.example.org",
                "MYSQL_PORT": "25060",
                "MYSQL_DATABASE": "cloud_proxied_db",
                "MYSQL_USER": "aura_migrator",
            }
        )
        app_unmapped = create_app(ProductionConfig.from_env(env_unmapped))
        with app_unmapped.app_context(), patch(
            "app.db.get_db_connection",
            return_value=_FakeCloudConnection(_FakeCloudCursor("cloud_proxied_db", "8.4.13", 3306)),
        ):
            with self.assertRaises(DatabaseError):
                init_database_schema(
                    authorize_production_migration=True,
                    expected_database="cloud_proxied_db",
                )

        # 2. With explicit MYSQL_EXPECTED_SERVER_PORT=3306, proxied 25060 -> @@port=3306 succeeds, wrong @@port=3307 still fails
        env_mapped = dict(env_unmapped)
        env_mapped["MYSQL_EXPECTED_SERVER_PORT"] = "3306"
        cfg_mapped = ProductionConfig.from_env(env_mapped)
        validate_production_configuration(cfg_mapped)
        app_mapped = create_app(cfg_mapped)

        cur_ok = _FakeCloudCursor("cloud_proxied_db", "8.4.13", 3306)
        with app_mapped.app_context(), patch("app.db.get_db_connection", return_value=_FakeCloudConnection(cur_ok)):
            tables = init_database_schema(
                authorize_production_migration=True,
                expected_database="cloud_proxied_db",
            )
            self.assertEqual(len(tables), 16)

        cur_wrong_backend = _FakeCloudCursor("cloud_proxied_db", "8.4.13", 3307)
        with app_mapped.app_context(), patch(
            "app.db.get_db_connection",
            return_value=_FakeCloudConnection(cur_wrong_backend),
        ):
            with self.assertRaises(DatabaseError):
                init_database_schema(
                    authorize_production_migration=True,
                    expected_database="cloud_proxied_db",
                )

        # 3. Local & test environments strictly forbid port-mapping bypass
        env_local_map = _valid_prod_env()
        env_local_map.update(
            {
                "MYSQL_HOST": "127.0.0.1",
                "MYSQL_PORT": "25060",
                "MYSQL_EXPECTED_SERVER_PORT": "3307",
                "MYSQL_DATABASE": "auratrace",
                "MYSQL_USER": "auratrace_user",
            }
        )
        app_local_map = create_app(ProductionConfig.from_env(env_local_map))
        with app_local_map.app_context():
            with self.assertRaises(DatabaseError):
                init_database_schema(authorize_production_migration=True, expected_database="auratrace")

        class _BadTestPortMap(TestConfig):
            MYSQL_EXPECTED_SERVER_PORT = 3306

        bad_test_app = create_app(_BadTestPortMap)
        with bad_test_app.app_context():
            with self.assertRaises(DatabaseError):
                init_database_schema(allow_test_db=True)


if __name__ == "__main__":
    unittest.main()
