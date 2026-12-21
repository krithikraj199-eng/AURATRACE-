"""Application configuration loaded from environment variables."""

import os
from datetime import timedelta
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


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

    # Host Header & Proxy Hardening
    TRUST_PROXY_HEADERS = os.getenv("TRUST_PROXY_HEADERS", "0") == "1"
    TRUSTED_HOSTS_RAW = os.getenv("TRUSTED_HOSTS", "127.0.0.1,localhost,::1")

    # MySQL 8.4 Configuration
    MYSQL_HOST = os.getenv("MYSQL_HOST", "127.0.0.1")
    MYSQL_PORT = int(os.getenv("MYSQL_PORT", "3307"))
    MYSQL_DATABASE = os.getenv("MYSQL_DATABASE", "auratrace")
    MYSQL_USER = os.getenv("MYSQL_USER", "auratrace_user")
    MYSQL_PASSWORD = os.getenv("MYSQL_PASSWORD", "")

    # Local Blockchain Configuration
    ETH_RPC_URL = os.getenv("ETH_RPC_URL", "http://127.0.0.1:8545")
    CONTRACT_ADDRESS = os.getenv("CONTRACT_ADDRESS", "")

    # Trusted Public Verification URL (never derived from untrusted Host headers)
    PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "http://127.0.0.1:5000").strip().rstrip("/")


class ProductionConfig(Config):
    """Hardened HTTPS production configuration enforcing fail-closed secret & cookie policies."""

    DEBUG = False
    TESTING = False
    SESSION_COOKIE_SECURE = True
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    PREFERRED_URL_SCHEME = "https"
    REMEMBER_COOKIE_SECURE = True
    TRUST_PROXY_HEADERS = False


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
