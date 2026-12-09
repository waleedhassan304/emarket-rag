# Implementation Plan: Custom User Roles

## Overview

Extend the existing RBAC system with admin-defined custom roles that bundle permission groups and/or individual permissions. Implementation follows the existing patterns in `apps/rbac/` — new models in `models.py`, service methods in `services.py`, DRF views/serializers, and integration with `PermissionEngine`.

## Tasks

- [x] 1. Create data models and migration
  - [x] 1.1 Add CustomRole and CustomRoleAssignment models to `apps/rbac/models.py`
    - Add `CustomRole` model with fields: name, description, brand_account FK, attached_groups M2M, attached_permissions M2M, created_by FK
    - Add `CustomRoleAssignment` model with fields: user FK, custom_role FK, brand_account FK, assigned_by FK
    - Both inherit from `BaseModel` (includes SoftDeleteModel)
    - Add `UniqueConstraint` with `condition=Q(deleted_at__isnull=True)` for name-per-brand and user-role-brand uniqueness
    - Set `db_table` to `rbac_custom_role` and `rbac_custom_role_assignment`
    - _Requirements: 1.1, 1.2, 4.4, 6.4, 9.1_

  - [x] 1.2 Generate and verify migration
    - Run `python manage.py makemigrations rbac`
    - Verify the migration creates both tables with correct constraints and M2M through tables
    - _Requirements: 1.1, 1.2_

- [x] 2. Implement CustomRoleService in `apps/rbac/services.py`
  - [x] 2.1 Implement `validate_role_name` and `check_escalation_groups` / `check_escalation_permissions` methods
    - Name validation: regex `^[a-zA-Z0-9 _-]+$`, max 100 chars, reject fixed role names
    - Escalation groups: verify admin's hierarchy level >= group's level via `ROLE_HIERARCHY`
    - Escalation permissions: verify admin holds each permission in their effective set; platform_admin bypasses
    - _Requirements: 1.4, 1.5, 8.1, 8.2, 8.3, 8.4_

  - [x] 2.2 Implement `create_role` and `update_role` methods
    - `create_role`: validate name, check escalation for groups and permissions, create CustomRole, set M2M relations, invalidate cache for affected users
    - `update_role`: partial update of name/description/groups/permissions, re-validate name uniqueness on rename, check escalation on new attachments, invalidate cache
    - _Requirements: 1.1, 1.2, 1.3, 2.1, 2.2, 3.1, 3.2, 5.1, 5.2, 5.3, 5.4_

  - [x] 2.3 Implement `delete_role`, `assign_to_user`, `unassign_from_user` methods
    - `delete_role`: soft-delete the role, soft-delete all assignments, invalidate cache for all affected users
    - `assign_to_user`: validate brand_account match, create CustomRoleAssignment, invalidate cache
    - `unassign_from_user`: soft-delete assignment, invalidate cache
    - _Requirements: 4.1, 4.3, 4.4, 6.1, 6.2, 6.3, 6.4, 9.3_

  - [x] 2.4 Implement `list_roles`, `get_role_users`, `get_user_custom_roles`, `get_role_effective_permissions` methods
    - `list_roles`: filter by brand_account, prefetch groups/permissions
    - `get_role_effective_permissions`: union of attached groups' permissions and individual permissions
    - _Requirements: 10.1, 10.2, 10.3, 10.4_

- [x] 3. Extend PermissionEngine for custom role integration
  - [x] 3.1 Add `_custom_role_permissions` method to `PermissionEngine`
    - Query `CustomRoleAssignment` for user+brand_account
    - Collect permissions from each assigned role's attached_groups and attached_permissions
    - Return as `set[str]` of codenames
    - _Requirements: 7.1, 4.1_

  - [x] 3.2 Update `_compute_effective_permissions` to include custom role permissions
    - Formula: (group_perms) UNION (custom_role_perms) UNION (grants) MINUS (revocations)
    - _Requirements: 7.1, 7.3_

  - [x] 3.3 Update `get_effective_permissions_detailed` to annotate custom role sources
    - Add `source="custom_role"` with `role_name` for permissions sourced from custom roles
    - _Requirements: 7.4_

