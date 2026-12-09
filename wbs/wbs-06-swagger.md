# WBS-06: Swagger / API Documentation (drf-spectacular)

**Scope**: OpenAPI 3.0 schema generation via `drf-spectacular`, Swagger UI and ReDoc interfaces, schema customisation, response envelope conventions, and per-app schema tagging.

---

## Why drf-spectacular

| Option | Verdict |
|--------|---------|
| `drf-yasg` | ❌ Deprecated, OpenAPI 2.0 only |
| `drf-spectacular` | ✅ Active, OpenAPI 3.0/3.1, Django 5.x support, best DRF integration |
| Manual OpenAPI | ❌ Maintenance nightmare at scale |

---

## 1. Installation & Configuration

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 1.1 | Install `drf-spectacular` | Add to `requirements/base.txt`: `drf-spectacular>=0.27` | WBS-01 1.2 | 2m |
| 1.2 | Add to `INSTALLED_APPS` | `'drf_spectacular'` in `base.py` | 1.1 | 2m |
| 1.3 | Set DRF schema class | `REST_FRAMEWORK['DEFAULT_SCHEMA_CLASS'] = 'drf_spectacular.openapi.AutoSchema'` | 1.2 | 2m |
| 1.4 | Configure `SPECTACULAR_SETTINGS` | Full configuration in `base.py` (see below) | 1.3 | 20m |

### `SPECTACULAR_SETTINGS` in `base.py`
```python
SPECTACULAR_SETTINGS = {
    'TITLE': 'Pulse API',
    'DESCRIPTION': (
        'Pulse — AI-powered two-sided marketplace platform.\n\n'
        'Consumers post purchase intent signals. AI matches them to brand catalogs. '
        'Brands respond with offers. Consumers accept in one tap.\n\n'
        '**Authentication**: JWT Bearer token via `Authorization: Bearer <token>`\n\n'
        '**Multi-tenancy**: Brand-scoped endpoints require `X-Brand-ID` header.'
    ),
    'VERSION': '1.0.0',
    'CONTACT': {
        'name': 'Pulse Development Team',
        'email': 'dev@wertec.com',
    },
    'LICENSE': {
        'name': 'Proprietary',
    },
    
    # Schema generation
    'SERVE_INCLUDE_SCHEMA': False,
    'SCHEMA_PATH_PREFIX': r'/api/v[0-9]+',
    'SCHEMA_PATH_PREFIX_TRIM': False,
    
    # Component naming
    'COMPONENT_SPLIT_REQUEST': True,  # Separate request/response schemas
    'COMPONENT_NO_READ_ONLY_REQUIRED': True,
    
    # Enum handling
    'ENUM_NAME_OVERRIDES': {},
    'ENUM_ADD_EXPLICIT_BLANK_NULL_CHOICE': False,
    
    # Authentication
    'SECURITY': [{'BearerAuth': []}],
    'APPEND_COMPONENTS': {
        'securitySchemes': {
            'BearerAuth': {
                'type': 'http',
                'scheme': 'bearer',
                'bearerFormat': 'JWT',
                'description': 'JWT access token. Obtain via POST /api/v1/identity/auth/login/',
            },
        },
    },
    
    # Sorting and grouping
    'SORT_OPERATIONS': True,
    'TAGS_SORTER': 'alpha',
    
    # Response envelope
    'POSTPROCESSING_HOOKS': [
        'drf_spectacular.hooks.postprocess_schema_enums',
    ],
    
    # Swagger UI settings
    'SWAGGER_UI_SETTINGS': {
        'deepLinking': True,
        'persistAuthorization': True,
        'displayOperationId': False,
        'filter': True,
        'docExpansion': 'list',
        'defaultModelsExpandDepth': 2,
        'tryItOutEnabled': True,
    },
    
    # Tags (API grouping)
    'TAGS': [
        {'name': 'Auth', 'description': 'Authentication & token management'},
        {'name': 'Identity', 'description': 'User profiles, consumer profiles, brand accounts'},
        {'name': 'RBAC', 'description': 'Role & permission management'},
        {'name': 'Intents', 'description': 'Consumer purchase intent signals'},
        {'name': 'Catalog', 'description': 'Products & seller listings'},
        {'name': 'Offers', 'description': 'Brand offers & automation'},
        {'name': 'Transactions', 'description': 'Payments, refunds & disputes'},
        {'name': 'Notifications', 'description': 'Push notifications & real-time events'},
        {'name': 'Analytics', 'description': 'Dashboards & metrics'},
        {'name': 'Gifting', 'description': 'Gift orders & wishlists'},
        {'name': 'Subscriptions', 'description': 'Subscription management & renewals'},
        {'name': 'Tracking', 'description': 'Shipping & delivery tracking'},
        {'name': 'Admin', 'description': 'Platform administration'},
        {'name': 'Health', 'description': 'System health checks'},
    ],
}
```

