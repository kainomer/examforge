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
    # Times are saved in UTC; pages show them in this offset (Philippines = UTC+8, no daylight saving).
    DISPLAY_UTC_OFFSET_HOURS = float(os.getenv("DISPLAY_UTC_OFFSET_HOURS", "8"))
    RAW_DIR = BASE_DIR / "data" / "raw"
    PROCESSED_DIR = BASE_DIR / "data" / "processed"
    CACHE_DIR = BASE_DIR / "data" / "cache"
    LOG_DIR = BASE_DIR / "logs"

    # External services
    OPENTDB_BASE_URL = os.getenv("OPENTDB_BASE_URL", "https://opentdb.com/api.php")
    OPENTDB_CACHE_HOURS = int(os.getenv("OPENTDB_CACHE_HOURS", "24"))
    HTTP_TIMEOUT = float(os.getenv("HTTP_TIMEOUT", "6"))
    # Result emails to students go through Brevo (free plan). Without a key, emails are only previewed.
    # Result emails go through Mailjet or Brevo (both have free plans and send over HTTPS,
    # which free hosts allow). Set the keys of one of them, plus a verified sender address.
    MAILJET_API_KEY = os.getenv("MAILJET_API_KEY", "")
    MAILJET_SECRET_KEY = os.getenv("MAILJET_SECRET_KEY", "")
    BREVO_API_KEY = os.getenv("BREVO_API_KEY", "")
    MAIL_FROM = os.getenv("MAIL_FROM", "")              # a sender address verified in Mailjet or Brevo
    MAIL_FROM_NAME = os.getenv("MAIL_FROM_NAME", "NexTest")

    # Business rules
    DEFAULT_EXCLUDE_DAYS = int(os.getenv("DEFAULT_EXCLUDE_DAYS", "30"))
    MAX_UPLOAD_BYTES = 2 * 1024 * 1024  # 2 MB = 2 * 1024 ** 2 (CSV imports)
    AUTO_SEED = os.getenv("AUTO_SEED", "1") == "1"
    AUTO_CATALOG = os.getenv("AUTO_CATALOG", "1") == "1"  # add new ready-made subjects on start

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "0") == "1"
    MAX_CONTENT_LENGTH = 10 * 1024 * 1024 + 64 * 1024  # largest upload plus room for form fields
    TESTING = False
    CSRF_ENABLED = True


class TestConfig(Config):
    """Settings used by the unit tests (temporary database, no auto seed)."""

    TESTING = True
    AUTO_SEED = False
    AUTO_CATALOG = False
    SECRET_KEY = "test-secret"
    BREVO_API_KEY = ""           # tests never send real email
    MAILJET_API_KEY = ""
    MAILJET_SECRET_KEY = ""
    MAIL_FROM = ""
