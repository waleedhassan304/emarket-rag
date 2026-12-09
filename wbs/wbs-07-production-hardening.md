# WBS-07: Production Hardening & Performance

**Scope**: Gunicorn tuning for 5,000 concurrent users, structured JSON logging, Django security hardening, CORS, throttling/rate limiting, health checks, `.env` management, and load testing.

---

## 1. Gunicorn Configuration

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 1.1 | Create `gunicorn.conf.py` | Gunicorn config file (loaded by `gunicorn -c gunicorn.conf.py`) | — | 20m |
| 1.2 | Worker tuning | `workers = (2 * CPU_COUNT) + 1`, `worker_class = 'gevent'`, `worker_connections = 2000`, `timeout = 120`, `graceful_timeout = 30`, `keepalive = 5` | 1.1 | 10m |
| 1.3 | Install gevent | Add `gevent>=24.2` to `requirements/prod.txt` | — | 2m |
| 1.4 | Logging config | `accesslog = '-'`, `errorlog = '-'`, `loglevel = 'info'`, `access_log_format` with correlation_id | 1.1 | 10m |
| 1.5 | Pre-fork hooks | `pre_fork`: log worker spawn. `post_fork`: setup per-worker resources. `worker_exit`: cleanup. | 1.1 | 10m |

### `gunicorn.conf.py`
```python
import multiprocessing
import os

# Server socket
bind = '0.0.0.0:8000'
backlog = 2048

# Workers
workers = int(os.getenv('GUNICORN_WORKERS', (2 * multiprocessing.cpu_count()) + 1))
worker_class = os.getenv('GUNICORN_WORKER_CLASS', 'gevent')
worker_connections = int(os.getenv('GUNICORN_WORKER_CONNECTIONS', 2000))
threads = 1  # Not used with gevent

# Timeouts
timeout = 120
graceful_timeout = 30
keepalive = 5

# Limits
max_requests = 5000          # Recycle workers to prevent memory leaks
max_requests_jitter = 500    # Randomise to prevent all workers restarting at once
limit_request_line = 8190
limit_request_fields = 100

# Logging
accesslog = '-'
errorlog = '-'
loglevel = os.getenv('GUNICORN_LOG_LEVEL', 'info')
access_log_format = '%(h)s %(l)s %(u)s %(t)s "%(r)s" %(s)s %(b)s "%(f)s" "%(a)s" %(D)s'

# Process naming
proc_name = 'pulse'

# Server hooks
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

---

## 2. Structured JSON Logging

Per spec Section 11.3: every request tagged with `correlation_id`, structured JSON, no PII.

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 2.1 | Install `python-json-logger` | Add to `requirements/base.txt` | — | 2m |
| 2.2 | Configure `LOGGING` in `base.py` | JSON formatter for all loggers. Fields: `timestamp`, `level`, `logger`, `message`, `correlation_id`, `service` (= `pulse`), `user_id_hash` (never plaintext), `duration_ms`, `status_code` | 2.1 | 25m |
| 2.3 | Correlation ID injection | `CorrelationIdMiddleware` adds `correlation_id` to log context via `logging.LoggerAdapter` or thread-local / contextvars | WBS-01 7.1 | 15m |
| 2.4 | Sensitive data filter | Custom `logging.Filter` that strips PII from log records: emails, phone numbers, names, passwords | 2.2 | 15m |

### `LOGGING` Configuration
```python
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'filters': {
        'correlation_id': {
            '()': 'core.logging.CorrelationIdFilter',
        },
        'pii_filter': {
            '()': 'core.logging.PIIFilter',
        },
    },
    'formatters': {
        'json': {
            '()': 'pythonjsonlogger.jsonlogger.JsonFormatter',
            'format': '%(asctime)s %(levelname)s %(name)s %(message)s',
            'rename_fields': {
                'asctime': 'timestamp',
                'levelname': 'level',
                'name': 'logger',
            },
            'static_fields': {
                'service': 'pulse',
            },
        },
        'simple': {
            'format': '{levelname} {asctime} {name} {message}',
            'style': '{',
        },
    },
    'handlers': {
        'console_json': {
            'class': 'logging.StreamHandler',
            'formatter': 'json',
            'filters': ['correlation_id', 'pii_filter'],
        },
        'console_simple': {
            'class': 'logging.StreamHandler',
            'formatter': 'simple',
        },
    },
    'root': {
        'handlers': ['console_json'],
        'level': 'INFO',
    },
    'loggers': {
        'django': {
            'handlers': ['console_json'],
            'level': 'WARNING',
            'propagate': False,
        },
        'django.request': {
            'handlers': ['console_json'],
            'level': 'INFO',
            'propagate': False,
        },
        'celery': {
            'handlers': ['console_json'],
            'level': 'INFO',
            'propagate': False,
        },
        'celery.tasks': {
            'handlers': ['console_json'],
            'level': 'INFO',
            'propagate': False,
        },
        'celery.failures': {
            'handlers': ['console_json'],
            'level': 'ERROR',
            'propagate': False,
        },
        'pulse': {
            'handlers': ['console_json'],
            'level': 'DEBUG',
            'propagate': False,
        },
    },
}
```

---

## 3. Django Security Settings

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 3.1 | `production.py` security block | All security settings enabled (HSTS, secure cookies, XSS protection, content type nosniff, CSRF trusted origins) | WBS-01 2.5 | 10m |
| 3.2 | `CORS_ALLOWED_ORIGINS` | From env: `CORS_ALLOWED_ORIGINS` (comma-separated). Dev: `['http://localhost:3000']`. Prod: actual domains. | — | 10m |
| 3.3 | `CSRF_TRUSTED_ORIGINS` | From env. Must include brand portal and consumer app domains. | — | 5m |
| 3.4 | `django.middleware.security.SecurityMiddleware` | Ensure it's first in middleware stack | — | 2m |
| 3.5 | Django `check --deploy` | Run `python manage.py check --deploy` in CI. Must pass with zero warnings in production. | 3.1-3.4 | 5m |

### Security Checklist
```python
# production.py
SECURE_HSTS_SECONDS = 31536000          # 1 year
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
CSRF_COOKIE_HTTPONLY = True
X_FRAME_OPTIONS = 'DENY'
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_BROWSER_XSS_FILTER = True
SECURE_REFERRER_POLICY = 'strict-origin-when-cross-origin'
```

---

## 4. Throttling / Rate Limiting

Per spec Section 10: rate limits per consumer, brand, and IP.

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 4.1 | DRF throttle classes | Configure in `REST_FRAMEWORK` settings: `AnonRateThrottle`, `UserRateThrottle`, custom throttles | — | 15m |
| 4.2 | Custom `ConsumerIntentThrottle` | Max 10 intent creations per hour per consumer | 4.1 | 10m |
| 4.3 | Custom `BrandOfferThrottle` | Max 1000 offer creations per hour per brand | 4.1 | 10m |
| 4.4 | Custom `AuthThrottle` | Max 10 auth attempts per minute per IP | 4.1 | 10m |
| 4.5 | Nginx rate limiting | Backup rate limiting at Nginx level (see WBS-05) | WBS-05 3.2 | 5m |

### DRF Throttle Settings
```python
REST_FRAMEWORK = {
    'DEFAULT_THROTTLE_CLASSES': [
        'rest_framework.throttling.AnonRateThrottle',
        'rest_framework.throttling.UserRateThrottle',
    ],
    'DEFAULT_THROTTLE_RATES': {
        'anon': '100/hour',
        'user': '1000/hour',
        'auth': '10/minute',
        'intent_create': '10/hour',
        'offer_create': '1000/hour',
    },
}
```

---

## 5. Health Check Endpoint

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 5.1 | Create `HealthCheckView` | `GET /health/` — returns comprehensive health status | — | 20m |
| 5.2 | Check database | `connection.ensure_connection()` — verify DB is reachable | 5.1 | 5m |
| 5.3 | Check Redis | `redis.ping()` — verify Redis is reachable | 5.1 | 5m |
| 5.4 | Check Celery | `celery_app.control.ping()` — verify at least 1 worker is alive | 5.1 | 10m |
| 5.5 | Response format | `{"status": "healthy|degraded|unhealthy", "checks": {"db": "ok", "redis": "ok", "celery": "ok"}, "version": "1.0.0", "timestamp": "..."}` | 5.1 | 5m |
| 5.6 | Liveness vs readiness | `/health/live` (always 200 if process is up) vs `/health/ready` (200 only if all deps healthy) | 5.1 | 10m |

### Health Check View
```python
class HealthCheckView(APIView):
    permission_classes = []  # No auth required
    authentication_classes = []
    throttle_classes = []

    @extend_schema(tags=['Health'], responses={200: HealthCheckSerializer})
    def get(self, request):
        checks = {}
        overall = 'healthy'

        # Database
        try:
            from django.db import connection
            connection.ensure_connection()
            checks['database'] = 'ok'
        except Exception:
            checks['database'] = 'error'
            overall = 'unhealthy'

        # Redis
        try:
            from django.core.cache import cache
            cache.set('health_check', 'ok', 10)
            checks['redis'] = 'ok'
        except Exception:
            checks['redis'] = 'error'
            overall = 'degraded' if overall != 'unhealthy' else 'unhealthy'

        # Celery
        try:
            from pulse.celery import app as celery_app
            inspect = celery_app.control.inspect(timeout=2.0)
            if inspect.ping():
                checks['celery'] = 'ok'
            else:
                checks['celery'] = 'no_workers'
                overall = 'degraded' if overall != 'unhealthy' else 'unhealthy'
        except Exception:
            checks['celery'] = 'error'
            overall = 'degraded' if overall != 'unhealthy' else 'unhealthy'

        status_code = 200 if overall != 'unhealthy' else 503
        return Response({
            'status': overall,
            'checks': checks,
            'version': '1.0.0',
            'timestamp': timezone.now().isoformat(),
        }, status=status_code)
