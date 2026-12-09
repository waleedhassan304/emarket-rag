# Design: Swagger / API Documentation (drf-spectacular)

**Spec ID:** wbs-06-swagger
**Date:** 2025-01-27
**Status:** Draft

## Overview

This feature expands the existing drf-spectacular setup into a production-ready API documentation system. The implementation adds: (1) expanded `SPECTACULAR_SETTINGS` with security schemes, tags, and UI config; (2) conditional serving to hide docs in production; (3) a response envelope layer (`EnvelopeRenderer`, `EnvelopePagination`, `EnvelopeExceptionHandler`) that wraps all API responses in a consistent `{data, meta, errors}` structure; (4) a `PulseAutoSchema` subclass for per-app auto-tagging; (5) reusable schema decorators; and (6) Makefile targets for CI validation.

All new Python modules are placed in `apps/core/` following the project's existing structure. The envelope components integrate with the `CorrelationIdMiddleware` already providing `request.correlation_id`.

## Architecture

The feature follows a layered integration pattern within the existing Django/DRF stack:

```
┌─────────────────────────────────────────────────────────┐
│                    Django URL Router                      │
│         (conditional serving gate per ENVIRONMENT)       │
├─────────────────────────────────────────────────────────┤
│              DRF Views (all apps)                         │
│         PulseAutoSchema (per-app auto-tagging)           │
├──────────────┬──────────────────┬───────────────────────┤
│ EnvelopeRenderer │ EnvelopePagination │ EnvelopeExceptionHandler │
│  (response wrap) │  (cursor + meta)   │   (error formatting)     │
├──────────────┴──────────────────┴───────────────────────┤
│           drf-spectacular Schema Generator                │
│         (OpenAPI 3.0 spec from registered views)         │
├─────────────────────────────────────────────────────────┤
│     CorrelationIdMiddleware (provides request_id)        │
└─────────────────────────────────────────────────────────┘
```

- **Schema layer**: `drf-spectacular` introspects all registered DRF views and generates the OpenAPI 3.0 spec. `PulseAutoSchema` hooks into this layer to inject per-app tags.
- **Response layer**: `EnvelopeRenderer`, `EnvelopePagination`, and `EnvelopeExceptionHandler` sit between DRF's response pipeline and the final JSON output, wrapping everything in the `{data, meta, errors}` envelope.
- **Serving layer**: URL patterns are conditionally registered based on `ENVIRONMENT`, gating documentation access at the routing level rather than via middleware or permissions.
- **Decorator layer**: Reusable `@extend_schema` wrappers (`brand_scoped_endpoint`, `api_auth_required`, `api_paginated`) compose on top of views without altering runtime behavior — they only affect schema generation.

All components are stateless and introduce no new middleware, background tasks, or external service dependencies.

## Components and Interfaces

| Module | Location | Interface | Responsibility |
|--------|----------|-----------|----------------|
| **PulseAutoSchema** | `apps/core/schema.py` | Subclass of `drf_spectacular.openapi.AutoSchema`; overrides `get_tags()` | Auto-derives API tags from the view's Django app label using `APP_TAG_MAP` |
| **EnvelopeRenderer** | `apps/core/renderers.py` | Subclass of `rest_framework.renderers.JSONRenderer`; overrides `render()` | Wraps all successful responses in `{data, meta, errors}` envelope |
| **EnvelopePagination** | `apps/core/pagination.py` | Subclass of `rest_framework.pagination.CursorPagination`; overrides `get_paginated_response()` and `get_paginated_response_schema()` | Cursor-based pagination with metadata placed inside envelope `meta` |
| **EnvelopeExceptionHandler** | `apps/core/exception_handlers.py` | Function `envelope_exception_handler(exc, context) → Response` | Formats all DRF exceptions into envelope error structure |
| **Schema Decorators** | `apps/core/decorators.py` | Functions: `brand_scoped_endpoint(summary, **kwargs)`, `api_auth_required(summary, **kwargs)`, `api_paginated(summary, **kwargs)` | Reusable `@extend_schema` wrappers that inject common parameters/security into schemas |
| **Error Serializers** | `apps/core/serializers.py` | `ErrorResponseSerializer`, `ValidationErrorResponseSerializer` | Schema documentation helpers for error response shapes |
| **Conditional Serving** | `pulse/urls.py` | URL pattern registration gated by `settings.ENVIRONMENT` | Disables doc endpoints in production |
| **SPECTACULAR_SETTINGS** | `pulse/settings/base.py` | Django settings dict | Central configuration for schema generation, security schemes, tags, and UI |

