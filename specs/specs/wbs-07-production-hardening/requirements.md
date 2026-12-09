# Requirements: Production Hardening & Performance

**Spec ID:** wbs-07-production-hardening
**Date:** 2025-01-30
**Status:** Draft

## Summary

Harden the Pulse API for production deployment supporting 5,000 concurrent users. This covers Gunicorn tuning with gevent workers, structured JSON logging with PII filtering, Django security hardening, custom DRF throttling, health check improvements (liveness/readiness split), request timing middleware, DRF configuration upgrades, load testing infrastructure, and environment variable validation.

## Affected Services

- `pulse` (settings, WSGI config)
- `apps.core` (middleware, views, logging utilities)
- Root project (gunicorn.conf.py, locustfile.py, requirements.txt)

## User Stories

- As a **DevOps engineer**, I want Gunicorn configured for high concurrency with gevent workers, so the API can handle 5,000+ simultaneous connections.
- As a **platform engineer**, I want structured JSON logs with correlation IDs and PII filtering, so logs are machine-parseable and GDPR-compliant.
- As a **security engineer**, I want production security hardening (HSTS, CORS, CSRF trusted origins, referrer policy), so the platform meets security best practices.
- As a **backend developer**, I want custom throttle classes per endpoint type (auth, intent creation, offer creation), so abusive clients are rate-limited granularly.
- As a **SRE**, I want separate liveness (`/health/live`) and readiness (`/health/ready`) probes, so Kubernetes can properly manage pod lifecycle.
- As a **backend developer**, I want request timing middleware that logs slow requests and adds duration headers, so performance issues are surfaced early.
- As a **QA engineer**, I want a Locust load testing setup, so we can benchmark P50/P95/P99 latencies before each release.
- As a **DevOps engineer**, I want startup validation of required environment variables, so misconfigured deployments fail fast with clear errors.

## Acceptance Criteria

- [ ] `gunicorn.conf.py` exists at project root with gevent workers, max-requests recycling, pre/post fork hooks
- [ ] `gevent` added to `requirements.txt`
- [ ] `python-json-logger` added to `requirements.txt`
- [ ] `LOGGING` config in `base.py` uses JSON formatter with correlation_id injection
- [ ] PII filter strips emails, phone numbers, passwords from log records
- [ ] `production.py` includes `CSRF_COOKIE_HTTPONLY`, `SECURE_REFERRER_POLICY`, and `CSRF_TRUSTED_ORIGINS` from env
- [ ] `CORS_ALLOW_ALL_ORIGINS = False` enforced in production
- [ ] Custom throttle classes: `AuthThrottle` (10/min/IP), `IntentCreateThrottle` (10/hr/user), `OfferCreateThrottle` (1000/hr/brand)
- [ ] Throttle rates configurable via `DEFAULT_THROTTLE_RATES` in settings
- [ ] `HealthCheckView` refactored with proper JSON structure: `{status, checks, version, timestamp}`
- [ ] `/health/live` returns 200 if process is up (no dependency checks)
- [ ] `/health/ready` returns 200 only if DB, Redis, and Celery are healthy
- [ ] `RequestTimingMiddleware` measures duration, adds `X-Request-Duration-Ms` header, logs slow requests (>500ms)
- [ ] DRF `REST_FRAMEWORK` updated: cursor-based pagination default, search/ordering filter backends, custom exception handler, datetime format standardization
- [ ] `locustfile.py` at project root with scenarios: health, auth, intents, offers, transactions
- [ ] `locust` added to `requirements.txt`
- [ ] Startup env validation: missing required vars cause `ImproperlyConfigured` with clear message (already partially done via `get_env()`)
- [ ] All new code has tests

## Scope

### In Scope

- Gunicorn configuration file with gevent worker class
- Structured JSON logging with correlation ID and PII filter
- Security hardening in `production.py` (completing existing config)
- Custom DRF throttle classes
- Health check endpoint refactoring (liveness/readiness split)
- Request timing/logging middleware
- DRF configuration updates (pagination, filters, datetime format)
- Locust load testing setup
- Environment validation improvements

### Out of Scope

- Nginx configuration (covered in WBS-05)
- Sentry/APM integration (already has `sentry-sdk` in requirements — configuration is operational)
- Kubernetes deployment manifests
- CI/CD pipeline changes
- Database query optimization
- Celery worker tuning (covered in WBS-04)
- `django-environ` migration (the existing `get_env()` helper already handles type-safe parsing; no need to add another dependency)

## Dependencies

- WBS-01 (Django project scaffolding) — must be complete ✅
- WBS-04 (Celery async tasks) — Celery app must exist for health checks ✅
- WBS-05 (Docker containerization) — Docker setup exists ✅
- Redis running for cache and Celery broker

## References

- `wbs/wbs-07-production-hardening.md` — full WBS specification
- `pulse/settings/base.py` — current base settings
- `pulse/settings/production.py` — current production settings (partial)
- `apps/core/middleware.py` — existing CorrelationIdMiddleware
- `apps/core/views.py` — existing HealthCheckView
