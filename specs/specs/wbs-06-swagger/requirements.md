# Requirements: Swagger / API Documentation (drf-spectacular)

**Spec ID:** wbs-06-swagger
**Date:** 2025-01-27
**Status:** Draft

## Summary

Implement OpenAPI 3.0 schema generation, interactive API documentation (Swagger UI and ReDoc), a standardised response envelope convention, per-app schema tagging, and reusable schema customisation helpers for the Pulse platform using drf-spectacular. This enables discoverable, self-documenting APIs with consistent response formatting across all services.

## Affected Services

- `pulse` (project-level settings and URL configuration)
- `apps/core` (schema utilities, envelope renderer, auto-tagging, decorators)
- All app modules (auto-tagged via PulseAutoSchema)

## Glossary

- **Schema_Generator**: The drf-spectacular component that produces an OpenAPI 3.0 specification from registered DRF views
- **Swagger_UI**: The interactive web interface at `/api/docs/` serving the SpectacularSwaggerView
- **ReDoc_UI**: The documentation interface at `/api/docs/redoc/` serving the SpectacularRedocView
- **Schema_Endpoint**: The raw OpenAPI JSON/YAML download endpoint at `/api/schema/`
- **Envelope_Renderer**: A custom DRF renderer that wraps all API responses in a `{data, meta, errors}` structure
- **Envelope_Pagination**: A custom cursor-based pagination class that places pagination metadata inside the envelope `meta` field
- **Envelope_Exception_Handler**: A custom DRF exception handler that formats all errors into the envelope `errors` array
- **PulseAutoSchema**: A subclass of drf-spectacular's AutoSchema that auto-tags views based on their Django app label
- **APP_TAG_MAP**: A dictionary mapping Django app labels to human-readable API tag names
- **Brand_Scoped_Decorator**: A reusable `@extend_schema` decorator that adds `X-Brand-ID` header parameter documentation
- **Conditional_Serving**: Logic that disables Swagger UI and ReDoc in production environments

## User Stories

- As a developer, I want auto-generated OpenAPI 3.0 documentation from DRF views, so that the API specification stays in sync with the codebase
- As a developer, I want interactive Swagger UI and ReDoc interfaces, so that I can explore and test API endpoints during development
- As a mobile developer, I want a downloadable OpenAPI schema file, so that I can generate client SDKs for the Pulse API
- As a developer, I want a standardised response envelope wrapping all responses, so that consumers have a predictable format for success, error, and paginated responses
- As a developer, I want automatic per-app tagging of endpoints, so that the documentation is logically grouped without manual annotation on every view
- As a developer, I want reusable schema decorators for common patterns (brand-scoped, authenticated, paginated), so that I can document endpoints consistently with minimal boilerplate
- As a platform operator, I want API documentation disabled in production, so that internal implementation details are not exposed publicly

## Requirements

### Requirement 1: drf-spectacular Installation and Configuration

**User Story:** As a developer, I want drf-spectacular installed and configured, so that OpenAPI 3.0 schemas are generated from DRF views automatically.

#### Acceptance Criteria

1. THE `requirements/base.txt` file SHALL include `drf-spectacular>=0.27` as a dependency
2. THE `base.py` settings file SHALL include `'drf_spectacular'` in `INSTALLED_APPS`
3. THE `base.py` settings file SHALL set `REST_FRAMEWORK['DEFAULT_SCHEMA_CLASS']` to `'drf_spectacular.openapi.AutoSchema'`
4. THE `base.py` settings file SHALL define a `SPECTACULAR_SETTINGS` dictionary with `TITLE` set to `'Pulse API'`, `VERSION` set to `'1.0.0'`, and `DESCRIPTION` containing the platform summary
5. THE `SPECTACULAR_SETTINGS` SHALL configure `SECURITY` with a `BearerAuth` scheme of type `http`, scheme `bearer`, and bearerFormat `JWT`
6. THE `SPECTACULAR_SETTINGS` SHALL set `COMPONENT_SPLIT_REQUEST` to True to generate separate request and response schemas
7. THE `SPECTACULAR_SETTINGS` SHALL define a `TAGS` list containing entries for: Auth, Identity, RBAC, Intents, Catalog, Offers, Transactions, Notifications, Analytics, Gifting, Subscriptions, Tracking, Admin, Health — each with a `name` and `description` field
8. THE `SPECTACULAR_SETTINGS` SHALL configure `SWAGGER_UI_SETTINGS` with `deepLinking` set to True, `persistAuthorization` set to True, and `filter` set to True
9. WHEN `python manage.py spectacular --validate` is executed, THE Schema_Generator SHALL produce a valid OpenAPI 3.0 schema without errors

### Requirement 2: URL Configuration for Documentation Endpoints

**User Story:** As a developer, I want documentation endpoints available at well-known paths, so that the API is discoverable during development.

#### Acceptance Criteria

