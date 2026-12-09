# Design: Production Hardening & Performance

**Spec ID:** wbs-07-production-hardening
**Date:** 2025-01-30
**Status:** Draft

## Overview

Harden the Pulse API for 5,000 concurrent users by: (1) adding a Gunicorn config with gevent workers, (2) replacing the default Django logging with structured JSON + PII filtering, (3) completing the production security settings, (4) adding custom DRF throttle classes, (5) splitting health checks into liveness/readiness probes, (6) adding request timing middleware, (7) upgrading the DRF configuration, (8) adding a Locust load testing scaffold, and (9) improving environment variable validation on startup.

All changes land in existing modules (`apps/core/`, `pulse/settings/`) or new root-level files (`gunicorn.conf.py`, `locustfile.py`). No new Django apps or migrations are required.

---

## Database Changes

None. This WBS does not introduce or modify any models.

---

## API Changes

### Health Check Refactoring

| Endpoint | Method | View Class | Description |
|----------|--------|-----------|-------------|
| `/health/` | GET | `HealthCheckView` | Existing — refactored to return new JSON structure |
| `/health/live` | GET | `LivenessView` | New — simple 200 response (no dep checks) |
| `/health/ready` | GET | `ReadinessView` | New — 200 only if DB, Redis, Celery healthy |

**Response format** (all health endpoints):

```json
{
  "status": "healthy | degraded | unhealthy",
  "checks": {
    "database": "ok | error",
    "redis": "ok | error",
    "celery": "ok | no_workers | error"
  },
  "version": "1.0.0",
  "timestamp": "2025-01-30T12:00:00Z"
}
```

`/health/live` returns `{"status": "healthy", "timestamp": "..."}` with no checks.

**URL changes in `apps/core/urls.py`:**

```python
urlpatterns = [
    path("", HealthCheckView.as_view(), name="health-check"),
    path("live", LivenessView.as_view(), name="health-live"),
    path("ready", ReadinessView.as_view(), name="health-ready"),
    path("", include(router.urls)),
]
```

---

## Celery Tasks

No new Celery tasks. The existing Celery app is only consumed as a health-check dependency (inspect ping).

---

## Elasticsearch Changes

None.

---

## Integration Changes

None. No external service integrations are added or modified.

---

## Permissions & Auth

All health check endpoints remain unauthenticated (`AllowAny`, `authentication_classes = []`).

Custom throttle classes are added but do not change the auth model — they only restrict request rates:

| Throttle Class | Scope Key | Rate | Applied To |
|---------------|-----------|------|-----------|
| `AuthThrottle` | `auth` | 10/min per IP | `apps.identity` auth views |
| `IntentCreateThrottle` | `intent_create` | 10/hr per user | Intent creation endpoint |
| `OfferCreateThrottle` | `offer_create` | 1000/hr per brand | Offer creation endpoint |

---

## Backend Changes

### 1. `gunicorn.conf.py` (new file, project root)

```python
import multiprocessing
import os

bind = "0.0.0.0:8000"
backlog = 2048

workers = int(os.getenv("GUNICORN_WORKERS", (2 * multiprocessing.cpu_count()) + 1))
worker_class = os.getenv("GUNICORN_WORKER_CLASS", "gevent")
worker_connections = int(os.getenv("GUNICORN_WORKER_CONNECTIONS", "2000"))
threads = 1

timeout = 120
graceful_timeout = 30
keepalive = 5

max_requests = 5000
max_requests_jitter = 500
limit_request_line = 8190
limit_request_fields = 100

accesslog = "-"
errorlog = "-"
loglevel = os.getenv("GUNICORN_LOG_LEVEL", "info")
access_log_format = '%(h)s %(l)s %(u)s %(t)s "%(r)s" %(s)s %(b)s "%(f)s" "%(a)s" %(D)s'

proc_name = "pulse"


def pre_fork(server, worker):
    server.log.info("Worker spawning (pid: %s)", worker.pid)


def post_fork(server, worker):
    server.log.info("Worker spawned (pid: %s)", worker.pid)


def worker_exit(server, worker):
    server.log.info("Worker exited (pid: %s)", worker.pid)


def on_starting(server):
    server.log.info(
        "Pulse API starting — workers=%s, class=%s, connections=%s",
        workers, worker_class, worker_connections
    )
```