- [x] 4. Checkpoint
  - Ensure all tests pass, ask the user if questions arise.

- [x] 5. Implement API serializers in `apps/rbac/serializers.py`
  - [x] 5.1 Add CustomRole serializers
    - `CustomRoleCreateSerializer`: name, description, group_names list, permission_codenames list
    - `CustomRoleUpdateSerializer`: all fields optional for partial update
    - `CustomRoleAssignSerializer`: user_id UUID field
    - `CustomRoleDetailSerializer`: read-only with id, name, description, brand_account_id, attached_groups, attached_permissions, effective_permissions, timestamps
    - _Requirements: 1.1, 1.4, 2.1, 3.1, 10.1, 10.4_

- [x] 6. Implement API views in `apps/rbac/views.py`
  - [x] 6.1 Implement `CustomRoleListView` and `CustomRoleCreateView`
    - GET `/api/v1/rbac/custom-roles/` — list all custom roles for the brand
    - POST `/api/v1/rbac/custom-roles/` — create a new custom role
    - Require `IsAuthenticated` + `HasMinimumRole(brand_admin)`
    - Resolve brand_account from `X-Brand-Account-ID` header
    - _Requirements: 1.1, 10.1, 10.4_

  - [x] 6.2 Implement `CustomRoleDetailView`, `CustomRoleUpdateView`, `CustomRoleDeleteView`
    - GET `/api/v1/rbac/custom-roles/<uuid:role_id>/` — role detail with effective perms
    - PATCH `/api/v1/rbac/custom-roles/<uuid:role_id>/` — update role
    - DELETE `/api/v1/rbac/custom-roles/<uuid:role_id>/` — soft-delete role
    - _Requirements: 5.1, 5.2, 5.3, 6.1, 6.2, 6.3, 6.4_

  - [x] 6.3 Implement `CustomRoleAssignView`, `CustomRoleUnassignView`, `CustomRoleUsersView`, `UserCustomRolesView`
    - POST `/api/v1/rbac/custom-roles/<uuid:role_id>/assign/` — assign role to user
    - POST `/api/v1/rbac/custom-roles/<uuid:role_id>/unassign/` — unassign role from user
    - GET `/api/v1/rbac/custom-roles/<uuid:role_id>/users/` — list users with this role
    - GET `/api/v1/rbac/custom-roles/user/<uuid:user_id>/` — list custom roles for a user
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 10.2, 10.3_

  - [x] 6.4 Register URL patterns in `apps/rbac/urls.py`
    - Add all 9 endpoints under the `/api/v1/rbac/custom-roles/` prefix
    - _Requirements: 1.1, 4.1, 5.1, 6.1, 10.1_

- [x] 7. Checkpoint
  - Ensure all tests pass, ask the user if questions arise.

- [x] 8. Write unit tests
  - [x] 8.1 Create `apps/rbac/tests/test_custom_role_crud.py`
    - Test create role with valid name, duplicate name rejection, invalid name format, fixed role name collision
    - Test update role name/description/groups/permissions
    - Test soft-delete role and cascading assignment removal
    - Test name reuse after soft-delete (unique constraint with deleted_at condition)
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 5.1, 5.2, 5.3, 5.4, 6.1, 6.2, 6.3, 6.4_

  - [x] 8.2 Create `apps/rbac/tests/test_custom_role_assignment.py`
    - Test assign/unassign lifecycle
    - Test multiple custom roles on single user
    - Test cross-tenant assignment rejection
    - Test cache invalidation on assignment changes
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 7.2, 9.3_

  - [x] 8.3 Create `apps/rbac/tests/test_custom_role_api.py`
    - Test all 9 API endpoints for success cases
    - Test auth requirements (unauthenticated → 401, insufficient role → 403)
    - Test serializer validation and error responses
    - Test brand_account scoping on all endpoints
    - _Requirements: 1.1, 4.1, 5.1, 6.1, 8.3, 9.1, 9.2, 10.1, 10.2, 10.3, 10.4_