## Data Models

None — this feature introduces no database models or schema changes. All components are stateless utilities operating within the DRF request/response lifecycle.

## Database Changes

None

## API Changes

No new business API endpoints. Three documentation-serving endpoints already exist in `pulse/urls.py` and will be wrapped with conditional serving logic:

| Endpoint | View | Change |
|----------|------|--------|
| `GET /api/schema/` | `SpectacularAPIView` | Add conditional 404 in production |
| `GET /api/docs/` | `SpectacularSwaggerView` | Add conditional 404 in production |
| `GET /api/docs/redoc/` | `SpectacularRedocView` | Add conditional 404 in production |

## Celery Tasks

None

## Elasticsearch Changes

None

## Integration Changes

None

## Permissions & Auth

Documentation endpoints use `AllowAny` permissions (no auth required to view docs in dev/staging). The conditional serving gate uses the `ENVIRONMENT` setting to disable them entirely in production.

## Backend Changes

### 1. Settings Expansion (`pulse/settings/base.py`)

Add `ENVIRONMENT` variable and expand `SPECTACULAR_SETTINGS`:

```python
# Environment
ENVIRONMENT = get_env("ENVIRONMENT", "development", required=False)

# DRF Spectacular (expanded)
SPECTACULAR_SETTINGS = {
    "TITLE": "Pulse API",
    "DESCRIPTION": (
        "Pulse — AI-powered two-sided marketplace platform.\n\n"
        "Consumers post purchase intent signals. AI matches them to brand catalogs. "
        "Brands respond with offers. Consumers accept in one tap.\n\n"
        "**Authentication**: JWT Bearer token via `Authorization: Bearer <token>`\n\n"
        "**Multi-tenancy**: Brand-scoped endpoints require `X-Brand-ID` header."
    ),
    "VERSION": "1.0.0",
    "CONTACT": {
        "name": "Pulse Development Team",
        "email": "dev@wertec.com",
    },
    "LICENSE": {
        "name": "Proprietary",
    },
    # Schema generation
    "SERVE_INCLUDE_SCHEMA": False,
    "SCHEMA_PATH_PREFIX": r"/api/v[0-9]+",
    "SCHEMA_PATH_PREFIX_TRIM": False,
    # Component naming
    "COMPONENT_SPLIT_REQUEST": True,
    "COMPONENT_NO_READ_ONLY_REQUIRED": True,
    # Enum handling
    "ENUM_NAME_OVERRIDES": {},
    "ENUM_ADD_EXPLICIT_BLANK_NULL_CHOICE": False,
    # Authentication
    "SECURITY": [{"BearerAuth": []}],
    "APPEND_COMPONENTS": {
        "securitySchemes": {
            "BearerAuth": {
                "type": "http",
                "scheme": "bearer",
                "bearerFormat": "JWT",
                "description": (
                    "JWT access token. Obtain via POST /api/v1/identity/auth/login/"
                ),
            },
        },
    },
    # Sorting and grouping
    "SORT_OPERATIONS": True,
    "TAGS_SORTER": "alpha",
    # Default schema class
    "DEFAULT_GENERATOR_CLASS": "drf_spectacular.generators.SchemaGenerator",
    # Postprocessing
    "POSTPROCESSING_HOOKS": [
        "drf_spectacular.hooks.postprocess_schema_enums",
    ],
    # Swagger UI settings
    "SWAGGER_UI_SETTINGS": {
        "deepLinking": True,
        "persistAuthorization": True,
        "displayOperationId": False,
        "filter": True,
        "docExpansion": "list",
        "defaultModelsExpandDepth": 2,
        "tryItOutEnabled": True,
    },
    # Tags (API grouping)
    "TAGS": [
        {"name": "Auth", "description": "Authentication & token management"},
        {"name": "Identity", "description": "User profiles, consumer profiles, brand accounts"},
        {"name": "RBAC", "description": "Role & permission management"},
        {"name": "Intents", "description": "Consumer purchase intent signals"},
        {"name": "Catalog", "description": "Products & seller listings"},
        {"name": "Offers", "description": "Brand offers & automation"},
        {"name": "Transactions", "description": "Payments, refunds & disputes"},
        {"name": "Notifications", "description": "Push notifications & real-time events"},
        {"name": "Analytics", "description": "Dashboards & metrics"},
        {"name": "Gifting", "description": "Gift orders & wishlists"},
        {"name": "Subscriptions", "description": "Subscription management & renewals"},
        {"name": "Tracking", "description": "Shipping & delivery tracking"},
        {"name": "Admin", "description": "Platform administration"},
        {"name": "Health", "description": "System health checks"},
    ],
}
```

