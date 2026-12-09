# Requirements: Django Project Scaffolding

**Spec ID:** chore/wbs-01-django-project-scaffolding
**Date:** 2025-01-27
**Status:** Draft

## Summary

Scaffold the foundational Django project for the Pulse platform by Wertec. This includes creating the Django project structure, configuring multi-environment settings, defining base abstract models, setting up a custom user model, establishing URL routing with API versioning, implementing custom middleware for correlation tracking and tenant scoping, and configuring development tooling with property-based testing support.

## Affected Services

- `pulse` (Django project root)
- `apps/core` (base models, middleware, health check)
- `apps/identity` (custom user model)
- `apps/rbac` (role-based access control stubs)
- All remaining app stubs (`intent`, `catalog`, `offer`, `transaction`, `notification`, `analytics`, `ai_service`, `gifting`, `subscription`, `tracking`, `scheduler`)

## Glossary

- **Pulse**: The Django project and platform being scaffolded
- **Settings_Module**: The Python package at `pulse/settings/` containing environment-specific configuration files
- **Base_Model**: The abstract Django model combining UUID primary keys, timestamps, and soft delete behavior
- **Soft_Delete_Manager**: A custom Django model manager that excludes records where `deleted_at` is not NULL
- **User_Model**: The custom user model in the identity app extending AbstractBaseUser and PermissionsMixin
- **Correlation_ID_Middleware**: Middleware that generates a UUID per request and attaches it to logs and response headers
- **Tenant_Scope_Middleware**: Middleware that extracts `brand_account_id` from JWT claims and sets a PostgreSQL session variable for Row-Level Security
- **Health_Check_Endpoint**: An unauthenticated endpoint that verifies database, Redis, and Celery connectivity
- **App_Module**: A Django application within the `apps/` directory following the standard file structure

## User Stories

- As a developer, I want a Django project with split settings per environment, so that I can run the application locally, in staging, and in production with appropriate configuration
- As a developer, I want base abstract models with UUID primary keys, timestamps, and soft delete, so that all domain models share consistent behavior
- As a developer, I want a custom user model with hashed email and phone fields and role-based typing, so that the identity system meets platform requirements from day one
- As a developer, I want versioned API URL routing with Swagger documentation, so that the API is well-organized and self-documenting
- As a developer, I want correlation ID and tenant scope middleware, so that requests are traceable and multi-tenant data isolation is enforced at the database level
- As a developer, I want development tooling (linters, formatters, Makefile, property testing), so that the team has a consistent and productive workflow from the start

## Requirements

### Requirement 1: Project Initialisation

**User Story:** As a developer, I want a properly structured Django project with dependency management, so that the team can begin building features immediately.

#### Acceptance Criteria

1. THE Pulse project SHALL be a Django 5.x project (>=5.0, <6.0) created with the project name `pulse` and a `manage.py` entry point at the repository root
2. THE Pulse project SHALL contain a `requirements/` directory with four files: `base.txt`, `dev.txt`, `prod.txt`, `test.txt`, where `dev.txt`, `prod.txt`, and `test.txt` each include `base.txt` via a `-r base.txt` directive
3. THE `base.txt` file SHALL list these core dependencies with pinned major.minor versions: Django 5.x, djangorestframework, psycopg[binary], redis, celery, drf-spectacular, django-cors-headers, django-filter, gunicorn, whitenoise
4. THE Pulse project SHALL contain a `.env.example` file listing at minimum these environment variables with placeholder values: `SECRET_KEY`, `DJANGO_SETTINGS_MODULE`, `DATABASE_URL`, `REDIS_URL`, `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND`, `CORS_ALLOWED_ORIGINS`
5. THE Pulse project SHALL contain a `.gitignore` file excluding Python bytecode (`__pycache__/`, `*.pyc`), virtual environments (`venv/`, `.venv/`), `.env` files, `staticfiles/`, `media/`, Docker volumes (`data/`), and IDE files (`.vscode/`, `.idea/`, `*.swp`)

### Requirement 2: Settings Module Split

**User Story:** As a developer, I want environment-specific settings, so that configuration is appropriate for each deployment target.

#### Acceptance Criteria

