# WBS-01: Django Project Scaffolding

**Scope**: Create the Django project, configure settings for multi-environment support, define base models, set up URL routing, middleware, and dev tooling.

---

## 1. Project Initialisation

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 1.1 | Create Django project | `django-admin startproject pulse .` in `d:\Wertec\Pulse` | — | 5m |
| 1.2 | Create `requirements/` directory | Split: `base.txt`, `dev.txt`, `prod.txt`, `test.txt` | 1.1 | 15m |
| 1.3 | Install core dependencies | Django 5.x, DRF, psycopg[binary], redis, celery, drf-spectacular, django-cors-headers, django-filter, gunicorn, whitenoise | 1.2 | 10m |
| 1.4 | Create `.gitignore` | Django-specific, Python, Docker, IDE files, `.env*`, `staticfiles/`, `media/` | 1.1 | 5m |
| 1.5 | Create `.env.example` | Template with all required environment variables (no secrets) | 1.1 | 10m |
| 1.6 | Initialise git repo | `git init`, initial commit | 1.4, 1.5 | 5m |

---

## 2. Settings Module Split

Split `settings.py` into a settings package for environment-specific configuration.

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 2.1 | Create `pulse/settings/` package | `__init__.py`, `base.py`, `development.py`, `staging.py`, `production.py` | 1.1 | 10m |
| 2.2 | **base.py** — Core settings | `SECRET_KEY` from env, `DEBUG=False` (overridden in dev), `ALLOWED_HOSTS` from env (comma-separated), `INSTALLED_APPS` (core + DRF + custom apps), `MIDDLEWARE` stack, `DATABASES` from env (`DATABASE_URL`), `AUTH_USER_MODEL = 'identity.User'`, `REST_FRAMEWORK` config (pagination, auth, throttle classes), `CELERY_*` settings, `SPECTACULAR_SETTINGS`, `CACHES` (Redis), `CORS_*` settings, `LANGUAGE_CODE='en'`, `TIME_ZONE='UTC'`, `USE_TZ=True`, `CONN_MAX_AGE=600` | 2.1 | 1h |
| 2.3 | **development.py** — Dev overrides | `DEBUG=True`, `ALLOWED_HOSTS=['*']`, `INSTALLED_APPS += ['debug_toolbar']`, `MIDDLEWARE += ['debug_toolbar.middleware.DebugToolbarMiddleware']`, `EMAIL_BACKEND='django.core.mail.backends.console.EmailBackend'`, relaxed throttle rates | 2.2 | 20m |
| 2.4 | **staging.py** — Staging overrides | `DEBUG=False`, `SECURE_SSL_REDIRECT=True`, Sentry DSN from env, `CSRF_TRUSTED_ORIGINS` from env | 2.2 | 15m |
| 2.5 | **production.py** — Production hardening | All security settings: `SECURE_HSTS_SECONDS=31536000`, `SECURE_HSTS_INCLUDE_SUBDOMAINS=True`, `SESSION_COOKIE_SECURE=True`, `CSRF_COOKIE_SECURE=True`, `X_FRAME_OPTIONS='DENY'`, `SECURE_CONTENT_TYPE_NOSNIFF=True`, `SECURE_BROWSER_XSS_FILTER=True` | 2.2 | 20m |
| 2.6 | **Environment selection** | `DJANGO_SETTINGS_MODULE` env var determines which settings file loads. Default: `pulse.settings.development` | 2.3, 2.4, 2.5 | 5m |

### Settings Package Structure
```
pulse/settings/
├── __init__.py          # Empty or imports based on env
├── base.py              # All shared settings
├── development.py       # from .base import * + dev overrides
├── staging.py           # from .base import * + staging overrides
└── production.py        # from .base import * + prod hardening
```

---

## 3. Django Apps (Module Boundaries)

Create the internal app structure following the modular monolith architecture (ADR-001).

| # | Task | App Name | Purpose | Depends On | Est. |
|---|------|----------|---------|-----------|------|
| 3.1 | Create `core` app | `core` | Base abstract models, common utilities, shared middleware, health check endpoint | 1.1 | 20m |
| 3.2 | Create `identity` app | `identity` | Custom User model, consumer profiles, brand accounts, JWT auth | 1.1 | 20m |
| 3.3 | Create `rbac` app | `rbac` | Roles, permissions, role assignments, decorators, middleware | 1.1 | 20m |
| 3.4 | Create remaining app stubs | `intent`, `catalog`, `offer`, `transaction`, `notification`, `analytics`, `ai_service`, `gifting`, `subscription`, `tracking`, `scheduler` | Empty apps with `__init__.py`, `apps.py`, `models.py`, `urls.py`, `views.py`, `serializers.py`, `tests/` | 1.1 | 30m |

