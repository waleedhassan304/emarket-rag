"""Base settings for Pulse project."""
import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured


BASE_DIR = Path(__file__).resolve().parent.parent.parent


def get_env(name, default=None, required=True):
    """Get environment variable or raise ImproperlyConfigured."""
    value = os.environ.get(name, default)
    if required and value is None:
        raise ImproperlyConfigured(f"Environment variable '{name}' is required.")
    return value


# Security
SECRET_KEY = get_env("SECRET_KEY")
DEBUG = False
ALLOWED_HOSTS = [h.strip() for h in get_env("ALLOWED_HOSTS", "localhost").split(",")]

# Application definition
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Third party
    "rest_framework",
    "corsheaders",
    "django_filters",
    "drf_spectacular",
    "django_celery_beat",
    "django_celery_results",
    # Local apps
    "apps.core",
    "apps.identity",
    "apps.rbac",
    "apps.intent",
    "apps.catalog",
    "apps.offer",
    "apps.transaction",
    "apps.notification",
    "apps.analytics",
    "apps.ai_service",
    "apps.brand_portal_ui",
    "apps.gifting",
    "apps.subscription",
    "apps.tracking",
    "apps.scheduler",
    # WBS-08: Mobile API
    "rest_framework_simplejwt.token_blacklist",
    "apps.mobile",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "apps.core.middleware.CorrelationIdMiddleware",
    "apps.core.middleware.RequestTimingMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.core.middleware.OnboardingGateMiddleware",
    "apps.core.middleware.TenantScopeMiddleware",
    "apps.rbac.middleware.RBACMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    # WBS-08: Mobile API middleware
    "apps.core.middleware.APIDeprecationMiddleware",
    "apps.core.middleware.MaintenanceModeMiddleware",
]

ROOT_URLCONF = "pulse.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "pulse.wsgi.application"

# Database (via PgBouncer on port 6432)
DATABASE_URL = get_env("DATABASE_URL", "postgres://pulse:pulse@localhost:6432/pulse", required=False)

if DATABASE_URL.startswith("postgres"):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": DATABASE_URL.split("/")[-1].split("?")[0],
            "USER": DATABASE_URL.split("://")[1].split(":")[0],
            "PASSWORD": DATABASE_URL.split("://")[1].split(":")[1].split("@")[0],
            "HOST": DATABASE_URL.split("@")[1].split(":")[0],
            "PORT": DATABASE_URL.split("@")[1].split(":")[1].split("/")[0],
            "CONN_MAX_AGE": 0,
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

# Auth
AUTH_USER_MODEL = "identity.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Internationalization
LANGUAGE_CODE = "en"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

# Static files
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_STORAGE = "whitenoise.storage.CompressedManifestStaticFilesStorage"

# Default primary key field type
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# DRF
# Environment
ENVIRONMENT = get_env("ENVIRONMENT", "development", required=False)

REST_FRAMEWORK = {
    "DEFAULT_PAGINATION_CLASS": "apps.core.pagination.EnvelopePagination",
    "PAGE_SIZE": 25,
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ],
    # API versioning (WBS-08)
    "DEFAULT_VERSIONING_CLASS": "rest_framework.versioning.URLPathVersioning",
    "DEFAULT_VERSION": "v1",
    "ALLOWED_VERSIONS": ["v1"],
    "VERSION_PARAM": "version",
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": "100/hour",
        "user": "1000/hour",
        "auth": "10/minute",
        "intent_create": "10/hour",
        "offer_create": "1000/hour",
    },
    "DEFAULT_FILTER_BACKENDS": [
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.SearchFilter",
        "rest_framework.filters.OrderingFilter",
    ],
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ],
    "DEFAULT_SCHEMA_CLASS": "apps.core.schema.PulseAutoSchema",
    "EXCEPTION_HANDLER": "apps.core.exception_handlers.envelope_exception_handler",
    "DATETIME_FORMAT": "%Y-%m-%dT%H:%M:%S.%fZ",
    "DATE_FORMAT": "%Y-%m-%d",
    "TEST_REQUEST_DEFAULT_FORMAT": "json",
}

