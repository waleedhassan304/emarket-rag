# Requirements Document

## Introduction

**Feature:** Mobile API Readiness
**Spec ID:** wbs-08-mobile-web-api
**Date:** 2025-01-28
**Status:** Draft

Configure a unified Django REST Framework API that serves both web applications and mobile apps seamlessly. This feature covers formal API versioning with DRF URLPathVersioning, JWT authentication with token rotation and replay protection, push notification device registries via Firebase Cloud Messaging, mobile app lifecycle management (forced updates, maintenance mode), and mobile payload optimization (cursor pagination, dynamic field selection). The system must support distinct but unified security patterns for web (HttpOnly cookies) and mobile (JSON payload) token delivery.

## Affected Services

- `pulse` (root URL configuration, settings)
- `apps/core` (middleware, pagination — already has `EnvelopePagination`)
- `apps/identity` (auth endpoints, JWT configuration, MFA, brute force protection)
- `apps/notification` (push notification device registry, FCM integration, Celery push task)
- New app or module for mobile lifecycle configuration

## Glossary

- **API_Router**: The DRF URL routing system configured with `URLPathVersioning` under `/api/v1/`, `/api/v2/`, etc.
- **Deprecation_Middleware**: Middleware that injects `X-API-Deprecated` and `X-API-Sunset` response headers when a request hits a versioned API endpoint scheduled for retirement
- **JWT_Provider**: The `djangorestframework-simplejwt` library already configured as `DEFAULT_AUTHENTICATION_CLASSES` in DRF settings
- **Access_Token**: A short-lived JWT (15-minute lifetime) used for API request authorization
- **Refresh_Token**: A longer-lived JWT (7-day lifetime) used to obtain new access tokens without re-authentication
- **Token_Family**: A chain of refresh tokens originating from a single authentication event, used for compromise detection
- **Compromise_Detection**: Logic that revokes an entire Token_Family when a previously-used refresh token is presented again
- **FCMDevice**: A Django model representing a mobile device registered for push notifications, linking a user to their Firebase Cloud Messaging token
- **MobileAppConfig**: A Django model storing per-platform mobile app version requirements, store URLs, and maintenance mode flags
- **Maintenance_Mode_Middleware**: Middleware that intercepts all API requests and returns HTTP 503 when global or per-platform maintenance mode is enabled
- **Dynamic_Field_Mixin**: A serializer mixin that allows clients to specify `?fields=id,name` query parameters to reduce JSON payload size
- **Device_Trust_Token**: A hardware-bound long-lived refresh token issued after biometric verification on a trusted mobile device
- **TOTP**: Time-based One-Time Password algorithm used for multi-factor authentication
- **Brute_Force_Guard**: A mechanism that locks authentication attempts after 5 consecutive failures with exponential backoff

## User Stories

- As a mobile developer, I want versioned API endpoints, so that breaking changes do not crash older app versions still in the field
- As a mobile developer, I want JWT tokens delivered in JSON payloads, so that the mobile app can store them securely in the device Keychain/Keystore
- As a web developer, I want JWT refresh tokens stored in HttpOnly Secure cookies, so that XSS attacks cannot steal authentication tokens
- As a platform admin, I want MFA (TOTP) required for admin-level actions, so that compromised passwords alone cannot grant admin access
- As a mobile user, I want to register my device for push notifications, so that I receive timely alerts on my phone
- As a platform operator, I want to force-update outdated mobile apps, so that deprecated API versions can be sunset safely
- As a platform operator, I want maintenance mode that returns 503 to mobile clients, so that planned downtime is communicated gracefully
- As a mobile developer, I want to request only the fields I need from API responses, so that cellular data usage is minimized

## Requirements

### Requirement 1: API Versioning Configuration

**User Story:** As a mobile developer, I want versioned API endpoints, so that breaking changes do not crash older app versions still in the field.

#### Acceptance Criteria