1. THE Settings_Module SHALL be a Python package at `pulse/settings/` containing `__init__.py`, `base.py`, `development.py`, `staging.py`, and `production.py`
2. THE `base.py` file SHALL read `SECRET_KEY` from an environment variable and SHALL raise `ImproperlyConfigured` with a message naming the missing variable if it is not set
3. THE `base.py` file SHALL set `AUTH_USER_MODEL` to `'identity.User'`
4. THE `base.py` file SHALL configure Django REST Framework with `PageNumberPagination` (page size 25), `JWTAuthentication` as the default authentication class, and anonymous throttle rate of `100/hour` and user throttle rate of `1000/hour`
5. THE `base.py` file SHALL configure Celery broker URL and result backend URL from environment variables, raising `ImproperlyConfigured` if either is missing
6. THE `base.py` file SHALL configure CORS headers via `django-cors-headers` with allowed origins read from the `CORS_ALLOWED_ORIGINS` environment variable as a comma-separated list
7. THE `base.py` file SHALL configure Redis as the default cache backend using the `REDIS_URL` environment variable
8. THE `base.py` file SHALL set `CONN_MAX_AGE` to 600
9. THE `development.py` file SHALL set `DEBUG` to True, `ALLOWED_HOSTS` to `['*']`, and SHALL add `debug_toolbar` to `INSTALLED_APPS`
10. THE `production.py` file SHALL set `SECURE_HSTS_SECONDS` to 31536000, `SECURE_HSTS_INCLUDE_SUBDOMAINS` to True, `SESSION_COOKIE_SECURE` to True, `CSRF_COOKIE_SECURE` to True, `X_FRAME_OPTIONS` to `'DENY'`, and `SECURE_CONTENT_TYPE_NOSNIFF` to True
11. WHEN the `DJANGO_SETTINGS_MODULE` environment variable is not set, THE `manage.py` file SHALL default to `pulse.settings.development`

### Requirement 3: Django App Module Structure

**User Story:** As a developer, I want a modular monolith app structure, so that domain boundaries are clear and each module is independently maintainable.

#### Acceptance Criteria

1. THE Pulse project SHALL contain an `apps/` directory with an `__init__.py` file and these Django applications: `core`, `identity`, `rbac`, `intent`, `catalog`, `offer`, `transaction`, `notification`, `analytics`, `ai_service`, `gifting`, `subscription`, `tracking`, `scheduler`
2. WHEN a new App_Module is created, THE App_Module SHALL contain these files as valid, importable Python modules: `__init__.py`, `admin.py`, `apps.py`, `models.py`, `serializers.py`, `views.py`, `urls.py`, `permissions.py`, `filters.py`, `signals.py`, `tasks.py`, `services.py`
3. WHEN a new App_Module is created, THE App_Module SHALL contain a `tests/` directory with `__init__.py`, `test_models.py`, `test_views.py`, `test_serializers.py`, and `test_services.py`
4. WHEN a new App_Module is created, THE App_Module SHALL contain a `migrations/` directory with an `__init__.py` file
5. THE `apps.py` file in each App_Module SHALL define an `AppConfig` subclass with the `name` attribute set to `apps.<module_name>` (e.g., `apps.core`) and `default_auto_field` set to `django.db.models.BigAutoField`
6. THE `base.py` settings file SHALL register all 14 App_Module applications in `INSTALLED_APPS` using their `apps.<module_name>` path

### Requirement 4: Base Abstract Models

**User Story:** As a developer, I want reusable abstract models, so that all domain models automatically get UUID primary keys, timestamps, and soft delete behavior.

#### Acceptance Criteria

1. THE `core` app SHALL provide a `TimeStampedModel` abstract model with a `created_at` timezone-aware datetime field set automatically on creation and an `updated_at` timezone-aware datetime field updated automatically on each save
2. THE `core` app SHALL provide a `UUIDModel` abstract model with `id` as a UUID primary key field that is auto-generated and not editable
3. THE `core` app SHALL provide a `SoftDeleteModel` abstract model with a nullable `deleted_at` datetime field, a `soft_delete()` method that sets `deleted_at` to the current timezone-aware time, and a `restore()` method that sets `deleted_at` to NULL
4. THE Soft_Delete_Manager SHALL be the default manager on `SoftDeleteModel` and SHALL exclude records where `deleted_at` is not NULL
5. THE `SoftDeleteModel` SHALL provide an `all_objects` manager that returns all records including soft-deleted ones
6. IF `soft_delete()` is called on a record where `deleted_at` is already set, THEN THE `SoftDeleteModel` SHALL update `deleted_at` to the current time
7. THE `core` app SHALL provide a `BaseModel` abstract model that inherits from `UUIDModel`, `TimeStampedModel`, and `SoftDeleteModel` in that order
8. THE `BaseModel` SHALL order records by `-created_at` by default
9. THE `core` app SHALL provide an `AuditLogMixin` that, on each create, update, or delete operation via Django signals, writes a record to an audit log table containing: the action type, the affected model name, the affected object ID, a SHA-256 hashed actor ID, and a timezone-aware timestamp
10. WHEN no authenticated user is available during an audited operation, THE `AuditLogMixin` SHALL record the actor ID as NULL

### Requirement 5: Custom User Model

**User Story:** As a developer, I want a custom user model with UUID primary keys and hashed PII fields, so that the identity system is secure and extensible from the first migration.

#### Acceptance Criteria

