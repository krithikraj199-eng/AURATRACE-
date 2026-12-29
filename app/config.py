"""Application configuration loaded from environment variables."""

from collections.abc import Mapping
from datetime import timedelta
import os
from pathlib import Path
import re
from typing import Any
from urllib.parse import urlparse

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

_HEX_ADDRESS_RE = re.compile(r"^0x[a-fA-F0-9]{40}$")
_ZERO_ADDRESS = "0x0000000000000000000000000000000000000000"
_PLACEHOLDER_SECRETS = frozenset({
    "dev-placeholder-change-in-env",
    "replace-with-random-secret-key",
    "changeme",
    "secret",
})
_PLACEHOLDER_PASSWORDS = frozenset({
    "replace-with-strong-password",
    "replace-with-strong-test-password",
    "changeme",
    "password",
    "root",
})
_LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "0.0.0.0"})


def _parse_int_env(raw_val: str | None, default: int) -> int:
    try:
        return int(str(raw_val if raw_val is not None else default).strip())
    except (TypeError, ValueError):
        return default


def _cfg_value(config_source: Any, key: str, default: Any = None) -> Any:
    if isinstance(config_source, Mapping):
        return config_source.get(key, default)
    return getattr(config_source, key, default)


class Config:
    """Base configuration for AURA TRACE Flask application."""

    SECRET_KEY = os.getenv("FLASK_SECRET_KEY", "dev-placeholder-change-in-env")
    DEBUG = os.getenv("FLASK_DEBUG", "1") == "1"
    TESTING = False

    # Request & Upload Caps
    MAX_CONTENT_LENGTH = 8 * 1024 * 1024  # 8 MiB hard HTTP payload guard

    # Session & Cookie Security
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "0") == "1"
    SESSION_REFRESH_EACH_REQUEST = False
    PERMANENT_SESSION_LIFETIME = timedelta(hours=2)

    # CSRF Protection
    WTF_CSRF_ENABLED = True
    WTF_CSRF_TIME_LIMIT = 3600

    # Login & Wallet Rate Limiting (sliding window)
    LOGIN_MAX_ATTEMPTS = int(os.getenv("LOGIN_MAX_ATTEMPTS", "5"))
    LOGIN_WINDOW_SECONDS = int(os.getenv("LOGIN_WINDOW_SECONDS", "300"))
    PUBLIC_VERIFY_MAX_ATTEMPTS = int(os.getenv("PUBLIC_VERIFY_MAX_ATTEMPTS", "120"))

    # Host Header & Proxy Hardening (Proxy trust disabled by default)
    TRUST_PROXY_HEADERS = os.getenv("TRUST_PROXY_HEADERS", "0") == "1"
    TRUSTED_PROXY_IPS_RAW = os.getenv("TRUSTED_PROXY_IPS", "").strip()
    PROXY_FIX_X_FOR = _parse_int_env(os.getenv("PROXY_FIX_X_FOR"), 1)
    PROXY_FIX_X_PROTO = _parse_int_env(os.getenv("PROXY_FIX_X_PROTO"), 1)
    PROXY_FIX_X_HOST = _parse_int_env(os.getenv("PROXY_FIX_X_HOST"), 0)
    PROXY_FIX_X_PORT = _parse_int_env(os.getenv("PROXY_FIX_X_PORT"), 0)
    PROXY_FIX_X_PREFIX = _parse_int_env(os.getenv("PROXY_FIX_X_PREFIX"), 0)
    PROXY_ALLOW_HOST_PORT_PREFIX = os.getenv("PROXY_ALLOW_HOST_PORT_PREFIX", "0").strip() == "1"
    REQUIRE_TRUSTED_PROXY = os.getenv("REQUIRE_TRUSTED_PROXY", "0").strip() == "1"
    TRUSTED_HOSTS_RAW = os.getenv("TRUSTED_HOSTS", "127.0.0.1,localhost,::1")

    # MySQL 8.4 Configuration
    MYSQL_HOST = os.getenv("MYSQL_HOST", "127.0.0.1")
    MYSQL_PORT = int(os.getenv("MYSQL_PORT", "3307"))
    MYSQL_EXPECTED_SERVER_PORT = _parse_int_env(os.getenv("MYSQL_EXPECTED_SERVER_PORT"), 0)
    MYSQL_DATABASE = os.getenv("MYSQL_DATABASE", "auratrace")
    MYSQL_USER = os.getenv("MYSQL_USER", "auratrace_user")
    MYSQL_PASSWORD = os.getenv("MYSQL_PASSWORD", "")
    MYSQL_SSL_CA = os.getenv("MYSQL_SSL_CA", "").strip()
    MYSQL_SSL_VERIFY_IDENTITY = os.getenv("MYSQL_SSL_VERIFY_IDENTITY", "1").strip() == "1"
    MYSQL_SSL_REQUIRED = os.getenv("MYSQL_SSL_REQUIRED", "0").strip() == "1"

    # Local Blockchain Configuration
    ETH_RPC_URL = os.getenv("ETH_RPC_URL", "http://127.0.0.1:8545")
    CONTRACT_ADDRESS = os.getenv("CONTRACT_ADDRESS", "")

    # Trusted Public Verification URL (never derived from untrusted Host headers)
    PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "http://127.0.0.1:5000").strip().rstrip("/")