Also update `REST_FRAMEWORK['DEFAULT_SCHEMA_CLASS']` to point to `PulseAutoSchema`:

```python
"DEFAULT_SCHEMA_CLASS": "apps.core.schema.PulseAutoSchema",
```

### 2. Conditional Serving (`pulse/urls.py`)

Wrap documentation URL patterns so they only register when not in production:

```python
from django.conf import settings

# API Documentation (disabled in production)
if getattr(settings, "ENVIRONMENT", "development") != "production":
    urlpatterns += [
        path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
        path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
        path("api/docs/redoc/", SpectacularRedocView.as_view(url_name="schema"), name="redoc"),
    ]
```

The existing unconditional doc paths will be removed and replaced with this conditional block.

### 3. PulseAutoSchema (`apps/core/schema.py` — NEW)

```python
"""Schema utilities for drf-spectacular."""
from drf_spectacular.openapi import AutoSchema


APP_TAG_MAP = {
    "identity": "Identity",
    "rbac": "RBAC",
    "intent": "Intents",
    "catalog": "Catalog",
    "offer": "Offers",
    "transaction": "Transactions",
    "notification": "Notifications",
    "analytics": "Analytics",
    "gifting": "Gifting",
    "subscription": "Subscriptions",
    "tracking": "Tracking",
    "core": "Health",
}


class PulseAutoSchema(AutoSchema):
    """Auto-tag views based on their Django app label."""

    def get_tags(self):
        """Return tags from explicit annotation or auto-derive from app label."""
        tags = super().get_tags()
        # If super() returned a meaningful tag (from @extend_schema), use it
        if tags and tags != [self._get_default_tag()]:
            return tags
        # Auto-tag from app module path: apps.<app_name>.views
        try:
            module = self.view.__class__.__module__
            parts = module.split(".")
            if len(parts) >= 2 and parts[0] == "apps":
                app_label = parts[1]
            else:
                app_label = parts[0]
        except (AttributeError, IndexError):
            return tags or []
        tag = APP_TAG_MAP.get(app_label, app_label.replace("_", " ").title())
        return [tag]

    def _get_default_tag(self):
        """Get the default tag that drf-spectacular would generate."""
        try:
            return self.view.__class__.__module__.split(".")[1].replace("_", " ").title()
        except (AttributeError, IndexError):
            return ""
```

### 4. Envelope Renderer (`apps/core/renderers.py` — NEW)

```python
"""Custom DRF renderer implementing the response envelope convention."""
from django.utils import timezone
from rest_framework.renderers import JSONRenderer


class EnvelopeRenderer(JSONRenderer):
    """Wrap all API responses in {data, meta, errors} envelope."""

    def render(self, data, accepted_media_type=None, renderer_context=None):
        """Render response data inside the envelope structure."""
        response = renderer_context.get("response") if renderer_context else None
        request = renderer_context.get("request") if renderer_context else None

        # Get correlation ID from request (set by CorrelationIdMiddleware)
        request_id = getattr(request, "correlation_id", None) if request else None

        # If data is already enveloped (e.g., from exception handler), pass through
        if isinstance(data, dict) and set(data.keys()) == {"data", "meta", "errors"}:
            return super().render(data, accepted_media_type, renderer_context)

        # Build envelope
        envelope = {
            "data": data,
            "meta": {
                "request_id": request_id,
                "timestamp": timezone.now().isoformat(),
            },
            "errors": None,
        }

        return super().render(envelope, accepted_media_type, renderer_context)
```

### 5. Envelope Pagination (`apps/core/pagination.py` — NEW)

