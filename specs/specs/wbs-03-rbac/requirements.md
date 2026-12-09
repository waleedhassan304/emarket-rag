# Requirements: Role-Based Access Control (RBAC)

**Spec ID:** wbs-03-rbac
**Date:** 2025-07-17
**Status:** Draft

## Summary

Implement a Role-Based Access Control system for the Pulse LMS platform using Django's built-in `auth.Group` and `auth.Permission` framework. The system defines five hierarchical roles (consumer, brand_staff, brand_admin, brand_owner, platform_admin), scopes role assignments to specific brand accounts for multi-tenancy, provides DRF permission classes for endpoint protection, and exposes API endpoints for role management. This builds upon the existing User model (`apps/identity`), TenantScopeMiddleware (`apps/core`), and the scaffolded `apps/rbac` app.

## Glossary

- **RBAC_System**: The Role-Based Access Control module in the `apps/rbac` Django app
- **User**: The custom user model defined in `apps/identity` (extends AbstractBaseUser + PermissionsMixin)
- **Brand_Account**: An organization/tenant entity that scopes data isolation (to be created in `apps/identity`)
- **Role**: A Django `auth.Group` representing a named set of permissions (e.g., consumer, brand_admin)
- **Permission**: A Django `auth.Permission` representing a fine-grained capability (e.g., `offer.add_offer`)
- **UserOrganizationRole**: A bridge model that scopes a User's role assignment to a specific Brand_Account
- **RBACService**: A service class providing role assignment, revocation, and permission-checking logic
- **Permission_Class**: A DRF BasePermission subclass that enforces access rules on API views
- **RBACMiddleware**: Django middleware that attaches role context to authenticated requests
- **Permission_Matrix**: The mapping of which permissions are granted to which roles by default

## Affected Services

- apps/rbac (primary — models, views, serializers, permissions, services)
- apps/core (middleware integration, base permission classes)
- apps/identity (User model groups integration, Brand_Account model)

## User Stories

- As a platform administrator, I want predefined roles backed by Django Groups, so that users can be categorized with appropriate access levels
- As a platform administrator, I want role assignments scoped to specific brand accounts, so that a user's permissions are isolated to the organizations they belong to
- As a developer, I want reusable DRF permission classes, so that I can protect API endpoints with role and permission checks declaratively
- As a developer, I want a centralized service class for role operations, so that role management logic is consistent and reusable
- As a platform administrator, I want API endpoints to manage roles, so that I can assign and revoke roles programmatically
- As a platform architect, I want cross-tenant role isolation, so that brand admins cannot access other brands' data

## Acceptance Criteria

### Requirement 1: Role Definitions via Django Groups

- [ ] THE RBAC_System SHALL create five `auth.Group` records via data migration: `consumer`, `brand_staff`, `brand_admin`, `brand_owner`, `platform_admin`
- [ ] THE RBAC_System SHALL assign a numeric hierarchy level to each role: consumer=10, brand_staff=20, brand_admin=30, brand_owner=40, platform_admin=100
- [ ] WHEN a new role group is created, THE RBAC_System SHALL assign the default permissions defined in the Permission_Matrix to that group
- [ ] THE RBAC_System SHALL support rolling back the group creation migration without data loss to other tables

### Requirement 2: Custom Permissions Definition

- [ ] THE RBAC_System SHALL define custom permissions via Django model `Meta.permissions` on the relevant app models: `manage_automation`, `view_analytics`, `manage_brand_staff`, `manage_brand_settings`, `manage_brand_billing`, `manage_users`, `manage_brands`, `view_all_data`, `process_refund`
- [ ] THE RBAC_System SHALL register all custom permissions in the Django permissions table via migrations
- [ ] WHEN the Permission_Matrix is applied, THE RBAC_System SHALL assign each permission to the correct groups as defined in the matrix

### Requirement 3: Permission Matrix Enforcement

- [ ] THE RBAC_System SHALL grant `consumer` group: `intent.add_intent`, `intent.view_intent`, `offer.view_offer`, `catalog.view_product`
- [ ] THE RBAC_System SHALL grant `brand_staff` group: `offer.view_offer`, `offer.add_offer`, `catalog.view_product`, `catalog.change_product`, `analytics.view_analytics`
- [ ] THE RBAC_System SHALL grant `brand_admin` group: all `brand_staff` permissions plus `offer.manage_automation`, `identity.manage_brand_staff`, `transaction.process_refund`
- [ ] THE RBAC_System SHALL grant `brand_owner` group: all `brand_admin` permissions plus `identity.manage_brand_settings`, `identity.manage_brand_billing`
- [ ] THE RBAC_System SHALL grant `platform_admin` group: all permissions defined in the Permission_Matrix
- [ ] WHEN the Permission_Matrix data migration runs, THE RBAC_System SHALL be idempotent — running the migration multiple times produces the same permission state