# DRF Spectacular
SPECTACULAR_SETTINGS = {
    "TITLE": "Pulse API",
    "DESCRIPTION": (
        "Pulse — AI-powered two-sided marketplace platform.\n\n"
        "Consumers post purchase intent signals. AI matches them to brand catalogs. "
        "Brands respond with offers. Consumers accept in one tap.\n\n"
        "**Authentication**: JWT Bearer token via `Authorization: Bearer <token>`\n\n"
        "**Multi-tenancy**: Brand-scoped endpoints require `X-Brand-ID` header."
    ),
    "VERSION": "1.0.0",
    "CONTACT": {
        "name": "Pulse Development Team",
        "email": "dev@wertec.com",
    },
    "LICENSE": {
        "name": "Proprietary",
    },
    # Schema generation
    "SERVE_INCLUDE_SCHEMA": False,
    "SCHEMA_PATH_PREFIX": r"/api/v[0-9]+",
    "SCHEMA_PATH_PREFIX_TRIM": False,
    # Component naming
    "COMPONENT_SPLIT_REQUEST": True,
    "COMPONENT_NO_READ_ONLY_REQUIRED": True,
    # Enum handling
    "ENUM_NAME_OVERRIDES": {},
    "ENUM_ADD_EXPLICIT_BLANK_NULL_CHOICE": False,
    # Authentication
    "SECURITY": [{"BearerAuth": []}],
    "APPEND_COMPONENTS": {
        "securitySchemes": {
            "BearerAuth": {
                "type": "http",
                "scheme": "bearer",
                "bearerFormat": "JWT",
                "description": (
                    "JWT access token. Obtain via POST /api/v1/identity/auth/login/"
                ),
            },
        },
    },
    # Sorting and grouping
    "SORT_OPERATIONS": True,
    "TAGS_SORTER": "alpha",
    # Default schema class
    "DEFAULT_GENERATOR_CLASS": "drf_spectacular.generators.SchemaGenerator",
    # Postprocessing
    "POSTPROCESSING_HOOKS": [
        "drf_spectacular.hooks.postprocess_schema_enums",
    ],
    # Swagger UI settings
    "SWAGGER_UI_SETTINGS": {
        "deepLinking": True,
        "persistAuthorization": True,
        "displayOperationId": False,
        "filter": True,
        "docExpansion": "list",
        "defaultModelsExpandDepth": 2,
        "tryItOutEnabled": True,
    },
    # Tags (API grouping)
    "TAGS": [
        {"name": "Auth", "description": "Authentication & token management"},
        {"name": "Identity", "description": "User profiles, consumer profiles, brand accounts"},
        {"name": "RBAC", "description": "Role & permission management"},
        {"name": "Intents", "description": "Consumer purchase intent signals"},
        {"name": "Catalog", "description": "Products & seller listings"},
        {"name": "Offers", "description": "Brand offers & automation"},
        {"name": "Transactions", "description": "Payments, refunds & disputes"},
        {"name": "Notifications", "description": "Push notifications & real-time events"},
        {"name": "Analytics", "description": "Dashboards & metrics"},
        {"name": "Gifting", "description": "Gift orders & wishlists"},
        {"name": "Subscriptions", "description": "Subscription management & renewals"},
        {"name": "Tracking", "description": "Shipping & delivery tracking"},
        {"name": "Admin", "description": "Platform administration"},
        {"name": "Health", "description": "System health checks"},
    ],
}

# =============================================================================
# Celery Configuration
# =============================================================================
CELERY_BROKER_URL = get_env("CELERY_BROKER_URL", "redis://redis:6379/0", required=False)
CELERY_RESULT_BACKEND = "django-db"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_TIMEZONE = "UTC"
CELERY_ENABLE_UTC = True

# Execution limits
CELERY_TASK_SOFT_TIME_LIMIT = 300   # 5 min soft limit
CELERY_TASK_TIME_LIMIT = 600        # 10 min hard kill
CELERY_TASK_ACKS_LATE = True        # Re-queue on worker crash
CELERY_WORKER_PREFETCH_MULTIPLIER = 1  # Fair distribution

# Retry defaults
CELERY_TASK_DEFAULT_RETRY_DELAY = 60
CELERY_TASK_MAX_RETRIES = 3

# Worker
CELERY_WORKER_CONCURRENCY = int(get_env("CELERY_WORKER_CONCURRENCY", "8", required=False))

# Beat scheduler
CELERY_BEAT_SCHEDULER = "django_celery_beat.schedulers:DatabaseScheduler"

# Task queue routes
CELERY_TASK_ROUTES = {
    "ai_service.tasks.*": {"queue": "ai_processing"},
    "notification.tasks.*": {"queue": "notifications"},
    "identity.tasks.*": {"queue": "notifications"},
    "scheduler.tasks.*": {"queue": "scheduled_jobs"},
    "analytics.tasks.*": {"queue": "analytics"},
}
CELERY_TASK_DEFAULT_QUEUE = "default"

# =============================================================================
# Email Configuration
# =============================================================================
EMAIL_BACKEND = get_env("EMAIL_BACKEND", "django.core.mail.backends.smtp.EmailBackend", required=False)
EMAIL_HOST = get_env("EMAIL_HOST", "smtp.gmail.com", required=False)
EMAIL_PORT = int(get_env("EMAIL_PORT", "587", required=False))
EMAIL_USE_TLS = get_env("EMAIL_USE_TLS", "True", required=False).lower() in ("true", "1", "yes")
EMAIL_HOST_USER = get_env("EMAIL_HOST_USER", "", required=False)
EMAIL_HOST_PASSWORD = get_env("EMAIL_HOST_PASSWORD", "", required=False)
DEFAULT_FROM_EMAIL = get_env("DEFAULT_FROM_EMAIL", "noreply@pulse.wertec.com", required=False)