### App Structure (each app)
```
apps/<app_name>/
├── __init__.py
├── admin.py
├── apps.py
├── models.py
├── serializers.py
├── views.py
├── urls.py
├── permissions.py        # App-specific DRF permissions
├── filters.py            # django-filter filtersets
├── signals.py            # Django signals (if needed)
├── tasks.py              # Celery tasks for this module
├── services.py           # Business logic layer
├── tests/
│   ├── __init__.py
│   ├── test_models.py
│   ├── test_views.py
│   ├── test_serializers.py
│   └── test_services.py
└── migrations/
    └── __init__.py
```

---

## 4. Base Abstract Models (`core` app)

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 4.1 | `TimeStampedModel` | Abstract: `created_at`, `updated_at` (auto fields) | 3.1 | 10m |
| 4.2 | `SoftDeleteModel` | Abstract: `deleted_at` nullable timestamp, custom manager that filters `WHERE deleted_at IS NULL`, `soft_delete()` method, `restore()` method. Per ADR-008. | 3.1 | 20m |
| 4.3 | `UUIDModel` | Abstract: `id = UUIDField(primary_key=True, default=uuid.uuid4, editable=False)` | 3.1 | 5m |
| 4.4 | `BaseModel` | Combines `UUIDModel + TimeStampedModel + SoftDeleteModel`. All app models inherit from this. | 4.1, 4.2, 4.3 | 10m |
| 4.5 | `AuditLogMixin` | Mixin: auto-logs create/update/delete to `audit_log` table with hashed actor_id | 3.1 | 30m |

### Code Example — BaseModel
```python
class BaseModel(UUIDModel, TimeStampedModel, SoftDeleteModel):
    """Base model for all Pulse entities."""

    class Meta:
        abstract = True
        ordering = ['-created_at']
```

---

## 5. Custom User Model (`identity` app)

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 5.1 | Custom `User` model | Extends `AbstractBaseUser + PermissionsMixin`. Fields: `id` (UUID PK), `email_hash` (bcrypt), `phone_hash` (bcrypt), `role` (ENUM: consumer/brand/admin), `is_active`, `is_staff`, `created_at`, `deleted_at`. Custom `UserManager` with `create_user()`, `create_superuser()` | 3.2, 4.4 | 45m |
| 5.2 | Set `AUTH_USER_MODEL` | `AUTH_USER_MODEL = 'identity.User'` in `base.py` | 5.1, 2.2 | 2m |
| 5.3 | Create initial migration | `python manage.py makemigrations identity` — must be the FIRST migration before any FK references | 5.1, 5.2 | 5m |

> [!CAUTION]
> `AUTH_USER_MODEL` must be set **before the first `migrate`**. Changing it after initial migrations is extremely painful. This is why the `identity` app and User model are created first.

---

## 6. URL Configuration

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 6.1 | Root `urls.py` | Include all app URLs under versioned prefix: `api/v1/`. Include Swagger URLs. Include admin URLs. | 3.1-3.4 | 15m |
| 6.2 | Health check endpoint | `GET /health/` — returns `200 {"status": "healthy", "db": "ok", "redis": "ok", "celery": "ok"}`. Checks DB connection, Redis ping, Celery inspect. | 3.1 | 20m |
| 6.3 | API versioning | URL-based: `/api/v1/`. Configured in DRF `DEFAULT_VERSIONING_CLASS` | 6.1 | 10m |

### URL Structure
```
/                         → Redirect to /api/docs/
/health/                  → Health check (no auth)
/admin/                   → Django admin
/api/v1/identity/         → Identity app URLs
/api/v1/rbac/             → RBAC app URLs
/api/v1/intents/          → Intent app URLs
/api/v1/catalog/          → Catalog app URLs
/api/v1/offers/           → Offer app URLs
/api/v1/transactions/     → Transaction app URLs
...
/api/docs/                → Swagger UI
/api/docs/redoc/          → ReDoc
/api/schema/              → Raw OpenAPI JSON/YAML
```

---

## 7. Middleware Stack

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 7.1 | `CorrelationIdMiddleware` | Generate UUID `correlation_id` per request. Attach to `request.correlation_id`. Include in all log entries. Return in response header `X-Correlation-ID`. | 3.1 | 20m |
| 7.2 | `TenantScopeMiddleware` | For brand-scoped requests: extract `brand_account_id` from JWT claims. Set `SET LOCAL app.current_brand_id` on the database connection for RLS. | 3.1 | 30m |
| 7.3 | Configure middleware order | SecurityMiddleware → CorsMiddleware → CorrelationIdMiddleware → SessionMiddleware → CommonMiddleware → CsrfViewMiddleware → AuthenticationMiddleware → TenantScopeMiddleware → MessageMiddleware | 7.1, 7.2 | 10m |