class ProductionConfig(Config):
    """Hardened HTTPS production configuration enforcing fail-closed secret & cookie policies."""

    SECRET_KEY = ""
    DEBUG = False
    TESTING = False
    SESSION_COOKIE_SECURE = True
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    PREFERRED_URL_SCHEME = "https"
    REMEMBER_COOKIE_SECURE = True
    TRUST_PROXY_HEADERS = False
    TRUSTED_PROXY_IPS_RAW = ""
    PROXY_FIX_X_FOR = 1
    PROXY_FIX_X_PROTO = 1
    PROXY_FIX_X_HOST = 0
    PROXY_FIX_X_PORT = 0
    PROXY_FIX_X_PREFIX = 0
    PROXY_ALLOW_HOST_PORT_PREFIX = False
    REQUIRE_TRUSTED_PROXY = False
    TRUSTED_HOSTS_RAW = ""

    # Never inherit local operational DB, local Anvil RPC, or localhost verification URL defaults
    MYSQL_HOST = ""
    MYSQL_PORT = 0
    MYSQL_EXPECTED_SERVER_PORT = 0
    MYSQL_DATABASE = ""
    MYSQL_USER = ""
    MYSQL_PASSWORD = ""
    MYSQL_SSL_CA = ""
    MYSQL_SSL_VERIFY_IDENTITY = True
    MYSQL_SSL_REQUIRED = True
    ETH_RPC_URL = ""
    CONTRACT_ADDRESS = ""
    PUBLIC_BASE_URL = ""

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> type["ProductionConfig"]:
        """Build an explicit ProductionConfig subclass from environment variables (ignores FLASK_ENV)."""
        src = os.environ if environ is None else environ
        raw_host = (src.get("MYSQL_HOST") or "").strip()
        raw_ssl_ca = (src.get("MYSQL_SSL_CA") or "").strip()
        is_remote_host = bool(raw_host and raw_host.lower() not in _LOCAL_HOSTS)
        raw_ssl_req = (src.get("MYSQL_SSL_REQUIRED") or "").strip().lower()
        raw_ssl_verify_id = (src.get("MYSQL_SSL_VERIFY_IDENTITY") or "").strip().lower()

        ssl_req_disable_attempt = is_remote_host and raw_ssl_req in ("0", "false", "no")
        ssl_required = is_remote_host or bool(raw_ssl_ca) or (raw_ssl_req in ("1", "true", "yes"))
        ssl_disabled_attempt = (src.get("MYSQL_SSL_DISABLED") or "").strip().lower() in ("1", "true", "yes")
        ssl_noverify_cert_attempt = (src.get("MYSQL_SSL_VERIFY_CERT") or "").strip().lower() in ("0", "false", "no")
        ssl_noverify_id_attempt = is_remote_host and raw_ssl_verify_id in ("0", "false", "no")
        verify_identity_val = True if is_remote_host else (raw_ssl_verify_id not in ("0", "false", "no"))
        raw_expected_srv_port = (src.get("MYSQL_EXPECTED_SERVER_PORT") or "").strip()
        expected_srv_port_bad = bool(raw_expected_srv_port) and not (
            1 <= _parse_int_env(raw_expected_srv_port, 0) <= 65535
        )

        raw_proxy_x_for = src.get("PROXY_FIX_X_FOR", "1")
        raw_proxy_x_proto = src.get("PROXY_FIX_X_PROTO", "1")
        raw_proxy_x_host = src.get("PROXY_FIX_X_HOST", "0")
        raw_proxy_x_port = src.get("PROXY_FIX_X_PORT", "0")
        raw_proxy_x_prefix = src.get("PROXY_FIX_X_PREFIX", "0")
        proxy_x_for_bad = not str(raw_proxy_x_for).strip().isdigit()
        proxy_x_proto_bad = not str(raw_proxy_x_proto).strip().isdigit()
        proxy_x_host_bad = not str(raw_proxy_x_host).strip().isdigit()
        proxy_x_port_bad = not str(raw_proxy_x_port).strip().isdigit()
        proxy_x_prefix_bad = not str(raw_proxy_x_prefix).strip().isdigit()

        class _ConfiguredProduction(cls):
            SECRET_KEY = (src.get("FLASK_SECRET_KEY") or "").strip()
            DEBUG = False
            TESTING = False
            SESSION_COOKIE_SECURE = True
            SESSION_COOKIE_HTTPONLY = True
            SESSION_COOKIE_SAMESITE = "Lax"
            PREFERRED_URL_SCHEME = "https"
            REMEMBER_COOKIE_SECURE = True
            TRUST_PROXY_HEADERS = (src.get("TRUST_PROXY_HEADERS", "0") or "").strip().lower() in ("1", "true", "yes")
            TRUSTED_PROXY_IPS_RAW = (src.get("TRUSTED_PROXY_IPS") or "").strip()
            PROXY_FIX_X_FOR = -1 if proxy_x_for_bad else int(str(raw_proxy_x_for).strip())
            PROXY_FIX_X_PROTO = -1 if proxy_x_proto_bad else int(str(raw_proxy_x_proto).strip())
            PROXY_FIX_X_HOST = -1 if proxy_x_host_bad else int(str(raw_proxy_x_host).strip())
            PROXY_FIX_X_PORT = -1 if proxy_x_port_bad else int(str(raw_proxy_x_port).strip())
            PROXY_FIX_X_PREFIX = -1 if proxy_x_prefix_bad else int(str(raw_proxy_x_prefix).strip())
            PROXY_ALLOW_HOST_PORT_PREFIX = (src.get("PROXY_ALLOW_HOST_PORT_PREFIX", "0") or "").strip().lower() in ("1", "true", "yes")
            REQUIRE_TRUSTED_PROXY = (src.get("REQUIRE_TRUSTED_PROXY", "0") or "").strip().lower() in ("1", "true", "yes")
            WTF_CSRF_ENABLED = True

            MYSQL_HOST = raw_host
            MYSQL_PORT = _parse_int_env(src.get("MYSQL_PORT"), 0)
            MYSQL_EXPECTED_SERVER_PORT = _parse_int_env(raw_expected_srv_port, 0) if raw_expected_srv_port else 0
            _MYSQL_EXPECTED_PORT_INVALID = expected_srv_port_bad
            MYSQL_DATABASE = (src.get("MYSQL_DATABASE") or "").strip()
            MYSQL_USER = (src.get("MYSQL_USER") or "").strip()
            MYSQL_PASSWORD = src.get("MYSQL_PASSWORD") or ""
            MYSQL_POOL_SIZE = max(1, _parse_int_env(src.get("MYSQL_POOL_SIZE"), 12))
            MYSQL_SSL_CA = raw_ssl_ca
            MYSQL_SSL_VERIFY_IDENTITY = verify_identity_val
            MYSQL_SSL_REQUIRED = ssl_required
            _MYSQL_SSL_OVERRIDE_ATTEMPT = (
                ssl_disabled_attempt
                or ssl_noverify_cert_attempt
                or ssl_noverify_id_attempt
                or ssl_req_disable_attempt
            )

            ETH_RPC_URL = (src.get("ETH_RPC_URL") or "").strip()
            CONTRACT_ADDRESS = (src.get("CONTRACT_ADDRESS") or "").strip()

            PUBLIC_BASE_URL = (src.get("PUBLIC_BASE_URL") or "").strip().rstrip("/")
            TRUSTED_HOSTS_RAW = (src.get("TRUSTED_HOSTS") or "").strip()

            LOGIN_MAX_ATTEMPTS = max(1, _parse_int_env(src.get("LOGIN_MAX_ATTEMPTS"), 5))
            LOGIN_WINDOW_SECONDS = max(1, _parse_int_env(src.get("LOGIN_WINDOW_SECONDS"), 300))
            PUBLIC_VERIFY_MAX_ATTEMPTS = max(1, _parse_int_env(src.get("PUBLIC_VERIFY_MAX_ATTEMPTS"), 120))

        return _ConfiguredProduction


