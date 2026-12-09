# Implementation Plan: Swagger / API Documentation (drf-spectacular)

## Overview

Expand the existing drf-spectacular setup into a production-ready API documentation system with: expanded `SPECTACULAR_SETTINGS`, conditional serving, a response envelope layer (`EnvelopeRenderer`, `EnvelopePagination`, `EnvelopeExceptionHandler`), `PulseAutoSchema` for per-app auto-tagging, reusable schema decorators, and Makefile targets for CI validation. All new modules are placed in `apps/core/`.

## Tasks

- [x] 1. Configure drf-spectacular settings and project-level setup
  - [x] 1.1 Expand SPECTACULAR_SETTINGS in `pulse/settings/base.py`
    - Add `ENVIRONMENT` variable from env with default `"development"`
    - Expand `SPECTACULAR_SETTINGS` with full security schemes, tags list, Swagger UI settings, component settings, and postprocessing hooks as defined in design
    - Update `REST_FRAMEWORK['DEFAULT_SCHEMA_CLASS']` to `'apps.core.schema.PulseAutoSchema'`
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8_

  - [x] 1.2 Implement conditional serving in `pulse/urls.py`
    - Replace existing unconditional doc URL patterns with conditional block gated by `ENVIRONMENT != "production"`
    - Register `SpectacularAPIView` at `/api/schema/`, `SpectacularSwaggerView` at `/api/docs/`, `SpectacularRedocView` at `/api/docs/redoc/`
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5_

- [x] 2. Implement PulseAutoSchema and schema utilities
  - [x] 2.1 Create `apps/core/schema.py` with PulseAutoSchema
    - Define `APP_TAG_MAP` dictionary with all 12 app-label-to-tag mappings
    - Implement `PulseAutoSchema` subclass with `get_tags()` that auto-derives tags from app label
    - Handle explicit `@extend_schema(tags=[...])` override, unknown app labels (title-case fallback)
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6_

  - [x]* 2.2 Write property test for PulseAutoSchema explicit tag override
    - **Property 5: Explicit tags override auto-tagging**
    - **Validates: Requirements 4.4**

  - [x]* 2.3 Write property test for PulseAutoSchema unknown app labels
    - **Property 6: Unknown app labels produce title-cased tags**
    - **Validates: Requirements 4.6**

- [x] 3. Implement response envelope layer
  - [x] 3.1 Create `apps/core/renderers.py` with EnvelopeRenderer
    - Subclass `JSONRenderer`, override `render()` to wrap responses in `{data, meta, errors}` structure
    - Include `request_id` from `correlation_id` and ISO timestamp in `meta`
    - Pass through already-enveloped data without double-wrapping
    - _Requirements: 3.1, 3.2, 3.3, 3.10_

  - [x] 3.2 Create `apps/core/pagination.py` with EnvelopePagination
    - Subclass `CursorPagination` with `page_size=25`, `max_page_size=100`, `ordering="-created_at"`
    - Override `get_paginated_response()` to return envelope format with pagination metadata in `meta`
    - Override `get_paginated_response_schema()` for OpenAPI schema generation
    - _Requirements: 3.4, 3.5_

  - [x] 3.3 Create `apps/core/exception_handlers.py` with envelope_exception_handler
    - Implement `envelope_exception_handler(exc, context)` function
    - Parse DRF error details into list of `{code, message, field}` entries
    - Handle field-level errors, non-field errors, and unhandled server errors (500 with generic message)
    - _Requirements: 3.6, 3.7, 3.8, 3.9, 3.11_

  - [x]* 3.4 Write property test for EnvelopeRenderer structure invariant
    - **Property 1: Envelope structure invariant**
    - **Validates: Requirements 3.1, 3.3, 3.10**

  - [x]* 3.5 Write property test for error envelope invariant
    - **Property 2: Error envelope invariant**
    - **Validates: Requirements 3.6, 3.11**

  - [x]* 3.6 Write property test for field attribution in error responses
    - **Property 3: Field attribution in error responses**
    - **Validates: Requirements 3.7, 3.8**

  - [x]* 3.7 Write property test for paginated envelope structure
    - **Property 4: Paginated envelope structure**
    - **Validates: Requirements 3.4, 3.5**