---

## 8. Development Tooling

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 8.1 | `pyproject.toml` / `setup.cfg` | Ruff linter config, pytest config, isort config, black config | 1.1 | 15m |
| 8.2 | `Makefile` | Common commands: `make run`, `make test`, `make lint`, `make migrate`, `make shell`, `make celery`, `make beat`, `make docker-up`, `make docker-down` | 1.1 | 15m |
| 8.3 | `conftest.py` | Pytest fixtures: `api_client`, `authenticated_user`, `brand_account`, `consumer_profile` | 3.1-3.4 | 20m |
| 8.4 | Pre-commit hooks | `.pre-commit-config.yaml`: ruff, black, isort, trailing whitespace, end-of-file fixer | 1.1 | 10m |
| 8.5 | Property testing setup | Add `hypothesis` and `pytest-django` to `requirements/dev.txt`. Configure `hypothesis` profiles in `conftest.py` (e.g., `dev` vs `ci`). | 1.2 | 15m |

---

## 9. Testing & Verification

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 9.1 | Unit & Property tests for base models | Test `SoftDeleteModel` (soft_delete, restore, manager filtering), `UUIDModel` (auto UUID), `TimeStampedModel` (auto timestamps), `AuditLogMixin` (log creation). Use `hypothesis` for property-based fuzzing of model creation methods. | 4.1–4.5 | 4h |
| 9.2 | Unit tests for Custom User | Test `UserManager.create_user()`, `create_superuser()`, email/phone hashing, role assignment, login | 5.1 | 3h |
| 9.3 | Unit tests for middleware | Test `CorrelationIdMiddleware` (UUID in header), `TenantScopeMiddleware` (DB session var set correctly, no scope for unauthenticated), edge cases (malformed JWT, missing brand_id) | 7.1–7.2 | 3h |
| 9.4 | Settings validation tests | Test each settings file loads correctly, env var parsing, missing env vars fail fast, security settings in production.py | 2.1–2.6 | 2h |
| 9.5 | URL routing tests | Test all URL patterns resolve correctly, Swagger/ReDoc routes, health check route, API versioning prefix | 6.1–6.3 | 2h |
| 9.6 | Integration test — full startup | Boot Django with all apps registered, run `python manage.py check`, `python manage.py check --deploy` (production), verify no import errors | All | 2h |
| 9.7 | Code review & refactor | Review all code for consistency, docstrings, type hints, edge cases. Refactor based on review findings. | All | 4h |
| 9.8 | Documentation | Update README with setup instructions, architecture decisions, app descriptions, and development workflow | All | 3h |

---

## Summary

| Phase | Tasks | Estimated Time |
|-------|-------|---------------|
| Project init | 1.1–1.6 | 1 day |
| Settings | 2.1–2.6 | 1 day |
| Apps & base models | 3.1–3.4, 4.1–4.5 | 1 day |
| Custom User & URLs | 5.1–5.3, 6.1–6.3 | 0.5 day |
| Middleware & dev tooling | 7.1–7.3, 8.1–8.4 | 0.5 day |
| Testing & verification | 9.1–9.6 | 1.5 days |
| Code review & docs | 9.7–9.8 | 1 day |
| **Total** | **42 tasks** | **~6.5 days (5–7 days)** |

---

## Dependencies Graph

```mermaid
graph TD
    A["1.1 Create Project"] --> B["1.2 Requirements"]
    A --> C["2.1 Settings Package"]
    C --> D["2.2 base.py"]
    D --> E["2.3 development.py"]
    D --> F["2.4 staging.py"]
    D --> G["2.5 production.py"]
    A --> H["3.1-3.4 Create Apps"]
    H --> I["4.1-4.4 Base Models"]
    I --> J["5.1 Custom User Model"]
    D --> J
    J --> K["5.3 Initial Migration"]
    H --> L["6.1 Root URLs"]
    H --> M["7.1-7.2 Middleware"]
    I --> N["9.1 Model Tests"]
    J --> O["9.2 User Tests"]
    M --> P["9.3 Middleware Tests"]
    N --> Q["9.7 Code Review"]
    O --> Q
    P --> Q
    Q --> R["9.8 Documentation"]
```