**Dependency:** `gevent>=24.2` added to `requirements.txt`.

---

### 2. Structured JSON Logging (`apps/core/logging.py`, new file)

```python
"""Structured logging utilities: correlation ID filter and PII filter."""

import logging
import re
import contextvars

# Thread-safe correlation ID storage
_correlation_id: contextvars.ContextVar[str] = contextvars.ContextVar(
    "correlation_id", default="-"
)


def set_correlation_id(cid: str) -> None:
    _correlation_id.set(cid)


def get_correlation_id() -> str:
    return _correlation_id.get()


class CorrelationIdFilter(logging.Filter):
    """Inject correlation_id into every log record."""

    def filter(self, record):
        record.correlation_id = get_correlation_id()
        return True


class PIIFilter(logging.Filter):
    """Strip PII patterns from log record messages."""

    EMAIL_RE = re.compile(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+")
    PHONE_RE = re.compile(r"\+?\d[\d\-\s]{7,}\d")
    PASSWORD_RE = re.compile(
        r"(password|passwd|pwd|secret|token)[\"\']?\s*[:=]\s*[\"\']?[^\s,;\"\']+",
        re.IGNORECASE,
    )

    REDACTED = "***REDACTED***"

    def filter(self, record):
        if record.msg and isinstance(record.msg, str):
            record.msg = self._scrub(record.msg)
        if record.args:
            record.args = tuple(
                self._scrub(str(a)) if isinstance(a, str) else a
                for a in record.args
            )
        return True

    def _scrub(self, text: str) -> str:
        text = self.EMAIL_RE.sub(self.REDACTED, text)
        text = self.PHONE_RE.sub(self.REDACTED, text)
        text = self.PASSWORD_RE.sub(self.REDACTED, text)
        return text
```

**Middleware update** — `CorrelationIdMiddleware` in `apps/core/middleware.py` will call `set_correlation_id(correlation_id)` in `process_request` to store the ID in the contextvar for log injection.

---

### 3. LOGGING Configuration (added to `pulse/settings/base.py`)

```python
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
```

**Dependency:** `python-json-logger>=2.0,<3.0` added to `requirements.txt`.

---

### 4. Security Hardening (`pulse/settings/production.py`)

Extend the existing file to add the missing settings:

```python
# Additions to production.py (existing settings remain)
CSRF_COOKIE_HTTPONLY = True
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
CSRF_TRUSTED_ORIGINS = [
    o.strip()
    for o in get_env("CSRF_TRUSTED_ORIGINS", "", required=False).split(",")
    if o.strip()
]
CORS_ALLOW_ALL_ORIGINS = False
```

---

### 5. Custom Throttle Classes (`apps/core/throttles.py`, new file)

```python
"""Custom DRF throttle classes for Pulse rate limiting."""

from rest_framework.throttling import SimpleRateThrottle


class AuthThrottle(SimpleRateThrottle):
    """Rate limit auth attempts: 10/min per IP."""

    scope = "auth"

    def get_cache_key(self, request, view):
        return self.cache_format % {
            "scope": self.scope,
            "ident": self.get_ident(request),
        }


class IntentCreateThrottle(SimpleRateThrottle):
    """Rate limit intent creation: 10/hr per user."""

    scope = "intent_create"

    def get_cache_key(self, request, view):
        if request.user and request.user.is_authenticated:
            ident = str(request.user.pk)
        else:
            ident = self.get_ident(request)
        return self.cache_format % {"scope": self.scope, "ident": ident}


class OfferCreateThrottle(SimpleRateThrottle):
    """Rate limit offer creation: 1000/hr per brand."""

    scope = "offer_create"

    def get_cache_key(self, request, view):
        # Brand ID from JWT or request header
        brand_id = None
        if hasattr(request, "auth") and isinstance(request.auth, dict):
            brand_id = request.auth.get("brand_account_id")
        if not brand_id and request.user and request.user.is_authenticated:
            brand_id = getattr(request.user, "brand_account_id", None)
        ident = str(brand_id) if brand_id else self.get_ident(request)
        return self.cache_format % {"scope": self.scope, "ident": ident}
```

