# Requirements Document

## Introduction

The Pulse LMS platform currently has 5 fixed RBAC roles (`consumer`, `brand_staff`, `brand_admin`, `brand_owner`, `platform_admin`) defined in `VALID_ROLE_NAMES` with a static `PERMISSION_MATRIX`, plus an ABAC layer (`UserPermissionOverride`, `PermissionEngine`) for per-user permission customization. This feature introduces custom-named roles — admin-defined role templates that bundle multiple permission groups (existing fixed roles) or specific individual permissions together under a custom name. Users assigned a custom role receive all bundled permissions. Custom roles are scoped to a brand_account (multi-tenant) and integrate with the existing `PermissionEngine` for effective permission computation.

## Glossary

- **Custom_Role**: An admin-defined, named role template that bundles a set of permission groups and/or specific individual permissions, scoped to a brand_account
- **Permission_Engine**: The existing service (`apps/rbac/services.py`) that computes effective permissions by combining role-based group permissions with individual grants/revocations
- **Permission_Group**: One of the 5 fixed Django Groups (`consumer`, `brand_staff`, `brand_admin`, `brand_owner`, `platform_admin`) with pre-defined permission sets in PERMISSION_MATRIX
- **Individual_Permission**: A single permission codename from the platform's `auth.Permission` registry (e.g., `offer.manage_automation`)
- **Brand_Account**: The tenant/organization entity that scopes all role and permission assignments in the multi-tenant architecture
- **Admin_User**: A user with `brand_admin`, `brand_owner`, or `platform_admin` role who can manage custom roles
- **Role_Assignment**: The association between a user and a Custom_Role within a specific brand_account

## Requirements

### Requirement 1: Custom Role Creation

**User Story:** As an admin, I want to create a custom-named role with a descriptive name and optional description, so that I can define reusable permission bundles tailored to my organization's needs.

#### Acceptance Criteria

1. WHEN an Admin_User creates a Custom_Role with a unique name within a Brand_Account, THE Permission_Engine SHALL persist the Custom_Role with the provided name and optional description
2. THE Permission_Engine SHALL enforce that Custom_Role names are unique within a single Brand_Account
3. IF an Admin_User attempts to create a Custom_Role with a name that already exists in the same Brand_Account, THEN THE Permission_Engine SHALL return a descriptive error message
4. THE Permission_Engine SHALL validate that Custom_Role names contain only alphanumeric characters, spaces, hyphens, and underscores, with a maximum length of 100 characters
5. IF an Admin_User attempts to create a Custom_Role with a name matching one of the 5 fixed role names, THEN THE Permission_Engine SHALL reject the operation with a descriptive error message

### Requirement 2: Permission Group Attachment to Custom Role

**User Story:** As an admin, I want to attach one or more existing permission groups (fixed roles) to a custom role, so that the custom role inherits all permissions from those groups.

#### Acceptance Criteria

1. WHEN an Admin_User attaches a Permission_Group to a Custom_Role, THE Permission_Engine SHALL associate that group's permission set with the Custom_Role as a live reference
2. THE Permission_Engine SHALL support attaching multiple Permission_Groups to a single Custom_Role
3. WHEN the underlying permissions of an attached Permission_Group change, THE Permission_Engine SHALL reflect those changes in the Custom_Role's effective permission set on next evaluation (live reference, not a frozen copy)
4. IF an Admin_User attempts to attach a Permission_Group that does not exist, THEN THE Permission_Engine SHALL return a descriptive error message

### Requirement 3: Individual Permission Attachment to Custom Role

**User Story:** As an admin, I want to attach specific individual permissions to a custom role beyond what the attached groups provide, so that I can fine-tune the custom role's capabilities.

#### Acceptance Criteria

1. WHEN an Admin_User attaches an Individual_Permission to a Custom_Role, THE Permission_Engine SHALL include that permission in the Custom_Role's effective permission set
2. THE Permission_Engine SHALL allow attaching any valid permission codename from the platform's permission registry to a Custom_Role
3. WHEN an Individual_Permission attached to a Custom_Role already exists in one of the Custom_Role's attached Permission_Groups, THE Permission_Engine SHALL treat the operation as idempotent (no error, no duplicate in effective set)
4. IF an Admin_User attempts to attach a permission codename that does not exist in the registry, THEN THE Permission_Engine SHALL return a descriptive error message

### Requirement 4: Custom Role Assignment to Users

**User Story:** As an admin, I want to assign a custom role to a user, so that the user receives all permissions bundled in that custom role within the brand account.

#### Acceptance Criteria

1. WHEN an Admin_User assigns a Custom_Role to a user, THE Permission_Engine SHALL include all of the Custom_Role's effective permissions (from attached groups and individual permissions) in that user's Effective_Permissions
2. THE Permission_Engine SHALL support assigning multiple Custom_Roles to a single user within the same Brand_Account
3. WHEN a Custom_Role is unassigned from a user, THE Permission_Engine SHALL remove the Custom_Role's contributed permissions from the user's Effective_Permissions (unless those permissions are also granted by another assigned role or individual override)
4. THE Permission_Engine SHALL scope Custom_Role assignments to a specific Brand_Account

