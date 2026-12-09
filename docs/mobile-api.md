# Mobile & Web API

The Pulse API serves both web and mobile clients through a unified REST API. Mobile-specific features include app version enforcement, push notification device registration, platform-aware authentication, and maintenance mode.

## Feature Reference

**Spec:** `wbs-08-mobile-web-api`

## Mobile-Specific Endpoints

| Endpoint | Method | Auth | Description |
|----------|--------|------|-------------|
| `/api/v1/config/` | GET | Public | App configuration and version enforcement |
| `/api/v1/devices/register/` | POST | JWT | Register FCM device token for push notifications |
| `/api/v1/auth/login/` | POST | Public | Login (returns tokens via cookie for web, body for mobile) |
| `/api/v1/auth/refresh/` | POST | JWT | Platform-aware token refresh |
| `/api/v1/auth/logout/` | POST | JWT | Logout and revoke tokens |
| `/api/v1/auth/mfa/enroll/` | POST | JWT | Enroll in TOTP-based MFA |
| `/api/v1/auth/mfa/verify/` | POST | JWT | Verify MFA code |
| `/api/v1/auth/device-trust/` | GET/POST/DELETE | JWT | Manage trusted devices |

## App Configuration (`/api/v1/config/`)

Public endpoint that returns platform-specific mobile app configuration. Used by mobile clients on startup to check for force-update requirements and maintenance mode.

### Request Headers (optional)

| Header | Example | Description |
|--------|---------|-------------|
| `X-App-Version` | `2.1.0` | Client app version (semver) |
| `X-App-Platform` | `ios` or `android` | Client platform |

### Response

```json
{
  "platform_configs": [
    {
      "id": "uuid",
      "platform": "ios",
      "min_supported_version": "2.0.0",
      "latest_version": "2.3.1",
      "maintenance_mode": false,
      "store_url": "https://apps.apple.com/app/pulse/id123456",
      "force_update_message": "Please update to continue using Pulse."
    }
  ],
  "update_required": false
}
```

The `update_required` field is only present when both `X-App-Version` and `X-App-Platform` headers are provided. It is `true` when the client version is below `min_supported_version`.

### Caching

Config responses are cached for 60 seconds in Redis to reduce database load.

## Device Registration (`/api/v1/devices/register/`)

Registers an FCM (Firebase Cloud Messaging) device token for push notifications.

### Request Body

```json
{
  "token": "fcm-device-token-string",
  "platform": "ios"
}
```

## Platform-Aware Authentication

The auth endpoints detect client type via the `X-Client-Type` header:

| Header Value | Token Delivery |
|--------------|---------------|
| `web` | Refresh token in HttpOnly cookie, access token in body |
| `mobile` | Both tokens in response body |

### Login (`/api/v1/auth/login/`)

```json
{
  "email": "user@example.com",
  "password": "secret"
}
```

### Token Refresh (`/api/v1/auth/refresh/`)

- **Web clients:** Reads refresh token from cookie automatically
- **Mobile clients:** Send refresh token in request body

### Device Trust (`/api/v1/auth/device-trust/`)

Manages trusted devices for MFA skip. Trusted devices bypass MFA verification for a configured period.

- `GET` — List trusted devices for the authenticated user
- `POST` — Trust the current device
- `DELETE /api/v1/auth/device-trust/{device_id}/` — Revoke trust for a device

## Maintenance Mode

When `maintenance_mode` is `true` for a platform in MobileAppConfig, the middleware returns `503 Service Unavailable` for all API requests except:

- `/api/v1/config/` (so clients can check when maintenance ends)
- `/health/` (for infrastructure monitoring)

## Data Model

### MobileAppConfig

| Field | Type | Description |
|-------|------|-------------|
| `id` | UUID | Primary key |
| `platform` | CharField | `ios` or `android` (unique) |
| `min_supported_version` | CharField | Minimum supported version (semver) |
| `latest_version` | CharField | Latest available version (semver) |
| `maintenance_mode` | BooleanField | Global maintenance toggle |
| `store_url` | URLField | App store link for update redirection |
| `force_update_message` | TextField | User-facing update message |
| `created_at` | DateTimeField | Record creation timestamp |
| `updated_at` | DateTimeField | Last modification timestamp |

## Admin

MobileAppConfig records are manageable via Django Admin at `/admin/`. One record per platform (ios/android).
