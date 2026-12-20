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

    # Session & Cookie Security
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "0") == "1"
    PERMANENT_SESSION_LIFETIME = timedelta(hours=2)

    # CSRF Protection
    WTF_CSRF_ENABLED = True
    WTF_CSRF_TIME_LIMIT = 3600

    # Login Rate Limiting (sliding window)
    LOGIN_MAX_ATTEMPTS = int(os.getenv("LOGIN_MAX_ATTEMPTS", "5"))
    LOGIN_WINDOW_SECONDS = int(os.getenv("LOGIN_WINDOW_SECONDS", "300"))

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
