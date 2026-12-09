# Design: Mobile API Readiness

**Spec ID:** wbs-08-mobile-web-api
**Date:** 2025-01-28
**Status:** Draft

## Overview

This design covers a unified API layer enabling both web and mobile clients to consume the Pulse platform through a single versioned namespace (`/api/v1/`). The implementation spans five areas:

1. **API Versioning & Routing** — URLPathVersioning, deprecation headers, version-specific serializers
2. **Authentication & Security** — JWT lifecycle, platform-aware token delivery, MFA, brute force protection, device trust, token revocation
3. **Push Notifications** — Firebase Admin SDK, FCMDevice registry, async Celery dispatch
4. **Mobile Lifecycle** — MobileAppConfig model, public config endpoint, maintenance mode middleware
5. **Payload Optimization** — Cursor pagination enforcement (existing), dynamic field selection mixin

## Architecture

The design builds on existing infrastructure:
- #[[file:apps/core/middleware.py]] — existing middleware patterns (CorrelationId, TenantScope, RequestTiming)
- #[[file:apps/core/pagination.py]] — existing `EnvelopePagination` (already cursor-based, page_size=25, max=100)
- #[[file:apps/core/tasks_base.py]] — `RetryableTask` base class with DLQ fallback
- #[[file:pulse/settings/base.py]] — DRF and Celery configuration
- #[[file:pulse/urls.py]] — current routing already under `/api/v1/` per app
- #[[file:apps/identity/models.py]] — User model with role field, BrandAccount


## Data Models

### New Models

#### `FCMDevice` (apps/notification/models.py)

| Field | Type | Constraints |
|-------|------|-------------|
| `id` | UUIDField (PK) | via `BaseModel` |
| `user` | FK → User | `on_delete=CASCADE`, related_name=`fcm_devices` |
| `brand_account` | FK → BrandAccount | `on_delete=CASCADE`, nullable (org-scoping) |
| `device_id` | CharField(255) | unique per user (compound: user + device_id) |
| `fcm_token` | CharField(4096) | indexed for token migration lookups |
| `device_type` | CharField(10) | choices: `ios`, `android` |
| `is_active` | BooleanField | default=True |
| `created_at` | DateTimeField | via `BaseModel` |
| `updated_at` | DateTimeField | via `BaseModel` |
| `deleted_at` | DateTimeField | via `BaseModel` (soft-delete) |

**Indexes:** `(user, device_id)` unique together, `fcm_token` for migration queries.
**Org scoping:** `brand_account` populated from user's organization context at registration time.

#### `MobileAppConfig` (apps/core/models.py or new `apps/mobile/models.py`)

| Field | Type | Constraints |
|-------|------|-------------|
| `id` | UUIDField (PK) | via `UUIDModel` + `TimeStampedModel` (no soft-delete needed) |
| `platform` | CharField(10) | choices: `ios`, `android`; **unique** |
| `min_supported_version` | CharField(20) | semver format validated |
| `latest_version` | CharField(20) | semver format validated |
| `maintenance_mode` | BooleanField | default=False |
| `store_url` | URLField(2048) | blank=True |
| `force_update_message` | TextField | max_length=500, blank=True |
| `updated_at` | DateTimeField | auto_now=True |

**Constraints:** unique on `platform`, model-level `clean()` validates semver format and `min <= latest`.


#### `TrustedDevice` (apps/identity/models.py)

| Field | Type | Constraints |
|-------|------|-------------|
| `id` | UUIDField (PK) | via `BaseModel` |
| `user` | FK → User | `on_delete=CASCADE`, related_name=`trusted_devices` |
| `device_id` | CharField(255) | unique identifier from client |
| `public_key` | TextField | PEM-encoded public key from device attestation |
| `key_fingerprint` | CharField(64) | SHA-256 fingerprint of the public key |
| `device_name` | CharField(255) | human-readable device label |
| `is_active` | BooleanField | default=True |
| `last_used_at` | DateTimeField | nullable |
| `created_at` | DateTimeField | via `BaseModel` |

