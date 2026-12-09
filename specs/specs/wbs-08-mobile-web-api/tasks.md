# Implementation Plan: Mobile API Readiness

## Overview

This plan implements a unified API layer for web and mobile clients across five areas: API versioning & routing, JWT authentication & security, push notifications, mobile lifecycle management, and payload optimization. Tasks are ordered by dependency — models and settings first, then services, middleware, views, and finally integration wiring and tests.

## Tasks

- [x] 1. Project structure, dependencies, and settings
  - [x] 1.1 Add new pip dependencies and create app scaffolding
    - Add `pyotp`, `firebase-admin`, `cryptography` to `requirements.txt`
    - Create `apps/mobile/` app with `__init__.py`, `apps.py`, `models.py`, `views.py`, `serializers.py`, `urls.py`, `admin.py`
    - Create `apps/notification/` app with `__init__.py`, `apps.py`, `models.py`, `views.py`, `serializers.py`, `urls.py`, `admin.py`, `tasks.py`
    - Create `apps/identity/services/` package with `__init__.py`, `brute_force.py`, `token_delivery.py`, `mfa.py`
    - Create `apps/identity/auth_urls.py` for auth endpoint routing
    - _Requirements: 10.1, 11.1, 7.5, 5.1_

  - [x] 1.2 Configure DRF versioning and SIMPLE_JWT settings
    - Add `DEFAULT_VERSIONING_CLASS`, `DEFAULT_VERSION`, `ALLOWED_VERSIONS`, `VERSION_PARAM` to `REST_FRAMEWORK` in `pulse/settings/base.py`
    - Add `SIMPLE_JWT` configuration block (access 15min, refresh 7d, rotate=True, blacklist=True, custom serializers)
    - Add `API_DEPRECATION_SCHEDULE = {}` setting
    - Add `rest_framework_simplejwt.token_blacklist`, `apps.mobile`, `apps.notification` to `INSTALLED_APPS`
    - Add `APIDeprecationMiddleware` and `MaintenanceModeMiddleware` to `MIDDLEWARE`
    - _Requirements: 1.1, 2.1, 2.2, 2.3, 4.1, 4.2_

  - [x] 1.3 Create versioned URL routing module
    - Create `pulse/urls_v1.py` consolidating all app includes under one module
    - Update `pulse/urls.py` to use `path("api/v1/", include("pulse.urls_v1"))` and keep `/health/` outside
    - Ensure existing apps (identity, rbac, intent, core) are included in `urls_v1.py`
    - Include notification, mobile, and auth URL namespaces
    - _Requirements: 1.2, 1.3, 1.5_

- [x] 2. Data models and migrations
  - [x] 2.1 Create FCMDevice model in `apps/notification/models.py`
    - Fields: `user` FK, `brand_account` FK (nullable), `device_id` CharField(255), `fcm_token` CharField(4096), `device_type` choices(ios/android), `is_active` BooleanField
    - Inherit from `BaseModel` (provides id, created_at, updated_at, deleted_at)
    - Add unique_together constraint on `(user, device_id)`
    - Add index on `fcm_token` for token migration lookups
    - _Requirements: 11.1, 11.2_

  - [x] 2.2 Create MobileAppConfig model in `apps/mobile/models.py`
    - Fields: `platform` choices(ios/android) unique, `min_supported_version` CharField(20), `latest_version` CharField(20), `maintenance_mode` BooleanField(default=False), `store_url` URLField(2048, blank=True), `force_update_message` TextField(max_length=500, blank=True), `updated_at` auto_now
    - Use `UUIDModel` + `TimeStampedModel` base (no soft-delete)
    - Add `clean()` method validating semver format and `min <= latest`
    - Add unique constraint on `platform`
    - _Requirements: 13.1, 13.2, 13.3, 13.4_

  - [x] 2.3 Create TrustedDevice model in `apps/identity/models.py`
    - Fields: `user` FK(CASCADE), `device_id` CharField(255), `public_key` TextField, `key_fingerprint` CharField(64), `device_name` CharField(255), `is_active` BooleanField(default=True), `last_used_at` DateTimeField(nullable)
    - Inherit from `BaseModel`
    - Related name: `trusted_devices`
    - _Requirements: 8.1, 8.2_

  - [x] 2.4 Create TOTPDevice model in `apps/identity/models.py`
    - Fields: `user` OneToOneField(CASCADE), `secret` CharField(64), `is_confirmed` BooleanField(default=False), `backup_codes` JSONField, `failed_attempts` IntegerField(default=0), `last_failed_at` DateTimeField(nullable)
    - Inherit from `BaseModel`
    - Related name: `totp_device`
    - _Requirements: 6.2, 6.5_

  - [x] 2.5 Generate and verify migrations
    - Run `python manage.py makemigrations notification mobile identity`
    - Run `python manage.py migrate` to verify migrations apply cleanly
    - _Requirements: all model requirements_

