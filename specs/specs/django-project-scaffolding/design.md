# Design: Django Project Scaffolding

**Spec ID:** chore/wbs-01-django-project-scaffolding
**Date:** 2025-01-27
**Status:** Draft

## Overview

This design establishes the foundational architecture for the Pulse platform — a Django 5.x REST API with multi-environment settings, modular app structure, reusable abstract models, custom user identity, versioned URL routing, and custom middleware for request tracing and multi-tenant isolation.

The approach follows a modular monolith pattern: all 14 domain apps live in a single `apps/` directory, share base models from `apps/core`, and communicate through Django's standard import mechanisms. The custom `identity.User` model must be created before any migrations run. Middleware provides cross-cutting concerns (correlation tracking, tenant scoping) without coupling to individual apps.

Key design decisions:
- **UUID primary keys everywhere** — avoids sequential ID enumeration attacks and simplifies multi-system data sync
- **Soft deletes as default** — preserves audit trail and enables undo; `objects` manager filters deleted records automatically
- **Hashed PII** — email and phone stored as bcrypt hashes for lookup, not reversible storage
- **PostgreSQL session variables for tenant isolation** — enables Row-Level Security (RLS) at the database layer without application-level query scoping on every queryset
- **Hypothesis for property-based testing** — verifies model invariants hold across generated inputs rather than hand-picked examples

## Architecture

```mermaid
graph TD
    subgraph "Django Project Root"
        MP[manage.py]
        REQ[requirements/]
        ENV[.env.example]
    end

    subgraph "pulse/ package"
        SETTINGS[settings/]
        URLS[urls.py]
        WSGI[wsgi.py]
        ASGI[asgi.py]
        CELERY_APP[celery.py]
    end

    subgraph "settings/"
        BASE[base.py]
        DEV[development.py]
        STG[staging.py]
        PROD[production.py]
    end

    subgraph "apps/"
        CORE[core]
        IDENTITY[identity]
        RBAC[rbac]
        STUBS[11 domain app stubs]
    end

    subgraph "core app"
        MODELS[Base Abstract Models]
        MW[Middleware]
        HEALTH[Health Check]
    end

    subgraph "identity app"
        USER[Custom User Model]
        UMGR[UserManager]
    end

    MP --> SETTINGS
    SETTINGS --> BASE
    DEV --> BASE
    STG --> BASE
    PROD --> BASE
    URLS --> CORE
    URLS --> IDENTITY
    URLS --> RBAC
    URLS --> STUBS
    MW --> |CorrelationId| URLS
    MW --> |TenantScope| URLS
```

### Request Flow

```mermaid
sequenceDiagram
    participant Client
    participant SecurityMW as SecurityMiddleware
    participant CorsMW as CorsMiddleware
    participant CorrMW as CorrelationIdMiddleware
    participant AuthMW as AuthenticationMiddleware
    participant TenantMW as TenantScopeMiddleware
    participant View as DRF View
    participant DB as PostgreSQL

    Client->>SecurityMW: HTTP Request
    SecurityMW->>CorsMW: Pass through
    CorsMW->>CorrMW: Pass through
    CorrMW->>CorrMW: Generate/preserve correlation_id
    CorrMW->>AuthMW: Attach correlation_id to request
    AuthMW->>AuthMW: Authenticate JWT
    AuthMW->>TenantMW: Pass authenticated request
    TenantMW->>DB: SET LOCAL app.current_brand_id = {uuid}
    TenantMW->>View: Tenant-scoped request
    View->>DB: Query (RLS enforced)
    View-->>Client: Response with X-Correlation-ID header
```

## Components and Interfaces

### Settings Module (`pulse/settings/`)

| File | Responsibility |
|------|---------------|
| `base.py` | All shared configuration. Reads secrets from env vars. Raises `ImproperlyConfigured` for missing required vars. |
| `development.py` | `DEBUG=True`, `ALLOWED_HOSTS=['*']`, debug toolbar, relaxed throttles, console email backend |
| `staging.py` | `DEBUG=False`, SSL redirect, Sentry DSN, CSRF trusted origins from env |
| `production.py` | Full security hardening: HSTS, secure cookies, X-Frame-Options DENY, content type nosniff |