**Constraints:** max 5 active trusted devices per user (enforced at view level, not DB).

#### `TOTPDevice` (apps/identity/models.py)

| Field | Type | Constraints |
|-------|------|-------------|
| `id` | UUIDField (PK) | via `BaseModel` |
| `user` | OneToOneField → User | `on_delete=CASCADE`, related_name=`totp_device` |
| `secret` | CharField(64) | base32-encoded 160-bit secret (encrypted at rest) |
| `is_confirmed` | BooleanField | default=False (confirmed after first valid code) |
| `backup_codes` | JSONField | list of hashed backup codes |
| `failed_attempts` | IntegerField | default=0 |
| `last_failed_at` | DateTimeField | nullable |
| `created_at` | DateTimeField | via `BaseModel` |

### Modified Models

No changes to existing models. The `User.role` field already supports `consumer`, `brand`, `admin`.

### Migration Strategy

- New migrations in `apps/notification` for `FCMDevice`
- New migrations in `apps/identity` for `TrustedDevice`, `TOTPDevice`
- New app `apps/mobile` for `MobileAppConfig`
- No modifications to existing model schemas


## Components and Interfaces

### 1. API Versioning Configuration

**Settings changes** in #[[file:pulse/settings/base.py]]:

```python
REST_FRAMEWORK = {
    ...
    "DEFAULT_VERSIONING_CLASS": "rest_framework.versioning.URLPathVersioning",
    "DEFAULT_VERSION": "v1",
    "ALLOWED_VERSIONS": ["v1"],
    "VERSION_PARAM": "version",
}
```

**URL restructuring** — The current #[[file:pulse/urls.py]] already routes under `/api/v1/`. Formalize via a `pulse/urls_v1.py` module:

```python
# pulse/urls_v1.py — all v1 app includes
urlpatterns = [
    path("identity/", include("apps.identity.urls")),
    path("rbac/", include("apps.rbac.urls")),
    path("intents/", include("apps.intent.urls")),
    # ... all existing app includes
    path("devices/", include("apps.notification.urls")),
    path("config/", include("apps.mobile.urls")),
    path("auth/", include("apps.identity.auth_urls")),
]
```

```python
# pulse/urls.py — root
urlpatterns = [
    path("admin/", admin.site.urls),
    path("health/", include("apps.core.urls")),  # outside /api/
    path("api/v1/", include("pulse.urls_v1")),
]
```

### 2. Authentication Endpoints (apps/identity)

| Method | Path | View | Auth | Description |
|--------|------|------|------|-------------|
| POST | `/api/v1/auth/login/` | `LoginAPIView` | None | Credential login (returns MFA challenge for brand/admin) |
| POST | `/api/v1/auth/refresh/` | `TokenRefreshAPIView` | None | Refresh access token (reads from cookie or body per client type) |
| POST | `/api/v1/auth/logout/` | `LogoutAPIView` | JWT | Blacklist current refresh token |
| POST | `/api/v1/auth/mfa/enroll/` | `MFAEnrollAPIView` | JWT | Generate TOTP secret + backup codes |
| POST | `/api/v1/auth/mfa/verify/` | `MFAVerifyAPIView` | mfa_token | Verify TOTP code, complete authentication |
| POST | `/api/v1/auth/device-trust/` | `DeviceTrustAPIView` | JWT | Register trusted device |
| DELETE | `/api/v1/auth/device-trust/{device_id}/` | `DeviceTrustAPIView` | JWT | Deregister trusted device |

### 3. Push Notification Endpoints (apps/notification)

| Method | Path | View | Auth | Description |
|--------|------|------|------|-------------|
| POST | `/api/v1/devices/register/` | `DeviceRegisterAPIView` | JWT | Register/update FCM device |

### 4. Mobile Lifecycle Endpoints (apps/mobile)

| Method | Path | View | Auth | Description |
|--------|------|------|------|-------------|
| GET | `/api/v1/config/` | `MobileConfigAPIView` | None (public) | App config + update_required check |


### Celery Tasks

#### `send_push_notification` (apps/notification/tasks.py)

