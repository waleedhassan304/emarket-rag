# Tasks: Production Hardening & Performance

**Spec ID:** wbs-07-production-hardening
**Date:** 2025-01-30
**Status:** Complete

## Pre-Implementation

- [x] Requirements reviewed and approved
- [x] Design reviewed and approved
- [x] Dependencies identified and available

---

## Batch 1: Dependencies & New Root Files (Independent)

### Task 1.1 — Add Production Dependencies to `requirements.txt`

**File:** `requirements.txt`
**Action:** Modify — append new dependencies

Add:
```
gevent>=24.2
python-json-logger>=2.0,<3.0
locust>=2.20,<3.0
```

**Verification:** `pip install -r requirements.txt` completes without errors.

---

### Task 1.2 — Create `gunicorn.conf.py`

**File:** `gunicorn.conf.py` (project root, new)
**Action:** Create

Implement per design: gevent workers, `(2*CPU)+1` default, `worker_connections=2000`, `timeout=120`, `graceful_timeout=30`, `keepalive=5`, `max_requests=5000` with jitter, access/error log to stdout, `pre_fork`/`post_fork`/`worker_exit`/`on_starting` hooks.

**Verification:** `python -c "exec(open('gunicorn.conf.py').read())"` parses without error.

---

### Task 1.3 — Create `locustfile.py`

**File:** `locustfile.py` (project root, new)
**Action:** Create

Implement per design: `PulseUser` class with `on_start` login, tasks for health check (weight 10), list intents (5), list offers (3), create intent (2), transaction history (1).

**Verification:** `python -c "import locustfile"` imports without error (after Locust is installed).

---

## Batch 2: Core Logging Module (Independent of Batch 1)

### Task 2.1 — Create `apps/core/logging.py`

**File:** `apps/core/logging.py` (new)
**Action:** Create

Implement:
- `_correlation_id` contextvar with default `"-"`
- `set_correlation_id(cid)` / `get_correlation_id()` helper functions
- `CorrelationIdFilter(logging.Filter)` — injects `correlation_id` into log records
- `PIIFilter(logging.Filter)` — regex-based scrubbing of emails, phone numbers, password fields

**Verification:** Unit test (Task 7.1).

---

### Task 2.2 — Update `apps/core/middleware.py` — Correlation ID Contextvar

**File:** `apps/core/middleware.py`
**Action:** Modify — add `set_correlation_id()` call in `CorrelationIdMiddleware.process_request`

Import `set_correlation_id` from `apps.core.logging` and call it with the generated/incoming correlation ID so structured logs pick it up.

**Verification:** Correlation ID appears in JSON log output during request.

---

## Batch 3: Throttle Classes (Independent of Batches 1–2)

### Task 3.1 — Create `apps/core/throttles.py`

**File:** `apps/core/throttles.py` (new)
**Action:** Create

Implement per design:
- `AuthThrottle(SimpleRateThrottle)` — scope `auth`, key by IP
- `IntentCreateThrottle(SimpleRateThrottle)` — scope `intent_create`, key by user PK or IP
- `OfferCreateThrottle(SimpleRateThrottle)` — scope `offer_create`, key by brand account ID or IP

**Verification:** Unit tests (Task 7.2).

---

## Batch 4: Middleware Addition (Depends on Batch 2)

### Task 4.1 — Add `RequestTimingMiddleware` to `apps/core/middleware.py`

**File:** `apps/core/middleware.py`
**Action:** Modify — append new middleware class

Implement per design:
- `process_request`: store `request._start_time = time.perf_counter()`
- `process_response`: calculate duration, set `X-Request-Duration-Ms` header, log WARNING if >500ms

**Verification:** Unit test (Task 7.3).

---

## Batch 5: Health Check Refactoring (Independent of Batches 2–4)

### Task 5.1 — Refactor `apps/core/views.py` — Health Check Views

**File:** `apps/core/views.py`
**Action:** Modify — refactor `HealthCheckView`, add `LivenessView` and `ReadinessView`

- `LivenessView`: returns `{"status": "healthy", "timestamp": "..."}` — no dependency checks
- `ReadinessView`: checks DB, Redis, Celery — returns 200 or 503 with full status JSON
- `HealthCheckView`: delegates to same logic as `ReadinessView` for backward compat

All views: `permission_classes = [AllowAny]`, `authentication_classes = []`, `throttle_classes = []`

**Verification:** Unit tests (Task 7.4).

---

### Task 5.2 — Update `apps/core/urls.py` — Health Check Routes

**File:** `apps/core/urls.py`
**Action:** Modify — add routes for `/health/live` and `/health/ready`

```python
path("live", LivenessView.as_view(), name="health-live"),
path("ready", ReadinessView.as_view(), name="health-ready"),
```

**Verification:** URL resolution works for all three health endpoints.

---

## Batch 6: Settings Updates (Depends on Batches 2–5 for correct references)

### Task 6.1 — Update `pulse/settings/base.py` — LOGGING, REST_FRAMEWORK, Middleware, Env Validation

**File:** `pulse/settings/base.py`
**Action:** Modify

Changes:
1. Add `LOGGING` dict (JSON formatter, correlation_id filter, PII filter, loggers for django/celery/pulse)
2. Update `REST_FRAMEWORK`:
   - Pagination: `"apps.core.pagination.EnvelopePagination"`
   - `PAGE_SIZE`: 20
   - Add `SearchFilter`, `OrderingFilter` to filter backends
   - Add `"DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"]`
   - Add `"EXCEPTION_HANDLER": "apps.core.exception_handlers.envelope_exception_handler"`
   - Add throttle rates: `auth`, `intent_create`, `offer_create`
   - Add `DATETIME_FORMAT`, `DATE_FORMAT`, `TEST_REQUEST_DEFAULT_FORMAT`
