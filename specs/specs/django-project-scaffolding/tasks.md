# Implementation Plan: Django Project Scaffolding

## Overview

Scaffold the foundational Django 5.x project for the Pulse platform. This plan covers creating the project structure, multi-environment settings, 14 Django app modules, base abstract models (UUIDModel, TimeStampedModel, SoftDeleteModel, BaseModel, AuditLogMixin), custom User model, versioned URL routing with health check, custom middleware (CorrelationId, TenantScope), and development tooling with property-based testing.

## Tasks

- [x] 1. Create base abstract models in core app
  - [x] 1.1 Create `apps/core/models.py` with `UUIDModel`, `TimeStampedModel`, `SoftDeleteModel`, `SoftDeleteManager`, and `BaseModel`
    - Implement `UUIDModel` with UUID4 primary key (auto-generated, not editable)
    - Implement `TimeStampedModel` with `created_at` (auto_now_add) and `updated_at` (auto_now)
    - Implement `SoftDeleteManager` that filters `deleted_at__isnull=True`
    - Implement `SoftDeleteModel` with `deleted_at` nullable field, `soft_delete()`, `restore()`, `objects` (SoftDeleteManager), and `all_objects` (default Manager)
    - Implement `BaseModel` inheriting from `UUIDModel`, `TimeStampedModel`, `SoftDeleteModel` with `Meta.ordering = ['-created_at']`
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7, 4.8_

  - [x] 1.2 Create `AuditLogMixin` and `AuditLog` model in `apps/core/models.py`
    - Implement `AuditLog` concrete model with UUID PK, action choices (create/update/delete), model_name, object_id, actor_hash (SHA-256, nullable), timestamp
    - Add indexes on `(model_name, object_id)` and `(timestamp)`
    - Implement `AuditLogMixin` using `post_save` and `post_delete` signals to create AuditLog entries
    - Handle NULL actor when no authenticated user is available
    - _Requirements: 4.9, 4.10_

  - [x] 1.3 Create custom User model in `apps/identity/models.py`
    - Implement `User` extending `AbstractBaseUser`, `PermissionsMixin`, and `BaseModel`
    - Add `email_hash` (CharField max_length=128, unique), `phone_hash` (CharField max_length=128, nullable), `role` (choices: consumer/brand/admin, default consumer), `is_active`, `is_staff`
    - Set `USERNAME_FIELD = 'email_hash'`, `REQUIRED_FIELDS = ['role']`
    - Implement `UserManager` with `create_user(email, password, **extra_fields)` and `create_superuser(email, password, **extra_fields)` using bcrypt for email hashing
    - Raise `ValueError` if `create_user()` called without email
    - Set `is_staff=True` and `is_superuser=True` in `create_superuser()`
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 5.8, 5.9_

  - [x]* 1.4 Write property tests for base abstract models
    - Create concrete test proxy models in `apps/core/tests/test_models.py` for testing abstract behavior
    - **Property 2: TimeStampedModel timestamp ordering** — verify `created_at` set on creation, `updated_at` advances on subsequent saves
    - **Property 3: UUIDModel uniqueness and validity** — batch create N instances, verify all IDs are valid UUID4 and distinct
    - **Property 4: Soft delete round-trip** — verify `soft_delete()` excludes from `objects`, `restore()` re-includes, idempotent re-delete
    - **Validates: Requirements 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 9.1, 9.2, 9.3, 9.11**

  - [x]* 1.5 Write property tests for AuditLogMixin
    - **Property 5: AuditLogMixin creates complete audit records** — verify correct action type, model class name, object UUID, hashed actor, and timezone-aware timestamp for create/update/delete operations
    - **Validates: Requirements 4.9, 4.10**

  - [x]* 1.6 Write property tests for User model
    - **Property 6: User creation round-trip** — generate valid emails and roles, create user via `UserManager.create_user()`, read back, verify `role`, `is_active`, `is_staff` match and password is hashed
    - **Validates: Requirements 5.6, 5.9, 9.4**