```python
@shared_task(base=RetryableTask, bind=True, name="notification.tasks.send_push_notification")
def send_push_notification(self, user_id: str, title: str, body: str, data: dict | None = None):
    """Dispatch push notification to all active FCMDevice records for a user."""
```

- **Queue:** `notifications` (already routed in CELERY_TASK_ROUTES)
- **Retry:** 3 attempts with exponential backoff (60s, 120s, 240s)
- **DLQ:** Falls through to `RetryableTask.on_failure` → `FailedTask` record
- **Behavior:**
  1. Look up user by `user_id` — if not found, log warning and return
  2. Query `FCMDevice.objects.filter(user_id=user_id, is_active=True)`
  3. If no devices, return immediately (no Firebase calls)
  4. Check if Firebase is initialized (internal flag) — if not, skip and return
  5. For each device, call `messaging.send()` with constructed `Message`
  6. On `InvalidRegistration` / `NotRegistered` error: mark device `is_active=False`, continue
  7. On transient errors (network timeout, HTTP 5xx, `Unavailable`): raise `self.retry()`
  8. Validate inputs: `title` max 100 chars, `body` max 1024 chars, `data` max 10 keys


### Integration Changes

#### Firebase Admin SDK (apps/notification/apps.py)

Initialize in `NotificationConfig.ready()`:

```python
import firebase_admin
from firebase_admin import credentials

class NotificationConfig(AppConfig):
    def ready(self):
        cred_path = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
        if not cred_path or not os.path.exists(cred_path):
            logger.warning("Firebase credentials not configured — push disabled")
            return
        if not firebase_admin._apps:
            try:
                cred = credentials.Certificate(cred_path)
                firebase_admin.initialize_app(cred)
            except (ValueError, IOError) as e:
                logger.warning(f"Firebase init failed: {e} — push disabled")
```

- Sets module-level `_push_enabled` flag consumed by the task
- Initializes exactly once; no-op if already initialized
- Graceful degradation on missing/invalid credentials

#### djangorestframework-simplejwt Configuration

Add to #[[file:pulse/settings/base.py]]:

```python
from datetime import timedelta

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=15),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "TOKEN_OBTAIN_SERIALIZER": "apps.identity.serializers.PulseTokenObtainSerializer",
    "TOKEN_REFRESH_SERIALIZER": "apps.identity.serializers.PulseTokenRefreshSerializer",
}
```

Custom token serializer adds `user_id`, `role`, `brand_account_id` claims to access token.


### Permissions & Auth

#### Authentication Flow

```mermaid
sequenceDiagram
    participant Client
    participant LoginAPI
    participant BruteForce
    participant MFA
    participant TokenIssuer

    Client->>LoginAPI: POST /auth/login/ {email, password}
    LoginAPI->>BruteForce: Check lockout (username + IP)
    alt Locked
        BruteForce-->>Client: 429 Retry-After
    end
    LoginAPI->>LoginAPI: Validate credentials
    alt Invalid credentials
        LoginAPI->>BruteForce: Record failure
        LoginAPI-->>Client: 401
    end
    alt User role is brand/admin
        LoginAPI-->>Client: 200 {mfa_required: true, mfa_token}
        Client->>MFA: POST /auth/mfa/verify/ {mfa_token, code}
        MFA->>TokenIssuer: Issue tokens
    else User role is consumer
        LoginAPI->>TokenIssuer: Issue tokens directly
    end
    TokenIssuer-->>Client: Tokens (cookie or JSON per X-Client-Type)
```

#### Token Delivery Strategy

| Client Type | Access Token | Refresh Token | Detection |
|-------------|-------------|---------------|-----------|
| Web (default) | JSON body | HttpOnly Secure SameSite=Strict cookie | `X-Client-Type: web` or absent |
| Mobile | JSON body | JSON body | `X-Client-Type: mobile` |

#### Brute Force Protection (Redis)

