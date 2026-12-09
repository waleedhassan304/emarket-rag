# API Reference

## Overview

Pulse LMS exposes a RESTful API built with Django REST Framework (DRF). API documentation is auto-generated via `drf-spectacular` (OpenAPI 3.0).

## Base URL

```
http://localhost/api/v1/
```

## Documentation

| Endpoint | Type | Access |
|----------|------|--------|
| `/api/docs/` | Swagger UI | Browser |
| `/api/docs/redoc/` | ReDoc | Browser |
| `/api/schema/` | OpenAPI JSON | Programmatic |

## API Modules

| Path | App | Purpose |
|------|-----|---------|
| `/api/v1/identity/` | apps.identity | User registration, login, profile |
| `/api/v1/rbac/` | apps.rbac | Roles, permissions, assignments |
| `/api/v1/intents/` | apps.intent | User intent tracking |
| `/api/v1/catalog/` | apps.catalog | Product/service catalog |
| `/api/v1/offers/` | apps.offer | Promotional offers |
| `/api/v1/transactions/` | apps.transaction | Transaction history |
| `/api/v1/notifications/` | apps.notification | Notification management |
| `/api/v1/analytics/` | apps.analytics | Reporting and metrics |
| `/api/v1/ai/` | apps.ai_service | AI-powered features |
| `/api/v1/gifting/` | apps.gifting | Gift card management |
| `/api/v1/subscriptions/` | apps.subscription | Subscription management |
| `/api/v1/tracking/` | apps.tracking | Activity tracking |
| `/api/v1/scheduler/` | apps.scheduler | Job scheduling |

## Authentication

- **JWT** via `djangorestframework-simplejwt`
- Token endpoints at `/api/v1/identity/token/` (obtain) and `/api/v1/identity/token/refresh/` (refresh)

## Rate Limiting

Enforced at Nginx level:
- API: 30 requests/second per IP
- Auth endpoints: 10 requests/minute per IP

Application-level throttling (DRF):
- Anonymous: 1000/hour (dev), stricter in production
- Authenticated: 10000/hour (dev), stricter in production

## Health Check

```
GET /health/
```

Returns:
```json
{
  "status": "healthy",
  "database": true,
  "redis": true,
  "celery": true
}
```

Status codes: `200` (healthy), `503` (unhealthy)

## Admin Panel

Django admin available at `/admin/` (staff users only).
