# Implementation Plan: ABAC User Permissions

## Overview

This plan implements the ABAC layer on top of the existing RBAC system: a new `UserPermissionOverride` model, a `PermissionEngine` service (effective-permission computation, grant/revoke, copy, caching, escalation prevention), new serializers/views/URLs under `/api/v1/rbac/permissions/`, and admin registration. Work proceeds bottom-up: model → core computation → mutation methods → copy → API layer → admin, with property tests placed immediately after the logic they validate.

## Tasks

- [x] 1. Add `UserPermissionOverride` data model
  - [x] 1.1 Define `UserPermissionOverride` in `apps/rbac/models.py`
    - Fields: `user` (FK to `AUTH_USER_MODEL`), `brand_account` (FK to `identity.BrandAccount`, required/not-null), `permission` (FK to `auth.Permission`), `action` (`grant`/`revoke` choices), `granted_by` (FK, nullable, `SET_NULL`)
    - Add `UniqueConstraint` on `(user, brand_account, permission)` and `db_table = "rbac_user_permission_override"`
    - _Requirements: 2.1, 3.1, 8.1_

  - [x] 1.2 Generate and apply the migration for `UserPermissionOverride`
    - Run `makemigrations`/`migrate` for `apps/rbac`; no data migration required
    - _Requirements: 2.1, 3.1, 8.1_

- [x] 2. Implement effective permission computation in `PermissionEngine`
  - [x] 2.1 Create `PermissionEngine` in `apps/rbac/services.py` with `get_effective_permissions` and `get_effective_permissions_detailed`
    - `get_effective_permissions`: cached (`abac:{user_id}:{brand_account_id}`, TTL from `settings.ABAC_CACHE_TTL`, default 300s) computation of `(group perms) UNION (grants) MINUS (revocations)`, scoped to `brand_account`
    - `get_effective_permissions_detailed`: uncached, returns list annotated with source (`group`/`grant`/`revoked`)
    - Reuse `RBACService.get_user_roles` for group-level lookups; do not duplicate that logic
    - _Requirements: 1.1, 1.3, 4.1, 4.3, 4.4, 8.2, 8.3, 8.4_

  - [x]* 2.2 Write property test for effective permission formula
    - **Property 1: Effective permission computation formula**
    - **Validates: Requirements 1.1, 1.3, 3.1, 3.2, 3.4, 4.1**
    - File: `apps/rbac/tests/test_property_1_effective_permissions_formula.py`

  - [x]* 2.3 Write property test for group assignment live reference
    - **Property 2: Group assignment is a live reference, not a copy**
    - **Validates: Requirements 1.2**
    - File: `apps/rbac/tests/test_property_2_group_live_reference.py`

  - [x]* 2.4 Write property test for organization scoping isolation
    - **Property 10: Organization scoping isolation**
    - **Validates: Requirements 8.1, 8.2, 8.3, 8.4**
    - File: `apps/rbac/tests/test_property_10_org_scoping_isolation.py`

- [x] 3. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 4. Implement grant, revoke, and cache invalidation in `PermissionEngine`
  - [x] 4.1 Implement `PermissionEngine.grant_permission` in `apps/rbac/services.py`
    - Escalation check: verify `codename in get_effective_permissions(admin_user, brand_account)` unless `admin_user` holds `platform_admin`; raise a `PermissionDenied`-style exception otherwise
    - Idempotent via `update_or_create(action="grant")`
    - _Requirements: 2.1, 2.2, 2.3, 6.1, 6.3, 6.4_

  - [x] 4.2 Implement `PermissionEngine.revoke_permission` and `PermissionEngine.invalidate_cache`; wire into `RBACService`
    - `revoke_permission`: idempotent via `update_or_create(action="revoke")`, no escalation check
    - `invalidate_cache`: deletes the `abac:{user_id}:{brand_id}` key
    - Every mutating method calls `invalidate_cache`; add a call to `PermissionEngine.invalidate_cache` inside `RBACService.assign_role` and `RBACService.revoke_role` alongside their existing `RBACService.invalidate_cache` call
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 4.2_

  - [x]* 4.3 Write property test for individual grant application
    - **Property 3: Individual grant application**
    - **Validates: Requirements 2.1, 2.2**
    - File: `apps/rbac/tests/test_property_3_grant_application.py`

  - [x]* 4.4 Write property test for idempotence of grant and revoke
    - **Property 4: Idempotence of grant and revoke operations**
    - **Validates: Requirements 2.3, 3.3**
    - File: `apps/rbac/tests/test_property_4_idempotence.py`

  - [x]* 4.5 Write property test for cache consistency and invalidation
    - **Property 5: Cache consistency and invalidation**
    - **Validates: Requirements 4.2, 4.3, 4.4**
    - File: `apps/rbac/tests/test_property_5_cache_consistency.py`

  - [x]* 4.6 Write property test for escalation prevention
    - **Property 7: Escalation prevention**
    - **Validates: Requirements 6.1, 6.2, 6.3**
    - File: `apps/rbac/tests/test_property_7_escalation_prevention.py`

  - [x]* 4.7 Write property test for platform admin escalation bypass
    - **Property 8: Platform admin escalation bypass**
    - **Validates: Requirements 6.4**
    - File: `apps/rbac/tests/test_property_8_platform_admin_bypass.py`

