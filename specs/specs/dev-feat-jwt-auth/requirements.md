# Requirements: Dynamic Endpoint Permission Gate for AI Service

**Spec ID:** dev-feat-jwt-auth
**Date:** 2026-08-20
**Status:** Draft

## Summary

Build a dynamic, admin-configurable permission system that controls which user roles can access which specific AI service endpoints. Instead of hardcoding `permission_classes` per view, a superadmin registers endpoint-permission mappings in Django admin. At runtime, a DRF permission class checks whether the requesting user's role holds the required permission for the endpoint being accessed.

## Affected Services

- `apps/ai_service/` — permission enforcement on all AI views
- `apps/rbac/` — new model + admin for endpoint-permission mapping

## User Stories

- As a **platform superadmin**, I want to configure which roles can access each AI endpoint from Django admin, so that I can control access without code deployments.
- As a **brand user**, I want to access RAG ingestion and retrieval endpoints only if my role has been granted permission, so that access is controlled.
- As a **consumer user**, I want to access recommendation endpoints only if my role has been granted permission.
- As a **platform admin**, I want changes to take effect immediately (with cache invalidation) without restarting the server.

## Acceptance Criteria

- [ ] New model `EndpointPermission` stores: `view_name` (Django URL name or view class path), `permission_codename`, `http_methods` (optional: restrict to specific HTTP methods), `is_active` flag
- [ ] Django admin interface to CRUD endpoint-permission mappings with search/filter
- [ ] A reusable DRF permission class (`DynamicEndpointPermission`) that looks up the current view's name and checks the user's effective permissions via the existing `PermissionEngine`
- [ ] For consumers (no brand_account context), fallback to checking Django's built-in `user.has_perm()` or role-based check
- [ ] Redis caching of endpoint-permission lookups with invalidation on admin save
- [ ] If no mapping exists for an endpoint, default behavior is configurable (allow or deny) — default: deny
- [ ] Works with the existing JWT auth (no new auth mechanism)
- [ ] Initial seed permissions created for AI service endpoints: `ai_service.ingest_data`, `ai_service.retrieve_data`, `ai_service.query_recommendations`
- [ ] Permissions added to `PERMISSION_MATRIX` in `apps/rbac/constants.py` for appropriate roles

## Scope

### In Scope

- `EndpointPermission` model + migration
- Django admin for managing mappings
- `DynamicEndpointPermission` DRF permission class
- Cache layer with invalidation
- Seed permissions for AI service in `PERMISSION_MATRIX`
- Integration with existing `PermissionEngine` (RBAC+ABAC)

### Out of Scope

- Building the actual AI API views (RAG ingestion, retrieval, recommendations) — separate ticket
- Object-level permissions (this is endpoint-level only)
- UI for managing permissions (admin panel only for now)
- Rate limiting per endpoint (already handled by DRF throttle classes)

## Dependencies

- Existing RBAC system: #[[file:apps/rbac/models.py]], #[[file:apps/rbac/services.py]], #[[file:apps/rbac/permissions.py]]
- Existing permission constants: #[[file:apps/rbac/constants.py]]
- Django admin: #[[file:apps/rbac/admin.py]]
- AI service scaffold: #[[file:apps/ai_service/permissions.py]]

## References

- Current branch: `dev-feat-jwt-auth`
- Existing auth: SimpleJWT with custom claims (role, brand_account_id)
- Existing RBAC: `RBACService` + `PermissionEngine` with Redis caching