1. THE API_Router SHALL configure `DEFAULT_VERSIONING_CLASS` as `rest_framework.versioning.URLPathVersioning` in DRF settings with `DEFAULT_VERSION` set to `v1`, `ALLOWED_VERSIONS` containing at minimum `v1`, and `VERSION_PARAM` set to `version`
2. THE API_Router SHALL namespace all existing app URL patterns under `/api/v1/` so that each previously accessible path is available at its original relative path beneath the `/api/v1/` prefix
3. THE API_Router SHALL keep infrastructure endpoints (`/health/`, `/health/live`, `/health/ready`) outside the versioned `/api/` namespace so they remain accessible without a version prefix
4. WHEN a request targets an API version not in `ALLOWED_VERSIONS`, THE API_Router SHALL return HTTP 404 with a JSON response body containing `status` and `message` fields, where `message` indicates the requested version is not supported
5. THE API_Router SHALL organize versioned URL configuration using separate `include()` entries per version (e.g., `path("api/v1/", include("pulse.urls_v1"))`) so that adding a future version requires only a new `include()` entry and a new URL module without modifying the v1 URL module

### Requirement 2: API Deprecation Headers

**User Story:** As a mobile developer, I want deprecation warnings in response headers, so that the app can alert users before an API version is removed.

#### Acceptance Criteria

1. IF the requested API version is present in the `API_DEPRECATION_SCHEDULE` setting, THEN THE Deprecation_Middleware SHALL inject an `X-API-Deprecated: true` response header and an `X-API-Sunset` response header containing the sunset date as an ISO 8601 date string in `YYYY-MM-DD` format
2. WHEN the requested API version is not present in the `API_DEPRECATION_SCHEDULE` setting, THE Deprecation_Middleware SHALL not inject `X-API-Deprecated` or `X-API-Sunset` headers into the response
3. THE Deprecation_Middleware SHALL read deprecation configuration from a Django setting (`API_DEPRECATION_SCHEDULE`) mapping version strings to sunset date strings
4. IF the `API_DEPRECATION_SCHEDULE` setting is not defined or is empty, THEN THE Deprecation_Middleware SHALL process requests without injecting deprecation headers and without raising an error
5. FOR ALL API requests processed by Deprecation_Middleware, either both `X-API-Deprecated` and `X-API-Sunset` headers are present or neither is present (invariant property)

### Requirement 3: Version-Specific Serializers

**User Story:** As a mobile developer, I want the API to serve different response shapes per version, so that older clients continue to work while newer clients get improved payloads.

#### Acceptance Criteria

1. THE API_Router SHALL provide a base `VersionedSerializer` mixin that selects the appropriate serializer class based on `request.version` by reading a `versioned_serializers` dictionary attribute on the view, mapping version strings to serializer classes
2. WHEN a view uses the `VersionedSerializer` mixin and the request version is `v1`, THE view SHALL use the serializer class mapped to the key `v1` in the `versioned_serializers` dictionary
3. WHEN a view uses the `VersionedSerializer` mixin and the request version is not present as a key in the `versioned_serializers` dictionary, THE view SHALL fall back to the view's `serializer_class` attribute
4. IF a view uses the `VersionedSerializer` mixin but does not define a `versioned_serializers` dictionary attribute, THEN THE view SHALL raise a configuration error during class initialization indicating the missing attribute
5. FOR ALL valid version strings in ALLOWED_VERSIONS, requesting the same resource with different versions SHALL return responses that are each valid JSON conforming to their respective serializer schema (metamorphic property)

### Requirement 4: JWT Token Lifecycle

**User Story:** As a security engineer, I want short-lived access tokens with rotating refresh tokens, so that stolen tokens have limited blast radius.

#### Acceptance Criteria

