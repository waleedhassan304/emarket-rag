# Tasks: Brand Owner User & Permission Management

**Spec ID:** dev
**Date:** 2026-07-23
**Status:** Not Started

## Pre-Implementation

- [ ] Requirements reviewed and approved
- [ ] Design reviewed and approved
- [ ] Dependencies identified and available (RBACService, PermissionEngine, UserOrganizationRole, UserPermissionOverride all exist)

## Task 1: Create Serializers

**File:** `apps/identity/serializers_team.py` (new)

- [ ] Create `BrandTeamCreateSerializer` (email, first_name, last_name, phone, role_name with choices brand_admin/brand_staff)
- [ ] Create `BrandTeamUpdateSerializer` (first_name, last_name, phone, email — all optional)
- [ ] Create `BrandTeamUserSerializer` (read-only output: id, username, email, first_name, last_name, phone, is_active, groups, last_login, created_at)
- [ ] Create `BrandTeamGroupActionSerializer` (group_name field with validation against VALID_ROLE_NAMES excluding platform_admin/brand_owner)
- [ ] Create `BrandTeamPermissionActionSerializer` (codename field with app_label.codename validation)

## Task 2: Create Views — User CRUD

**File:** `apps/identity/views_team.py` (new)

- [ ] Create `BrandTeamBaseView` with common auth (HasMinimumRole brand_owner), brand_account resolution, target validation guards
- [ ] Create `BrandTeamListView` — GET list users with active UserOrganizationRole in this brand (exclude platform_admin)
- [ ] Create `BrandTeamCreateView` — POST create user with role "brand", assign group via RBACService.assign_role, create UserOrganizationRole
- [ ] Create `BrandTeamDetailView` — GET single user detail with groups and effective permissions
- [ ] Create `BrandTeamUpdateView` — PATCH edit user fields (first_name, last_name, phone, email)
- [ ] Create `BrandTeamDeactivateView` — POST set is_active=False on user
- [ ] Create `BrandTeamActivateView` — POST set is_active=True on user

## Task 3: Create Views — Group Management

**File:** `apps/identity/views_team.py` (same file)

- [ ] Create `BrandTeamGroupListView` — GET list all Django Groups excluding platform_admin
- [ ] Create `BrandTeamGroupAssignView` — POST assign group to target user via RBACService.assign_role (validates: not platform_admin/brand_owner group, target belongs to brand)
- [ ] Create `BrandTeamGroupRemoveView` — POST remove group from target user via RBACService.revoke_role

## Task 4: Create Views — Permission Management

**File:** `apps/identity/views_team.py` (same file)

- [ ] Create `BrandTeamPermissionListView` — GET list all Django Permissions (reuse PermissionRegistryView pattern)
- [ ] Create `BrandTeamPermissionGrantView` — POST grant permission via PermissionEngine.grant_permission (escalation prevention built-in)
- [ ] Create `BrandTeamPermissionRevokeView` — POST revoke permission via PermissionEngine.revoke_permission
- [ ] Create `BrandTeamUserPermissionsView` — GET user's effective permissions via PermissionEngine.get_effective_permissions_detailed

## Task 5: URL Configuration

**File:** `apps/identity/urls.py` (modify)

- [ ] Add URL patterns for all 13 brand team endpoints under `brand/team/` prefix:
  - `brand/team/users/` (GET list, POST create)
  - `brand/team/users/<uuid:user_id>/` (GET detail, PATCH update)
  - `brand/team/users/<uuid:user_id>/deactivate/` (POST)
  - `brand/team/users/<uuid:user_id>/activate/` (POST)
  - `brand/team/groups/` (GET list)
  - `brand/team/users/<uuid:user_id>/groups/assign/` (POST)
  - `brand/team/users/<uuid:user_id>/groups/remove/` (POST)
  - `brand/team/permissions/` (GET list)
  - `brand/team/users/<uuid:user_id>/permissions/` (GET effective)
  - `brand/team/users/<uuid:user_id>/permissions/grant/` (POST)
  - `brand/team/users/<uuid:user_id>/permissions/revoke/` (POST)

## Task 6: Tests

**File:** `apps/identity/tests/test_brand_team.py` (new)

- [ ] Test: Brand Owner can list own brand's users (tenant isolation)
- [ ] Test: Brand Owner cannot see other brand's users
- [ ] Test: Brand Owner can create brand_staff user
- [ ] Test: Brand Owner can create brand_admin user
- [ ] Test: Brand Owner cannot create platform_admin
- [ ] Test: Brand Owner can edit team member
- [ ] Test: Brand Owner cannot edit self
- [ ] Test: Brand Owner cannot edit platform_admin
- [ ] Test: Brand Owner can deactivate/activate team member
- [ ] Test: Brand Owner can assign group (brand_staff/brand_admin)
- [ ] Test: Brand Owner cannot assign platform_admin group
- [ ] Test: Brand Owner can remove group
- [ ] Test: Brand Owner can grant permission
- [ ] Test: Brand Owner cannot grant permission they don't hold (escalation)
- [ ] Test: Brand Owner can revoke permission
- [ ] Test: Brand Owner can view user's effective permissions
- [ ] Test: Consumer/staff cannot access team endpoints (403)
- [ ] Test: Unauthenticated requests return 401

## Verification

- [ ] No diagnostics errors
- [ ] Organization scoping verified (no cross-tenant data leaks)
- [ ] Soft delete behavior verified (.objects excludes deleted records)
- [ ] Authentication/permissions tested for all endpoints
- [ ] All tests passing