- [x] 3. Checkpoint — Models verified
  - Ensure all migrations apply cleanly, ask the user if questions arise.

- [x] 4. Core mixins and middleware
  - [x] 4.1 Implement VersionedSerializerMixin in `apps/core/mixins.py`
    - Override `get_serializer_class()` to select from `versioned_serializers` dict based on `request.version`
    - Raise `ImproperlyConfigured` if `versioned_serializers` attribute missing
    - Fall back to `serializer_class` if version not in dict
    - _Requirements: 3.1, 3.2, 3.3, 3.4_

  - [x] 4.2 Implement DynamicFieldsMixin in `apps/core/mixins.py`
    - Override `get_serializer()` to inspect `?fields` query param
    - Split on comma, strip whitespace, intersect with serializer fields
    - Remove non-requested fields from serializer instance
    - Return all fields when param absent or empty/whitespace-only
    - _Requirements: 17.1, 17.2, 17.3, 17.4, 17.5, 17.6_

  - [x] 4.3 Implement APIDeprecationMiddleware in `apps/core/middleware.py`
    - Read `API_DEPRECATION_SCHEDULE` from settings
    - Inject `X-API-Deprecated: true` and `X-API-Sunset` headers if version is in schedule
    - No-op if setting is missing/empty or version not in schedule
    - Ensure both headers appear together or neither (invariant)
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5_

  - [x] 4.4 Implement MaintenanceModeMiddleware in `apps/core/middleware.py`
    - Check Redis cache (30s TTL) for maintenance mode status, fallback to DB query
    - Return 503 JSON response for all `/api/` paths when active
    - Exclude `/api/v1/config/` and `/health/` from interception
    - Log warning on Redis cache miss
    - _Requirements: 15.1, 15.2, 15.3, 15.4, 15.5, 15.6_

  - [x]* 4.5 Write property tests for middleware and mixins
    - **Property 1: Deprecation Header Pairing Invariant** — generate random versions and schedules, verify both headers present or neither
    - **Property 2: Deprecated Version Headers Contain Valid ISO Date** — verify X-API-Sunset matches ISO 8601
    - **Property 3: VersionedSerializer Selection** — generate version strings and verify correct serializer returned or fallback
    - **Property 23: Dynamic Field Selection** — generate random field subsets, verify intersection logic
    - **Validates: Requirements 2.1, 2.5, 3.1-3.3, 17.1-17.6**
    - Test files: `apps/core/tests/test_deprecation_middleware.py`, `apps/core/tests/test_versioned_serializer.py`, `apps/core/tests/test_dynamic_fields.py`