```python
"""Custom pagination implementing the envelope convention."""
from collections import OrderedDict

from rest_framework.pagination import CursorPagination
from rest_framework.response import Response


class EnvelopePagination(CursorPagination):
    """Cursor-based pagination that places metadata in the envelope meta field."""

    page_size = 25
    page_size_query_param = "page_size"
    max_page_size = 100
    ordering = "-created_at"

    def get_paginated_response(self, data):
        """Return paginated response in envelope format."""
        return Response(
            OrderedDict(
                [
                    ("data", data),
                    (
                        "meta",
                        OrderedDict(
                            [
                                ("cursor", self.get_next_link()),
                                ("count", self.page.paginator.count if hasattr(self, "page") and hasattr(self.page, "paginator") else None),
                                ("next", self.get_next_link()),
                                ("previous", self.get_previous_link()),
                            ]
                        ),
                    ),
                    ("errors", None),
                ]
            )
        )

    def get_paginated_response_schema(self, schema):
        """Return schema for paginated envelope response."""
        return {
            "type": "object",
            "required": ["data", "meta", "errors"],
            "properties": {
                "data": schema,
                "meta": {
                    "type": "object",
                    "properties": {
                        "cursor": {"type": "string", "nullable": True},
                        "count": {"type": "integer", "nullable": True},
                        "next": {"type": "string", "nullable": True, "format": "uri"},
                        "previous": {"type": "string", "nullable": True, "format": "uri"},
                    },
                },
                "errors": {"type": "null"},
            },
        }
```

### 6. Envelope Exception Handler (`apps/core/exception_handlers.py` — NEW)

```python
"""Custom DRF exception handler implementing the envelope error format."""
import logging

from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

logger = logging.getLogger(__name__)


def envelope_exception_handler(exc, context):
    """Format all exceptions into the envelope {data, meta, errors} structure."""
    # Call DRF's default handler first to get standard error response
    response = drf_exception_handler(exc, context)

    request = context.get("request")
    request_id = getattr(request, "correlation_id", None) if request else None

    if response is None:
        # Unhandled exception — return generic 500
        logger.exception("Unhandled exception: %s", exc)
        error_data = {
            "data": None,
            "meta": {
                "request_id": request_id,
                "timestamp": timezone.now().isoformat(),
            },
            "errors": [
                {
                    "code": "server_error",
                    "message": "An unexpected error occurred.",
                    "field": None,
                }
            ],
        }
        return Response(error_data, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    # Parse DRF's error detail into envelope format
    errors = _parse_errors(response)

    envelope = {
        "data": None,
        "meta": {
            "request_id": request_id,
            "timestamp": timezone.now().isoformat(),
        },
        "errors": errors,
    }

    response.data = envelope
    return response


def _parse_errors(response):
    """Convert DRF error response data into a list of error entries."""
    errors = []
    detail = response.data
    status_code = response.status_code

    if isinstance(detail, list):
        # Non-field errors as list
        for item in detail:
            errors.append({
                "code": _get_error_code(item, status_code),
                "message": str(item),
                "field": None,
            })
    elif isinstance(detail, dict):
        for field, messages in detail.items():
            if field in ("detail", "non_field_errors"):
                # Non-field errors
                if isinstance(messages, list):
                    for msg in messages:
                        errors.append({
                            "code": _get_error_code(msg, status_code),
                            "message": str(msg),
                            "field": None,
                        })
                else:
                    errors.append({
                        "code": _get_error_code(messages, status_code),
                        "message": str(messages),
                        "field": None,
                    })
            else:
                # Field-level errors
                if isinstance(messages, list):
                    for msg in messages:
                        errors.append({
                            "code": _get_error_code(msg, status_code),
                            "message": str(msg),
                            "field": field,
                        })
                else:
                    errors.append({
                        "code": _get_error_code(messages, status_code),
                        "message": str(messages),
                        "field": field,
                    })
    else:
        # Simple string detail
        errors.append({
            "code": _get_error_code(detail, status_code),
            "message": str(detail),
            "field": None,
        })

    return errors or [{"code": "error", "message": "An error occurred.", "field": None}]


def _get_error_code(detail, status_code):
    """Extract error code from ErrorDetail or derive from status code."""
    if hasattr(detail, "code") and detail.code:
        return str(detail.code)
    code_map = {
        400: "validation_error",
        401: "authentication_failed",
        403: "permission_denied",
        404: "not_found",
        405: "method_not_allowed",
        429: "throttled",
    }
    return code_map.get(status_code, "error")
```

### 7. Schema Decorators (`apps/core/decorators.py` — NEW)