- **Key pattern:** `bf:username:{username}` and `bf:ip:{ip}`
- **Value:** JSON `{"attempts": N, "lockout_level": L, "locked_until": timestamp}`
- **TTL:** Equal to current lockout duration (auto-expire)
- **Escalation:** 1min → 2min → 4min → 8min → 16min (capped)
- **Reset:** On successful login after lockout expires

#### Token Revocation Triggers

| Event | Action |
|-------|--------|
| Logout | Blacklist current refresh token |
| Password change | Blacklist ALL user refresh + deactivate trusted devices |
| Permission downgrade | Blacklist ALL user refresh + deactivate trusted devices |
| Compromise detection | Blacklist entire token family |

#### Permission Classes

- `AllowAny` — `/api/v1/config/` (public GET)
- `IsAuthenticated` (existing) — all other endpoints
- MFA gating enforced at view level (not via permission class)


### Backend Changes

#### New Middleware (apps/core/middleware.py)

#### `APIDeprecationMiddleware`

```python
class APIDeprecationMiddleware(MiddlewareMixin):
    """Inject X-API-Deprecated and X-API-Sunset headers for deprecated versions."""

    def process_response(self, request, response):
        version = getattr(request, "version", None)
        schedule = getattr(settings, "API_DEPRECATION_SCHEDULE", {})
        if version and version in schedule:
            response["X-API-Deprecated"] = "true"
            response["X-API-Sunset"] = schedule[version]  # ISO 8601 date
        return response
```

- Reads `API_DEPRECATION_SCHEDULE` from settings (dict: version → sunset date)
- No-op if setting is missing or version not deprecated
- Invariant: both headers present together or neither

#### `MaintenanceModeMiddleware`

```python
class MaintenanceModeMiddleware(MiddlewareMixin):
    """Return 503 for all /api/ requests when maintenance mode is active."""

    EXCLUDED_PATHS = ["/api/v1/config/", "/health/"]

    def process_request(self, request):
        if not request.path.startswith("/api/"):
            return None
        if any(request.path.startswith(p) for p in self.EXCLUDED_PATHS):
            return None
        if self._is_maintenance_mode():
            return JsonResponse(
                {"status": "maintenance",
                 "message": "Service is temporarily unavailable for scheduled maintenance",
                 "retry_after": 300},
                status=503,
            )
        return None

    def _is_maintenance_mode(self):
        # Check Redis cache (30s TTL), fallback to DB on cache miss
        ...
```


#### New Mixins (apps/core/mixins.py)

#### `VersionedSerializerMixin`

```python
class VersionedSerializerMixin:
    """Select serializer class based on request.version."""
    versioned_serializers: dict  # must be defined by subclass

    def get_serializer_class(self):
        if not hasattr(self, "versioned_serializers"):
            raise ImproperlyConfigured("...")
        version = self.request.version
        return self.versioned_serializers.get(version, self.serializer_class)
```

#### `DynamicFieldsMixin`

```python
class DynamicFieldsMixin:
    """Allow clients to specify ?fields=id,name to reduce payload."""

    def get_serializer(self, *args, **kwargs):
        serializer = super().get_serializer(*args, **kwargs)
        fields_param = self.request.query_params.get("fields", "")
        if not fields_param or not fields_param.strip():
            return serializer
        requested = {f.strip() for f in fields_param.split(",") if f.strip()}
        existing = set(serializer.fields.keys())
        allowed = existing & requested
        for field_name in existing - allowed:
            serializer.fields.pop(field_name)
        return serializer
```

#### New Service: Brute Force Guard (apps/identity/services/brute_force.py)

```python
class BruteForceGuard:
    """Redis-based brute force protection with exponential backoff."""

    LOCKOUT_DURATIONS = [60, 120, 240, 480, 960]  # seconds
    MAX_ATTEMPTS = 5
    WINDOW = 900  # 15 minutes

    def check_lockout(self, username: str, ip: str) -> tuple[bool, int]:
        """Return (is_locked, retry_after_seconds)."""

    def record_failure(self, username: str, ip: str) -> None:
        """Increment failure counter, trigger lockout if threshold reached."""

    def reset(self, username: str) -> None:
        """Reset counters after successful login."""
```