- [x] 5. Authentication services
  - [x] 5.1 Implement BruteForceGuard in `apps/identity/services/brute_force.py`
    - Redis key pattern: `bf:username:{username}` and `bf:ip:{ip}`
    - Store JSON with `attempts`, `lockout_level`, `locked_until`
    - Lockout escalation: 60s, 120s, 240s, 480s, 960s (capped)
    - `check_lockout(username, ip)` → returns `(is_locked, retry_after_seconds)`
    - `record_failure(username, ip)` → increments counter, triggers lockout at 5 attempts
    - `reset(username)` → clears failure state on successful login
    - TTL auto-expires keys in Redis
    - Log security events on lockout
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5, 7.6_

  - [x] 5.2 Implement TokenDelivery service in `apps/identity/services/token_delivery.py`
    - Inspect `X-Client-Type` header (default: `web`)
    - Web: set refresh token as HttpOnly/Secure/SameSite=Strict cookie (Path=/api/v1/auth/, Max-Age=7d), return access token in body
    - Mobile: return both tokens in JSON body
    - Validate delivery method consistency (web must use cookies for refresh)
    - Return 400 if web client sends refresh token in body
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 5.6_

  - [x] 5.3 Implement TOTP service logic in `apps/identity/services/mfa.py`
    - Generate 160-bit secret (base32-encoded) using `pyotp`
    - Build `otpauth://` URI with 30s time step, 6-digit codes
    - Verify codes with ±1 time step tolerance
    - Generate 10 backup codes (8 alphanumeric chars each), store hashed
    - Track failed attempts, enforce 5-attempt lockout (15min window, 5min cooldown)
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5, 6.6_

  - [x]* 5.4 Write property tests for authentication services
    - **Property 10: Brute Force Exponential Lockout** — generate failure sequences, verify escalation schedule
    - **Property 11: Locked Accounts Reject All Attempts** — verify locked identifiers reject even valid creds
    - **Property 12: Successful Login Resets Lockout State** — verify reset after successful login
    - **Property 8: TOTP Validation Window** — generate secrets and time offsets, verify ±1 step acceptance
    - **Property 9: Backup Codes Format and Single-Use** — verify 10 codes, 8 chars, single-use
    - **Validates: Requirements 7.1-7.4, 6.3-6.5**
    - Test files: `apps/identity/tests/test_brute_force.py`, `apps/identity/tests/test_auth_mfa.py`

- [x] 6. Authentication views and serializers
  - [x] 6.1 Implement custom JWT serializers in `apps/identity/serializers.py`
    - `PulseTokenObtainSerializer` — adds `user_id`, `role`, `brand_account_id` claims to access token
    - `PulseTokenRefreshSerializer` — handles platform-aware refresh (cookie vs body)
    - `LoginSerializer` — validates credentials, integrates BruteForceGuard check
    - `MFAEnrollSerializer` — returns `otpauth://` URI and backup codes
    - `MFAVerifySerializer` — validates TOTP code or backup code
    - `DeviceTrustSerializer` — validates device attestation payload
    - `DeviceRegisterSerializer` — validates FCM device registration fields
    - _Requirements: 4.5, 5.1-5.5, 6.1-6.4, 8.1, 11.3_

  - [x] 6.2 Implement LoginAPIView in `apps/identity/views.py`
    - POST `/api/v1/auth/login/` — credential validation with BruteForceGuard
    - If user role is brand/admin: return `{mfa_required: true, mfa_token}` without issuing tokens
    - If consumer: issue tokens directly via TokenDelivery service
    - Reset brute force on success
    - _Requirements: 6.1, 7.1-7.4_

  - [x] 6.3 Implement TokenRefreshAPIView in `apps/identity/views.py`
    - POST `/api/v1/auth/refresh/` — read refresh token from cookie (web) or body (mobile)
    - Validate delivery method consistency
    - Detect token reuse (compromise detection) → revoke family, return 401
    - Issue new token pair via TokenDelivery
    - _Requirements: 4.3, 4.4, 5.3, 5.4, 5.5_

  - [x] 6.4 Implement LogoutAPIView in `apps/identity/views.py`
    - POST `/api/v1/auth/logout/` — blacklist current refresh token
    - Return success response
    - _Requirements: 9.1_

  - [x] 6.5 Implement MFAEnrollAPIView and MFAVerifyAPIView in `apps/identity/views.py`
    - POST `/api/v1/auth/mfa/enroll/` — generate TOTP secret + backup codes (JWT required)
    - POST `/api/v1/auth/mfa/verify/` — verify code, complete auth, issue tokens (mfa_token required)
    - Enforce 5-attempt rate limit with 429 + Retry-After
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5, 6.6_

  - [x] 6.6 Implement DeviceTrustAPIView in `apps/identity/views.py`
    - POST `/api/v1/auth/device-trust/` — register trusted device, issue 30-day Device_Trust_Token
    - DELETE `/api/v1/auth/device-trust/{device_id}/` — deregister device, revoke token
    - Enforce 5-device limit (409 if exceeded)
    - Verify device signature on refresh requests
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.7_

  - [x] 6.7 Implement token revocation signals in `apps/identity/signals.py`
    - On password change: revoke all refresh tokens + deactivate trusted devices
    - On permission downgrade (role change, group removal): revoke all tokens + deactivate trusted devices
    - Use `post_save` signal on User for password changes
    - _Requirements: 9.2, 9.3, 9.6_

  - [x]* 6.8 Write property tests for JWT lifecycle
    - **Property 4: JWT Claims Preserved Across Refresh** — generate users with varying roles/brands, verify claim round-trip
    - **Property 5: Token Family Revocation on Replay** — generate token chains, verify reuse revokes family
    - **Property 6: JWT Access Token Contains Required Claims** — verify user_id, role, brand_account_id present
    - **Property 7: MFA Required for Brand/Admin Users** — verify mfa_required=true for brand/admin roles
    - **Property 13: Token Revocation on Security Events** — verify password change/downgrade revokes all
    - **Property 14: Revoked Token Rejection Is Idempotent** — verify repeated attempts always return 401
    - **Validates: Requirements 4.4-4.6, 6.1, 9.2, 9.3, 9.5**
    - Test files: `apps/identity/tests/test_auth_login.py`, `apps/identity/tests/test_auth_refresh.py`, `apps/identity/tests/test_token_revocation.py`