- [x] 9. Write property-based tests (Hypothesis)
  - [x]* 9.1 Create `apps/rbac/tests/test_property_custom_roles_formula.py`
    - **Property 1: Effective Permission Formula**
    - Generate arbitrary combinations of fixed groups, custom roles with attached groups/permissions, individual grants, and revocations
    - Assert computed effective permissions equals (group_perms UNION custom_role_perms UNION grants) MINUS revocations
    - `@settings(max_examples=200, deadline=None)`
    - **Validates: Requirements 7.1, 7.3, 4.1, 4.2, 4.3, 2.1, 2.2, 3.1, 3.3, 5.3, 5.4, 6.2**

  - [x]* 9.2 Create `apps/rbac/tests/test_property_custom_roles_validation.py`
    - **Property 2: Name Validation**
    - Generate arbitrary strings and verify acceptance iff matches `^[a-zA-Z0-9 _-]+$`, length 1-100, and not a fixed role name
    - `@settings(max_examples=200, deadline=None)`
    - **Validates: Requirements 1.4, 1.5**

  - [x]* 9.3 Create `apps/rbac/tests/test_property_custom_roles_isolation.py`
    - **Property 3: Tenant Isolation**
    - Generate user with custom role assignments in brand A, compute permissions in brand B, assert no leakage
    - `@settings(max_examples=100, deadline=None)`
    - **Validates: Requirements 9.1, 9.2, 9.3, 9.4, 4.4**

  - [x]* 9.4 Create `apps/rbac/tests/test_property_custom_roles_escalation.py`
    - **Property 4: Escalation Prevention**
    - Generate non-platform_admin users with various permission sets, attempt escalation, assert rejection
    - Generate platform_admin users, assert all operations succeed
    - `@settings(max_examples=100, deadline=None)`
    - **Validates: Requirements 8.1, 8.2, 8.3, 8.4**

  - [x]* 9.5 Create `apps/rbac/tests/test_property_custom_roles_annotation.py`
    - **Property 5: Source Annotation Correctness**
    - Generate users with custom roles, call `get_effective_permissions_detailed`, verify source annotations
    - `@settings(max_examples=100, deadline=None)`
    - **Validates: Requirements 7.4**

  - [x]* 9.6 Create `apps/rbac/tests/test_property_custom_roles_listing.py`
    - **Property 6: Listing Completeness**
    - Generate custom roles with various attachments, list them, verify all fields present and effective permissions match union computation
    - `@settings(max_examples=100, deadline=None)`
    - **Validates: Requirements 10.1, 10.4**

- [x] 10. Write integration tests
  - [x]* 10.1 Create `apps/rbac/tests/test_custom_role_integration.py`
    - Test cache invalidation on role attachment change (verify Redis cache cleared)
    - Test live reference behavior: modify group permissions, verify custom role reflects change
    - Test soft delete + unique constraint: delete role, create new with same name
    - Test full lifecycle: create role → attach groups/perms → assign user → verify effective permissions → unassign → verify removed
    - _Requirements: 2.3, 5.1, 6.2, 6.3, 7.1, 7.2_

- [x] 11. Final checkpoint
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for faster MVP
- Each task references specific requirements for traceability
- Checkpoints ensure incremental validation
- Property tests validate universal correctness properties from the design document
- Unit tests validate specific examples and edge cases
- All models use `BaseModel` (includes `SoftDeleteModel`) — use `.objects` for default queries
- Cache invalidation uses existing `PermissionEngine.invalidate_cache(user, brand_account)`
- Escalation checks reuse `ROLE_HIERARCHY` from existing RBAC infrastructure

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2"] },
    { "id": 2, "tasks": ["2.1", "5.1"] },
    { "id": 3, "tasks": ["2.2", "2.3", "2.4"] },
    { "id": 4, "tasks": ["3.1"] },
    { "id": 5, "tasks": ["3.2", "3.3"] },
    { "id": 6, "tasks": ["6.1", "6.2", "6.3"] },
    { "id": 7, "tasks": ["6.4"] },
    { "id": 8, "tasks": ["8.1", "8.2", "8.3"] },
    { "id": 9, "tasks": ["9.1", "9.2", "9.3", "9.4", "9.5", "9.6", "10.1"] }
  ]
}
```