1. THE JWT_Provider SHALL configure `ACCESS_TOKEN_LIFETIME` to 15 minutes and `REFRESH_TOKEN_LIFETIME` to 7 days via `SIMPLE_JWT` settings
2. THE JWT_Provider SHALL enable `ROTATE_REFRESH_TOKENS` so that each refresh request issues a new refresh token
3. THE JWT_Provider SHALL enable `BLACKLIST_AFTER_ROTATION` so that the previous refresh token is invalidated within the same request-response cycle as the rotation
4. WHEN a previously-blacklisted refresh token is presented for refresh, THE JWT_Provider SHALL revoke all tokens in the same Token_Family, return HTTP 401 with a structured error response indicating token reuse was detected, and reject the refresh request without issuing new tokens
5. THE JWT_Provider SHALL include `user_id`, `role`, and `brand_account_id` as custom claims in the Access_Token payload, where `brand_account_id` SHALL be set to null if the user is not associated with a BrandAccount
6. FOR ALL valid refresh operations, the new Access_Token SHALL contain the same `user_id`, `role`, and `brand_account_id` claims as the original token (round-trip property)

### Requirement 5: Secure Token Delivery

**User Story:** As a security engineer, I want platform-appropriate token storage, so that tokens are protected against XSS on web and stored securely on mobile.

#### Acceptance Criteria

1. WHEN a web client authenticates (identified by `X-Client-Type: web` header or absence of `X-Client-Type`), THE auth endpoint SHALL set the Refresh_Token as an `HttpOnly`, `Secure`, `SameSite=Strict` cookie with `Path` restricted to `/api/v1/auth/` and `Max-Age` equal to the configured Refresh_Token lifetime (7 days), and return only the Access_Token in the JSON response body
2. WHEN a mobile client authenticates (identified by `X-Client-Type: mobile` header), THE auth endpoint SHALL return both Access_Token and Refresh_Token in the JSON response body without setting cookies
3. WHEN a web client sends a refresh request, THE auth endpoint SHALL read the Refresh_Token from the HttpOnly cookie rather than the request body
4. WHEN a mobile client sends a refresh request, THE auth endpoint SHALL read the Refresh_Token from the JSON request body
5. IF a request includes `X-Client-Type: web` but supplies the Refresh_Token in the request body instead of the cookie, THEN THE auth endpoint SHALL return HTTP 400 with an error response indicating mismatched token delivery method and SHALL NOT issue new tokens
6. IF the `X-Client-Type` header contains a value other than `web` or `mobile`, THEN THE auth endpoint SHALL treat the request as a web client (default behavior per criterion 1)

### Requirement 6: Multi-Factor Authentication

**User Story:** As a platform admin, I want TOTP-based MFA, so that admin accounts are protected even if passwords are compromised.

#### Acceptance Criteria

1. WHEN a user with role `brand` or `admin` authenticates successfully with credentials, THE auth endpoint SHALL return HTTP 200 with a JSON response containing `mfa_required: true`, a short-lived `mfa_token` (valid for 5 minutes), and the available MFA methods, without issuing Access_Token or Refresh_Token
2. THE MFA system SHALL provide an endpoint to enroll a user in TOTP by generating a 160-bit shared secret and returning an `otpauth://` URI suitable for authenticator apps with a 30-second time step and 6-digit code length
3. WHEN a valid 6-digit TOTP code is submitted that matches the current or immediately adjacent 30-second time step (±1 step tolerance), THE auth endpoint SHALL complete authentication and issue Access_Token and Refresh_Token
4. IF an invalid TOTP code is submitted, THEN THE auth endpoint SHALL return HTTP 401 with a structured error indicating the code is invalid and SHALL NOT issue tokens
5. THE MFA system SHALL generate exactly 10 single-use backup codes of 8 alphanumeric characters each during enrollment, and WHEN a backup code is used successfully for authentication, THE system SHALL invalidate that code permanently
6. IF 5 consecutive invalid TOTP verification attempts occur for the same user within a 15-minute window, THEN THE MFA system SHALL reject further TOTP attempts for that user for 5 minutes and return HTTP 429 with a `Retry-After` header

### Requirement 7: Brute Force Protection

**User Story:** As a security engineer, I want login throttling, so that automated credential-stuffing attacks are mitigated.

#### Acceptance Criteria