#### New Service: Token Delivery (apps/identity/services/token_delivery.py)

Handles platform-aware token delivery:
- Inspects `X-Client-Type` header
- Web: sets refresh token as HttpOnly cookie, returns access token in body
- Mobile: returns both tokens in JSON body
- Validates delivery method consistency (web client must use cookies)


#### New App: `apps/mobile`

Minimal app for mobile lifecycle management:
- `apps/mobile/models.py` — `MobileAppConfig` model with semver validation
- `apps/mobile/views.py` — `MobileConfigAPIView` (public, cached 60s)
- `apps/mobile/serializers.py` — `MobileAppConfigSerializer`
- `apps/mobile/urls.py` — URL patterns
- `apps/mobile/admin.py` — Admin registration for MobileAppConfig

#### Dependencies (pip)

| Package | Purpose | Already Installed? |
|---------|---------|-------------------|
| `djangorestframework-simplejwt` | JWT auth | Yes |
| `pyotp` | TOTP generation/verification | New |
| `firebase-admin` | FCM push notifications | New |
| `cryptography` | Device attestation signature verification | New |

#### Settings Changes Summary

| Setting | Location | Value |
|---------|----------|-------|
| `DEFAULT_VERSIONING_CLASS` | `REST_FRAMEWORK` | `URLPathVersioning` |
| `DEFAULT_VERSION` | `REST_FRAMEWORK` | `v1` |
| `ALLOWED_VERSIONS` | `REST_FRAMEWORK` | `["v1"]` |
| `VERSION_PARAM` | `REST_FRAMEWORK` | `version` |
| `PAGE_SIZE` | `REST_FRAMEWORK` | `25` (change from 20) |
| `SIMPLE_JWT` | new top-level | See Integration Changes |
| `API_DEPRECATION_SCHEDULE` | new top-level | `{}` (empty initially) |
| `INSTALLED_APPS` | add | `token_blacklist`, `apps.mobile` |
| `MIDDLEWARE` | add | `APIDeprecationMiddleware`, `MaintenanceModeMiddleware` |


## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Deprecation Header Pairing Invariant

*For any* API request to any version (deprecated or not), either both `X-API-Deprecated` and `X-API-Sunset` headers are present in the response, or neither is present. They never appear independently.

**Validates: Requirements 2.5**

### Property 2: Deprecated Version Headers Contain Valid ISO Date

*For any* API request where the version is present in `API_DEPRECATION_SCHEDULE`, the response SHALL contain `X-API-Deprecated: true` and `X-API-Sunset` with a value matching ISO 8601 `YYYY-MM-DD` format equal to the configured sunset date.

**Validates: Requirements 2.1**

### Property 3: VersionedSerializer Selection

*For any* version string and view with a `versioned_serializers` dictionary, the mixin SHALL return the mapped serializer class if the version exists as a key, otherwise fall back to the view's `serializer_class`.

**Validates: Requirements 3.1, 3.2, 3.3**


### Property 4: JWT Claims Preserved Across Refresh (Round-Trip)

*For any* valid user, after issuing an access token and performing a refresh, the new access token SHALL contain the same `user_id`, `role`, and `brand_account_id` claims as the original token.

**Validates: Requirements 4.6**

### Property 5: Token Family Revocation on Replay

*For any* token rotation chain of length N (where N ≥ 2), if a previously-used refresh token is presented again, ALL tokens in that family SHALL be revoked and the response SHALL be HTTP 401.

**Validates: Requirements 4.4**

### Property 6: JWT Access Token Contains Required Claims

*For any* authenticated user (with or without a BrandAccount), the issued access token payload SHALL contain `user_id`, `role`, and `brand_account_id` claims, where `brand_account_id` is null if the user has no brand association.

**Validates: Requirements 4.5**

### Property 7: MFA Required for Brand/Admin Users

*For any* user with role `brand` or `admin`, successful credential authentication SHALL return `mfa_required: true` with an `mfa_token` and SHALL NOT issue access or refresh tokens.

**Validates: Requirements 6.1**

### Property 8: TOTP Validation Window