```

---

## 6. Request / Response Middleware

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 6.1 | `RequestTimingMiddleware` | Measure request duration. Add `X-Request-Duration-Ms` response header. Log slow requests (>500ms) at WARNING level. | — | 15m |
| 6.2 | `RequestLoggingMiddleware` | Log: method, path, status_code, duration_ms, user_id_hash, correlation_id. NO request body (may contain PII). | 6.1 | 15m |

---

## 7. Django REST Framework Configuration

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 7.1 | Full `REST_FRAMEWORK` settings | Authentication (JWT), pagination (cursor-based), throttling, filtering, schema, renderers, exception handler | — | 20m |

### Complete DRF Config
```python
REST_FRAMEWORK = {
    # Authentication
    'DEFAULT_AUTHENTICATION_CLASSES': [
        'rest_framework_simplejwt.authentication.JWTAuthentication',
    ],
    
    # Permissions
    'DEFAULT_PERMISSION_CLASSES': [
        'rest_framework.permissions.IsAuthenticated',
    ],
    
    # Pagination (cursor-based per spec)
    'DEFAULT_PAGINATION_CLASS': 'core.pagination.CursorPagination',
    'PAGE_SIZE': 20,
    
    # Filtering
    'DEFAULT_FILTER_BACKENDS': [
        'django_filters.rest_framework.DjangoFilterBackend',
        'rest_framework.filters.SearchFilter',
        'rest_framework.filters.OrderingFilter',
    ],
    
    # Schema
    'DEFAULT_SCHEMA_CLASS': 'core.schema.PulseAutoSchema',
    
    # Renderers
    'DEFAULT_RENDERER_CLASSES': [
        'rest_framework.renderers.JSONRenderer',
    ],
    
    # Exception handling
    'EXCEPTION_HANDLER': 'core.exceptions.pulse_exception_handler',
    
    # Throttling
    'DEFAULT_THROTTLE_CLASSES': [
        'rest_framework.throttling.AnonRateThrottle',
        'rest_framework.throttling.UserRateThrottle',
    ],
    'DEFAULT_THROTTLE_RATES': {
        'anon': '100/hour',
        'user': '1000/hour',
    },
    
    # Date/time
    'DATETIME_FORMAT': '%Y-%m-%dT%H:%M:%S.%fZ',
    'DATE_FORMAT': '%Y-%m-%d',
    
    # Testing
    'TEST_REQUEST_DEFAULT_FORMAT': 'json',
}
```

---

## 8. Load Testing (Locust)

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 8.1 | Install Locust | Add `locust>=2.20` to `requirements/test.txt` | — | 2m |
| 8.2 | Create `locustfile.py` | Load test scenarios: health check, auth login, intent creation, offer listing, transaction history | 8.1 | 30m |
| 8.3 | Run baseline load test | 500 concurrent users, 60 seconds. Record P50/P95/P99 latency, error rate. | 8.2 | 15m |
| 8.4 | Scale test to 5000 users | Ramp up to 5000 concurrent users. Identify bottlenecks. Tune settings. | 8.3 | 30m |
| 8.5 | Add to Makefile | `make loadtest` | 8.2 | 2m |

### `locustfile.py`
```python
from locust import HttpUser, task, between