1. THE Pulse project SHALL expose the Schema_Endpoint at `GET /api/schema/` returning the OpenAPI specification in JSON format
2. THE Pulse project SHALL expose the Swagger_UI at `GET /api/docs/` rendering the SpectacularSwaggerView with the schema URL pointing to the Schema_Endpoint
3. THE Pulse project SHALL expose the ReDoc_UI at `GET /api/docs/redoc/` rendering the SpectacularRedocView with the schema URL pointing to the Schema_Endpoint
4. WHEN the `ENVIRONMENT` setting is set to `'production'`, THE Pulse project SHALL return HTTP 404 for requests to `/api/docs/`, `/api/docs/redoc/`, and `/api/schema/`
5. WHILE the `ENVIRONMENT` setting is set to `'development'` or `'staging'`, THE Pulse project SHALL serve all three documentation endpoints with HTTP 200

### Requirement 3: Response Envelope Convention

**User Story:** As a developer, I want all API responses wrapped in a consistent envelope, so that consumers can rely on a predictable response structure.

#### Acceptance Criteria

1. THE Envelope_Renderer SHALL wrap successful responses in the format `{"data": <response_body>, "meta": {"request_id": "<correlation_id>", "timestamp": "<iso8601>"}, "errors": null}`
2. THE Envelope_Renderer SHALL set the response content type to `application/json`
3. WHEN a response has HTTP status code in the 2xx range, THE Envelope_Renderer SHALL place the serialized response body in the `data` field and set `errors` to null
4. THE Envelope_Pagination SHALL implement cursor-based pagination and place pagination metadata (`cursor`, `count`, `next`, `previous`) inside the envelope `meta` field
5. WHEN a paginated response is rendered, THE Envelope_Pagination SHALL place the list of results in the `data` field and pagination fields in `meta`
6. THE Envelope_Exception_Handler SHALL format all exceptions into the envelope structure `{"data": null, "meta": {"request_id": "<correlation_id>"}, "errors": [{"code": "<error_code>", "message": "<detail>", "field": "<field_name_or_null>"}]}`
7. WHEN a DRF `ValidationError` is raised with field-level errors, THE Envelope_Exception_Handler SHALL produce one entry per field in the `errors` array with the `field` attribute set to the field name
8. WHEN a non-field error is raised, THE Envelope_Exception_Handler SHALL produce an entry in the `errors` array with `field` set to null
9. IF an unhandled server error occurs, THEN THE Envelope_Exception_Handler SHALL return HTTP 500 with `errors` containing a single entry with `code` set to `'server_error'` and `message` set to `'An unexpected error occurred.'` without exposing internal details
10. FOR ALL valid API responses processed by Envelope_Renderer, the output SHALL contain exactly the three top-level keys: `data`, `meta`, `errors` (invariant property)
11. FOR ALL error responses processed by Envelope_Exception_Handler, `data` SHALL be null and `errors` SHALL be a non-empty list (invariant property)

### Requirement 4: Per-App Schema Auto-Tagging

**User Story:** As a developer, I want endpoints automatically tagged by their app, so that documentation is grouped logically without per-view annotation.

#### Acceptance Criteria

1. THE PulseAutoSchema SHALL be a subclass of `drf_spectacular.openapi.AutoSchema`
2. WHEN a view does not have an explicit `@extend_schema(tags=[...])` annotation, THE PulseAutoSchema SHALL assign a tag based on the view's Django app label using the APP_TAG_MAP
3. THE APP_TAG_MAP SHALL contain these mappings: `identity` → `'Identity'`, `rbac` → `'RBAC'`, `intent` → `'Intents'`, `catalog` → `'Catalog'`, `offer` → `'Offers'`, `transaction` → `'Transactions'`, `notification` → `'Notifications'`, `analytics` → `'Analytics'`, `gifting` → `'Gifting'`, `subscription` → `'Subscriptions'`, `tracking` → `'Tracking'`, `core` → `'Health'`
4. WHEN a view has an explicit `@extend_schema(tags=[...])` annotation, THE PulseAutoSchema SHALL use the explicitly provided tags instead of the auto-generated tag
5. THE `base.py` settings file SHALL set `REST_FRAMEWORK['DEFAULT_SCHEMA_CLASS']` to the PulseAutoSchema class path
6. IF a view's app label is not present in APP_TAG_MAP, THEN THE PulseAutoSchema SHALL use the app label in title case as the tag name

### Requirement 5: Schema Customisation Helpers

**User Story:** As a developer, I want reusable decorators for common endpoint patterns, so that I can document endpoints consistently with minimal boilerplate.

#### Acceptance Criteria