- [x] 7. Checkpoint — Auth services verified
  - Ensure all tests pass, ask the user if questions arise.

- [x] 8. Push notification system
  - [x] 8.1 Implement Firebase initialization in `apps/notification/apps.py`
    - Initialize Firebase Admin SDK in `NotificationConfig.ready()`
    - Read `GOOGLE_APPLICATION_CREDENTIALS` env var
    - Log warning and set `_push_enabled = False` if credentials missing/invalid
    - Skip init if Firebase app already exists
    - Graceful degradation — never crash on init failure
    - _Requirements: 10.1, 10.2, 10.3, 10.4_

  - [x] 8.2 Implement DeviceRegisterAPIView in `apps/notification/views.py`
    - POST `/api/v1/devices/register/` — JWT required
    - Upsert logic: update existing device_id record, or create new
    - Token migration: deactivate previous owner if fcm_token already registered to another user
    - Populate `brand_account` from user's org context
    - Return 201 (created) or 200 (updated)
    - _Requirements: 11.3, 11.4, 11.5, 11.6, 11.7_

  - [x] 8.3 Implement send_push_notification Celery task in `apps/notification/tasks.py`
    - Use `RetryableTask` base class, route to `notifications` queue
    - Validate inputs (title ≤100, body ≤1024, data ≤10 keys)
    - Skip if user not found, no active devices, or Firebase disabled
    - Dispatch to all active FCMDevice records via `messaging.send()`
    - Mark device `is_active=False` on `InvalidRegistration`/`NotRegistered`
    - Retry 3x with exponential backoff (60s, 120s, 240s) on transient errors
    - Falls through to DLQ via `RetryableTask.on_failure`
    - _Requirements: 12.1, 12.2, 12.3, 12.4, 12.5, 12.6, 12.7_

  - [x]* 8.4 Write property tests for push notification system
    - **Property 15: FCM Device Registration Upsert** — generate registration sequences, verify no duplicates
    - **Property 16: FCM Token Migration Deactivates Previous Owner** — verify previous owner deactivated
    - **Property 17: Active Device Count Invariant** — verify count equals unique active device_ids
    - **Property 18: Push Notification Dispatch Count** — verify N devices → N Firebase calls
    - **Validates: Requirements 11.4, 11.5, 11.8, 12.1**
    - Test files: `apps/notification/tests/test_fcm_device.py`, `apps/notification/tests/test_push_task.py`

- [x] 9. Mobile lifecycle system
  - [x] 9.1 Implement MobileConfigAPIView in `apps/mobile/views.py`
    - GET `/api/v1/config/` — public endpoint (AllowAny)
    - Return all MobileAppConfig records in `platform_configs` array
    - If `X-App-Version` and `X-App-Platform` headers present and matching config exists, include `update_required` boolean
    - Cache response for 60 seconds
    - Omit `update_required` if headers missing or platform not found
    - _Requirements: 14.1, 14.2, 14.3, 14.4, 14.5_

  - [x] 9.2 Implement MobileAppConfig admin registration in `apps/mobile/admin.py`
    - Register MobileAppConfig with Django admin
    - Display platform, versions, maintenance_mode, store_url
    - _Requirements: 13.1_

  - [x]* 9.3 Write property tests for mobile lifecycle
    - **Property 19: Semver Validation and Ordering** — generate random version pairs, verify clean() accepts iff valid format AND min ≤ latest
    - **Property 20: Config Endpoint update_required Correctness** — generate version/platform combos, verify update_required logic
    - **Property 21: Maintenance Mode Blocks All API Requests** — generate paths, verify 503 for /api/ (excluding config and health)
    - **Validates: Requirements 13.3-13.5, 14.3, 15.1**
    - Test files: `apps/mobile/tests/test_mobile_app_config.py`, `apps/mobile/tests/test_config_endpoint.py`, `apps/core/tests/test_maintenance_middleware.py`