- [x] 2. Checkpoint - Ensure all model tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 3. Create Django project skeleton and settings module
  - [x] 3.1 Create project root files: `manage.py`, `.env.example`, `.gitignore`
    - `manage.py` with default `DJANGO_SETTINGS_MODULE = 'pulse.settings.development'`
    - `.env.example` with placeholders for: `SECRET_KEY`, `DJANGO_SETTINGS_MODULE`, `DATABASE_URL`, `REDIS_URL`, `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND`, `CORS_ALLOWED_ORIGINS`
    - `.gitignore` excluding `__pycache__/`, `*.pyc`, `venv/`, `.venv/`, `.env`, `staticfiles/`, `media/`, `data/`, `.vscode/`, `.idea/`, `*.swp`
    - _Requirements: 1.1, 1.4, 1.5_

  - [x] 3.2 Create `requirements/` directory with dependency files
    - `base.txt` with pinned: Django 5.x, djangorestframework, psycopg[binary], redis, celery, drf-spectacular, django-cors-headers, django-filter, gunicorn, whitenoise
    - `dev.txt` with `-r base.txt` + django-debug-toolbar, ipython
    - `prod.txt` with `-r base.txt` + sentry-sdk
    - `test.txt` with `-r base.txt` + hypothesis, pytest-django, pytest-cov, factory-boy
    - _Requirements: 1.2, 1.3, 8.5_

  - [x] 3.3 Create `pulse/` package with `__init__.py`, `wsgi.py`, `asgi.py`, `celery.py`
    - Configure `celery.py` with autodiscover_tasks
    - _Requirements: 1.1_

  - [x] 3.4 Create `pulse/settings/` package with `__init__.py` and `base.py`
    - Implement `get_env()` helper that raises `ImproperlyConfigured` for missing required vars
    - Configure `SECRET_KEY`, `DATABASE_URL`, `REDIS_URL`, `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND` from env
    - Set `AUTH_USER_MODEL = 'identity.User'`
    - Configure DRF with `PageNumberPagination` (page_size=25), `JWTAuthentication`, throttle rates (anon 100/hour, user 1000/hour)
    - Configure CORS from `CORS_ALLOWED_ORIGINS` env var (comma-separated)
    - Configure Redis cache backend from `REDIS_URL`
    - Set `CONN_MAX_AGE = 600`
    - Register all 14 apps in `INSTALLED_APPS`
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 2.8, 3.6_

  - [x] 3.5 Create `pulse/settings/development.py`
    - Set `DEBUG=True`, `ALLOWED_HOSTS=['*']`, add `debug_toolbar` to `INSTALLED_APPS`
    - _Requirements: 2.9, 2.11_

  - [x] 3.6 Create `pulse/settings/staging.py`
    - Set `DEBUG=False`, SSL redirect, Sentry DSN from env, CSRF trusted origins from env
    - _Requirements: 2.1_

  - [x] 3.7 Create `pulse/settings/production.py`
    - Set `SECURE_HSTS_SECONDS=31536000`, `SECURE_HSTS_INCLUDE_SUBDOMAINS=True`, `SESSION_COOKIE_SECURE=True`, `CSRF_COOKIE_SECURE=True`, `X_FRAME_OPTIONS='DENY'`, `SECURE_CONTENT_TYPE_NOSNIFF=True`
    - _Requirements: 2.10_

