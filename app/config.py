"""Application configuration loaded from environment variables."""

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


class Config:
    """Base configuration for AURA TRACE Flask application."""

    SECRET_KEY = os.getenv("FLASK_SECRET_KEY", "dev-placeholder-change-in-env")
    DEBUG = os.getenv("FLASK_DEBUG", "1") == "1"

    MYSQL_HOST = os.getenv("MYSQL_HOST", "127.0.0.1")
    MYSQL_PORT = int(os.getenv("MYSQL_PORT", "3307"))
    MYSQL_DATABASE = os.getenv("MYSQL_DATABASE", "auratrace")
    MYSQL_USER = os.getenv("MYSQL_USER", "auratrace_user")
    MYSQL_PASSWORD = os.getenv("MYSQL_PASSWORD", "")

    ETH_RPC_URL = os.getenv("ETH_RPC_URL", "http://127.0.0.1:8545")
    CONTRACT_ADDRESS = os.getenv("CONTRACT_ADDRESS", "")