### Requirement 4: Organization-Scoped Role Assignment (UserOrganizationRole Model)

- [ ] THE RBAC_System SHALL provide a `UserOrganizationRole` model with fields: `id` (UUID PK), `user` (FK to User), `group` (FK to auth.Group), `brand_account` (FK to Brand_Account, nullable), `is_active` (boolean, default True), `assigned_at` (datetime, auto), `assigned_by` (FK to User, nullable)
- [ ] THE RBAC_System SHALL enforce a unique constraint on `(user, group, brand_account)` to prevent duplicate role assignments
- [ ] WHEN `brand_account` is null on a UserOrganizationRole, THE RBAC_System SHALL treat the role as a global assignment (applies to consumer and platform_admin roles)
- [ ] WHEN a User is deleted, THE RBAC_System SHALL cascade-delete all associated UserOrganizationRole records
- [ ] WHEN a Brand_Account is deleted, THE RBAC_System SHALL cascade-delete all UserOrganizationRole records scoped to that brand

### Requirement 5: RBAC Service Layer

- [ ] THE RBACService SHALL provide an `assign_role(user, group_name, brand_account, assigned_by)` method that adds the user to the Django Group and creates a UserOrganizationRole record
- [ ] THE RBACService SHALL provide a `revoke_role(user, group_name, brand_account)` method that removes the user from the Django Group and deactivates the UserOrganizationRole record
- [ ] THE RBACService SHALL provide a `get_user_roles(user, brand_account)` method that returns all active roles for a user, optionally filtered by brand_account
- [ ] THE RBACService SHALL provide a `has_org_permission(user, perm_codename, brand_account)` method that checks both Django permission AND active organization scope
- [ ] WHEN `has_org_permission` is called for a platform_admin user, THE RBACService SHALL return True without checking organization scope (platform admins bypass org scoping)
- [ ] WHEN a role is assigned or revoked, THE RBACService SHALL invalidate the Redis permission cache for the affected user and brand_account combination
- [ ] IF `assign_role` is called with a group_name that does not match any existing auth.Group, THEN THE RBACService SHALL raise a validation error with a descriptive message

### Requirement 6: Permission Caching

- [ ] THE RBAC_System SHALL cache organization-scoped permission results in Redis with key pattern `rbac:{user_id}:{brand_account_id}`
- [ ] THE RBAC_System SHALL set a cache TTL of 300 seconds on permission cache entries
- [ ] WHEN a role is assigned or revoked for a user, THE RBAC_System SHALL invalidate all cache entries for that user
- [ ] WHEN the cache entry is missing, THE RBAC_System SHALL compute the permission result from the database and populate the cache

### Requirement 7: DRF Permission Classes

- [ ] THE RBAC_System SHALL provide a `HasDjangoPermission` permission class that checks `request.user.has_perm(codename)` for a given permission codename
- [ ] THE RBAC_System SHALL provide a `HasOrgPermission` permission class that checks `RBACService.has_org_permission(user, codename, brand_account)` using the brand_account from the request context
- [ ] THE RBAC_System SHALL provide an `IsInGroup` permission class that checks whether the user belongs to a specified Django Group
- [ ] THE RBAC_System SHALL provide a `HasMinimumRole` permission class that checks whether the user's highest role hierarchy level meets or exceeds the required level
- [ ] THE RBAC_System SHALL provide an `IsOwnerOrAdmin` object-level permission class that grants access if `obj.user == request.user` OR the user has brand_admin or higher role
- [ ] THE RBAC_System SHALL provide an `IsBrandMember` permission class that checks whether a UserOrganizationRole exists for the user and the current brand_account
- [ ] WHEN a permission check fails, THE Permission_Class SHALL return a 403 Forbidden response with a descriptive error message

### Requirement 8: RBAC Middleware