- [x] 4. Create all 14 Django app modules under `apps/`
  - [x] 4.1 Create `apps/__init__.py` and scaffold all 14 apps with standard file structure
    - For each app (`core`, `identity`, `rbac`, `intent`, `catalog`, `offer`, `transaction`, `notification`, `analytics`, `ai_service`, `gifting`, `subscription`, `tracking`, `scheduler`):
      - Create `__init__.py`, `admin.py`, `apps.py`, `models.py`, `serializers.py`, `views.py`, `urls.py`, `permissions.py`, `filters.py`, `signals.py`, `tasks.py`, `services.py`
      - Create `tests/__init__.py`, `tests/test_models.py`, `tests/test_views.py`, `tests/test_serializers.py`, `tests/test_services.py`
      - Create `migrations/__init__.py`
      - Configure `AppConfig` with `name = 'apps.<module_name>'` and `default_auto_field = 'django.db.models.BigAutoField'`
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5_

  - [x]* 4.2 Write property test for app module structure completeness
    - **Property 1: App module structure completeness** — verify all 14 apps have required files, `tests/` directory, `migrations/` directory, and correct `AppConfig.name`
    - **Validates: Requirements 3.2, 3.3, 3.4, 3.5**

- [x] 5. Implement URL configuration and health check
  - [x] 5.1 Create `pulse/urls.py` with versioned routing
    - Mount all app URL includes under `/api/v1/` prefix
    - Register Swagger UI at `/api/docs/`
    - Register ReDoc at `/api/docs/redoc/`
    - Register OpenAPI schema at `/api/schema/`
    - Mount health check at `/health/`
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5_

  - [x] 5.2 Implement health check view in `apps/core/views.py`
    - Create `HealthCheckView` returning JSON with `status`, `database`, `redis`, `celery` booleans
    - Return HTTP 200 when all components healthy, HTTP 503 when any fails
    - Implement 3-second timeout per component check
    - Check database via Django connection, Redis via PING, Celery via inspector
    - _Requirements: 6.5, 6.6, 6.7_

  - [x] 5.3 Create `apps/core/urls.py` with health check route
    - Wire `HealthCheckView` to `health/` path
    - _Requirements: 6.5_

  - [x]* 5.4 Write unit tests for URL resolution
    - Test `resolve('/health/')`, `resolve('/api/docs/')`, `resolve('/api/docs/redoc/')`, `resolve('/api/schema/')`, `resolve('/api/v1/')` all succeed without `Resolver404`
    - **Validates: Requirements 6.1, 6.2, 6.3, 6.4, 6.5, 9.8**

- [x] 6. Implement custom middleware
  - [x] 6.1 Create `apps/core/middleware.py` with `CorrelationIdMiddleware`
    - Generate UUID v4 if `X-Correlation-ID` header absent or invalid
    - Preserve valid UUID from incoming header
    - Attach `correlation_id` to request object
    - Include `X-Correlation-ID` in response headers
    - _Requirements: 7.1, 7.2, 7.8_

  - [x] 6.2 Create `TenantScopeMiddleware` in `apps/core/middleware.py`
    - Extract `brand_account_id` from JWT claims on authenticated requests
    - Execute `SET LOCAL app.current_brand_id` on DB connection if valid UUID
    - Skip silently for unauthenticated requests, malformed JWT, or invalid `brand_account_id`
    - _Requirements: 7.3, 7.4, 7.5, 7.6_

  - [x] 6.3 Configure middleware order in `pulse/settings/base.py`
    - Set `MIDDLEWARE` list in order: SecurityMiddleware, CorsMiddleware, CorrelationIdMiddleware, SessionMiddleware, CommonMiddleware, CsrfViewMiddleware, AuthenticationMiddleware, TenantScopeMiddleware, MessageMiddleware
    - _Requirements: 7.7_

  - [x]* 6.4 Write property tests for CorrelationIdMiddleware
    - **Property 7: Correlation ID invariant** — generate random UUIDs and non-UUID strings as headers, verify response always contains valid UUID4, valid input preserved
    - **Validates: Requirements 7.1, 7.2, 7.8, 9.5**

  - [x]* 6.5 Write property tests for TenantScopeMiddleware
    - **Property 8: Tenant scope middleware correctness** — generate valid/invalid UUIDs and auth states, verify `SET LOCAL` called for valid brand_id, skipped otherwise
    - **Validates: Requirements 7.3, 7.4, 7.5, 7.6, 9.6**