*For any* valid TOTP secret and the current time, codes generated for the current time step, the immediately preceding step, and the immediately following step SHALL all be accepted. All other codes SHALL be rejected.

**Validates: Requirements 6.3, 6.4**


### Property 9: Backup Codes Format and Single-Use

*For any* MFA enrollment, the system SHALL generate exactly 10 backup codes, each 8 alphanumeric characters. *For any* backup code used successfully for authentication, subsequent attempts with the same code SHALL be rejected.

**Validates: Requirements 6.5**

### Property 10: Brute Force Exponential Lockout

*For any* identifier (username or IP address), after 5 consecutive failed login attempts within a 15-minute window, the system SHALL lock that identifier for a duration determined by the escalation level (1min, 2min, 4min, 8min, 16min). Each subsequent lockout SHALL escalate to the next duration level.

**Validates: Requirements 7.1, 7.2**

### Property 11: Locked Accounts Reject All Attempts

*For any* locked username or IP address, all login attempts (including valid credentials) SHALL be rejected with HTTP 429 and a `Retry-After` header until the lockout expires.

**Validates: Requirements 7.3**

### Property 12: Successful Login Resets Lockout State

*For any* previously-locked identifier, after the lockout expires and a successful login occurs, the failure counter and escalation level SHALL be reset to zero.

**Validates: Requirements 7.4**

### Property 13: Token Revocation on Security Events

*For any* user with active refresh tokens and trusted devices, when a password change or permission downgrade occurs, ALL active refresh tokens and Device_Trust_Tokens for that user SHALL be revoked.

**Validates: Requirements 9.2, 9.3**


### Property 14: Revoked Token Rejection Is Idempotent

*For any* revoked refresh token, presenting it for refresh N times (N ≥ 1) SHALL always return HTTP 401 with a structured error response. The response SHALL be identical regardless of how many times the attempt is repeated.

**Validates: Requirements 9.5**

### Property 15: FCM Device Registration Upsert

*For any* user and device_id, if the device_id already exists for that user, subsequent registrations SHALL update the existing `fcm_token` and `device_type` fields rather than creating a duplicate record.

**Validates: Requirements 11.4**

### Property 16: FCM Token Migration Deactivates Previous Owner

*For any* fcm_token registered to user A, if user B registers the same fcm_token, user A's FCMDevice record for that token SHALL be marked `is_active=False`.

**Validates: Requirements 11.5**

### Property 17: Active Device Count Invariant

*For any* user, after any sequence of device registrations, the count of active `FCMDevice` records SHALL equal the count of unique active `device_id` values registered by that user.

**Validates: Requirements 11.8**

### Property 18: Push Notification Dispatch Count

*For any* user with N active FCMDevice records (N ≥ 1), calling `send_push_notification` SHALL attempt exactly N Firebase message dispatches.

**Validates: Requirements 12.1**


### Property 19: Semver Validation and Ordering

*For any* pair of version strings assigned to `min_supported_version` and `latest_version`, `MobileAppConfig.clean()` SHALL accept the save if and only if both strings match `MAJOR.MINOR.PATCH` format (non-negative integers) AND `min_supported_version ≤ latest_version` via numeric segment comparison.

**Validates: Requirements 13.3, 13.4, 13.5**

### Property 20: Config Endpoint update_required Correctness

*For any* `X-App-Version` header value and matching `X-App-Platform` MobileAppConfig record, the `update_required` field in the response SHALL be `true` if and only if the client version is strictly less than `min_supported_version` (using numeric semver comparison).

**Validates: Requirements 14.3**

### Property 21: Maintenance Mode Blocks All API Requests

*For any* request path starting with `/api/` (excluding `/api/v1/config/` and `/health/`), while any `MobileAppConfig` record has `maintenance_mode=True`, the response SHALL be HTTP 503 with a JSON body containing `status`, `message`, and `retry_after` fields.

**Validates: Requirements 15.1**

### Property 22: Pagination Response Size Invariant