1. WHEN 5 consecutive failed login attempts occur for the same username within a 15-minute window, THE Brute_Force_Guard SHALL lock that username for a duration based on the lockout escalation level: 1 minute for the 1st lockout, 2 minutes for the 2nd, 4 minutes for the 3rd, 8 minutes for the 4th, and 16 minutes for the 5th and all subsequent lockouts
2. WHEN 5 consecutive failed login attempts occur from the same IP address within a 15-minute window regardless of username, THE Brute_Force_Guard SHALL lock that IP address using the same escalation schedule as username lockouts
3. WHILE an account or IP is locked, THE auth endpoint SHALL reject all login attempts (including those with valid credentials) and return HTTP 429 with a `Retry-After` header indicating the number of seconds remaining until unlock
4. WHEN a successful login occurs after a lockout expires, THE Brute_Force_Guard SHALL reset the failure counter and the lockout escalation level for that username back to zero
5. THE Brute_Force_Guard SHALL store lockout state in Redis with a TTL equal to the current lockout duration so that locks auto-expire without manual cleanup
6. IF an account or IP is locked due to brute force, THEN THE Brute_Force_Guard SHALL log a security event including the username, IP address, attempt count, and current lockout duration in seconds

### Requirement 8: Biometric Device Trust

**User Story:** As a mobile user, I want to use biometrics to stay logged in, so that I do not need to re-enter my password every 7 days.

#### Acceptance Criteria

1. THE auth system SHALL provide a `/api/v1/auth/device-trust/` endpoint that accepts POST requests with a device attestation payload containing a hardware-bound public key and a device identifier (maximum 255 characters)
2. WHEN a valid device attestation is submitted by an authenticated user, THE endpoint SHALL issue a Device_Trust_Token with a 30-day lifetime explicitly bound to the device's public key fingerprint, and return HTTP 201 with the token in the JSON response body
3. WHEN a Device_Trust_Token is used for refresh, THE auth system SHALL verify that the request includes a signature from the registered device private key
4. IF the device signature verification fails, THEN THE auth system SHALL return HTTP 401 with a structured error response indicating signature mismatch, and revoke the Device_Trust_Token
5. IF a user attempts to register a 6th trusted device while already having 5 registered devices, THEN THE auth system SHALL return HTTP 409 with a structured error response indicating the device limit has been reached and listing the currently registered device identifiers
6. IF the device attestation payload is malformed or fails platform verification, THEN THE auth system SHALL return HTTP 400 with a structured error response indicating the attestation is invalid without issuing a Device_Trust_Token
7. THE auth system SHALL provide a DELETE `/api/v1/auth/device-trust/{device_id}/` endpoint that allows an authenticated user to deregister one of their trusted devices and revoke the associated Device_Trust_Token

### Requirement 9: Token Revocation

**User Story:** As a security engineer, I want comprehensive token revocation, so that compromised or stale sessions are terminated immediately.

#### Acceptance Criteria

1. WHEN a user logs out, THE auth endpoint SHALL add the current Refresh_Token to the blacklist database and return a success response confirming the session has been terminated
2. WHEN a user changes their password, THE auth system SHALL revoke all active Refresh_Tokens and Device_Trust_Tokens for that user
3. WHEN a user's permissions are downgraded (role change from admin to consumer, or removal from a Django Group), THE auth system SHALL revoke all active Refresh_Tokens and Device_Trust_Tokens for that user
4. THE blacklist database SHALL use the `rest_framework_simplejwt.token_blacklist` app for token invalidation
5. IF a revoked Refresh_Token is presented for a refresh attempt, THEN THE auth endpoint SHALL return HTTP 401 with a structured error response indicating the token has been revoked, regardless of how many times the attempt is repeated (idempotence property)
6. WHEN tokens are revoked for a user, THE auth system SHALL allow already-issued Access_Tokens to remain valid until their natural 15-minute expiry without attempting stateless token invalidation

### Requirement 10: FCM Integration

**User Story:** As a platform operator, I want Firebase Cloud Messaging configured, so that the backend can deliver push notifications to mobile devices.

#### Acceptance Criteria

