"""Test settings — uses direct PostgreSQL connection (bypasses PgBouncer)."""
import os
from pathlib import Path

try:
    from dotenv import load_dotenv
    # Load .env file
    env_file = Path(__file__).resolve().parent.parent.parent / ".env"
    if env_file.exists():
        load_dotenv(env_file)
except ImportError:
    pass

from .base import *  # noqa: F401, F403

DEBUG = True
ALLOWED_HOSTS = ["*"]

# Use direct PostgreSQL connection (bypasses PgBouncer)
DATABASE_URL_DIRECT = os.environ.get("DATABASE_URL_DIRECT", "postgres://pulse:pulse@postgres:5432/pulse")

if DATABASE_URL_DIRECT.startswith("postgres"):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": DATABASE_URL_DIRECT.split("/")[-1].split("?")[0],
            "USER": DATABASE_URL_DIRECT.split("://")[1].split(":")[0],
            "PASSWORD": DATABASE_URL_DIRECT.split("://")[1].split(":")[1].split("@")[0],
            "HOST": DATABASE_URL_DIRECT.split("@")[1].split(":")[0],
            "PORT": DATABASE_URL_DIRECT.split("@")[1].split(":")[1].split("/")[0],
            "CONN_MAX_AGE": 0,
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": Path(__file__).resolve().parent.parent.parent / "db_test.sqlite3",
        }
    }

# Use local memory cache for tests (no Redis dependency required)
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
    }
}

EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"

# Relaxed throttle rates for tests
REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"].update({  # noqa: F405
    "anon": "10000/hour",
    "user": "100000/hour",
})