**Settings update** — add rates to `DEFAULT_THROTTLE_RATES` in `base.py`:

```python
"DEFAULT_THROTTLE_RATES": {
    "anon": "100/hour",
    "user": "1000/hour",
    "auth": "10/minute",
    "intent_create": "10/hour",
    "offer_create": "1000/hour",
},
```

---

### 6. Health Check Refactoring (`apps/core/views.py`)

Refactor the existing `HealthCheckView` and add two new views:

```python
class LivenessView(APIView):
    """Liveness probe — returns 200 if process is running."""
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = []

    def get(self, request):
        return Response({"status": "healthy", "timestamp": timezone.now().isoformat()})


class ReadinessView(APIView):
    """Readiness probe — returns 200 only if all dependencies healthy."""
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = []

    def get(self, request):
        checks = {}
        overall = "healthy"

        # Database
        try:
            connection.ensure_connection()
            checks["database"] = "ok"
        except Exception:
            checks["database"] = "error"
            overall = "unhealthy"

        # Redis
        try:
            from django.core.cache import cache
            cache.set("health_check", "ok", 10)
            checks["redis"] = "ok"
        except Exception:
            checks["redis"] = "error"
            overall = "degraded" if overall != "unhealthy" else "unhealthy"

        # Celery
        try:
            from pulse.celery import app as celery_app
            inspect = celery_app.control.inspect(timeout=2.0)
            if inspect.ping():
                checks["celery"] = "ok"
            else:
                checks["celery"] = "no_workers"
                overall = "degraded" if overall != "unhealthy" else "unhealthy"
        except Exception:
            checks["celery"] = "error"
            overall = "degraded" if overall != "unhealthy" else "unhealthy"

        status_code = 200 if overall != "unhealthy" else 503
        return Response({
            "status": overall,
            "checks": checks,
            "version": settings.SPECTACULAR_SETTINGS.get("VERSION", "1.0.0"),
            "timestamp": timezone.now().isoformat(),
        }, status=status_code)
```

The existing `HealthCheckView.get()` is refactored to delegate to the same check logic as `ReadinessView`, keeping `/health/` backward-compatible with monitoring that already hits it.

---

### 7. Request Timing Middleware (`apps/core/middleware.py`)

Add `RequestTimingMiddleware` to the existing middleware file:

```python
import time
import logging

logger = logging.getLogger("pulse.middleware")

SLOW_REQUEST_THRESHOLD_MS = 500


class RequestTimingMiddleware(MiddlewareMixin):
    """Measure request duration, add header, log slow requests."""

    def process_request(self, request):
        request._start_time = time.perf_counter()

    def process_response(self, request, response):
        start = getattr(request, "_start_time", None)
        if start is None:
            return response
        duration_ms = (time.perf_counter() - start) * 1000
        response["X-Request-Duration-Ms"] = f"{duration_ms:.1f}"
        if duration_ms > SLOW_REQUEST_THRESHOLD_MS:
            logger.warning(
                "Slow request: %s %s took %.1fms (status=%s)",
                request.method,
                request.path,
                duration_ms,
                response.status_code,
            )
        return response
```

**Middleware order** — insert after `CorrelationIdMiddleware` in `MIDDLEWARE`:

```python
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "apps.core.middleware.CorrelationIdMiddleware",
    "apps.core.middleware.RequestTimingMiddleware",  # <-- new
    ...
]
```

---

### 8. DRF Configuration Update (`pulse/settings/base.py`)

Upgrade `REST_FRAMEWORK` to match the WBS spec:

```python
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_PAGINATION_CLASS": "apps.core.pagination.EnvelopePagination",
    "PAGE_SIZE": 20,
    "DEFAULT_FILTER_BACKENDS": [
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.SearchFilter",
        "rest_framework.filters.OrderingFilter",
    ],
    "DEFAULT_SCHEMA_CLASS": "apps.core.schema.PulseAutoSchema",
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ],
    "EXCEPTION_HANDLER": "apps.core.exception_handlers.envelope_exception_handler",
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
    "DATETIME_FORMAT": "%Y-%m-%dT%H:%M:%S.%fZ",
    "DATE_FORMAT": "%Y-%m-%d",
    "TEST_REQUEST_DEFAULT_FORMAT": "json",
}
```