**Environment selection**: `DJANGO_SETTINGS_MODULE` env var. Default in `manage.py`: `pulse.settings.development`.

**Env var parsing pattern** (used in `base.py`):

```python
import os
from django.core.exceptions import ImproperlyConfigured

def get_env(name: str, default=None) -> str:
    """Get environment variable or raise if required and missing."""
    value = os.environ.get(name, default)
    if value is None:
        raise ImproperlyConfigured(f"Environment variable '{name}' is not set.")
    return value
```

### App Module Structure (`apps/`)

Each of the 14 apps follows the same file structure:

```
apps/<app_name>/
├── __init__.py
├── admin.py
├── apps.py              # AppConfig with name='apps.<app_name>'
├── models.py
├── serializers.py
├── views.py
├── urls.py
├── permissions.py
├── filters.py
├── signals.py
├── tasks.py
├── services.py
├── tests/
│   ├── __init__.py
│   ├── test_models.py
│   ├── test_views.py
│   ├── test_serializers.py
│   └── test_services.py
└── migrations/
    └── __init__.py
```

**Apps list**: `core`, `identity`, `rbac`, `intent`, `catalog`, `offer`, `transaction`, `notification`, `analytics`, `ai_service`, `gifting`, `subscription`, `tracking`, `scheduler`

### Middleware Components

| Middleware | Position | Responsibility |
|-----------|----------|---------------|
| `CorrelationIdMiddleware` | After CorsMiddleware, before SessionMiddleware | Generates/preserves UUID v4 per request, attaches to request + response header |
| `TenantScopeMiddleware` | After AuthenticationMiddleware | Extracts `brand_account_id` from JWT, sets PostgreSQL session variable |

### Health Check (`GET /health/`)

Returns JSON with individual component status. 3-second timeout per check.

```python
# Response shape
{
    "status": true,        # overall: all components healthy
    "database": true,      # Django DB connection check
    "redis": true,         # Redis PING
    "celery": true         # Celery inspector ping
}
```

- **200** when all components healthy
- **503** when any component unreachable (still reports all statuses)

## Data Models

### Abstract Model Hierarchy

```mermaid
classDiagram
    class UUIDModel {
        <<abstract>>
        +UUID id [PK, auto, not editable]
    }

    class TimeStampedModel {
        <<abstract>>
        +DateTimeField created_at [auto_now_add]
        +DateTimeField updated_at [auto_now]
    }

    class SoftDeleteModel {
        <<abstract>>
        +DateTimeField deleted_at [nullable]
        +soft_delete()
        +restore()
        --
        objects: SoftDeleteManager
        all_objects: Manager
    }

    class BaseModel {
        <<abstract>>
        Meta: ordering=['-created_at']
    }

    class AuditLogMixin {
        <<mixin>>
        +post_save signal → AuditLog
        +post_delete signal → AuditLog
    }

    UUIDModel <|-- BaseModel
    TimeStampedModel <|-- BaseModel
    SoftDeleteModel <|-- BaseModel
```

### SoftDeleteManager

```python
class SoftDeleteManager(models.Manager):
    """Default manager that excludes soft-deleted records."""

    def get_queryset(self):
        return super().get_queryset().filter(deleted_at__isnull=True)
```

### SoftDeleteModel

```python
class SoftDeleteModel(models.Model):
    deleted_at = models.DateTimeField(null=True, blank=True, db_index=True)

    objects = SoftDeleteManager()
    all_objects = models.Manager()

    class Meta:
        abstract = True

    def soft_delete(self):
        self.deleted_at = timezone.now()
        self.save(update_fields=['deleted_at'])

    def restore(self):
        self.deleted_at = None
        self.save(update_fields=['deleted_at'])
```

### AuditLog Table

```python
class AuditLog(models.Model):
    ACTION_CHOICES = [
        ('create', 'Create'),
        ('update', 'Update'),
        ('delete', 'Delete'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    action = models.CharField(max_length=10, choices=ACTION_CHOICES)
    model_name = models.CharField(max_length=100)
    object_id = models.UUIDField()
    actor_hash = models.CharField(max_length=64, null=True, blank=True)  # SHA-256
    timestamp = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-timestamp']
        indexes = [
            models.Index(fields=['model_name', 'object_id']),
            models.Index(fields=['timestamp']),
        ]
```

