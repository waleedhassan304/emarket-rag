# Requirements: Brand Owner User & Permission Management

**Spec ID:** dev
**Date:** 2026-07-23
**Status:** Draft

## Summary

Replicate the Super Admin's User, Group, and Permission management functionality inside the Brand Owner Portal. Brand Owners can create/manage users (brand_admin, brand_staff) within their tenant, and assign/remove Groups and Individual Permissions — using the same Django Group/Permission models and RBAC infrastructure that the Super Admin panel already uses.

## Affected Services

- `apps/identity/` — Brand team user CRUD (create/edit/deactivate brand_admin/brand_staff)
- `apps/rbac/` — Reuse existing `RBACService`, `PermissionEngine`, `UserOrganizationRole`, `UserPermissionOverride`

## User Stories

- As a **Brand Owner**, I want to create Brand Admin and Brand Staff users within my brand, so that I can build my team.
- As a **Brand Owner**, I want to assign/remove Django Groups to my team members, so that I can control their role-based access.
- As a **Brand Owner**, I want to grant/revoke individual Django Permissions to my team members, so that I can fine-tune access.
- As a **Brand Owner**, I want to see all available Groups and Permissions (excluding Super Admin), so that I know what I can assign.
- As a **Brand Owner**, I want to edit and activate/deactivate team members, so that I can manage my workforce.
- As a **Brand Owner**, I must NOT be able to manage Super Admin users/groups/permissions, or access another brand's users.

## Acceptance Criteria

- [ ] Brand Owner can list all users belonging to their brand (tenant-isolated)
- [ ] Brand Owner can create a user with role `brand_admin` or `brand_staff` scoped to their brand
- [ ] Brand Owner can edit team members (name, email, phone, role, status)
- [ ] Brand Owner can activate/deactivate team members
- [ ] Brand Owner cannot create or edit `platform_admin` users
- [ ] Brand Owner cannot edit themselves or other Brand Owners
- [ ] Brand Owner can view all available Groups (excluding `platform_admin` group)
- [ ] Brand Owner can assign/remove Groups to team members
- [ ] Brand Owner can view all available Permissions (existing registry endpoint, filtered)
- [ ] Brand Owner can grant/revoke individual Permissions to team members
- [ ] Escalation prevention: cannot grant permissions the Owner doesn't hold themselves
- [ ] All operations are tenant-scoped — no cross-brand data leakage
- [ ] Backend authorization validates every request (role check + tenant check)
- [ ] Unauthorized requests return HTTP 403
- [ ] Reuses existing `RBACService.assign_role`, `PermissionEngine.grant_permission`, `PermissionEngine.revoke_permission`

## Scope

### In Scope

- Brand team user CRUD APIs (list, create, update, deactivate)
- Group assignment/removal for team members (reuse `RBACService.assign_role` / `revoke_role`)
- Individual permission grant/revoke for team members (reuse `PermissionEngine.grant_permission` / `revoke_permission`)
- Available Groups list (filtered — excludes `platform_admin`)
- Available Permissions list (reuse existing `PermissionRegistryView` pattern)
- Tenant isolation enforcement on all endpoints
- Role escalation prevention

### Out of Scope

- Frontend/UI (backend APIs only)
- ABAC attribute model (separate future feature)
- Custom Role template CRUD (already exists)
- Audit logging enhancements (existing `AuditLogMixin` covers basic create/update/delete)
- Password reset for team members
- Email invitations / onboarding for new team members
- Outlet/branch assignment for team members

## Dependencies

- Existing `apps/rbac/services.py`: `RBACService`, `PermissionEngine`
- Existing `apps/rbac/models.py`: `UserOrganizationRole`, `UserPermissionOverride`
- Existing `apps/rbac/permissions.py`: `HasMinimumRole`, `IsBrandMember`
- Existing `apps/rbac/constants.py`: `ROLE_HIERARCHY` (brand_owner=40, platform_admin=100)
- Existing `apps/rbac/middleware.py`: `RBACMiddleware` (resolves `request.brand_account`)
- Existing `apps/identity/models.py`: `User`, `BrandAccount`

## References

- #[[file:apps/rbac/services.py]] — RBACService.assign_role, PermissionEngine.grant_permission
- #[[file:apps/rbac/views.py]] — Existing Super Admin pattern (RoleAssignView, PermissionGrantView, PermissionRegistryView)
- #[[file:apps/rbac/permissions.py]] — HasMinimumRole, IsBrandMember
- #[[file:apps/rbac/constants.py]] — ROLE_HIERARCHY
- #[[file:apps/identity/models.py]] — User, BrandAccount

## Key Design Constraint

**Reuse over reinvention.** The existing `RBACService` and `PermissionEngine` already handle:
- Role assignment with org-scoping (`UserOrganizationRole`)
- Permission grant/revoke with escalation prevention (`UserPermissionOverride`)
- Redis cache invalidation
- Django Group/Permission models

The Brand Owner endpoints will be thin wrappers that:
1. Verify the requester is a `brand_owner` (hierarchy level 40)
2. Verify the target user belongs to the same `brand_account`
3. Verify the target is not a `platform_admin`
4. Delegate to existing service methods