Key changes from current:
- Pagination: `PageNumberPagination` → `EnvelopePagination` (cursor-based, already built)
- Added `SearchFilter`, `OrderingFilter` filter backends
- Added `JSONRenderer` as sole renderer (removes BrowsableAPI in production)
- Added `EXCEPTION_HANDLER` pointing to existing `envelope_exception_handler`
- Added custom throttle rates
- Standardized datetime format

---

### 9. Load Testing (`locustfile.py`, new file, project root)

```python
"""Locust load testing scenarios for Pulse API."""

from locust import HttpUser, task, between


class PulseUser(HttpUser):
    wait_time = between(1, 3)

    def on_start(self):
        response = self.client.post("/api/v1/identity/auth/login/", json={
            "email": "loadtest@example.com",
            "password": "testpassword123",
        })
        if response.status_code == 200:
            data = response.json().get("data", response.json())
            self.token = data.get("access", "")
            self.client.headers["Authorization"] = f"Bearer {self.token}"

    @task(10)
    def health_check(self):
        self.client.get("/health/")

    @task(5)
    def list_intents(self):
        self.client.get("/api/v1/intents/")

    @task(3)
    def list_offers(self):
        self.client.get("/api/v1/offers/")

    @task(2)
    def create_intent(self):
        self.client.post("/api/v1/intents/", json={
            "raw_input": "Looking for wireless headphones under $100",
            "input_type": "text",
            "urgency": "flexible",
            "mode": "online",
            "signal_type": "buy",
        })

    @task(1)
    def transaction_history(self):
        self.client.get("/api/v1/transactions/")
```

**Dependency:** `locust>=2.20,<3.0` added to `requirements.txt`.

---

### 10. Environment Validation (`pulse/settings/base.py`)

The existing `get_env()` helper already raises `ImproperlyConfigured` for missing required vars. The design extends this with a startup validation block at the end of `base.py`:

```python
# === Startup Validation ===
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
```

---

## File Change Summary

| File | Action | Description |
|------|--------|-------------|
| `gunicorn.conf.py` | Create | Gunicorn configuration (gevent, max-requests, hooks) |
| `locustfile.py` | Create | Locust load test scenarios |
| `requirements.txt` | Modify | Add `gevent`, `python-json-logger`, `locust` |
| `apps/core/logging.py` | Create | CorrelationIdFilter, PIIFilter, contextvar helpers |
| `apps/core/throttles.py` | Create | AuthThrottle, IntentCreateThrottle, OfferCreateThrottle |
| `apps/core/middleware.py` | Modify | Add `set_correlation_id()` call, add `RequestTimingMiddleware` |
| `apps/core/views.py` | Modify | Refactor HealthCheckView, add LivenessView, ReadinessView |
| `apps/core/urls.py` | Modify | Add `/health/live` and `/health/ready` routes |
| `pulse/settings/base.py` | Modify | Add LOGGING config, update REST_FRAMEWORK, add env validation, add timing middleware to MIDDLEWARE |
| `pulse/settings/production.py` | Modify | Add CSRF_COOKIE_HTTPONLY, SECURE_REFERRER_POLICY, CSRF_TRUSTED_ORIGINS, CORS_ALLOW_ALL_ORIGINS |

---

## Testing Strategy

| Area | Test Approach |
|------|--------------|
| Throttle classes | Unit tests: verify cache key generation, mock rate exhaustion → 429 response |
| PII filter | Unit tests: verify emails, phones, passwords are redacted from log records |
| Correlation ID | Unit test: verify contextvar set/get, integration test: verify header round-trip |
| Health checks | Unit tests: mock DB/Redis/Celery failures → verify status codes and response shape |
| Request timing | Unit test: verify `X-Request-Duration-Ms` header present, slow request logged |
| Env validation | Unit test: unset required var → verify `ImproperlyConfigured` raised |
| Load testing | Manual: `locust -f locustfile.py --host=http://localhost:8000` |