1. THE notification system SHALL initialize the Firebase Admin SDK using a service account JSON path read from the `GOOGLE_APPLICATION_CREDENTIALS` environment variable
2. IF the `GOOGLE_APPLICATION_CREDENTIALS` environment variable is not set, the file does not exist, or the file contains invalid JSON, THEN THE notification system SHALL log a warning indicating the reason for failure and set an internal flag marking push notification functionality as disabled, without crashing the application
3. THE notification system SHALL initialize Firebase exactly once on application startup (via Django `AppConfig.ready()`), skip initialization if a Firebase app instance already exists, and reuse the same Firebase app instance for all subsequent operations
4. IF a push notification operation is attempted while push notification functionality is disabled, THEN THE notification system SHALL skip the send operation and return immediately without raising an exception

### Requirement 11: Push Notification Device Registry

**User Story:** As a mobile user, I want to register my device for push notifications, so that I receive timely alerts on my phone.

#### Acceptance Criteria

1. THE FCMDevice model SHALL contain fields: `user` (FK to User), `device_id` (unique hardware identifier, max 255 characters), `fcm_token` (the Firebase registration token, max 4096 characters), `device_type` (choices: `ios`, `android`), `is_active` (boolean, default True), `created_at`, and `updated_at`
2. THE FCMDevice model SHALL be scoped to the user's organization via the BrandAccount relationship
3. THE device registration endpoint at `/api/v1/devices/register/` SHALL accept POST requests with `device_id`, `fcm_token`, and `device_type`, and SHALL return HTTP 201 with the created or updated device record on success
4. WHEN a registration request contains a `device_id` that already exists for the user, THE endpoint SHALL update the existing record's `fcm_token` and `device_type` rather than creating a duplicate, and SHALL return HTTP 200 with the updated record
5. WHEN a registration request contains an `fcm_token` that is already registered to a different user, THE endpoint SHALL deactivate the previous registration and create a new one for the requesting user
6. THE device registration endpoint SHALL require authentication via JWT
7. IF a registration request is missing any required field (`device_id`, `fcm_token`, or `device_type`) or contains a `device_type` value other than `ios` or `android`, THEN THE endpoint SHALL return HTTP 400 with a structured error response indicating the validation failure
8. FOR ALL device registrations, the count of active FCMDevice records for a user SHALL equal the count of unique active device_ids registered by that user (invariant property)

### Requirement 12: Async Push Notification Task

**User Story:** As a platform operator, I want push notifications sent asynchronously, so that API response times are not blocked by external Firebase calls.

#### Acceptance Criteria

1. THE notification system SHALL provide a Celery task `send_push_notification(user_id, title, body, data)` that dispatches push notifications to all active FCMDevice records for the specified user, where `title` is limited to 100 characters, `body` to 1024 characters, and `data` to a flat dictionary with a maximum of 10 keys
2. WHEN the Firebase SDK returns an `InvalidRegistration` or `NotRegistered` error for a device, THE task SHALL mark that FCMDevice as `is_active=False` and continue dispatching to the remaining devices
3. IF no active FCMDevice records exist for the user, THEN THE task SHALL return immediately without calling Firebase
4. THE task SHALL be routed to the `notifications` Celery queue
5. IF the Firebase API call fails with a transient error (network timeout, HTTP 5xx from Firebase, or `Unavailable` error), THEN THE task SHALL retry up to 3 times with exponential backoff (60s, 120s, 240s)
6. IF all retry attempts are exhausted for a transient error, THEN THE task SHALL log the failure and persist the failed task to the dead-letter queue via the RetryableTask base class
7. IF the specified `user_id` does not correspond to an existing user, THEN THE task SHALL log a warning and return without calling Firebase

### Requirement 13: Mobile App Config Model

**User Story:** As a platform operator, I want to define minimum supported app versions, so that outdated clients are prompted or forced to update.

#### Acceptance Criteria