- [x] 10. Checkpoint — All features implemented
  - Ensure all tests pass, ask the user if questions arise.

- [x] 11. Integration wiring and URL registration
  - [x] 11.1 Wire auth URLs in `apps/identity/auth_urls.py`
    - Register login, refresh, logout, mfa/enroll, mfa/verify, device-trust endpoints
    - Include in `pulse/urls_v1.py` under `auth/` prefix
    - _Requirements: 1.2, 1.5_

  - [x] 11.2 Wire notification URLs in `apps/notification/urls.py`
    - Register device registration endpoint at `register/`
    - Include in `pulse/urls_v1.py` under `devices/` prefix
    - _Requirements: 11.3_

  - [x] 11.3 Wire mobile URLs in `apps/mobile/urls.py`
    - Register config endpoint at root
    - Include in `pulse/urls_v1.py` under `config/` prefix
    - _Requirements: 14.1_

  - [x] 11.4 Add Celery task routing for notifications queue
    - Add `"notification.tasks.*": {"queue": "notifications"}` to `CELERY_TASK_ROUTES` in settings
    - _Requirements: 12.4_

- [x] 12. Payload optimization verification
  - [x] 12.1 Verify EnvelopePagination configuration
    - Confirm `DEFAULT_PAGINATION_CLASS` points to `apps.core.pagination.EnvelopePagination`
    - Confirm `PAGE_SIZE = 25` in DRF settings
    - Verify `page_size_query_param = "page_size"` and `max_page_size = 100` in EnvelopePagination
    - _Requirements: 16.1, 16.2, 16.3, 16.4_

  - [x]* 12.2 Write property test for pagination
    - **Property 22: Pagination Response Size Invariant** — generate datasets and page_size values, verify response size ≤ min(P, D)
    - **Validates: Requirements 16.3, 16.4, 16.5**
    - Test file: `apps/core/tests/test_pagination_props.py`

- [x] 13. Final checkpoint — Full integration verification
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for faster MVP
- Each task references specific requirements for traceability
- Checkpoints ensure incremental validation
- Property tests validate universal correctness properties (23 properties from design)
- Unit tests validate specific examples and edge cases
- The project uses `BaseModel` with soft-delete for FCMDevice, TrustedDevice, TOTPDevice
- `MobileAppConfig` uses `UUIDModel` + `TimeStampedModel` (no soft-delete needed)
- Organization scoping applies to FCMDevice via `brand_account` FK
- All existing utilities in `apps/core/` should be reused (pagination, exception handlers, middleware patterns)
- Firebase SDK initialization is graceful — push disabled if credentials unavailable

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2", "1.3"] },
    { "id": 2, "tasks": ["2.1", "2.2", "2.3", "2.4"] },
    { "id": 3, "tasks": ["2.5"] },
    { "id": 4, "tasks": ["4.1", "4.2", "4.3", "4.4"] },
    { "id": 5, "tasks": ["4.5", "5.1", "5.2", "5.3"] },
    { "id": 6, "tasks": ["5.4", "6.1"] },
    { "id": 7, "tasks": ["6.2", "6.3", "6.4", "6.5", "6.6", "6.7"] },
    { "id": 8, "tasks": ["6.8", "8.1"] },
    { "id": 9, "tasks": ["8.2", "8.3"] },
    { "id": 10, "tasks": ["8.4", "9.1", "9.2"] },
    { "id": 11, "tasks": ["9.3", "11.1", "11.2", "11.3", "11.4"] },
    { "id": 12, "tasks": ["12.1", "12.2"] }
  ]
}
```