1. THE User_Model SHALL extend `AbstractBaseUser` and `PermissionsMixin` with a UUID primary key inherited from `BaseModel`
2. THE User_Model SHALL store `email_hash` as a CharField(max_length=128) and `phone_hash` as a CharField(max_length=128, blank=True, null=True) using bcrypt hashing
3. THE User_Model SHALL have a `role` field with choices limited to: `consumer`, `brand`, `admin`, defaulting to `consumer`
4. THE User_Model SHALL have `is_active` (default True), `is_staff` (default False), `created_at`, and `deleted_at` fields
5. THE User_Model SHALL set `USERNAME_FIELD` to `'email_hash'` and `REQUIRED_FIELDS` to `['role']`
6. THE User_Model SHALL use a custom `UserManager` that implements `create_user(email, password, **extra_fields)` and `create_superuser(email, password, **extra_fields)` where `create_superuser` sets `is_staff=True` and `is_superuser=True`
7. IF `create_user()` is called without an email value, THEN THE `UserManager` SHALL raise `ValueError`
8. THE `AUTH_USER_MODEL` setting SHALL be set to `'identity.User'` BEFORE any migrations are generated
9. FOR ALL valid inputs, creating a User and reading the User back SHALL produce an object with matching `role`, `is_active`, and `is_staff` values (round-trip property)

### Requirement 6: URL Configuration

**User Story:** As a developer, I want versioned API routing with built-in documentation endpoints, so that the API is organized and discoverable.

#### Acceptance Criteria

1. THE Pulse project SHALL route all app API endpoints under the `/api/v1/` prefix
2. THE Pulse project SHALL expose a Swagger UI at `/api/docs/`
3. THE Pulse project SHALL expose a ReDoc UI at `/api/docs/redoc/`
4. THE Pulse project SHALL expose a raw OpenAPI schema at `/api/schema/`
5. THE Health_Check_Endpoint SHALL be accessible at `GET /health/` without authentication
6. WHEN the Health_Check_Endpoint is called and all components are reachable, THE Health_Check_Endpoint SHALL return HTTP 200 with a JSON body containing a boolean status field for each component (database, Redis, Celery) set to true and an overall status field set to true, within a maximum check timeout of 3 seconds per component
7. IF the database, Redis, or Celery is unreachable, THEN THE Health_Check_Endpoint SHALL return HTTP 503 with the JSON body indicating the failing component's status as false while still reporting the status of all other components

### Requirement 7: Middleware Stack

**User Story:** As a developer, I want correlation tracking and tenant scoping middleware, so that requests are traceable and multi-tenant isolation is enforced.

#### Acceptance Criteria

1. WHEN an incoming request contains a valid UUID in the `X-Correlation-ID` header, THE Correlation_ID_Middleware SHALL preserve that value and attach it to the request object as `correlation_id`. WHEN the header is absent or does not contain a valid UUID, THE Correlation_ID_Middleware SHALL generate a new UUID v4 and attach it to the request object as `correlation_id`
2. THE Correlation_ID_Middleware SHALL include the correlation ID in the response header `X-Correlation-ID`
3. WHILE processing an authenticated request, THE Tenant_Scope_Middleware SHALL extract `brand_account_id` from the JWT claims
4. WHEN a `brand_account_id` that is a valid UUID is present in JWT claims, THE Tenant_Scope_Middleware SHALL execute `SET LOCAL app.current_brand_id` on the database connection using the extracted value
5. IF a request is unauthenticated, THEN THE Tenant_Scope_Middleware SHALL skip tenant scoping without raising an error
6. IF a JWT is malformed or the `brand_account_id` claim is missing or not a valid UUID, THEN THE Tenant_Scope_Middleware SHALL skip tenant scoping without raising an error
7. THE middleware order SHALL be: SecurityMiddleware, CorsMiddleware, CorrelationIdMiddleware, SessionMiddleware, CommonMiddleware, CsrfViewMiddleware, AuthenticationMiddleware, TenantScopeMiddleware, MessageMiddleware
8. FOR ALL requests processed by Correlation_ID_Middleware, the response SHALL contain a valid UUID in the `X-Correlation-ID` header (invariant property)

### Requirement 8: Development Tooling

**User Story:** As a developer, I want pre-configured linting, formatting, testing, and automation tools, so that the team follows consistent practices from day one.

#### Acceptance Criteria