1. THE MobileAppConfig model SHALL contain fields: `platform` (choices: `ios`, `android`, required), `min_supported_version` (string, max 20 characters, required), `latest_version` (string, max 20 characters, required), `maintenance_mode` (boolean, default False), `store_url` (URL, max 2048 characters, optional/blank allowed), `force_update_message` (text, max 500 characters, optional/blank allowed), and `updated_at` (auto-set on save)
2. THE MobileAppConfig model SHALL enforce a unique constraint on the `platform` field (one config record per platform)
3. THE MobileAppConfig model SHALL validate that `min_supported_version` and `latest_version` each conform to semantic versioning format MAJOR.MINOR.PATCH where each segment is a non-negative integer, and SHALL validate that `min_supported_version` is less than or equal to `latest_version` using numeric comparison of major, then minor, then patch segments
4. IF a MobileAppConfig record is saved with `min_supported_version` greater than `latest_version` or with a version string not matching MAJOR.MINOR.PATCH format, THEN THE MobileAppConfig model SHALL reject the save and return a validation error indicating the constraint that was violated
5. FOR ALL valid MobileAppConfig records, `min_supported_version` SHALL be less than or equal to `latest_version` (invariant property)

### Requirement 14: Mobile Config Endpoint

**User Story:** As a mobile developer, I want a public config endpoint, so that the app can check version requirements and maintenance status on startup.

#### Acceptance Criteria

1. THE config endpoint at `GET /api/v1/config/` SHALL be publicly accessible without authentication
2. THE config endpoint SHALL return a JSON response containing `platform_configs` (array of all MobileAppConfig records), each including `platform`, `min_supported_version`, `latest_version`, `maintenance_mode`, `store_url`, and `force_update_message`; if no MobileAppConfig records exist, `platform_configs` SHALL be an empty array
3. WHEN a client sends both a valid `X-App-Version` header (semantic version string) and a valid `X-App-Platform` header (value matching a configured platform: `ios` or `android`), THE config endpoint SHALL include an `update_required` boolean field indicating whether the client version is below the `min_supported_version` for that platform using semantic version comparison
4. IF the `X-App-Version` header or `X-App-Platform` header is missing, or if `X-App-Platform` does not match any existing MobileAppConfig record, THEN THE config endpoint SHALL omit the `update_required` field from the response without returning an error
5. THE config endpoint response SHALL be cached for 60 seconds to minimize database queries from high-frequency mobile app startup checks

### Requirement 15: Maintenance Mode Middleware

**User Story:** As a platform operator, I want maintenance mode to block API access gracefully, so that clients display appropriate messaging during planned downtime.

#### Acceptance Criteria

1. WHILE any MobileAppConfig record has `maintenance_mode` set to True, THE Maintenance_Mode_Middleware SHALL intercept all API requests under `/api/` and return HTTP 503 with a JSON body containing `status` (string value "maintenance"), `message` (string value "Service is temporarily unavailable for scheduled maintenance"), and `retry_after` (integer representing seconds, defaulting to 300)
2. THE Maintenance_Mode_Middleware SHALL exclude the `/api/v1/config/` endpoint from interception so that clients can still check maintenance status
3. THE Maintenance_Mode_Middleware SHALL exclude the `/health/` endpoints from interception so that monitoring systems continue to function
4. THE Maintenance_Mode_Middleware SHALL cache the maintenance mode status in Redis with a 30-second TTL to avoid database queries on every request
5. WHEN maintenance mode is disabled (no MobileAppConfig record has `maintenance_mode` set to True), THE Maintenance_Mode_Middleware SHALL allow all requests through without modification
6. IF the Redis cache is unavailable when checking maintenance mode status, THEN THE Maintenance_Mode_Middleware SHALL fall back to querying the database directly and SHALL log a warning indicating the cache read failure

### Requirement 16: Global Pagination

**User Story:** As a mobile developer, I want all list endpoints paginated by default, so that large datasets do not overwhelm mobile devices on slow connections.

#### Acceptance Criteria

1. THE API SHALL enforce `CursorPagination` as the default pagination class for all list endpoints by setting `DEFAULT_PAGINATION_CLASS` to `apps.core.pagination.EnvelopePagination` and `PAGE_SIZE` to 25 in the DRF settings
2. THE `EnvelopePagination` class SHALL configure `page_size` to 25, `max_page_size` to 100, and `page_size_query_param` to `page_size`
3. WHEN a client provides a `page_size` query parameter with an integer value between 1 and 100 inclusive, THE pagination SHALL return at most that number of items in the `data` array
4. IF a client provides a `page_size` query parameter with a value less than 1 or greater than 100 or a non-integer value, THEN THE API SHALL clamp the value to the nearest valid bound (1 or 100) for out-of-range integers, or fall back to the default page size of 25 for non-integer values
5. FOR ALL paginated list responses, the number of items in the `data` array SHALL be less than or equal to the effective `page_size` (invariant property)