- [x] 4. Implement schema decorators and error serializers
  - [x] 4.1 Create `apps/core/decorators.py` with schema decorators
    - Implement `brand_scoped_endpoint(summary, **kwargs)` adding X-Brand-ID header param and 403 response
    - Implement `api_auth_required(summary, **kwargs)` adding BearerAuth security and 401 response
    - Implement `api_paginated(summary, **kwargs)` adding cursor/page_size query params
    - _Requirements: 5.1, 5.2, 5.3, 5.4_

  - [x] 4.2 Add error serializers to `apps/core/serializers.py`
    - Add `ErrorResponseSerializer` with `code`, `message`, `field` (nullable) fields
    - Add `ValidationErrorResponseSerializer` wrapping envelope structure with errors list
    - _Requirements: 5.5, 5.6_

  - [x]* 4.3 Write property test for decorator parameter injection
    - **Property 7: Decorator parameter injection**
    - **Validates: Requirements 5.1, 5.2, 5.3**

  - [x]* 4.4 Write property test for decorator composition
    - **Property 8: Decorator composition preserves all parameters**
    - **Validates: Requirements 5.4**

- [x] 5. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 6. Add Makefile targets and CI integration
  - [x] 6.1 Add schema-validate and schema-export Makefile targets
    - Add `schema-validate` target running `docker compose exec web python manage.py spectacular --validate --fail-on-warn`
    - Add `schema-export` target running `docker compose exec web python manage.py spectacular --file schema.yml`
    - _Requirements: 6.1, 6.2, 6.3, 6.4_

- [x] 7. Write unit and integration tests
  - [x] 7.1 Create `tests/test_swagger/test_schema_generation.py`
    - Test `spectacular --validate` passes without errors
    - Test schema export round-trip (export + re-validate)
    - _Requirements: 7.1, 7.12_

  - [x] 7.2 Create `tests/test_swagger/test_endpoints.py`
    - Test GET `/api/docs/` returns 200 with Swagger UI HTML
    - Test GET `/api/docs/redoc/` returns 200 with ReDoc HTML
    - Test GET `/api/schema/` returns 200 with valid OpenAPI JSON containing title and version
    - Test all three endpoints return 404 when `ENVIRONMENT=production`
    - _Requirements: 7.2, 7.3, 7.4, 7.9_

  - [x] 7.3 Create `tests/test_swagger/test_auto_tagging.py`
    - Test PulseAutoSchema assigns correct tags from APP_TAG_MAP for each registered app
    - Test explicit `@extend_schema(tags=[...])` overrides auto-tagging
    - _Requirements: 7.7, 7.8_

  - [x] 7.4 Create `tests/test_swagger/test_decorators.py`
    - Test `brand_scoped_endpoint` adds X-Brand-ID parameter to generated schema
    - Test stacking multiple decorators produces schema with all expected parameters and security
    - _Requirements: 7.10, 7.11_

- [x] 8. Final checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for faster MVP
- Each task references specific requirements for traceability
- Checkpoints ensure incremental validation
- Property tests validate universal correctness properties using Hypothesis
- Unit tests validate specific examples and edge cases
- All new modules go in `apps/core/` following existing project structure
- The `ENVIRONMENT` variable defaults to `"development"` so docs are always available in dev/staging
- No database models or migrations are introduced by this feature

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2", "2.1", "3.1", "3.2", "3.3", "4.1", "4.2"] },
    { "id": 2, "tasks": ["2.2", "2.3", "3.4", "3.5", "3.6", "3.7", "4.3", "4.4", "6.1"] },
    { "id": 3, "tasks": ["7.1", "7.2", "7.3", "7.4"] }
  ]
}
```
