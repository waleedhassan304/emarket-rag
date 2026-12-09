# WBS-08: Mobile API Readiness

**Scope**: Configure a unified Django API that serves both web applications and mobile apps seamlessly. Covers API versioning, JWT authentication, push notification device registries, payload optimization, and mobile app lifecycle management.

---

## 1. API Versioning & Routing

Mobile apps are distributed binaries that users do not always update immediately. Breaking changes to the API must be versioned to support legacy app versions.

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 1.1 | Namespace URL routing | Configure all root API endpoints under `/api/v1/`. Set up DRF `NamespaceVersioning` or `URLPathVersioning` globally in settings. | WBS-01 | 30m |
| 1.2 | API Deprecation Headers | Add middleware to inject `X-API-Deprecated` and `X-API-Sunset` headers when a mobile app hits an older API version scheduled for retirement. | 1.1 | 45m |
| 1.3 | Version-specific serializers | Create architectural pattern for maintaining multiple versions of a serializer (e.g., `ProductSerializerV1`, `ProductSerializerV2`) using DRF versioning context. | 1.1 | 1h |

---

## 2. API Authentication & Security Protocols

Web and mobile require distinct but unified approaches to secure JWT storage and transmission to prevent XSS, CSRF, and Replay attacks.

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 2.1 | Install JWT provider | Install `djangorestframework-simplejwt`. Configure DRF `DEFAULT_AUTHENTICATION_CLASSES` to use JWT. | WBS-01 | 15m |
| 2.2 | Token Rotation & Replay Protection | Set `ACCESS_TOKEN_LIFETIME` (15m) and `REFRESH_TOKEN_LIFETIME` (7d). Enable `ROTATE_REFRESH_TOKENS = True`. Implement **Compromise Detection**: if a used refresh token is presented again, revoke the entire token family. | 2.1 | 45m |
| 2.3 | Secure Web Token Storage | Implement endpoints to set the Refresh Token as an `HttpOnly`, `Secure`, `SameSite=Strict` cookie for web clients (prevents XSS/CSRF). Mobile apps will receive it in the JSON payload to store in their Secure Enclave/Keystore. | 2.2 | 1.5h |
| 2.4 | Multi-Factor Auth (MFA) | Integrate `django-two-factor-auth` or custom TOTP logic for Brand Admins/Platform Admins. Require an OTP verification step before returning the final access/refresh tokens. | 2.2 | 3h |
| 2.5 | Brute Force Protection | Implement `django-axes` or a custom Redis-based lock to throttle failed login attempts (e.g., lockout after 5 failed attempts with exponential backoff) on `/api/v1/auth/login/`. | 2.1 | 1h |
| 2.6 | Biometric login support | Implement `/api/v1/auth/device-trust/` to issue specific long-lived refresh tokens explicitly tied to hardware cryptographic keys/biometrics from the mobile device. | 2.2 | 2h |
| 2.7 | Token Revocation & Password Reset | Implement logout endpoint that adds the current refresh token to the blacklist database. Automatically revoke all active tokens for a user upon password change or permission downgrade. | 2.2 | 1.5h |

---

## 3. Push Notification Registry

To send notifications to mobile phones, the backend must map users to their device push tokens.

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 3.1 | FCM Integration Setup | Install Firebase Admin SDK (`firebase-admin`). Configure Firebase service account JSON securely via env vars. | WBS-01 | 1h |
| 3.2 | Device Registry Model | Create `FCMDevice` model (user FK, device_id, fcm_token, device_type: ios/android, is_active). | 3.1 | 45m |
| 3.3 | Device Registration API | Implement `/api/v1/devices/register/` for the mobile app to send its push token on login/startup. Handle duplicate tokens and token rotation from Google/Apple. | 3.2 | 1.5h |
| 3.4 | Async Push Task | Create Celery task `send_push_notification(user_id, title, body, data)` that looks up active `FCMDevice` records and dispatches via Firebase. | 3.1, WBS-04 | 2h |

---

## 4. Mobile App Lifecycle Management

The backend must control when the mobile app is allowed to run or when it must force an update in the App Store/Google Play.

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 4.1 | App Config Model | Create `MobileAppConfig` model (platform, min_supported_version, latest_version, maintenance_mode, store_url). | — | 30m |
| 4.2 | Config Endpoint | Implement public `/api/v1/config/` endpoint that the mobile app checks on every startup. | 4.1 | 30m |
| 4.3 | Maintenance Mode Interceptor | Add middleware that intercepts all API requests and returns HTTP 503 (Service Unavailable) with a structured JSON payload if global maintenance mode is enabled. | 4.1 | 1h |

---

## 5. Mobile Payload Optimization

Mobile network connections can be flaky and slow.

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 5.1 | Global Pagination | Enforce `CursorPagination` or `LimitOffsetPagination` on all list endpoints to ensure mobile screens are loaded in manageable chunks. | WBS-01 | 30m |
| 5.2 | Dynamic Field Serialization | Add `drf-dynamic-fields` or custom mixin so mobile apps can append `?fields=id,name` to responses to dramatically reduce JSON payload sizes over cellular networks. | WBS-01 | 1h |

---

## 6. Testing & Verification

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 6.1 | Versioning tests | Test routing to `/api/v1/` vs `/api/v2/`. Verify deprecation headers are injected properly. | 1.1-1.3 | 2h |
| 6.2 | JWT lifecycle tests | Test token issuance, expiration, refresh token rotation, and blacklisting (logout). | 2.1-2.4 | 3h |
| 6.3 | Push notification tests | Unit test FCM token registration and deregistration. Mock Firebase SDK to test Celery push notification task logic. | 3.1-3.4 | 3h |
| 6.4 | Lifecycle tests | Test `/api/v1/config/` returns correct upgrade triggers. Test maintenance mode middleware returns 503. | 4.1-4.3 | 2h |
| 6.5 | Payload tests | Verify dynamic fields properly strip unrequested columns. | 5.1-5.2 | 2h |

---

## Summary

| Phase | Tasks | Estimated Time |
|-------|-------|---------------|
| Versioning & Routing | 1.1–1.3 | 0.5 day |
| Authentication (JWT) | 2.1–2.4 | 0.5 day |
| Push Notifications | 3.1–3.4 | 1 day |
| App Lifecycle | 4.1–4.3 | 0.5 day |
| Payload Optimization | 5.1–5.2 | 0.5 day |
| Testing & Verification | 6.1–6.5 | 1.5 days |
| Code review & Docs | All | 0.5 day |
| **Total** | **23 tasks** | **~5 days** |