---

## 2. URL Configuration

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 2.1 | Schema endpoint | `GET /api/schema/` — raw OpenAPI JSON/YAML download | 1.4 | 5m |
| 2.2 | Swagger UI endpoint | `GET /api/docs/` — interactive Swagger UI | 1.4 | 5m |
| 2.3 | ReDoc endpoint | `GET /api/docs/redoc/` — clean documentation view | 1.4 | 5m |
| 2.4 | Conditional serving | Only serve Swagger UI in development/staging (disable in production via setting) | 2.1-2.3 | 10m |

### URL Configuration
```python
# pulse/urls.py
from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularSwaggerView,
    SpectacularRedocView,
)

urlpatterns = [
    # API Documentation
    path('api/schema/', SpectacularAPIView.as_view(), name='schema'),
    path('api/docs/', SpectacularSwaggerView.as_view(url_name='schema'), name='swagger-ui'),
    path('api/docs/redoc/', SpectacularRedocView.as_view(url_name='schema'), name='redoc'),
    
    # Health check
    path('health/', include('core.urls')),
    
    # Admin
    path('admin/', admin.site.urls),
    
    # API v1
    path('api/v1/identity/', include('apps.identity.urls')),
    path('api/v1/rbac/', include('apps.rbac.urls')),
    path('api/v1/intents/', include('apps.intent.urls')),
    # ... other apps
]
```

---

## 3. Response Envelope Convention

Per spec Section 16: `{data, meta, errors}` response format.

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 3.1 | Create `EnvelopeRenderer` | Custom DRF renderer that wraps all responses in `{"data": ..., "meta": {...}, "errors": null}` | — | 20m |
| 3.2 | Create `EnvelopePagination` | Custom pagination class that includes cursor, count, next/prev in `meta` | 3.1 | 15m |
| 3.3 | Create `EnvelopeExceptionHandler` | Custom exception handler: returns `{"data": null, "meta": {}, "errors": [{"code": "...", "message": "...", "field": "..."}]}` | 3.1 | 15m |
| 3.4 | Document envelope in schema | Add `@extend_schema` examples showing the envelope format | 3.1-3.3 | 10m |

### Envelope Example
```json
{
  "data": {
    "id": "550e8400-e29b-41d4-a716-446655440000",
    "email": "user@example.com",
    "role": "consumer"
  },
  "meta": {
    "request_id": "abc-123",
    "timestamp": "2026-06-23T10:30:00Z"
  },
  "errors": null
}
```

### Paginated Response
```json
{
  "data": [
    {"id": "...", "name": "Product A"},
    {"id": "...", "name": "Product B"}
  ],
  "meta": {
    "cursor": "eyJpZCI6IDEwfQ==",
    "count": 150,
    "next": "/api/v1/catalog/products/?cursor=eyJpZCI6IDEwfQ==",
    "previous": null
  },
  "errors": null
}
```

### Error Response
```json
{
  "data": null,
  "meta": {
    "request_id": "abc-123"
  },
  "errors": [
    {
      "code": "validation_error",
      "message": "This field is required.",
      "field": "email"
    }
  ]
}
```

---

## 4. Per-App Schema Tagging

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 4.1 | Create `@extend_schema` conventions doc | Document how each view should use `@extend_schema(tags=['TagName'])` | 1.4 | 10m |
| 4.2 | `SpectacularAutoSchema` subclass | Default auto-tagging based on app name → tag mapping. Views in `identity` app auto-tagged as `Identity`. | 1.4 | 15m |
| 4.3 | Example: Health check endpoint | Annotate with `@extend_schema(tags=['Health'], responses={200: HealthCheckSerializer})` | 4.1 | 5m |
| 4.4 | Example: Auth login endpoint | Full `@extend_schema` with request body, response, error responses, and examples | 4.1 | 10m |

### Auto-Tagging
```python
# core/schema.py
from drf_spectacular.openapi import AutoSchema

APP_TAG_MAP = {
    'identity': 'Identity',
    'rbac': 'RBAC',
    'intent': 'Intents',
    'catalog': 'Catalog',
    'offer': 'Offers',
    'transaction': 'Transactions',
    'notification': 'Notifications',
    'analytics': 'Analytics',
    'gifting': 'Gifting',
    'subscription': 'Subscriptions',
    'tracking': 'Tracking',
    'core': 'Health',
}

class PulseAutoSchema(AutoSchema):
    """Auto-tag views based on their app label."""
    
    def get_tags(self):
        tags = super().get_tags()
        if not tags:
            app_label = self.view.__class__.__module__.split('.')[1]  # apps.<app_name>.views
            tag = APP_TAG_MAP.get(app_label, app_label.title())
            return [tag]
        return tags
```