### Requirement 17: Dynamic Field Selection

**User Story:** As a mobile developer, I want to request only specific fields in API responses, so that payload sizes are reduced over cellular networks.

#### Acceptance Criteria

1. THE Dynamic_Field_Mixin SHALL accept a `fields` query parameter containing a comma-separated list of field names, where each field name is trimmed of leading and trailing whitespace before processing
2. WHEN the `fields` query parameter is present and contains at least one non-empty field name after trimming, THE serializer SHALL include only the specified fields that exist in the serializer's defined field set, excluding all others
3. WHEN the `fields` query parameter is absent, THE serializer SHALL return all fields as defined in the serializer class
4. IF the `fields` query parameter contains only field names not defined in the serializer (empty intersection), THEN THE Dynamic_Field_Mixin SHALL return an empty object with no fields rather than falling back to the full field set
5. IF the `fields` query parameter is present but empty or contains only whitespace (e.g., `?fields=` or `?fields=  `), THEN THE serializer SHALL return all fields as defined in the serializer class
6. IF the `fields` query parameter contains a field name not defined in the serializer alongside valid field names, THEN THE Dynamic_Field_Mixin SHALL ignore the invalid field name and return only the valid requested fields without raising an error

## Scope

### In Scope

- DRF URLPathVersioning configuration and `SIMPLE_JWT` settings
- API deprecation header middleware
- Version-specific serializer mixin pattern
- JWT token rotation, blacklisting, and compromise detection
- Platform-aware token delivery (web cookies vs mobile JSON)
- TOTP-based MFA for admin/brand users
- Redis-based brute force protection with exponential backoff
- Biometric device trust endpoint and token binding
- Token revocation on logout, password change, and permission downgrade
- Firebase Admin SDK initialization and FCMDevice model
- Device registration API endpoint
- Async Celery task for push notification dispatch
- MobileAppConfig model and public config endpoint
- Maintenance mode middleware (503 responses)
- Cursor pagination enforcement (existing `EnvelopePagination`)
- Dynamic field selection serializer mixin

### Out of Scope

- Actual Firebase project creation or service account provisioning
- Apple Push Notification Service (APNs) direct integration (FCM handles iOS via APNs relay)
- SMS-based MFA (only TOTP is in scope)
- Rate limiting per API version (covered by existing DRF throttling)
- WebSocket or real-time push (server-sent events, WebSockets)
- API gateway or load balancer configuration
- Client-side token storage implementation (mobile Keychain/Keystore)
- App store submission or mobile app builds
- Offline-first data sync strategies
- GraphQL or gRPC alternatives

## Dependencies

- `djangorestframework-simplejwt` (already in DRF auth classes — needs `SIMPLE_JWT` settings configured)
- `rest_framework_simplejwt.token_blacklist` app (needs to be added to `INSTALLED_APPS`)
- `firebase-admin` Python SDK (new dependency for push notifications)
- Redis (already configured — needed for brute force lockout state)
- Celery (already configured — needed for async push dispatch)
- `pyotp` library (for TOTP generation and verification)
- Existing `apps/core/pagination.py` `EnvelopePagination` class
- Existing `apps/notification` app (device registry will be added here)
- Existing `apps/identity` app (auth endpoints will be added here)

## References

- #[[file:wbs/wbs-08-mobile-web-api.md]] — Full work breakdown structure
- #[[file:pulse/settings/base.py]] — Current DRF and JWT configuration
- #[[file:apps/core/middleware.py]] — Existing middleware patterns
- #[[file:apps/core/pagination.py]] — Existing cursor pagination
- #[[file:apps/notification/tasks.py]] — Existing Celery task pattern
- #[[file:apps/identity/models.py]] — User and BrandAccount models