- [ ] THE RBACMiddleware SHALL attach `request.user_roles` (set of group names) to every authenticated request
- [ ] THE RBACMiddleware SHALL attach `request.brand_account` (Brand_Account instance or None) extracted from the JWT `brand_account_id` claim or request header `X-Brand-Account-ID`
- [ ] THE RBACMiddleware SHALL execute after Django's AuthenticationMiddleware and after TenantScopeMiddleware in the middleware stack
- [ ] WHEN the request is unauthenticated, THE RBACMiddleware SHALL set `request.user_roles` to an empty set and `request.brand_account` to None
- [ ] IF the `brand_account_id` from the JWT does not match a valid Brand_Account record, THEN THE RBACMiddleware SHALL set `request.brand_account` to None and continue processing

### Requirement 9: RBAC API Endpoints

- [ ] THE RBAC_System SHALL provide `GET /api/v1/rbac/roles/` endpoint that lists all available roles with their permissions (platform_admin only)
- [ ] THE RBAC_System SHALL provide `POST /api/v1/rbac/assign/` endpoint that assigns a role to a user for a given brand_account (brand_owner+ or platform_admin)
- [ ] THE RBAC_System SHALL provide `POST /api/v1/rbac/revoke/` endpoint that revokes a role from a user (brand_owner+ or platform_admin)
- [ ] THE RBAC_System SHALL provide `GET /api/v1/rbac/me/` endpoint that returns the current user's roles, permissions, and org-scoped assignments (any authenticated user)
- [ ] WHEN a non-authorized user calls the assign or revoke endpoints, THE RBAC_System SHALL return 403 Forbidden
- [ ] WHEN the assign endpoint receives an invalid user_id or role_name, THE RBAC_System SHALL return 400 Bad Request with a descriptive error message
- [ ] THE RBAC_System SHALL prevent role escalation: a brand_admin cannot assign brand_owner or platform_admin roles; only users with equal or higher hierarchy can assign a role

### Requirement 10: Cross-Tenant Isolation

- [ ] WHEN a user with brand_admin role for Brand A makes a request with Brand B context, THE RBAC_System SHALL deny access
- [ ] THE RBAC_System SHALL validate that the user has an active UserOrganizationRole for the requested brand_account before granting org-scoped permissions
- [ ] WHEN a UserOrganizationRole record has `is_active=False`, THE RBAC_System SHALL treat the role as revoked and deny permissions through that role
- [ ] THE RBAC_System SHALL prevent a user from self-assigning roles to organizations they do not already have admin access to

### Requirement 11: Django Admin Integration

- [ ] THE RBAC_System SHALL register UserOrganizationRole in Django Admin with list filters for group, brand_account, and is_active status
- [ ] THE RBAC_System SHALL display UserOrganizationRole records as an inline on the User admin page
- [ ] THE RBAC_System SHALL provide admin actions to bulk activate/deactivate role assignments

## Scope

### In Scope

- Django Groups creation and permission assignment via data migrations
- UserOrganizationRole model for org-scoped role assignments
- RBACService utility class with assign/revoke/check methods
- Redis-backed permission caching with cache invalidation
- Six DRF permission classes (HasDjangoPermission, HasOrgPermission, IsInGroup, HasMinimumRole, IsOwnerOrAdmin, IsBrandMember)
- RBACMiddleware for request context enrichment
- RBAC API endpoints (list roles, assign, revoke, current user permissions)
- Django Admin registration for UserOrganizationRole
- Role escalation prevention logic
- Cross-tenant isolation enforcement
- Brand_Account model creation (prerequisite for org-scoped roles)

### Out of Scope

- OAuth/LDAP/OTP authentication (separate WBS items)
- Feature entitlements per organization (separate system)
- Bolt-on permission bundles (future enhancement)
- Custom role creation by brand admins (future enhancement)
- Permission audit logging (handled by existing AuditLog in core)
- User invitation/onboarding flow
- Frontend role management UI

## Dependencies

- WBS-02 Database Setup (PostgreSQL, RLS, PgBouncer) — completed
- `apps/identity.User` model with PermissionsMixin — exists
- `apps/core.BaseModel` abstract model — exists
- `apps/core.middleware.TenantScopeMiddleware` — exists
- Redis cache backend — configured in settings
- `djangorestframework-simplejwt` JWT authentication — configured

## References

- #[[file:wbs/wbs-03-rbac.md]] — WBS planning document
- #[[file:apps/rbac/]] — Scaffolded RBAC app (empty models/views)
- #[[file:apps/identity/models.py]] — User model with PermissionsMixin
- #[[file:apps/core/middleware.py]] — TenantScopeMiddleware
- #[[file:apps/core/models.py]] — BaseModel, AuditLog, SoftDeleteModel
- #[[file:pulse/settings/base.py]] — Django settings with RBAC app registered