---

## 5. Schema Customisation Helpers

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 5.1 | Common `@extend_schema` decorators | Create reusable decorators for common patterns: `@api_auth_required`, `@api_paginated`, `@api_brand_scoped` | 4.1 | 15m |
| 5.2 | Error response schemas | Define `ErrorResponseSerializer`, `ValidationErrorSerializer` for consistent error documentation | 3.3 | 10m |
| 5.3 | Example requests/responses | Create inline examples for key endpoints (login, intent creation, offer creation) | 5.1 | 15m |

### Reusable Decorator Example
```python
from drf_spectacular.utils import extend_schema, OpenApiResponse

def brand_scoped_endpoint(summary, **kwargs):
    """Decorator for endpoints that require brand context."""
    return extend_schema(
        summary=summary,
        parameters=[
            OpenApiParameter(
                name='X-Brand-ID',
                type=str,
                location=OpenApiParameter.HEADER,
                required=True,
                description='Brand account UUID for multi-tenant scoping',
            ),
        ],
        responses={
            403: OpenApiResponse(description='Insufficient permissions or wrong brand context'),
            **kwargs.get('responses', {}),
        },
        **{k: v for k, v in kwargs.items() if k != 'responses'},
    )
```

---

## 6. Schema Validation & CI

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 6.1 | Schema generation test | `python manage.py spectacular --validate --fail-on-warn` — add to CI pipeline | 1.4 | 5m |
| 6.2 | Schema export | `python manage.py spectacular --file schema.yml` — export for external consumers (mobile team, brand portal team) | 1.4 | 5m |
| 6.3 | Add to Makefile | `make schema-validate`, `make schema-export` | 6.1, 6.2 | 5m |

---

## 7. Tests

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 7.1 | Test schema generation | Verify `spectacular --validate` passes without warnings. Verify schema includes all registered endpoints. Verify no orphaned schemas. | 1.4 | 3h |
| 7.2 | Test Swagger UI accessible | `GET /api/docs/` returns 200 with HTML. Verify all tags render. Verify authentication widget works. Verify "Try it out" functionality. | 2.2 | 3h |
| 7.3 | Test ReDoc accessible | `GET /api/docs/redoc/` returns 200 with HTML. Verify navigation sidebar renders all endpoints. Verify code samples display. | 2.3 | 2h |
| 7.4 | Test schema download | `GET /api/schema/` returns valid OpenAPI 3.0 JSON. Validate against OpenAPI 3.0 spec using `openapi-spec-validator`. Test YAML format download. | 2.1 | 2h |
| 7.5 | Test envelope format | Verify all API responses match `{data, meta, errors}` envelope. Test success, validation error, 404, 500 error responses. Test paginated responses include correct `meta` fields. | 3.1-3.3 | 4h |
| 7.6 | Test auto-tagging | Verify each app's views are tagged correctly. Verify custom `@extend_schema` tags override auto-tags. Test tag sorting. | 4.1-4.4 | 2h |
| 7.7 | Test reusable decorators | Test `@brand_scoped_endpoint` adds `X-Brand-ID` header parameter. Test `@api_auth_required` adds security requirement. Test decorator stacking. | 5.1-5.3 | 3h |
| 7.8 | Test conditional serving | Verify Swagger UI NOT accessible in production settings. Verify schema endpoint respects `SERVE_INCLUDE_SCHEMA` flag. | 2.4 | 2h |
| 7.9 | Schema regression test | Export schema to file. Make a code change. Re-export. Diff schemas to catch unintended breaking changes. Add to CI as a check. | 6.1-6.3 | 3h |
| 7.10 | API contract testing | Use generated schema to validate actual API responses match documented schema (response body structure, status codes, content types). | All | 4h |
| 7.11 | Code review & documentation | Review all schema customisation code. Write developer guide: how to add new endpoints with proper `@extend_schema`. Write API documentation standards guide. | All | 4h |

---

## Summary

| Phase | Tasks | Estimated Time |
|-------|-------|---------------|
| Installation & config | 1.1–1.4 | 0.5 day |
| URL config & routing | 2.1–2.4 | 0.5 day |
| Response envelope | 3.1–3.4 | 1 day |
| Schema tagging & helpers | 4.1–4.4, 5.1–5.3 | 0.5 day |
| CI integration | 6.1–6.3 | 0.5 day |
| Unit & integration tests | 7.1–7.8 | 1.5 days |
| Contract & regression tests | 7.9–7.10 | 1 day |
| Code review & docs | 7.11 | 0.5 day |
| **Total** | **32 tasks** | **~6 days (5–7 days)** |