```python
"""Reusable schema decorators for drf-spectacular."""
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema

from apps.core.serializers import ErrorResponseSerializer


def brand_scoped_endpoint(summary, **kwargs):
    """Decorator for endpoints requiring brand context (X-Brand-ID header)."""
    responses = kwargs.pop("responses", {})
    responses.setdefault(403, OpenApiResponse(description="Insufficient permissions or wrong brand context"))
    return extend_schema(
        summary=summary,
        parameters=[
            OpenApiParameter(
                name="X-Brand-ID",
                type=str,
                location=OpenApiParameter.HEADER,
                required=True,
                description="Brand account UUID for multi-tenant scoping",
            ),
        ],
        responses=responses,
        **kwargs,
    )


def api_auth_required(summary, **kwargs):
    """Decorator for endpoints requiring JWT authentication."""
    responses = kwargs.pop("responses", {})
    responses.setdefault(401, OpenApiResponse(description="Authentication credentials were not provided or are invalid"))
    return extend_schema(
        summary=summary,
        auth=[{"BearerAuth": []}],
        responses=responses,
        **kwargs,
    )


def api_paginated(summary, **kwargs):
    """Decorator documenting cursor-based pagination parameters."""
    parameters = kwargs.pop("parameters", [])
    parameters.extend([
        OpenApiParameter(
            name="cursor",
            type=str,
            location=OpenApiParameter.QUERY,
            required=False,
            description="Pagination cursor for the next page of results",
        ),
        OpenApiParameter(
            name="page_size",
            type=int,
            location=OpenApiParameter.QUERY,
            required=False,
            description="Number of results per page (max 100, default 25)",
        ),
    ])
    return extend_schema(
        summary=summary,
        parameters=parameters,
        **kwargs,
    )
```

### 8. Error Response Serializers (added to `apps/core/serializers.py`)

```python
class ErrorResponseSerializer(serializers.Serializer):
    """Single error entry in the envelope errors array."""

    code = serializers.CharField(help_text="Machine-readable error code")
    message = serializers.CharField(help_text="Human-readable error message")
    field = serializers.CharField(
        allow_null=True, help_text="Field name for validation errors, null for non-field errors"
    )


class ValidationErrorResponseSerializer(serializers.Serializer):
    """Envelope-wrapped validation error response for schema documentation."""

    data = serializers.JSONField(default=None, help_text="Always null for error responses")
    meta = serializers.DictField(help_text="Request metadata")
    errors = ErrorResponseSerializer(many=True, help_text="List of validation errors")
```

### 9. Makefile Targets

```makefile
# === Schema Management ===
schema-validate:
	docker compose exec web python manage.py spectacular --validate --fail-on-warn

schema-export:
	docker compose exec web python manage.py spectacular --file schema.yml
```

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Envelope structure invariant

*For any* JSON-serializable value (dict, list, string, number, None, nested structures) passed as response data through the `EnvelopeRenderer`, the rendered output SHALL contain exactly three top-level keys: `data`, `meta`, and `errors`, with `errors` set to `null` for successful responses.

**Validates: Requirements 3.1, 3.3, 3.10**

### Property 2: Error envelope invariant

*For any* DRF exception type (ValidationError, NotFound, PermissionDenied, AuthenticationFailed, Throttled, MethodNotAllowed, or any custom APIException subclass) processed by the `envelope_exception_handler`, the output SHALL have `data` set to `null` and `errors` as a non-empty list where every entry contains `code`, `message`, and `field` keys.

**Validates: Requirements 3.6, 3.11**

### Property 3: Field attribution in error responses

*For any* DRF `ValidationError` containing field-level errors, the `envelope_exception_handler` SHALL produce one error entry per field with the `field` attribute set to the field name; and for any non-field error, the `field` attribute SHALL be `null`.

**Validates: Requirements 3.7, 3.8**

### Property 4: Paginated envelope structure

*For any* list of items paginated through `EnvelopePagination`, the response SHALL contain `data` as a list, `meta` as a dict containing `cursor`, `count`, `next`, and `previous` keys, and `errors` set to `null`.

**Validates: Requirements 3.4, 3.5**

### Property 5: Explicit tags override auto-tagging

*For any* tag string explicitly set via `@extend_schema(tags=[...])` on a view, the `PulseAutoSchema` SHALL return that explicit tag instead of deriving one from the app label.

**Validates: Requirements 4.4**

### Property 6: Unknown app labels produce title-cased tags

*For any* app label string not present in `APP_TAG_MAP`, the `PulseAutoSchema` SHALL return the app label converted to title case (with underscores replaced by spaces) as the tag.

**Validates: Requirements 4.6**

### Property 7: Decorator parameter injection

*For any* summary string passed to `brand_scoped_endpoint`, `api_auth_required`, or `api_paginated`, the resulting schema extension SHALL contain the decorator's documented parameters (`X-Brand-ID` header, `BearerAuth` security, or `cursor`/`page_size` query params respectively) regardless of other kwargs provided.

**Validates: Requirements 5.1, 5.2, 5.3**