class PulseUser(HttpUser):
    wait_time = between(1, 3)
    
    def on_start(self):
        # Login and store token
        response = self.client.post('/api/v1/identity/auth/login/', json={
            'email': 'loadtest@example.com',
            'password': 'testpassword123',
        })
        if response.status_code == 200:
            self.token = response.json()['data']['access']
            self.client.headers['Authorization'] = f'Bearer {self.token}'
    
    @task(10)
    def health_check(self):
        self.client.get('/health/')
    
    @task(5)
    def list_intents(self):
        self.client.get('/api/v1/intents/')
    
    @task(3)
    def list_offers(self):
        self.client.get('/api/v1/offers/')
    
    @task(2)
    def create_intent(self):
        self.client.post('/api/v1/intents/', json={
            'raw_input': 'Looking for wireless headphones under $100',
            'input_type': 'text',
            'urgency': 'flexible',
            'mode': 'online',
            'signal_type': 'buy',
        })
    
    @task(1)
    def transaction_history(self):
        self.client.get('/api/v1/transactions/')
```

---

## 9. `.env` Security

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 9.1 | `.env` in `.gitignore` | NEVER commit `.env` to version control | — | 2m |
| 9.2 | `django-environ` | Install and use for type-safe env parsing: `env.bool()`, `env.int()`, `env.list()` | — | 10m |
| 9.3 | Secret key generation | Management command: `python manage.py generate_secret_key` | — | 5m |
| 9.4 | Env validation | On startup: validate all required env vars are set. Fail fast with clear error if missing. | 9.2 | 10m |

---

## 10. Testing & Verification

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 10.1 | Load testing | Execute Locust scripts against staging environment. Scale from 100 to 5,000 concurrent users. Measure latency and error rates. | 8.1–8.5 | 6h |
| 10.2 | Security scan | Run `bandit` and `safety` checks. Verify Django deployment check (`python manage.py check --deploy`). | 3.1–3.5 | 3h |
| 10.3 | Throttling tests | Test all DRF throttling rates. Verify `X-RateLimit-*` headers are returned. Verify 429 Too Many Requests response. | 4.1–4.5 | 3h |
| 10.4 | Logging tests | Test structured JSON logging format. Verify correlation ID propagates through all log lines. Test exception logging with traceback. | 2.1–2.4 | 2h |
| 10.5 | Gunicorn stress test | Test `gevent` worker performance under high concurrency. Verify timeout and keepalive behaviour. | 1.1–1.5 | 4h |
| 10.6 | Health check tests | Verify health check endpoint returns 503 if DB/Redis is down. Verify memory/disk space checks. | 5.1–5.6 | 2h |
| 10.7 | Environment validation | Test startup behaviour with missing required environment variables (should fail fast). | 9.4 | 1h |
| 10.8 | Penetration test | Basic manual pen test on authentication and authorization endpoints. Verify CORS and CSRF protections. | 3.1–3.5, 6.1 | 4h |
| 10.9 | Code review & documentation | Review all security and performance configurations. Document load test results and deployment runbook. | All | 4h |

---

## Summary

| Phase | Tasks | Estimated Time |
|-------|-------|---------------|
| Gunicorn & Logging | 1.1–1.5, 2.1–2.4 | 0.5 day |
| Security & Throttling | 3.1–3.5, 4.1–4.5 | 0.5 day |
| Health checks & Middleware | 5.1–5.6, 6.1–6.2 | 0.5 day |
| DRF config & env security | 7.1, 9.1–9.4 | 0.5 day |
| Load testing preparation | 8.1–8.5 | 0.5 day |
| Performance & Load tests | 10.1, 10.5 | 1.5 days |
| Security & Integration tests | 10.2–10.4, 10.6–10.8 | 2 days |
| Code review & docs | 10.9 | 0.5 day |
| **Total** | **42 tasks** | **~6.5 days (5–7 days)** |
