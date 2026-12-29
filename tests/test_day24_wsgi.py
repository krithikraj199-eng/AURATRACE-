"""Day 24: Production WSGI Entry Point, Configuration Safety & Waitress Startup Tests."""

from __future__ import annotations

import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

from app import create_app
from app.config import Config, ProductionConfig, validate_production_configuration

REPO_ROOT = Path(__file__).resolve().parent.parent


def _valid_prod_env() -> dict[str, str]:
    return {
        "FLASK_SECRET_KEY": "ProdSecretKey_AURA_TRACE_Min32Chars_9876543210",
        "MYSQL_HOST": "127.0.0.1",
        "MYSQL_PORT": "3307",
        "MYSQL_DATABASE": "auratrace_test",
        "MYSQL_USER": "auratrace_test_user",
        "MYSQL_PASSWORD": "IsolatedWaitressTestPassword_!99",
        "ETH_RPC_URL": "http://127.0.0.1:18545",
        "CONTRACT_ADDRESS": "0x5FbDB2315678afecb367f032d93F642f64180aa3",
        "PUBLIC_BASE_URL": "https://trace.example.org",
        "TRUSTED_HOSTS": "trace.example.org,127.0.0.1",
    }


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class Day24ProductionWsgiTests(unittest.TestCase):
    """Verify wsgi.py, ProductionConfig fail-closed guards, and Windows Waitress serving."""

    def test_01_production_config_defaults_have_no_local_fallbacks(self) -> None:
        self.assertFalse(ProductionConfig.DEBUG)
        self.assertFalse(ProductionConfig.TESTING)
        self.assertTrue(ProductionConfig.SESSION_COOKIE_SECURE)
        self.assertTrue(ProductionConfig.SESSION_COOKIE_HTTPONLY)
        self.assertEqual(ProductionConfig.PREFERRED_URL_SCHEME, "https")
        self.assertEqual(ProductionConfig.MYSQL_HOST, "")
        self.assertEqual(ProductionConfig.MYSQL_PORT, 0)
        self.assertEqual(ProductionConfig.MYSQL_DATABASE, "")
        self.assertEqual(ProductionConfig.ETH_RPC_URL, "")
        self.assertEqual(ProductionConfig.PUBLIC_BASE_URL, "")

    def test_02_from_env_ignores_flask_env_and_flask_debug(self) -> None:
        env = _valid_prod_env()
        env["FLASK_ENV"] = "development"
        env["FLASK_DEBUG"] = "1"
        env["SESSION_COOKIE_SECURE"] = "0"

        cfg_cls = ProductionConfig.from_env(env)
        validate_production_configuration(cfg_cls)
        prod_app = create_app(cfg_cls)

        self.assertFalse(prod_app.debug)
        self.assertFalse(prod_app.testing)
        self.assertTrue(prod_app.config["SESSION_COOKIE_SECURE"])
        self.assertTrue(prod_app.config["SESSION_COOKIE_HTTPONLY"])
        self.assertEqual(prod_app.config["PREFERRED_URL_SCHEME"], "https")
        self.assertEqual(prod_app.config["PUBLIC_BASE_URL"], "https://trace.example.org")

    def test_03_invalid_production_configs_fail_closed(self) -> None:
        bad_cases: list[tuple[str, dict[str, str]]] = [
            ("empty_secret", {"FLASK_SECRET_KEY": ""}),
            ("short_secret", {"FLASK_SECRET_KEY": "too-short-secret"}),
            ("placeholder_secret", {"FLASK_SECRET_KEY": "replace-with-random-secret-key"}),
            ("dev_placeholder_secret", {"FLASK_SECRET_KEY": "dev-placeholder-change-in-env"}),
            ("empty_mysql_pw", {"MYSQL_PASSWORD": ""}),
            ("placeholder_mysql_pw", {"MYSQL_PASSWORD": "replace-with-strong-password"}),
            ("missing_mysql_host", {"MYSQL_HOST": ""}),
            ("bad_mysql_port", {"MYSQL_PORT": "0"}),
            (
                "primary_local_db_fallback",
                {
                    "MYSQL_HOST": "127.0.0.1",
                    "MYSQL_PORT": "3307",
                    "MYSQL_DATABASE": "auratrace",
                    "MYSQL_USER": "auratrace_user",
                },
            ),
            (
                "primary_local_user_fallback",
                {
                    "MYSQL_HOST": "localhost",
                    "MYSQL_PORT": "3307",
                    "MYSQL_DATABASE": "other_db",
                    "MYSQL_USER": "auratrace_user",
                },
            ),
            ("missing_rpc", {"ETH_RPC_URL": ""}),
            ("local_anvil_8545", {"ETH_RPC_URL": "http://127.0.0.1:8545"}),
            ("localhost_anvil_8545", {"ETH_RPC_URL": "http://localhost:8545"}),
            ("missing_contract", {"CONTRACT_ADDRESS": ""}),
            ("zero_contract", {"CONTRACT_ADDRESS": "0x0000000000000000000000000000000000000000"}),
            ("http_public_url", {"PUBLIC_BASE_URL": "http://trace.example.org"}),
            ("local_public_url", {"PUBLIC_BASE_URL": "https://127.0.0.1:5000"}),
            ("missing_trusted_hosts", {"TRUSTED_HOSTS": ""}),
            ("wildcard_trusted_hosts", {"TRUSTED_HOSTS": "*"}),
        ]

        for label, patch_env in bad_cases:
            with self.subTest(case=label):
                env = _valid_prod_env()
                env.update(patch_env)
                cfg_cls = ProductionConfig.from_env(env)
                with self.assertRaises(RuntimeError):
                    validate_production_configuration(cfg_cls)

    def test_04_startup_does_not_initialize_or_seed_database(self) -> None:
        env = _valid_prod_env()
        cfg_cls = ProductionConfig.from_env(env)
        validate_production_configuration(cfg_cls)

        with (
            patch("app.db.init_database_schema", side_effect=AssertionError("Must not auto-init DB")),
            patch("app.services.catalog_service.seed_botanical_catalog", side_effect=AssertionError("Must not auto-seed DB")),
            patch("app.db.get_db_connection", side_effect=AssertionError("Must not open DB on startup")),
        ):
            prod_app = create_app(cfg_cls)
            self.assertFalse(prod_app.debug)

    def test_05_wsgi_module_fails_closed_under_default_local_env(self) -> None:
        # Subprocess importing wsgi.py without production overrides must fail closed immediately
        proc = subprocess.run(
            [sys.executable, "-c", "import wsgi"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("Invalid production WSGI configuration", proc.stderr)

    def test_06_live_waitress_single_worker_production_serving_and_security(self) -> None:
        port = _find_free_port()
        env = os.environ.copy()
        env.update(_valid_prod_env())
        env["FLASK_ENV"] = "development"  # Must be ignored by wsgi.py
        env["FLASK_DEBUG"] = "1"          # Must be ignored by wsgi.py

        waitress_exe = Path(sys.executable).parent / "waitress-serve.exe"
        self.assertTrue(waitress_exe.exists(), f"Missing {waitress_exe}")

        proc = subprocess.Popen(
            [
                str(waitress_exe),
                f"--listen=127.0.0.1:{port}",
                "--threads=4",
                "wsgi:application",
            ],
            cwd=str(REPO_ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            base = f"http://127.0.0.1:{port}"
            ready = False
            for _ in range(40):
                if proc.poll() is not None:
                    out, err = proc.communicate()
                    self.fail(f"Waitress exited early ({proc.returncode}): {out}\n{err}")
                try:
                    with urllib.request.urlopen(f"{base}/", timeout=2) as resp:
                        if resp.status == 200:
                            ready = True
                            headers = dict(resp.headers)
                            self.assertIn("Content-Security-Policy", headers)
                            self.assertEqual(headers.get("X-Frame-Options"), "DENY")
                            self.assertEqual(headers.get("X-Content-Type-Options"), "nosniff")
                            self.assertIn("max-age=31536000", headers.get("Strict-Transport-Security", ""))
                            break
                except Exception:
                    time.sleep(0.15)
            self.assertTrue(ready, "Waitress did not serve HTTP 200 on GET / in time.")

            # /health must return redacted payload without mysql/blockchain internals
            req_health = urllib.request.Request(f"{base}/health")
            try:
                with urllib.request.urlopen(req_health, timeout=5) as h_resp:
                    h_code = h_resp.status
                    h_body = h_resp.read().decode("utf-8")
            except urllib.error.HTTPError as err_resp:
                h_code = err_resp.code
                h_body = err_resp.read().decode("utf-8")

            self.assertIn(h_code, (200, 503))
            payload = json.loads(h_body)
            self.assertEqual(payload.get("app"), "AURA TRACE")
            self.assertIn(payload.get("status"), ("ok", "degraded"))
            self.assertNotIn("mysql", payload)
            self.assertNotIn("blockchain", payload)

            # /status must deny anonymous access (403) in production mode
            with self.assertRaises(urllib.error.HTTPError) as status_err:
                urllib.request.urlopen(f"{base}/status", timeout=3)
            self.assertEqual(status_err.exception.code, 403)

            # Spoofed Host header must return 400
            bad_host_req = urllib.request.Request(f"{base}/", headers={"Host": "evil.attacker.invalid"})
            with self.assertRaises(urllib.error.HTTPError) as host_err:
                urllib.request.urlopen(bad_host_req, timeout=3)
            self.assertEqual(host_err.exception.code, 400)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
            if proc.stdout:
                proc.stdout.close()
            if proc.stderr:
                proc.stderr.close()

    def test_07_local_dev_entrypoint_preserved(self) -> None:
        import run

        self.assertIsNotNone(run.app)
        self.assertEqual(run.app.config.get("MYSQL_DATABASE"), Config.MYSQL_DATABASE)
        self.assertEqual(run.app.config.get("ETH_RPC_URL"), Config.ETH_RPC_URL)


if __name__ == "__main__":
    unittest.main()