- [x] 7. Checkpoint - Ensure middleware and API tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 8. Configure development tooling
  - [x] 8.1 Create `pyproject.toml` with tool configurations
    - Configure ruff: select rules `E`, `F`, `I`, `W`
    - Configure black: line-length 120
    - Configure isort: profile `black`
    - Configure pytest: `django_settings_module = 'pulse.settings.development'`
    - _Requirements: 8.1_

  - [x] 8.2 Create `Makefile` with standard targets
    - Targets: `run`, `test`, `lint`, `migrate`, `shell`, `celery`, `beat`, `docker-up`, `docker-down`
    - _Requirements: 8.2_

  - [x] 8.3 Create `.pre-commit-config.yaml`
    - Hooks for: ruff, black, isort, trailing-whitespace, end-of-file-fixer
    - _Requirements: 8.4_

  - [x] 8.4 Create root-level `conftest.py` with test fixtures and hypothesis profiles
    - Fixtures: `api_client` (DRF APIClient), `authenticated_user`, `brand_account`, `consumer_profile`
    - Configure hypothesis profiles: `dev` (max_examples=10), `ci` (max_examples=200)
    - Register `dev` profile as default
    - _Requirements: 8.3, 8.6_

- [x] 9. Write settings and integration tests
  - [x]* 9.1 Write unit tests for settings loading
    - Verify each settings file loads without import error
    - Verify `development.py` sets `DEBUG=True`
    - Verify `production.py` sets `SECURE_HSTS_SECONDS > 0`
    - **Validates: Requirements 9.7**

  - [x]* 9.2 Write unit tests for UserManager
    - Test `create_user()` without email raises `ValueError`
    - Test `create_superuser()` sets `is_staff=True` and `is_superuser=True`
    - Test stored password is hashed (not equal to plaintext input)
    - **Validates: Requirements 9.4, 9.10**

  - [x]* 9.3 Write integration test for Django boot
    - Verify `manage.py check` exits 0 with all 14 apps registered
    - **Validates: Requirements 9.9**

  - [x]* 9.4 Write unit tests for health check endpoint
    - Test returns 200 with correct JSON when all components mocked as available
    - Test returns 503 when any component mocked as unreachable
    - **Validates: Requirements 6.6, 6.7**

- [x] 10. Final checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.
  - No diagnostics errors
  - Organization scoping verified (TenantScopeMiddleware sets session variable)
  - Soft delete behavior verified (.objects excludes deleted records)
  - All 14 apps registered in INSTALLED_APPS
  - Middleware order matches specification
  - All URL patterns resolve without errors
  - All tests passing (`make test`)

## Notes

- Tasks marked with `*` are optional and can be skipped for faster MVP
- Each task references specific requirements for traceability
- Checkpoints ensure incremental validation
- Property tests validate universal correctness properties from the design document
- Unit tests validate specific examples and edge cases
- Concrete proxy models are used to test abstract model behavior in isolation
- The implementation language is Python 3.11+ with Django 5.x

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["3.1", "3.2", "3.3", "4.1"] },
    { "id": 1, "tasks": ["3.4", "3.5", "3.6", "3.7", "8.1", "8.2", "8.3"] },
    { "id": 2, "tasks": ["1.1", "1.2", "8.4"] },
    { "id": 3, "tasks": ["1.3", "4.2"] },
    { "id": 4, "tasks": ["1.4", "1.5", "1.6", "5.1", "6.1", "6.2"] },
    { "id": 5, "tasks": ["5.2", "5.3", "6.3"] },
    { "id": 6, "tasks": ["5.4", "6.4", "6.5", "9.1", "9.2"] },
    { "id": 7, "tasks": ["9.3", "9.4"] }
  ]
}
```