### Custom User Model (`identity.User`)

```python
class User(AbstractBaseUser, PermissionsMixin, BaseModel):
    ROLE_CHOICES = [
        ('consumer', 'Consumer'),
        ('brand', 'Brand'),
        ('admin', 'Admin'),
    ]

    email_hash = models.CharField(max_length=128, unique=True)
    phone_hash = models.CharField(max_length=128, blank=True, null=True)
    role = models.CharField(max_length=10, choices=ROLE_CHOICES, default='consumer')
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)

    objects = UserManager()
    all_objects = models.Manager()

    USERNAME_FIELD = 'email_hash'
    REQUIRED_FIELDS = ['role']
```

**UserManager** handles bcrypt hashing of email during `create_user()` / `create_superuser()`.

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: App module structure completeness

*For any* app in the 14-app list, the app directory SHALL contain all required Python modules (`__init__.py`, `admin.py`, `apps.py`, `models.py`, `serializers.py`, `views.py`, `urls.py`, `permissions.py`, `filters.py`, `signals.py`, `tasks.py`, `services.py`), a `tests/` directory with required test files, a `migrations/` directory with `__init__.py`, and an `AppConfig` with `name` set to `'apps.<module_name>'`.

**Validates: Requirements 3.2, 3.3, 3.4, 3.5**

### Property 2: TimeStampedModel timestamp ordering

*For any* concrete model inheriting from `TimeStampedModel`, creating an instance SHALL set `created_at` to a timezone-aware datetime, and saving the instance a second time SHALL result in `updated_at` being greater than or equal to the initial `updated_at` value.

**Validates: Requirements 4.1, 9.3**

### Property 3: UUIDModel uniqueness and validity

*For any* batch of N instances created from a concrete model inheriting from `UUIDModel`, all `id` values SHALL be valid UUID version 4 strings, and all N values SHALL be distinct.

**Validates: Requirements 4.2, 9.2**

### Property 4: Soft delete round-trip

*For any* concrete model instance inheriting from `SoftDeleteModel`, calling `soft_delete()` SHALL cause the instance to be excluded from `objects.all()` but included in `all_objects.all()`, and subsequently calling `restore()` SHALL cause the instance to be included in both managers' querysets. Additionally, calling `soft_delete()` on an already-deleted instance SHALL update `deleted_at` to the current time.

**Validates: Requirements 4.3, 4.4, 4.5, 4.6, 9.1**

### Property 5: AuditLogMixin creates complete audit records

*For any* model instance using `AuditLogMixin` and any operation (create, update, delete), an `AuditLog` record SHALL be written containing the correct action type, the model's class name, the object's UUID, a SHA-256 hashed actor ID (or NULL if unauthenticated), and a timezone-aware timestamp.

**Validates: Requirements 4.9, 4.10**

### Property 6: User creation round-trip

*For any* valid email string and valid role in `['consumer', 'brand', 'admin']`, creating a User via `UserManager.create_user()` and reading it back from the database SHALL produce an object where `role`, `is_active`, and `is_staff` match the input values, and the stored password SHALL not equal the plaintext input.

**Validates: Requirements 5.6, 5.9, 9.4**

### Property 7: Correlation ID invariant

*For any* HTTP request processed by `CorrelationIdMiddleware`, the response SHALL contain a valid UUID v4 in the `X-Correlation-ID` header. If the incoming request contains a valid UUID in the `X-Correlation-ID` header, that exact value SHALL be preserved in the response.

**Validates: Requirements 7.1, 7.2, 7.8**

### Property 8: Tenant scope middleware correctness

*For any* authenticated request with a JWT containing a `brand_account_id` claim that is a valid UUID, the `TenantScopeMiddleware` SHALL execute `SET LOCAL app.current_brand_id` on the database connection with that UUID value. For unauthenticated requests or requests with missing/invalid `brand_account_id`, the middleware SHALL skip scoping without raising an error.

**Validates: Requirements 7.3, 7.4, 7.5, 7.6**

## Error Handling