def validate_production_configuration(config_source: Any) -> None:
    """Fail closed unless production WSGI configuration is explicitly set and free of local fallbacks."""
    errors: list[str] = []

    if _cfg_value(config_source, "DEBUG", False) is not False:
        errors.append("DEBUG must remain False in production.")
    if _cfg_value(config_source, "TESTING", False) is not False:
        errors.append("TESTING must remain False in production.")
    if not _cfg_value(config_source, "WTF_CSRF_ENABLED", True):
        errors.append("WTF_CSRF_ENABLED must remain True.")
    if not _cfg_value(config_source, "SESSION_COOKIE_SECURE", False):
        errors.append("SESSION_COOKIE_SECURE must remain True.")
    if not _cfg_value(config_source, "SESSION_COOKIE_HTTPONLY", False):
        errors.append("SESSION_COOKIE_HTTPONLY must remain True.")

    secret = str(_cfg_value(config_source, "SECRET_KEY") or "")
    secret_lower = secret.strip().lower()
    if not secret or len(secret) < 32 or secret_lower in _PLACEHOLDER_SECRETS or "replace-with" in secret_lower:
        errors.append("FLASK_SECRET_KEY must be an explicit non-placeholder secret of at least 32 characters.")

    mysql_host = str(_cfg_value(config_source, "MYSQL_HOST") or "").strip()
    mysql_port = _parse_int_env(_cfg_value(config_source, "MYSQL_PORT", 0), 0)
    mysql_db = str(_cfg_value(config_source, "MYSQL_DATABASE") or "").strip()
    mysql_user = str(_cfg_value(config_source, "MYSQL_USER") or "").strip()
    mysql_pw = str(_cfg_value(config_source, "MYSQL_PASSWORD") or "")
    mysql_pw_lower = mysql_pw.strip().lower()

    if not mysql_host:
        errors.append("MYSQL_HOST must be explicitly set.")
    if not (1 <= mysql_port <= 65535):
        errors.append("MYSQL_PORT must be explicitly set to a valid TCP port (1-65535).")
    if not mysql_db:
        errors.append("MYSQL_DATABASE must be explicitly set.")
    elif not re.match(r"^[A-Za-z][A-Za-z0-9_]{0,63}$", mysql_db) or mysql_db.lower() in {
        "mysql",
        "information_schema",
        "performance_schema",
        "sys",
    }:
        errors.append("MYSQL_DATABASE must be a valid non-system MySQL schema identifier.")
    if not mysql_user:
        errors.append("MYSQL_USER must be explicitly set.")
    if not mysql_pw or mysql_pw_lower in _PLACEHOLDER_PASSWORDS or "replace-with" in mysql_pw_lower:
        errors.append("MYSQL_PASSWORD must be explicitly configured with a non-placeholder password.")

    if bool(_cfg_value(config_source, "_MYSQL_SSL_OVERRIDE_ATTEMPT", False)):
        errors.append(
            "Disabling MySQL TLS certificate or identity verification "
            "(MYSQL_SSL_DISABLED / MYSQL_SSL_VERIFY_CERT=0 / MYSQL_SSL_VERIFY_IDENTITY=0 / remote MYSQL_SSL_REQUIRED=0) is forbidden."
        )

    if bool(_cfg_value(config_source, "_MYSQL_EXPECTED_PORT_INVALID", False)):
        errors.append("MYSQL_EXPECTED_SERVER_PORT must be a valid TCP port (1-65535).")
    expected_srv_port = _parse_int_env(_cfg_value(config_source, "MYSQL_EXPECTED_SERVER_PORT", 0), 0)
    if expected_srv_port < 0 or expected_srv_port > 65535:
        errors.append("MYSQL_EXPECTED_SERVER_PORT must be between 1 and 65535.")

    ssl_ca = str(_cfg_value(config_source, "MYSQL_SSL_CA") or "").strip()
    ssl_required = bool(_cfg_value(config_source, "MYSQL_SSL_REQUIRED", False))
    ssl_verify_identity = bool(_cfg_value(config_source, "MYSQL_SSL_VERIFY_IDENTITY", True))
    is_remote_host = bool(mysql_host and mysql_host.lower() not in _LOCAL_HOSTS)
    if is_remote_host:
        if not ssl_required:
            errors.append("Remote production MySQL hosts require verified TLS (MYSQL_SSL_REQUIRED=True).")
        if not ssl_verify_identity:
            errors.append("Remote production MySQL hosts require MYSQL_SSL_VERIFY_IDENTITY=True.")
    if ssl_ca:
        ca_path = Path(ssl_ca)
        if not ca_path.is_file():
            errors.append(f"MYSQL_SSL_CA file not found or unreadable: {ssl_ca}")
    elif is_remote_host and not ssl_required:
        errors.append("Remote MySQL hosts require verified TLS (MYSQL_SSL_REQUIRED / MYSQL_SSL_CA).")

    if (
        mysql_host.lower() in _LOCAL_HOSTS
        and mysql_port == 3307
        and (mysql_db.lower() == "auratrace" or mysql_user.lower() == "auratrace_user")
    ):
        errors.append(
            "Refusing accidental fallback to primary local operational MySQL database (127.0.0.1:3307/auratrace)."
        )

    rpc_url = str(_cfg_value(config_source, "ETH_RPC_URL") or "").strip()
    if not rpc_url:
        errors.append("ETH_RPC_URL must be explicitly set.")
    else:
        parsed_rpc = urlparse(rpc_url)
        rpc_host = (parsed_rpc.hostname or "").strip("[]").lower()
        if parsed_rpc.scheme not in ("http", "https") or not rpc_host:
            errors.append("ETH_RPC_URL must be a valid http:// or https:// RPC URL.")
        elif rpc_host in _LOCAL_HOSTS and parsed_rpc.port == 8545:
            errors.append("Refusing local primary Anvil RPC endpoint (port 8545) in production WSGI mode.")

    contract_addr = str(_cfg_value(config_source, "CONTRACT_ADDRESS") or "").strip()
    if not _HEX_ADDRESS_RE.match(contract_addr) or contract_addr.lower() == _ZERO_ADDRESS:
        errors.append("CONTRACT_ADDRESS must be a valid non-zero deployed Ethereum contract address.")

    public_url = str(_cfg_value(config_source, "PUBLIC_BASE_URL") or "").strip()
    if not public_url:
        errors.append("PUBLIC_BASE_URL must be explicitly set.")
    else:
        parsed_pub = urlparse(public_url)
        pub_host = (parsed_pub.hostname or "").strip("[]").lower()
        if (
            parsed_pub.scheme != "https"
            or not pub_host
            or pub_host in _LOCAL_HOSTS
            or parsed_pub.username
            or parsed_pub.password
            or parsed_pub.query
            or parsed_pub.fragment
        ):
            errors.append(
                "PUBLIC_BASE_URL must be an explicit non-local https:// origin without credentials, query strings, or fragments."
            )

    trusted_hosts = str(_cfg_value(config_source, "TRUSTED_HOSTS_RAW") or "").strip()
    if not trusted_hosts:
        errors.append("TRUSTED_HOSTS must be explicitly configured.")
    elif "*" in [h.strip() for h in trusted_hosts.split(",")]:
        errors.append("TRUSTED_HOSTS must not contain wildcard '*'.")

    from app.proxy import validate_proxy_configuration

    try:
        validate_proxy_configuration(config_source)
    except RuntimeError as exc:
        errors.append(str(exc))

    if errors:
        raise RuntimeError("Invalid production WSGI configuration: " + " | ".join(errors))


class TestConfig(Config):
    """Isolated configuration exclusively targeting auratrace_test and ephemeral test infrastructure."""

    TESTING = True

    # Strictly isolated MySQL 8.4 test schema & restricted credentials (never falls back to auratrace)
    MYSQL_HOST = os.getenv("TEST_MYSQL_HOST", "127.0.0.1").strip()
    MYSQL_PORT = int(os.getenv("TEST_MYSQL_PORT", "3307"))
    MYSQL_DATABASE = os.getenv("TEST_MYSQL_DATABASE", "").strip()
    MYSQL_USER = os.getenv("TEST_MYSQL_USER", "").strip()
    MYSQL_PASSWORD = os.getenv("TEST_MYSQL_PASSWORD", "")

    # Never inherit operational contract address or live 8545 node automatically
    ETH_RPC_URL = "http://127.0.0.1:18545"
    CONTRACT_ADDRESS = ""