3. Insert `"apps.core.middleware.RequestTimingMiddleware"` after `CorrelationIdMiddleware` in `MIDDLEWARE`
4. Add startup env validation block at bottom (check `SECRET_KEY`, `DATABASE_URL`, `REDIS_URL`, `CELERY_BROKER_URL`, `ALLOWED_HOSTS`; add `CORS_ALLOWED_ORIGINS`, `CSRF_TRUSTED_ORIGINS` for production)

**Verification:** `python manage.py check` passes. `python -c "import pulse.settings.base"` succeeds.

---

### Task 6.2 — Update `pulse/settings/production.py` — Security Hardening

**File:** `pulse/settings/production.py`
**Action:** Modify — add missing security settings

Add:
```python
CSRF_COOKIE_HTTPONLY = True
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
CSRF_TRUSTED_ORIGINS = [o.strip() for o in get_env("CSRF_TRUSTED_ORIGINS", "", required=False).split(",") if o.strip()]
CORS_ALLOW_ALL_ORIGINS = False
```

**Verification:** `python manage.py check --deploy --settings=pulse.settings.production` runs clean.

---

## Batch 7: Tests (All Independent — Parallel)

### Task 7.1 — Unit Tests for `apps/core/logging.py`

**File:** `apps/core/tests/test_logging.py` (new)
**Action:** Create

Test cases:
- `CorrelationIdFilter` injects `correlation_id` attribute into log records
- `set_correlation_id` / `get_correlation_id` round-trip
- `PIIFilter` scrubs emails from log messages
- `PIIFilter` scrubs phone numbers from log messages
- `PIIFilter` scrubs password-like patterns from log messages
- `PIIFilter` leaves non-PII text unchanged

---

### Task 7.2 — Unit Tests for `apps/core/throttles.py`

**File:** `apps/core/tests/test_throttles.py` (new)
**Action:** Create

Test cases:
- `AuthThrottle.get_cache_key` uses client IP
- `IntentCreateThrottle.get_cache_key` uses user PK when authenticated, IP otherwise
- `OfferCreateThrottle.get_cache_key` uses brand_account_id from auth dict, falls back to IP

---

### Task 7.3 — Unit Tests for `RequestTimingMiddleware`

**File:** `apps/core/tests/test_middleware.py` (new or append)
**Action:** Create/Modify

Test cases:
- Response includes `X-Request-Duration-Ms` header
- Slow request (mocked sleep >500ms) triggers WARNING log
- Normal request does not trigger warning

---

### Task 7.4 — Unit Tests for Health Check Views

**File:** `apps/core/tests/test_health.py` (new)
**Action:** Create

Test cases:
- `LivenessView` returns 200 with `{"status": "healthy", "timestamp": "..."}`
- `ReadinessView` returns 200 when all deps healthy (mock DB, Redis, Celery)
- `ReadinessView` returns 503 when DB is down
- `ReadinessView` returns `degraded` when Redis is down but DB is up
- `ReadinessView` returns `degraded` when Celery has no workers
- `HealthCheckView` returns same structure as `ReadinessView`
- All health endpoints require no authentication

---

### Task 7.5 — Unit Tests for Environment Validation

**File:** `apps/core/tests/test_env_validation.py` (new)
**Action:** Create

Test cases:
- Missing `SECRET_KEY` raises `ImproperlyConfigured`
- Missing `DATABASE_URL` raises `ImproperlyConfigured`
- All required vars present → no exception
- Production mode requires additional vars (`CORS_ALLOWED_ORIGINS`, `CSRF_TRUSTED_ORIGINS`)

---

## Batch 8: Verification (Depends on All Above)

- [x] No diagnostics errors on all modified files
- [x] `python manage.py check` passes
- [x] `python manage.py check --deploy --settings=pulse.settings.production` passes (with env vars set)
- [x] All new tests passing (`pytest apps/core/tests/`)
- [x] Health endpoints respond correctly: `GET /health/`, `GET /health/live`, `GET /health/ready`
- [x] `X-Request-Duration-Ms` header present in API responses
- [x] Structured JSON appears in log output when running with `DJANGO_SETTINGS_MODULE=pulse.settings.base`
- [x] Throttle rates are applied (manual curl test or integration test)

---

## Task Dependency Graph

```
Batch 1 (1.1, 1.2, 1.3)  ──┐
Batch 2 (2.1, 2.2)         ──┤
Batch 3 (3.1)              ──┤
                              ├── Batch 6 (6.1, 6.2)
Batch 4 (4.1) ← Batch 2   ──┤
Batch 5 (5.1, 5.2)         ──┘
                                    │
                                    ▼
                            Batch 7 (7.1–7.5) ← all parallel
                                    │
                                    ▼
                            Batch 8 (Verification)
```

**Parallelism notes:**
- Batches 1, 2, 3, 5 are fully independent — execute in parallel
- Batch 4 depends on Batch 2 (imports `set_correlation_id`)
- Batch 6 depends on Batches 2–5 (references new modules in settings)
- Batch 7 tests are all independent of each other — execute in parallel
- Batch 8 is final verification after everything else