| Scenario | Behavior |
|----------|----------|
| Missing required env var (`SECRET_KEY`, `DATABASE_URL`, `REDIS_URL`, `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND`) | Raise `django.core.exceptions.ImproperlyConfigured` with variable name in message |
| `UserManager.create_user()` called without email | Raise `ValueError("Users must have an email address")` |
| Health check — component unreachable | Return HTTP 503 with failing component status as `false`; still check remaining components |
| Health check — component times out | Treat as unreachable after 3-second timeout |
| `CorrelationIdMiddleware` — invalid UUID in header | Ignore invalid value, generate new UUID v4 |
| `TenantScopeMiddleware` — malformed JWT | Skip tenant scoping silently (no error raised) |
| `TenantScopeMiddleware` — `brand_account_id` not a valid UUID | Skip tenant scoping silently |
| `SoftDeleteModel.soft_delete()` on already-deleted record | Update `deleted_at` to current time (idempotent re-delete) |

## Testing Strategy

### Property-Based Testing (Hypothesis)

This feature is well-suited for property-based testing because the base models and middleware implement universal invariants that should hold across all valid inputs.

**Library**: `hypothesis` with `pytest-django`
**Profiles**: `dev` (10 examples, fast local iteration), `ci` (200 examples, thorough CI coverage)
**Minimum iterations**: 100 per property in CI

Each property test references its design property:

```python
# Tag format example:
# Feature: django-project-scaffolding, Property 4: Soft delete round-trip
```

**Property tests to implement** (one test per property):

| Property | Test Focus | Strategy |
|----------|-----------|----------|
| P1: App module structure | All 14 apps have correct file structure | Generate app names from list, verify file existence + AppConfig |
| P2: Timestamp ordering | created_at set, updated_at advances | Generate instances via `@given(st.builds(...))`, save twice, compare timestamps |
| P3: UUID uniqueness | Batch creation produces unique valid UUID4s | Generate batches of N instances, verify all IDs unique and valid |
| P4: Soft delete round-trip | soft_delete → excluded, restore → included | Generate instances, perform soft_delete/restore cycle, verify manager behavior |
| P5: AuditLog completeness | All operations produce correct log entries | Generate model instances + operations, verify AuditLog records |
| P6: User round-trip | Create user → read back → fields match | Generate valid emails + roles, create + re-read, compare |
| P7: Correlation ID | Response always has valid UUID, preserves input | Generate random UUIDs and non-UUID strings as headers, verify response |
| P8: Tenant scope | Valid brand_id → SET LOCAL, invalid → skip | Generate valid/invalid UUIDs + authenticated/unauthenticated requests |

### Unit Tests (Example-Based)

| Area | Tests |
|------|-------|
| Settings | Each file loads without error; `development.py` has `DEBUG=True`; `production.py` has HSTS > 0 |
| URL routing | `resolve('/health/')`, `resolve('/api/docs/')`, `resolve('/api/docs/redoc/')`, `resolve('/api/schema/')`, `resolve('/api/v1/')` all succeed |
| UserManager | `create_user` without email raises `ValueError`; `create_superuser` sets `is_staff=True`, `is_superuser=True` |
| BaseModel inheritance | MRO includes `UUIDModel`, `TimeStampedModel`, `SoftDeleteModel` in correct order |
| Middleware order | `MIDDLEWARE` setting has correct ordering |

### Integration Tests

| Test | What It Verifies |
|------|-----------------|
| Django boot | `manage.py check` exits 0 with all 14 apps registered |
| Health check (mocked) | Returns 200 with correct JSON when all components mocked as available; returns 503 when any mocked as down |

### Test Infrastructure

- **Concrete test models**: Create non-abstract proxy models inheriting from `UUIDModel`, `TimeStampedModel`, `SoftDeleteModel` to test abstract behavior in isolation
- **Fixtures** (`conftest.py`): `api_client`, `authenticated_user`, `brand_account`, `consumer_profile`
- **Factories** (factory-boy): `UserFactory` for generating test users with valid data

## References

- #[[file:wbs/wbs-01-django-project.md]] — Full work breakdown structure
- #[[file:.kiro/specs/django-project-scaffolding/requirements.md]] — Feature requirements
- #[[file:.kiro/steering/product.md]] — Platform overview
- #[[file:.kiro/steering/testing.md]] — Testing policy
- #[[file:.kiro/steering/code-style.md]] — Code style conventions