*For any* list endpoint with a dataset of size D and an effective page_size P (clamped to [1, 100] for integers, defaulting to 25 for non-integers), the number of items in the `data` array SHALL be ≤ min(P, D).

**Validates: Requirements 16.3, 16.4, 16.5**

### Property 23: Dynamic Field Selection

*For any* serializer with defined fields F and a `?fields` query parameter, the response SHALL contain exactly the intersection of the requested field names (after whitespace trimming) and F. If the intersection is empty, the response SHALL be an empty object.

**Validates: Requirements 17.1, 17.2, 17.4, 17.6**


## Error Handling

| Scenario | Status | Response Body |
|----------|--------|---------------|
| Invalid API version in URL | 404 | `{"status": "error", "message": "Version not supported"}` |
| Brute force lockout | 429 | `{"status": "error", "message": "Too many attempts"}` + `Retry-After` |
| Invalid credentials | 401 | `{"status": "error", "message": "Invalid credentials"}` |
| Invalid TOTP code | 401 | `{"status": "error", "message": "Invalid verification code"}` |
| MFA rate limited | 429 | `{"status": "error", "message": "Too many verification attempts"}` + `Retry-After` |
| Token reuse (compromise) | 401 | `{"status": "error", "message": "Token reuse detected"}` |
| Revoked token | 401 | `{"status": "error", "message": "Token has been revoked"}` |
| Mismatched token delivery | 400 | `{"status": "error", "message": "Invalid token delivery method"}` |
| Device limit reached | 409 | `{"status": "error", "message": "Device limit reached", "devices": [...]}` |
| Invalid device attestation | 400 | `{"status": "error", "message": "Invalid attestation"}` |
| Device signature mismatch | 401 | `{"status": "error", "message": "Device signature verification failed"}` |
| Invalid FCM registration | 400 | `{"status": "error", "message": "Validation failed", "errors": {...}}` |
| Maintenance mode | 503 | `{"status": "maintenance", "message": "...", "retry_after": 300}` |
| Firebase disabled (push) | — | Task returns silently (no exception raised) |
| Invalid user_id (push) | — | Task logs warning, returns without Firebase call |

All error responses follow the envelope format via #[[file:apps/core/exception_handlers.py]].


## Testing Strategy

### Property-Based Tests (Hypothesis)

Properties suitable for PBT with `hypothesis` (minimum 100 iterations each):
- **Properties 1-3** (deprecation middleware): Generate random version strings and schedules
- **Property 4** (JWT round-trip): Generate random users with varying roles/brands
- **Properties 8-9** (TOTP): Generate random secrets and time offsets
- **Properties 10-12** (brute force): Generate random failure sequences and timing
- **Properties 15-17** (FCM device): Generate random registration sequences
- **Property 19** (semver): Generate random version string pairs
- **Property 22** (pagination): Generate random datasets and page_size values
- **Property 23** (dynamic fields): Generate random field name subsets

Each test tagged:
```python
# Feature: wbs-08-mobile-web-api, Property N: {property_text}
```

### Unit Tests (pytest)

- Token delivery: web vs mobile client type behavior
- MFA enrollment: URI format, backup code generation
- Device trust: attestation validation, signature verification
- Config endpoint: public access, caching behavior
- Maintenance mode exclusions: `/api/v1/config/`, `/health/`

### Integration Tests

- Full login flow: credentials → MFA → token issuance → refresh → logout
- Firebase SDK initialization: env var handling, graceful degradation
- Celery task: mock Firebase, verify dispatch and error handling
- Redis: brute force key TTL, maintenance mode cache

### Test Organization

```
apps/identity/tests/
    test_auth_login.py
    test_auth_refresh.py
    test_auth_mfa.py
    test_auth_device_trust.py
    test_brute_force.py
    test_token_revocation.py
apps/notification/tests/
    test_fcm_device.py
    test_push_task.py
apps/mobile/tests/
    test_config_endpoint.py
    test_mobile_app_config.py
apps/core/tests/
    test_deprecation_middleware.py
    test_maintenance_middleware.py
    test_versioned_serializer.py
    test_dynamic_fields.py
    test_pagination_props.py
```
