"""Strict test-isolation helpers and fail-closed guards for AURA TRACE automated tests.

Guarantees that automated tests:
1. Connect ONLY to the dedicated `auratrace_test` database using restricted `TEST_MYSQL_*` credentials.
2. Refuse any schema initialization or fixture writes against operational `auratrace`.
3. Store uploaded test files and generated QR codes inside ephemeral temporary directories.
4. Keep operational `app/contracts/deployment.json` and primary `127.0.0.1:8545` untouched.
"""

from __future__ import annotations

import atexit
from pathlib import Path
import shutil
import tempfile
from typing import Any

from app import create_app
from app.auth.rate_limit import login_rate_limiter, wallet_rate_limiter
from app.blockchain import DEPLOYMENT_META_PATH as OP_DEPLOYMENT_META_PATH
from app.config import Config, TestConfig
from app.db import fetch_one, init_database_schema
from app.services.catalog_service import seed_botanical_catalog
from app.services.upload_security import UPLOADS_ROOT as OP_UPLOADS_ROOT

_SCHEMA_READY = False
_TEMP_DIRS: list[Path] = []


class TestIsolationError(RuntimeError):
    """Raised when a test environment fails strict isolation checks."""


def _cleanup_all_temp_dirs() -> None:
    while _TEMP_DIRS:
        p = _TEMP_DIRS.pop()
        if p.exists():
            shutil.rmtree(p, ignore_errors=True)


atexit.register(_cleanup_all_temp_dirs)


def assert_isolated_test_environment(
    config: dict[str, Any],
    *,
    require_isolated_rpc: bool = False,
) -> None:
    """Fail closed if configuration could touch operational DB, uploads, deployment.json, or primary node."""
    db_name = str(config.get("MYSQL_DATABASE") or "").strip()
    db_user = str(config.get("MYSQL_USER") or "").strip()
    db_pass = str(config.get("MYSQL_PASSWORD") or "")
    db_port = int(config.get("MYSQL_PORT") or 0)
    op_db = str(Config.MYSQL_DATABASE or "auratrace").strip()
    op_user = str(Config.MYSQL_USER or "auratrace_user").strip()

    if not db_name or db_name == op_db or db_name != "auratrace_test":
        raise TestIsolationError(
            f"Refusing test execution against MYSQL_DATABASE={db_name!r}; expected 'auratrace_test'."
        )
    if db_port != 3307:
        raise TestIsolationError(f"Refusing test execution on MySQL port {db_port}; expected 3307.")
    if not db_user or db_user == op_user or db_user in ("root", "auratrace_user"):
        raise TestIsolationError(
            f"Refusing test execution with MYSQL_USER={db_user!r}; dedicated restricted test user required."
        )
    if not db_pass:
        raise TestIsolationError("TEST_MYSQL_PASSWORD is empty; refusing unauthenticated test DB connection.")

    uploads_root = config.get("UPLOADS_ROOT")
    if not uploads_root:
        raise TestIsolationError("Isolated UPLOADS_ROOT must be configured for tests.")
    resolved_uploads = Path(uploads_root).resolve()
    op_uploads = OP_UPLOADS_ROOT.resolve()
    if resolved_uploads == op_uploads or resolved_uploads.is_relative_to(op_uploads):
        raise TestIsolationError(f"Refusing test uploads pointing to operational folder: {resolved_uploads}")

    dep_meta = config.get("DEPLOYMENT_META_PATH")
    if not dep_meta:
        raise TestIsolationError("Isolated DEPLOYMENT_META_PATH must be configured for tests.")
    if Path(dep_meta).resolve() == OP_DEPLOYMENT_META_PATH.resolve():
        raise TestIsolationError("Refusing test deployment manifest pointing to operational deployment.json.")

    if require_isolated_rpc:
        rpc_url = str(config.get("ETH_RPC_URL") or "").strip().lower()
        if ":8545" in rpc_url:
            raise TestIsolationError(f"Refusing mutating blockchain test against primary RPC URL: {rpc_url}")


def cleanup_isolated_test_app(app) -> None:
    """Remove temporary upload/deployment directories created for an isolated test app."""
    login_rate_limiter.clear_all()
    wallet_rate_limiter.clear_all()
    for p in getattr(app, "_isolated_temp_dirs", []):
        if p.exists():
            shutil.rmtree(p, ignore_errors=True)
        if p in _TEMP_DIRS:
            _TEMP_DIRS.remove(p)


def create_isolated_test_app(
    *,
    production_like: bool = False,
    rpc_url: str | None = None,
    contract_address: str = "",
    uploads_root: str | Path | None = None,
    deployment_meta_path: str | Path | None = None,
):
    """Create a Flask app locked to auratrace_test, temporary uploads, and isolated deployment metadata."""
    global _SCHEMA_READY

    created_tmp: list[Path] = []
    if uploads_root is None:
        up_dir = Path(tempfile.mkdtemp(prefix="auratrace_test_uploads_")).resolve()
        created_tmp.append(up_dir)
        _TEMP_DIRS.append(up_dir)
    else:
        up_dir = Path(uploads_root).resolve()

    if deployment_meta_path is None:
        dep_dir = Path(tempfile.mkdtemp(prefix="auratrace_test_deploy_")).resolve()
        created_tmp.append(dep_dir)
        _TEMP_DIRS.append(dep_dir)
        dep_path = dep_dir / "deployment.json"
    else:
        dep_path = Path(deployment_meta_path).resolve()

    class _DynamicTestConfig(TestConfig):
        TESTING = not production_like
        DEBUG = False if production_like else True
        UPLOADS_ROOT = str(up_dir)
        DEPLOYMENT_META_PATH = str(dep_path)
        ETH_RPC_URL = rpc_url or "http://127.0.0.1:18545"
        CONTRACT_ADDRESS = contract_address

    assert_isolated_test_environment(
        {
            "MYSQL_HOST": _DynamicTestConfig.MYSQL_HOST,
            "MYSQL_PORT": _DynamicTestConfig.MYSQL_PORT,
            "MYSQL_DATABASE": _DynamicTestConfig.MYSQL_DATABASE,
            "MYSQL_USER": _DynamicTestConfig.MYSQL_USER,
            "MYSQL_PASSWORD": _DynamicTestConfig.MYSQL_PASSWORD,
            "UPLOADS_ROOT": _DynamicTestConfig.UPLOADS_ROOT,
            "DEPLOYMENT_META_PATH": _DynamicTestConfig.DEPLOYMENT_META_PATH,
            "ETH_RPC_URL": _DynamicTestConfig.ETH_RPC_URL,
            "CONTRACT_ADDRESS": _DynamicTestConfig.CONTRACT_ADDRESS,
        },
        require_isolated_rpc=bool(rpc_url),
    )

    app = create_app(_DynamicTestConfig)
    app._isolated_temp_dirs = created_tmp  # type: ignore[attr-defined]

    with app.app_context():
        live_info = fetch_one("SELECT DATABASE() AS db, CURRENT_USER() AS cu, @@port AS port") or {}
        if live_info.get("db") != "auratrace_test" or int(live_info.get("port") or 0) != 3307:
            raise TestIsolationError(f"Live MySQL connection mismatch: {live_info}")
        if not _SCHEMA_READY:
            init_database_schema(allow_test_db=True)
            seed_botanical_catalog()
            _SCHEMA_READY = True

    return app