1. THE `core` app SHALL provide a `brand_scoped_endpoint` decorator that adds an `X-Brand-ID` header parameter (type string, required, description referencing brand UUID for multi-tenant scoping) and a 403 error response to the schema
2. THE `core` app SHALL provide an `api_auth_required` decorator that adds the `BearerAuth` security requirement and 401 error response to the schema
3. THE `core` app SHALL provide an `api_paginated` decorator that documents cursor-based pagination query parameters (`cursor`, `page_size`) in the schema
4. WHEN multiple schema decorators are stacked on a single view method, THE decorators SHALL compose correctly without overwriting each other's parameters or responses
5. THE `core` app SHALL provide an `ErrorResponseSerializer` with fields `code` (string), `message` (string), and `field` (nullable string) for consistent error documentation in the schema
6. THE `core` app SHALL provide a `ValidationErrorResponseSerializer` wrapping a list of `ErrorResponseSerializer` entries within the envelope structure for use in 400 response documentation

### Requirement 6: Schema Validation and CI Integration

**User Story:** As a developer, I want schema validation in CI, so that schema-breaking changes are caught before merge.

#### Acceptance Criteria

1. WHEN `make schema-validate` is executed, THE Makefile target SHALL run `python manage.py spectacular --validate --fail-on-warn` and return exit code 0 on success
2. WHEN `make schema-export` is executed, THE Makefile target SHALL run `python manage.py spectacular --file schema.yml` and write the schema to `schema.yml` at the repository root
3. IF schema validation fails with warnings or errors, THEN THE `schema-validate` command SHALL return a non-zero exit code
4. THE generated schema file SHALL be a valid OpenAPI 3.0 document parseable by standard OpenAPI validators

### Requirement 7: Testing and Verification

**User Story:** As a developer, I want comprehensive tests for all documentation components, so that schema generation, envelope formatting, and auto-tagging are verified.

#### Acceptance Criteria

1. THE test suite SHALL include a test verifying that `python manage.py spectacular --validate` passes without errors or warnings
2. THE test suite SHALL include a test verifying that `GET /api/docs/` returns HTTP 200 with an HTML response containing Swagger UI markup
3. THE test suite SHALL include a test verifying that `GET /api/docs/redoc/` returns HTTP 200 with an HTML response containing ReDoc markup
4. THE test suite SHALL include a test verifying that `GET /api/schema/` returns HTTP 200 with a valid OpenAPI 3.0 JSON document containing the configured title and version
5. THE test suite SHALL include property-based tests for Envelope_Renderer verifying that all rendered responses contain exactly the keys `data`, `meta`, `errors` regardless of input payload structure
6. THE test suite SHALL include property-based tests for Envelope_Exception_Handler verifying that all error responses have `data` set to null and `errors` as a non-empty list regardless of the exception type
7. THE test suite SHALL include tests verifying that PulseAutoSchema assigns correct tags based on APP_TAG_MAP for views in each registered app
8. THE test suite SHALL include tests verifying that explicit `@extend_schema(tags=[...])` overrides the auto-generated tag
9. THE test suite SHALL include tests verifying that Conditional_Serving returns HTTP 404 for documentation endpoints when `ENVIRONMENT` is set to `'production'`
10. THE test suite SHALL include tests verifying that `brand_scoped_endpoint` decorator adds the `X-Brand-ID` parameter to the generated schema
11. THE test suite SHALL include tests verifying that stacking multiple decorators (`brand_scoped_endpoint`, `api_auth_required`, `api_paginated`) produces a schema containing all expected parameters and security requirements
12. THE test suite SHALL include a round-trip test verifying that exporting the schema via `schema-export` and re-validating the exported file produces no errors

## Scope

### In Scope

- drf-spectacular installation and `SPECTACULAR_SETTINGS` configuration
- URL endpoints for schema download, Swagger UI, and ReDoc
- Conditional serving (disabled in production)
- Response envelope renderer, pagination, and exception handler
- Per-app auto-tagging via PulseAutoSchema subclass
- Reusable schema decorators (`brand_scoped_endpoint`, `api_auth_required`, `api_paginated`)
- Error response serializers for schema documentation
- Makefile targets for schema validation and export
- Unit, property-based, and integration tests for all components

### Out of Scope

- Annotating existing views with `@extend_schema` (each app adds annotations as endpoints are built)
- API versioning strategy beyond the existing `/api/v1/` prefix
- Rate limiting documentation (covered in separate WBS)
- WebSocket or async endpoint documentation
- External API gateway or proxy configuration
- Client SDK generation (consumers use the exported schema directly)
- Custom Swagger UI theming or branding

## Dependencies

- WBS-01 (Django project scaffolding — settings module, URL configuration, core app)
- WBS-07 (Middleware — Correlation ID middleware provides `request_id` for envelope `meta`)
- `drf-spectacular>=0.27` (PyPI package)
- Django REST Framework (already in base dependencies)

## References

- #[[file:wbs/wbs-06-swagger.md]] — Full work breakdown structure for this feature
- #[[file:.kiro/steering/product.md]] — Pulse platform product overview
- #[[file:.kiro/steering/code-style.md]] — Code style conventions
- #[[file:.kiro/steering/testing.md]] — Testing policy and conventions