### Property 8: Decorator composition preserves all parameters

*For any* subset of decorators from `{brand_scoped_endpoint, api_auth_required, api_paginated}` stacked on a single view method, the generated schema SHALL contain the union of all parameters and security requirements from each applied decorator without any being overwritten.

**Validates: Requirements 5.4**

## Error Handling

| Scenario | Handling |
|----------|----------|
| Unhandled exception reaches `envelope_exception_handler` | Log exception, return HTTP 500 with generic `server_error` message — never expose internals |
| `ValidationError` with nested serializer errors | Flatten into individual field entries with dot-notation field names where applicable |
| Request without `correlation_id` (middleware not in stack) | `request_id` in meta is `null` — no crash |
| `ENVIRONMENT` not set in env vars | Defaults to `"development"` — docs endpoints remain available |
| Schema generation fails during `spectacular --validate` | Non-zero exit code from management command; CI blocks merge |

## Testing Strategy

### Property-Based Tests (using Hypothesis)

Property-based tests validate universal invariants across randomized inputs. Each test runs a minimum of 100 iterations.

| Property | Test File | Strategy |
|----------|-----------|----------|
| P1: Envelope structure invariant | `tests/test_swagger/test_envelope_properties.py` | Generate random JSON-serializable values via `hypothesis.strategies`, render through `EnvelopeRenderer`, assert output has exactly `{data, meta, errors}` keys |
| P2: Error envelope invariant | `tests/test_swagger/test_envelope_properties.py` | Generate random DRF exception subclasses with random detail strings, pass through handler, assert `data` is None and `errors` is a non-empty list |
| P3: Field attribution | `tests/test_swagger/test_envelope_properties.py` | Generate random field name → error message dicts, create `ValidationError`, pass through handler, verify field names match |
| P4: Paginated envelope structure | `tests/test_swagger/test_pagination_properties.py` | Generate random lists of dicts, paginate, verify envelope structure |
| P5: Explicit tags override | `tests/test_swagger/test_schema_properties.py` | Generate random tag strings, mock view with explicit tags, verify override |
| P6: Unknown app labels | `tests/test_swagger/test_schema_properties.py` | Generate random snake_case strings, verify title-case conversion |
| P7: Decorator parameter injection | `tests/test_swagger/test_decorator_properties.py` | Generate random summary strings, apply each decorator, verify parameters present |
| P8: Decorator composition | `tests/test_swagger/test_decorator_properties.py` | Generate random subsets of decorators via `hypothesis.strategies.sampled_from`, stack them, verify union of parameters |

**Library**: `hypothesis` (already used in the project — `.hypothesis/` directory exists)

**Tag format**: `# Feature: wbs-06-swagger, Property {N}: {title}`

### Unit Tests (example-based)

| Test | File | Description |
|------|------|-------------|
| Schema validation passes | `tests/test_swagger/test_schema_generation.py` | Call `spectacular --validate`, assert exit 0 |
| Swagger UI accessible | `tests/test_swagger/test_endpoints.py` | GET `/api/docs/` → 200 + HTML |
| ReDoc accessible | `tests/test_swagger/test_endpoints.py` | GET `/api/docs/redoc/` → 200 + HTML |
| Schema download | `tests/test_swagger/test_endpoints.py` | GET `/api/schema/` → 200 + valid OpenAPI JSON |
| Production returns 404 | `tests/test_swagger/test_endpoints.py` | Override ENVIRONMENT=production, verify 404 |
| Auto-tagging per app | `tests/test_swagger/test_auto_tagging.py` | Mock views from each app, verify correct tag per APP_TAG_MAP |
| Error serializer fields | `tests/test_swagger/test_serializers.py` | Instantiate `ErrorResponseSerializer`, verify field presence |
| Schema export round-trip | `tests/test_swagger/test_schema_generation.py` | Export schema, re-validate exported file |

### Integration Tests

| Test | File | Description |
|------|------|-------------|
| Full schema includes all registered endpoints | `tests/test_swagger/test_schema_generation.py` | Generate schema, verify all URL patterns present |
| Envelope renderer in live request | `tests/test_swagger/test_integration.py` | Hit a real endpoint, verify response envelope structure |

### Test Configuration

```python
# In conftest.py or test settings
from hypothesis import settings as hypothesis_settings

hypothesis_settings.register_profile("ci", max_examples=200)
hypothesis_settings.register_profile("dev", max_examples=100)
hypothesis_settings.load_profile("dev")
```