1. THE Pulse project SHALL contain a `pyproject.toml` file with configuration for ruff (linter selecting at minimum the `E`, `F`, `I`, and `W` rule sets), black (formatter with a line-length of 120), isort (using the `black` profile), and pytest (with `django_settings_module` set to `pulse.settings.development`)
2. THE Pulse project SHALL contain a `Makefile` with targets: `run`, `test`, `lint`, `migrate`, `shell`, `celery`, `beat`, `docker-up`, `docker-down`
3. THE Pulse project SHALL contain a root-level `conftest.py` with pytest fixtures for: `api_client` (returning a DRF `APIClient` instance), `authenticated_user` (returning a user with a valid JWT), `brand_account` (returning a brand-role user with `brand_account_id` set), and `consumer_profile` (returning a consumer-role user)
4. THE Pulse project SHALL contain a `.pre-commit-config.yaml` with hooks for ruff, black, isort, trailing whitespace, and end-of-file fixer
5. THE `requirements/test.txt` file SHALL include `hypothesis`, `pytest-django`, `pytest-cov`, and `factory-boy` as test dependencies
6. THE root-level `conftest.py` SHALL configure hypothesis profiles: `dev` with `max_examples` set to 10 and `ci` with `max_examples` set to 200, and SHALL register the `dev` profile as the default

### Requirement 9: Testing and Verification

**User Story:** As a developer, I want comprehensive tests for base models, the custom user, middleware, settings, and URL routing, so that the foundation is verified before building features on top.

#### Acceptance Criteria

1. THE test suite SHALL include property-based tests for `SoftDeleteModel` verifying that soft-deleted records are excluded by the default manager and included by `all_objects`
2. THE test suite SHALL include property-based tests for `UUIDModel` verifying that every created instance has a unique, valid UUID4 primary key across a batch of generated instances
3. THE test suite SHALL include property-based tests for `TimeStampedModel` verifying that `created_at` is set on creation and `updated_at` after a subsequent save is strictly greater than or equal to the previous `updated_at` value
4. THE test suite SHALL include unit tests for `UserManager.create_user()` and `UserManager.create_superuser()` verifying that: the returned user's `role` matches the input, `is_active` defaults to True, `is_staff` is False for regular users and True for superusers, `is_superuser` is True for superusers, and the stored password is hashed (not equal to the plaintext input)
5. THE test suite SHALL include unit tests for Correlation_ID_Middleware verifying that a valid UUID4 is present in the `X-Correlation-ID` response header
6. THE test suite SHALL include unit tests for Tenant_Scope_Middleware verifying that the database session variable is set for authenticated requests with `brand_account_id` and skipped for unauthenticated requests
7. THE test suite SHALL include tests verifying that each settings file (`development.py`, `staging.py`, `production.py`) loads without import error and that `development.py` sets `DEBUG` to True, and `production.py` sets `SECURE_HSTS_SECONDS` to a value greater than zero
8. THE test suite SHALL include tests verifying that all URL patterns resolve via Django's `resolve()` function without raising `Resolver404`, including `/health/`, `/api/docs/`, `/api/docs/redoc/`, `/api/schema/`, and `/api/v1/`
9. THE test suite SHALL include an integration test that boots Django with all apps registered and passes `python manage.py check` with exit code 0
10. IF `UserManager.create_user()` is called without an email value, THEN THE test suite SHALL verify that a `ValueError` is raised
11. THE test suite SHALL use concrete proxy models inheriting from `UUIDModel`, `TimeStampedModel`, and `SoftDeleteModel` to test abstract model behavior

## Scope

### In Scope

- Django project creation and directory structure
- Multi-environment settings package (development, staging, production)
- All 14 Django app stubs with standard file structure under `apps/`
- Base abstract models in `core` app (TimeStampedModel, SoftDeleteModel, UUIDModel, BaseModel, AuditLogMixin)
- Custom User model in `identity` app with UUID PK, hashed PII fields, and role enum
- Root URL configuration with API versioning, health check, and documentation endpoints
- CorrelationIdMiddleware and TenantScopeMiddleware
- Development tooling: pyproject.toml, Makefile, conftest.py, pre-commit hooks
- Property-based testing setup with hypothesis
- Unit and property tests for all foundational components

### Out of Scope

- Database migrations execution (migrations will be generated but not applied)
- Docker and Docker Compose configuration (covered in WBS-05)
- Celery worker configuration and task queue setup (covered in WBS-04)
- Database schema, RLS policies, and PostgreSQL configuration (covered in WBS-02)
- RBAC implementation beyond app stubs (covered in WBS-03)
- API documentation content beyond endpoint registration (covered in WBS-06)
- Production hardening, monitoring, and deployment (covered in WBS-07)
- Business logic implementation in any app module
- CI/CD pipeline configuration
- Frontend or client applications

## Dependencies

- Python 3.11+
- PostgreSQL (for local development database connection in settings)
- Redis (for cache and Celery broker configuration in settings)
- No external service integrations required at this stage

## References

- #[[file:wbs/wbs-01-django-project.md]] — Full work breakdown structure for this feature
- #[[file:.kiro/steering/product.md]] — Pulse platform product overview
- #[[file:.kiro/steering/testing.md]] — Testing policy and conventions
- #[[file:.kiro/steering/code-style.md]] — Code style conventions