### Requirement 5: Custom Role Modification

**User Story:** As an admin, I want to update a custom role's name, description, attached groups, or attached permissions, so that I can evolve role definitions as organizational needs change.

#### Acceptance Criteria

1. WHEN an Admin_User updates a Custom_Role's attached Permission_Groups or Individual_Permissions, THE Permission_Engine SHALL immediately reflect the change in the Effective_Permissions of all users assigned that Custom_Role (after cache invalidation)
2. WHEN an Admin_User renames a Custom_Role, THE Permission_Engine SHALL update the name without affecting any existing user assignments
3. THE Permission_Engine SHALL support removing Permission_Groups or Individual_Permissions from a Custom_Role
4. WHEN a Permission_Group or Individual_Permission is removed from a Custom_Role, THE Permission_Engine SHALL remove those permissions from assigned users' Effective_Permissions (unless also granted by another source)

### Requirement 6: Custom Role Deletion

**User Story:** As an admin, I want to delete a custom role that is no longer needed, so that I can keep the role list clean and relevant.

#### Acceptance Criteria

1. WHEN an Admin_User deletes a Custom_Role, THE Permission_Engine SHALL remove all user assignments of that Custom_Role
2. WHEN a Custom_Role is deleted, THE Permission_Engine SHALL remove the associated permissions from all previously assigned users' Effective_Permissions (unless those permissions are also granted by another source)
3. THE Permission_Engine SHALL invalidate cached Effective_Permissions for all users who were assigned the deleted Custom_Role
4. THE Permission_Engine SHALL use soft delete for Custom_Role records to preserve audit history

### Requirement 7: Effective Permission Computation with Custom Roles

**User Story:** As the system, I need to include custom role permissions in the effective permission computation, so that access control decisions accurately reflect all permission sources.

#### Acceptance Criteria

1. THE Permission_Engine SHALL compute Effective_Permissions as: (permissions from fixed Permission_Groups) UNION (permissions from assigned Custom_Roles) UNION (individual grants) MINUS (individual revocations)
2. WHEN a user's custom role assignments change, THE Permission_Engine SHALL invalidate the cached permission set for that user in the affected Brand_Account
3. THE Permission_Engine SHALL treat individual revocations (from UserPermissionOverride) as taking precedence over permissions granted by Custom_Roles
4. THE Permission_Engine SHALL annotate permissions sourced from Custom_Roles with source "custom_role" and the role name in detailed permission listings

### Requirement 8: Escalation Prevention for Custom Roles

**User Story:** As the system, I need to prevent admins from creating custom roles with permissions they do not possess, so that privilege escalation via custom roles is blocked.

#### Acceptance Criteria

1. WHEN an Admin_User attaches an Individual_Permission to a Custom_Role, THE Permission_Engine SHALL verify the Admin_User possesses that permission in their own Effective_Permissions
2. WHEN an Admin_User attaches a Permission_Group to a Custom_Role, THE Permission_Engine SHALL verify the Admin_User's role hierarchy level is greater than or equal to the level associated with that Permission_Group
3. IF an Admin_User attempts to attach a permission or group they do not possess, THEN THE Permission_Engine SHALL reject the operation with a 403 Forbidden response
4. THE Permission_Engine SHALL allow platform_admin users to bypass escalation checks for Custom_Role management

### Requirement 9: Organization Scoping for Custom Roles

**User Story:** As the system, I need custom roles scoped per brand account, so that each organization can define its own role templates independently without cross-tenant leakage.

#### Acceptance Criteria

1. THE Permission_Engine SHALL scope all Custom_Roles to a specific Brand_Account
2. WHEN listing or querying Custom_Roles, THE Permission_Engine SHALL only return Custom_Roles belonging to the current Brand_Account context
3. THE Permission_Engine SHALL prevent assigning a Custom_Role from one Brand_Account to a user in a different Brand_Account
4. WHEN a user has Custom_Role assignments in multiple organizations, THE Permission_Engine SHALL evaluate permissions independently per organization

### Requirement 10: Custom Role Listing and Querying

**User Story:** As an admin, I want to view all custom roles in my organization with their attached groups and permissions, so that I can manage and audit the role structure.

#### Acceptance Criteria

1. WHEN an Admin_User queries Custom_Roles, THE Permission_Engine SHALL return all Custom_Roles in the current Brand_Account with their names, descriptions, attached Permission_Groups, and attached Individual_Permissions
2. THE Permission_Engine SHALL support querying which users are assigned to a specific Custom_Role
3. THE Permission_Engine SHALL support querying which Custom_Roles are assigned to a specific user within a Brand_Account
4. THE Permission_Engine SHALL include the computed effective permission set for each Custom_Role in listing responses