# Cache
REDIS_URL = get_env("REDIS_URL", "redis://localhost:6379/0", required=False)
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": REDIS_URL,
    }
}
ABAC_CACHE_TTL = int(get_env("ABAC_CACHE_TTL", "300", required=False))

# CORS
CORS_ALLOWED_ORIGINS = [
    o.strip()
    for o in get_env("CORS_ALLOWED_ORIGINS", "http://localhost:3000", required=False).split(",")
    if o.strip()
]

# =============================================================================
# JWT Configuration (WBS-08)
# =============================================================================
from datetime import timedelta  # noqa: E402

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=15),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "TOKEN_OBTAIN_SERIALIZER": "apps.identity.serializers.PulseTokenObtainSerializer",
    "TOKEN_REFRESH_SERIALIZER": "apps.identity.serializers.PulseTokenRefreshSerializer",
}

# API Deprecation schedule: version -> sunset date (ISO 8601)
API_DEPRECATION_SCHEDULE = {}

# =============================================================================
# Structured Logging Configuration
# =============================================================================
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "correlation_id": {
            "()": "apps.core.logging.CorrelationIdFilter",
        },
        "pii_filter": {
            "()": "apps.core.logging.PIIFilter",
        },
    },
    "formatters": {
        "json": {
            "()": "pythonjsonlogger.jsonlogger.JsonFormatter",
            "format": "%(asctime)s %(levelname)s %(name)s %(message)s",
            "rename_fields": {
                "asctime": "timestamp",
                "levelname": "level",
                "name": "logger",
            },
            "static_fields": {
                "service": "pulse",
            },
        },
        "simple": {
            "format": "{levelname} {asctime} {name} {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console_json": {
            "class": "logging.StreamHandler",
            "formatter": "json",
            "filters": ["correlation_id", "pii_filter"],
        },
        "console_simple": {
            "class": "logging.StreamHandler",
            "formatter": "simple",
        },
    },
    "root": {
        "handlers": ["console_json"],
        "level": "INFO",
    },
    "loggers": {
        "django": {
            "handlers": ["console_json"],
            "level": "WARNING",
            "propagate": False,
        },
        "django.request": {
            "handlers": ["console_json"],
            "level": "INFO",
            "propagate": False,
        },
        "celery": {
            "handlers": ["console_json"],
            "level": "INFO",
            "propagate": False,
        },
        "pulse": {
            "handlers": ["console_json"],
            "level": "DEBUG",
            "propagate": False,
        },
    },
}

# =============================================================================
# Startup Environment Validation
# =============================================================================
_REQUIRED_ENV_VARS = [
    "SECRET_KEY",
    "DATABASE_URL",
    "REDIS_URL",
    "CELERY_BROKER_URL",
    "ALLOWED_HOSTS",
]

if ENVIRONMENT == "production":
    _REQUIRED_ENV_VARS += [
        "CORS_ALLOWED_ORIGINS",
        "CSRF_TRUSTED_ORIGINS",
    ]

_missing = [var for var in _REQUIRED_ENV_VARS if not os.environ.get(var)]
if _missing:
    raise ImproperlyConfigured(
        f"Missing required environment variables: {', '.join(_missing)}. "
        f"Check .env.example for reference."
    )

# =============================================================================
# Google Cloud / Vertex AI
# =============================================================================
GOOGLE_APPLICATION_CREDENTIALS = get_env(
    "GOOGLE_APPLICATION_CREDENTIALS",
    str(BASE_DIR / "keys" / "demand-first-commerce-944d56268778.json"),
    required=False,
)
GCP_PROJECT_ID = get_env("GCP_PROJECT_ID", "demand-first-commerce", required=False)
GCP_REGION = get_env("GCP_REGION", "us-central1", required=False)
VERTEX_INDEX_ID = get_env("VERTEX_INDEX_ID", "", required=False)
VERTEX_INDEX_ENDPOINT_ID = get_env("VERTEX_INDEX_ENDPOINT_ID", "", required=False)
VERTEX_DEPLOYED_INDEX_ID = get_env("VERTEX_DEPLOYED_INDEX_ID", "", required=False)
VERTEX_EMBEDDING_MODEL = get_env("VERTEX_EMBEDDING_MODEL", "text-embedding-005", required=False)
GCS_BUCKET = get_env("GCS_BUCKET", "", required=False)
VECTOR_SEARCH_STAGING_BUCKET = get_env("VECTOR_SEARCH_STAGING_BUCKET", "vector-search-staging-bucket-demand-first-commerce", required=False)
RAG_MATCH_THRESHOLD = float(get_env("RAG_MATCH_THRESHOLD", "0.50", required=False))

from apps.ai_service.adc import apply_adc_guard  # noqa: E402
apply_adc_guard(GOOGLE_APPLICATION_CREDENTIALS)