- [x] 5. Implement permission copying in `PermissionEngine`
  - [x] 5.1 Implement `PermissionEngine.copy_permissions` in `apps/rbac/services.py`
    - Full copy (`codenames=None`): replicate source's group assignments and individual grants to target
    - Selective copy (`codenames` provided): grant only the selected permissions as individual grants
    - Never copies revocations in either mode
    - _Requirements: 5.1, 5.2, 5.3_

  - [x]* 5.2 Write property test for permission copy semantics
    - **Property 6: Permission copy semantics**
    - **Validates: Requirements 5.1, 5.2, 5.3**
    - File: `apps/rbac/tests/test_property_6_copy_semantics.py`

- [x] 6. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 7. Implement serializers for ABAC endpoints
  - [x] 7.1 Add `PermissionGrantSerializer`, `PermissionRevokeSerializer`, `PermissionCopySerializer`, `EffectivePermissionSerializer`, `PermissionRegistrySerializer` to `apps/rbac/serializers.py`
    - Follow the existing `Serializer` (not `ModelSerializer`) pattern used for `RoleAssignSerializer`
    - Validate permission codenames against `Permission.objects` (400 on invalid); `PermissionCopySerializer` validates source user existence (400 if missing)
    - _Requirements: 2.4, 5.4, 7.4_

  - [x]* 7.2 Write unit tests for serializer validation
    - Invalid/non-existent permission codename returns a descriptive validation error (Requirement 2.4)
    - Non-existent source user on copy returns a descriptive validation error (Requirement 5.4)
    - File: `apps/rbac/tests/test_serializers.py`
    - _Requirements: 2.4, 5.4_

- [x] 8. Implement views and wire URL routing
  - [x] 8.1 Implement `PermissionGrantView` and `PermissionRevokeView` in `apps/rbac/views.py`
    - `APIView` + `get_permissions()` pattern gated by `HasMinimumRole(ROLE_HIERARCHY["brand_admin"])`
    - Require `X-Brand-Account-ID` resolved via existing `RBACMiddleware`; return 400 if unresolved
    - Grant view returns 403 on escalation failure (via `PermissionEngine.grant_permission`); both return success for idempotent repeat operations
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 3.1, 3.2, 3.3, 3.4, 6.1, 6.3, 6.4_

  - [x] 8.2 Implement `PermissionCopyView` in `apps/rbac/views.py`
    - Accepts optional `codenames` list; full copy when omitted, selective grant-only copy when present
    - Returns 400 for non-existent source user
    - _Requirements: 5.1, 5.2, 5.3, 5.4_

  - [x] 8.3 Implement `UserEffectivePermissionsView` and `PermissionRegistryView` in `apps/rbac/views.py`
    - Effective permissions view returns groups, permissions (with source), and a separate `revoked` list
    - Registry view returns `Permission.objects.all()`
    - _Requirements: 4.1, 7.1, 7.2, 7.3, 7.4_

  - [x] 8.4 Register new routes in `apps/rbac/urls.py`
    - `permissions/grant/`, `permissions/revoke/`, `permissions/copy/`, `permissions/users/<uuid:user_id>/`, `permissions/registry/`
    - _Requirements: 7.1, 7.4_

  - [x]* 8.5 Write property test for permission listing reflecting effective state and sources
    - **Property 9: Permission listing reflects effective state and sources**
    - **Validates: Requirements 7.1, 7.2, 7.3**
    - File: `apps/rbac/tests/test_property_9_permission_listing.py`

  - [x]* 8.6 Write unit tests for API error handling paths
    - Invalid permission codename on grant returns 400 (Requirement 2.4)
    - Non-existent source user on copy returns 400 (Requirement 5.4)
    - Missing/invalid `X-Brand-Account-ID` returns 400
    - Idempotent grant-already-granted and revoke-not-held return success rather than error (Requirements 2.3, 3.3)
    - File: `apps/rbac/tests/test_error_handling.py`
    - _Requirements: 2.4, 5.4, 2.3, 3.3_

  - [x]* 8.7 Write integration test for grant-to-read end-to-end flow
    - `PermissionGrantView` → DB write → `PermissionEngine.invalidate_cache` → subsequent `GET .../users/<id>/` reflects the grant through the API layer
    - File: `apps/rbac/tests/test_integration_grant_flow.py`
    - _Requirements: 4.2, 4.3, 4.4_

- [x] 9. Register `UserPermissionOverride` in Django admin
  - [x] 9.1 Add `UserPermissionOverrideAdmin` to `apps/rbac/admin.py`
    - List/search/filter by `user`, `brand_account`, `action`, matching the existing `UserOrganizationRoleAdmin` pattern
    - _Requirements: 8.1_

- [x] 10. Final checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for faster MVP.
- Each task references specific requirements for traceability.
- Checkpoints ensure incremental validation.
- Property tests validate the 10 universal correctness properties defined in `design.md`; each is implemented as a Hypothesis test with `@settings(max_examples=100)` and a comment referencing its property number.
- Unit and integration tests validate specific examples, error paths, and end-to-end wiring — complementary to the property tests.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2", "9.1"] },
    { "id": 2, "tasks": ["2.1", "7.1"] },
    { "id": 3, "tasks": ["2.2", "2.3", "2.4", "4.1", "7.2"] },
    { "id": 4, "tasks": ["4.2"] },
    { "id": 5, "tasks": ["4.3", "4.4", "4.5", "4.6", "4.7", "5.1"] },
    { "id": 6, "tasks": ["5.2", "8.1"] },
    { "id": 7, "tasks": ["8.2"] },
    { "id": 8, "tasks": ["8.3"] },
    { "id": 9, "tasks": ["8.4", "8.5"] },
    { "id": 10, "tasks": ["8.6", "8.7"] }
  ]
}
```
