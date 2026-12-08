"""Application configuration.

Values come from environment variables (loaded from .env by python-dotenv).
Secrets are never hard-coded; see .env.example for the variable names.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


class Config:
    """Default (development / production) settings."""

    SECRET_KEY = os.getenv("SECRET_KEY", "dev-only-change-me")
    DATABASE_PATH = os.getenv("DATABASE_PATH", str(BASE_DIR / "data" / "examforge.db"))
    DATA_DIR = BASE_DIR / "data"
    RAW_DIR = BASE_DIR / "data" / "raw"
    PROCESSED_DIR = BASE_DIR / "data" / "processed"
    CACHE_DIR = BASE_DIR / "data" / "cache"
    LOG_DIR = BASE_DIR / "logs"

    # External services
    OPENTDB_BASE_URL = os.getenv("OPENTDB_BASE_URL", "https://opentdb.com/api.php")
    OPENTDB_CACHE_HOURS = int(os.getenv("OPENTDB_CACHE_HOURS", "24"))
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
    GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    HTTP_TIMEOUT = float(os.getenv("HTTP_TIMEOUT", "6"))

    # Business rules
    DEFAULT_EXCLUDE_DAYS = int(os.getenv("DEFAULT_EXCLUDE_DAYS", "30"))
    MAX_UPLOAD_BYTES = 2 * 1024 * 1024  # 2 MB = 2 * 1024 ** 2 (CSV imports)
    MAX_LESSON_BYTES = 10 * 1024 * 1024  # 10 MB (lesson files for AI generation)
    AUTO_SEED = os.getenv("AUTO_SEED", "1") == "1"

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "0") == "1"
    MAX_CONTENT_LENGTH = MAX_LESSON_BYTES + 64 * 1024  # largest upload plus room for form fields
    TESTING = False
    CSRF_ENABLED = True


class TestConfig(Config):
    """Settings used by the unit tests (temporary database, no auto seed)."""

    TESTING = True
    AUTO_SEED = False
    SECRET_KEY = "test-secret"
    GEMINI_API_KEY = ""
