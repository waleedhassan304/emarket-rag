# Implementation Plan: WBS-03 Role-Based Access Control (RBAC)

## Overview

This plan implements a hierarchical RBAC system for Pulse using Django's native `auth.Group` and `auth.Permission` framework, extended with organization-scoped role assignments via a `UserOrganizationRole` bridge model. The implementation layers: data models → service layer → middleware → permission classes → API endpoints → admin integration, with Redis caching throughout. Tasks are ordered so foundational models come first, followed by service logic, middleware, permissions, API, and admin.

## Tasks

- [x] 1. Data layer — BrandAccount model and RBAC models
  - [x] 1.1 Create BrandAccount model in apps/identity/models.py
    - Add `BrandAccount` model extending `BaseModel` with fields: `name` (CharField, max_length=255), `slug` (SlugField, max_length=100, unique), `is_active` (BooleanField, default=True), `owner` (FK to User, SET_NULL, nullable, related_name="owned_brands")
    - Set `db_table = "identity_brand_account"`
    - Add `__str__` returning `self.name`
    - _Requirements: 4.1, 4.5_

  - [x] 1.2 Create UserOrganizationRole model in apps/rbac/models.py
    - Add `UserOrganizationRole` model extending `BaseModel` with fields: `user` (FK to User, CASCADE, related_name="organization_roles"), `group` (FK to auth.Group, CASCADE, related_name="organization_assignments"), `brand_account` (FK to BrandAccount, CASCADE, nullable, blank, related_name="role_assignments"), `is_active` (BooleanField, default=True), `assigned_at` (DateTimeField, auto_now_add), `assigned_by` (FK to User, SET_NULL, nullable, blank, related_name="roles_assigned")
    - Add `UniqueConstraint` on `(user, group, brand_account)` with name `unique_user_group_brand`
    - Set `db_table = "rbac_user_organization_role"`
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5_

  - [x] 1.3 Create role hierarchy constants in apps/rbac/constants.py
    - Define `ROLE_HIERARCHY` dict: consumer=10, brand_staff=20, brand_admin=30, brand_owner=40, platform_admin=100
    - Define `PERMISSION_MATRIX` dict mapping each role to its list of permission codenames
    - Define `VALID_ROLE_NAMES` as a set of the 5 valid group names
    - _Requirements: 1.2, 3.1, 3.2, 3.3, 3.4, 3.5_

  - [x] 1.4 Generate migrations for BrandAccount and UserOrganizationRole
    - Run `makemigrations identity` for BrandAccount model
    - Run `makemigrations rbac` for UserOrganizationRole model
    - Verify migration dependencies are correct (rbac depends on identity)
    - _Requirements: 4.1_

  - [x] 1.5 Create data migration for Django Groups and Permissions
    - Create `apps/rbac/migrations/0002_create_groups_permissions.py` as a data migration
    - Forward: create 5 auth.Group records (consumer, brand_staff, brand_admin, brand_owner, platform_admin), create custom permissions if not exists, apply PERMISSION_MATRIX to assign permissions to groups
    - Reverse: remove the 5 groups (permissions stay as they're tied to models)
    - Ensure idempotency — use `get_or_create` for groups, check existing permissions before assigning
    - _Requirements: 1.1, 1.3, 1.4, 2.1, 2.2, 2.3, 3.6_

  - [x]* 1.6 Write property test for permission matrix idempotence
    - **Property 1: Permission Matrix Idempotence**
    - For any initial permission state, applying the permission matrix function produces exactly the canonical state defined in PERMISSION_MATRIX regardless of how many times applied
    - Test file: `apps/rbac/tests/test_migrations.py`
    - **Validates: Requirements 3.6**

  - [x]* 1.7 Write property test for unique constraint on role assignment
    - **Property 2: Unique Constraint on Role Assignment**
    - For any user, group, and brand_account combination, creating a second UserOrganizationRole with the same triple raises IntegrityError
    - Test file: `apps/rbac/tests/test_models.py`
    - **Validates: Requirements 4.2**

  - [x]* 1.8 Write property test for cascade delete
    - **Property 3: Cascade Delete Preserves Data Integrity**
    - For any user with N role assignments, deleting the user results in zero UserOrganizationRole records referencing that user. Similarly for brand_account deletion.
    - Test file: `apps/rbac/tests/test_models.py`
    - **Validates: Requirements 4.4, 4.5**

- [x] 2. Checkpoint — Verify data layer
  - Ensure all migrations apply cleanly, models are created, data migration is idempotent. Ask the user if questions arise.

- [x] 3. Service layer — RBACService with Redis caching
  - [x] 3.1 Implement RBACService in apps/rbac/services.py
    - Implement `assign_role(user, group_name, brand_account=None, assigned_by=None)`: validate group_name exists in VALID_ROLE_NAMES (raise ValidationError if not), add user to Django Group, create UserOrganizationRole record, invalidate cache
    - Implement `revoke_role(user, group_name, brand_account=None)`: remove user from Django Group, deactivate UserOrganizationRole (set is_active=False), invalidate cache
    - Implement `get_user_roles(user, brand_account=None)`: return set of active group names, filtered by brand_account if provided (include global roles where brand_account is null)
    - Implement `has_org_permission(user, perm_codename, brand_account)`: platform_admin bypass (return True), else check user has active role in brand_account whose group contains the permission
    - Implement `get_cache_key(user_id, brand_account_id)`: return `f"rbac:{user_id}:{brand_account_id}"`
    - Implement `invalidate_cache(user)`: delete all cache entries for user using pattern matching
    - Use Django's `cache` framework with Redis backend, TTL=300s
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 6.1, 6.2, 6.3, 6.4_

  - [x]* 3.2 Write property test for assign/revoke round-trip
    - **Property 4: Assign/Revoke Round-Trip**
    - For any valid user, group_name, and brand_account, assign_role followed by revoke_role results in is_active=False and user no longer in Django Group
    - Test file: `apps/rbac/tests/test_services.py`
    - **Validates: Requirements 5.1, 5.2**

  - [x]* 3.3 Write property test for get_user_roles filtering
    - **Property 5: get_user_roles Returns Correct Filtered Set**
    - For any user with active/inactive roles across multiple orgs, get_user_roles returns exactly the set of group names where is_active=True and brand_account matches or is null
    - Test file: `apps/rbac/tests/test_services.py`
    - **Validates: Requirements 5.3**

  - [x]* 3.4 Write property test for has_org_permission evaluation
    - **Property 6: has_org_permission Evaluates Correctly**
    - For any non-platform_admin user, permission codename, and brand_account, has_org_permission returns True iff user has active role in that brand_account whose group contains the permission
    - Test file: `apps/rbac/tests/test_services.py`
    - **Validates: Requirements 5.4, 10.2, 10.3**

  - [x]* 3.5 Write property test for platform admin bypass
    - **Property 7: Platform Admin Bypasses Org Scope**
    - For any permission codename and any brand_account, has_org_permission returns True when user is platform_admin
    - Test file: `apps/rbac/tests/test_services.py`
    - **Validates: Requirements 5.5**

  - [x]* 3.6 Write property test for cache invalidation on role change
    - **Property 8: Role Change Invalidates Cache**
    - For any user with cached permission data, assign_role or revoke_role results in cache miss on next has_org_permission call
    - Test file: `apps/rbac/tests/test_services.py`
    - **Validates: Requirements 5.6, 6.3**

  - [x]* 3.7 Write property test for invalid group name error
    - **Property 9: Invalid Group Name Raises Error**
    - For any string not in VALID_ROLE_NAMES, assign_role raises ValidationError
    - Test file: `apps/rbac/tests/test_services.py`
    - **Validates: Requirements 5.7**

  - [x]* 3.8 Write property test for cache key pattern
    - **Property 10: Cache Key Follows Pattern**
    - For any UUID user_id and UUID brand_account_id, get_cache_key returns `f"rbac:{user_id}:{brand_account_id}"`
    - Test file: `apps/rbac/tests/test_services.py`
    - **Validates: Requirements 6.1**

  - [x]* 3.9 Write property test for cache-aside pattern
    - **Property 11: Cache-Aside Pattern**
    - For any permission query with empty cache, the system computes from DB, returns correct result, and populates cache so next query hits cache without DB
    - Test file: `apps/rbac/tests/test_services.py`
    - **Validates: Requirements 6.4**

- [x] 4. Checkpoint — Verify service layer
  - Ensure all service tests pass, cache integration works. Ask the user if questions arise.

- [x] 5. Permission classes — DRF permission enforcement
  - [x] 5.1 Implement six DRF permission classes in apps/rbac/permissions.py
    - `HasDjangoPermission`: accepts `codename` param, checks `request.user.has_perm(codename)`
    - `HasOrgPermission`: accepts `codename` param, calls `RBACService.has_org_permission(user, codename, request.brand_account)`
    - `IsInGroup`: accepts `group_name` param, checks `group_name in request.user_roles`
    - `HasMinimumRole`: accepts `min_level` param, checks max hierarchy level of user's roles >= min_level
    - `IsOwnerOrAdmin`: object-level, checks `obj.user == request.user` OR user has brand_admin+ role
    - `IsBrandMember`: checks active UserOrganizationRole exists for user and request.brand_account
    - Each class sets a descriptive `message` attribute for 403 responses
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 7.7_

  - [x]* 5.2 Write property test for HasDjangoPermission
    - **Property 12: HasDjangoPermission Evaluates Correctly**
    - For any user with a set of assigned permissions and any queried codename, returns True iff codename is in user's permission set
    - Test file: `apps/rbac/tests/test_permissions.py`
    - **Validates: Requirements 7.1**

  - [x]* 5.3 Write property test for IsInGroup
    - **Property 13: IsInGroup Evaluates Correctly**
    - For any user with group memberships and any target group name, returns True iff user is a member
    - Test file: `apps/rbac/tests/test_permissions.py`
    - **Validates: Requirements 7.3**

  - [x]* 5.4 Write property test for HasMinimumRole
    - **Property 14: HasMinimumRole Evaluates Correctly**
    - For any user with highest role level L and any threshold T, returns True iff L >= T
    - Test file: `apps/rbac/tests/test_permissions.py`
    - **Validates: Requirements 7.4**

  - [x]* 5.5 Write property test for IsOwnerOrAdmin
    - **Property 15: IsOwnerOrAdmin Evaluates Correctly**
    - For any user and any object with a user field, returns True iff obj.user == request.user OR user's highest role >= brand_admin
    - Test file: `apps/rbac/tests/test_permissions.py`
    - **Validates: Requirements 7.5**

  - [x]* 5.6 Write property test for IsBrandMember
    - **Property 16: IsBrandMember Evaluates Correctly**
    - For any user and brand_account, returns True iff active UserOrganizationRole exists for that pair
    - Test file: `apps/rbac/tests/test_permissions.py`
    - **Validates: Requirements 7.6**

- [x] 6. Checkpoint — Verify permission classes
  - Ensure all permission class tests pass. Ask the user if questions arise.

- [x] 7. Middleware — RBACMiddleware for request enrichment
  - [x] 7.1 Implement RBACMiddleware in apps/rbac/middleware.py
    - Extend `MiddlewareMixin`
    - In `process_request`: if user is authenticated, set `request.user_roles` to set of user's group names; resolve `request.brand_account` from JWT `brand_account_id` claim or `X-Brand-Account-ID` header
    - For unauthenticated requests: set `request.user_roles = set()` and `request.brand_account = None`
    - If brand_account_id doesn't match a valid BrandAccount, set `request.brand_account = None`
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5_

  - [x] 7.2 Register RBACMiddleware in Django settings
    - Add `apps.rbac.middleware.RBACMiddleware` to MIDDLEWARE list after `AuthenticationMiddleware` and after `TenantScopeMiddleware`
    - _Requirements: 8.3_

  - [x]* 7.3 Write property test for middleware enrichment
    - **Property 17: Middleware Enriches Request**
    - For any authenticated user with groups G and valid brand_account_id, after middleware processes request, request.user_roles == G and request.brand_account is the correct BrandAccount instance
    - Test file: `apps/rbac/tests/test_middleware.py`
    - **Validates: Requirements 8.1, 8.2**

- [x] 8. API layer — RBAC management endpoints
  - [x] 8.1 Create serializers in apps/rbac/serializers.py
    - `RoleSerializer`: name (CharField), hierarchy_level (IntegerField), permissions (ListField of CharField)
    - `RoleAssignSerializer`: user_id (UUIDField), role_name (CharField), brand_account_id (UUIDField, required=False, allow_null=True)
    - `RoleRevokeSerializer`: user_id (UUIDField), role_name (CharField), brand_account_id (UUIDField, required=False, allow_null=True)
    - `UserRoleDetailSerializer`: roles (RoleSerializer, many=True), permissions (ListField), org_assignments (ListField)
    - _Requirements: 9.1, 9.2, 9.3, 9.4_

  - [x] 8.2 Create API views in apps/rbac/views.py
    - `RoleListView` (GET /api/v1/rbac/roles/): list all roles with permissions, restricted to platform_admin (HasMinimumRole(100))
    - `RoleAssignView` (POST /api/v1/rbac/assign/): assign role via RBACService, restricted to brand_owner+ (HasMinimumRole(40)), enforce role escalation prevention
    - `RoleRevokeView` (POST /api/v1/rbac/revoke/): revoke role via RBACService, restricted to brand_owner+ (HasMinimumRole(40))
    - `CurrentUserRolesView` (GET /api/v1/rbac/me/): return current user's roles/permissions, IsAuthenticated only
    - Implement role escalation check: assigning user's max role level must be >= target role level
    - _Requirements: 9.1, 9.2, 9.3, 9.4, 9.5, 9.6, 9.7_

  - [x] 8.3 Create URL configuration in apps/rbac/urls.py
    - Wire up 4 endpoints under `/api/v1/rbac/` prefix
    - Register in project-level URL config
    - _Requirements: 9.1, 9.2, 9.3, 9.4_

  - [x]* 8.4 Write property test for role escalation prevention
    - **Property 18: Role Escalation Prevention**
    - For any assigning user at level L and target role at level T where T > L, the assignment is rejected
    - Test file: `apps/rbac/tests/test_views.py`
    - **Validates: Requirements 9.7**

  - [x]* 8.5 Write property test for cross-tenant isolation
    - **Property 19: Cross-Tenant Isolation**
    - For any user with active role in brand A and no role in brand B, has_org_permission for brand B returns False
    - Test file: `apps/rbac/tests/test_views.py`
    - **Validates: Requirements 10.1**

- [x] 9. Checkpoint — Verify API layer
  - Ensure all API tests pass, endpoints return correct responses, escalation prevention works. Ask the user if questions arise.

- [x] 10. Django Admin integration
  - [x] 10.1 Register UserOrganizationRole in Django Admin
    - Create `apps/rbac/admin.py` with `UserOrganizationRoleAdmin`: list_display (user, group, brand_account, is_active, assigned_at), list_filter (group, brand_account, is_active), search_fields (user__email)
    - Add `UserOrganizationRoleInline` (TabularInline) for use on User admin page
    - Add bulk admin actions: `activate_roles` and `deactivate_roles`
    - _Requirements: 11.1, 11.2, 11.3_

  - [x]* 10.2 Write unit tests for admin registration
    - Verify UserOrganizationRole is registered in admin
    - Verify inline is configured correctly
    - Verify bulk actions exist
    - Test file: `apps/rbac/tests/test_admin.py`
    - _Requirements: 11.1, 11.2, 11.3_

- [x] 11. Integration and wiring
  - [x] 11.1 Create test factories and conftest fixtures
    - Create `apps/rbac/tests/factories.py` with `BrandAccountFactory`, `UserOrganizationRoleFactory` using factory_boy
    - Create `apps/rbac/tests/conftest.py` with pytest fixtures: `brand_account`, `brand_admin_user`, `platform_admin_user`, `consumer_user`, `brand_owner_user`
    - Add hypothesis strategies for generating arbitrary role assignments
    - _Requirements: 4.1, 5.1_

  - [x] 11.2 Wire RBACMiddleware with existing TenantScopeMiddleware
    - Ensure middleware ordering is correct in settings
    - Verify brand_account resolution works with JWT claims from existing auth
    - Add integration test for full request flow: authenticate → tenant scope → RBAC middleware → permission class
    - _Requirements: 8.3, 10.1, 10.2_

- [x] 12. Final checkpoint — Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional property-based test tasks and can be skipped for faster MVP
- Each task references specific requirements for traceability
- Checkpoints ensure incremental validation
- Property tests validate the 19 universal correctness properties from the design document using hypothesis
- Unit tests validate specific examples and edge cases
- The design uses Python/Django — all implementation tasks use Python
- BrandAccount goes in `apps/identity/models.py` (organizational identity)
- UserOrganizationRole and all RBAC logic goes in `apps/rbac/`
- RBACMiddleware must execute AFTER AuthenticationMiddleware and TenantScopeMiddleware
- Redis caching uses Django's cache framework (already configured for Redis)
- The permission classes use a factory pattern (accepting params) to be reusable across views
- Migration ordering: identity (BrandAccount) → rbac model → rbac data migration (groups/permissions)

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "1.3"] },
    { "id": 1, "tasks": ["1.2", "1.4"] },
    { "id": 2, "tasks": ["1.5", "1.6", "1.7", "1.8", "11.1"] },
    { "id": 3, "tasks": ["3.1"] },
    { "id": 4, "tasks": ["3.2", "3.3", "3.4", "3.5", "3.6", "3.7", "3.8", "3.9"] },
    { "id": 5, "tasks": ["5.1", "7.1"] },
    { "id": 6, "tasks": ["5.2", "5.3", "5.4", "5.5", "5.6", "7.2", "7.3"] },
    { "id": 7, "tasks": ["8.1"] },
    { "id": 8, "tasks": ["8.2", "8.3"] },
    { "id": 9, "tasks": ["8.4", "8.5", "10.1", "10.2"] },
    { "id": 10, "tasks": ["11.2"] }
  ]
}
```
