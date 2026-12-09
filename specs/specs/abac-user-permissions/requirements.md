# Requirements Document

## Introduction

The Pulse LMS platform currently uses Role-Based Access Control (RBAC) via Django Groups, where users are assigned roles (consumer, brand_staff, brand_admin, brand_owner, platform_admin) and each role has a fixed set of permissions defined in a PERMISSION_MATRIX. This feature extends the system to support Attribute-Based Access Control (ABAC), allowing admins to assign individual permissions to users beyond their role defaults — enabling fine-grained, per-user permission customization while preserving the existing role-based permission groups as assignable templates.

## Glossary

- **Permission_Engine**: The service responsible for evaluating a user's effective permissions, combining role-based group permissions with individually assigned/revoked permissions
- **Permission_Group**: A named collection of permissions associated with an existing role (e.g., "brand_admin" has a pre-defined set of permissions)
- **User_Permission_Override**: A record that grants or revokes a specific permission for a specific user, independent of their role
- **Effective_Permissions**: The computed set of permissions for a user, calculated as (role group permissions + individual grants) - individual revocations
- **Admin_User**: A user with brand_admin, brand_owner, or platform_admin role who can manage other users' permissions
- **Target_User**: The user whose permissions are being assigned or modified

## Requirements

### Requirement 1: Permission Group Assignment

**User Story:** As an admin, I want to assign a role's permission group to a user during or after user creation, so that the user receives a baseline set of permissions matching that role.

#### Acceptance Criteria

1. WHEN an Admin_User assigns a Permission_Group to a Target_User, THE Permission_Engine SHALL associate all permissions from that group with the Target_User
2. WHEN a Permission_Group is assigned, THE Permission_Engine SHALL store the assignment as a reference to the group (not as individual permission copies)
3. THE Permission_Engine SHALL support assigning multiple Permission_Groups to a single Target_User
4. IF an Admin_User attempts to assign a Permission_Group that does not exist, THEN THE Permission_Engine SHALL return a descriptive error message

### Requirement 2: Individual Permission Grant

**User Story:** As an admin, I want to grant specific individual permissions to a user beyond their assigned role's defaults, so that I can give users access to specific functionality without changing their role.

#### Acceptance Criteria

1. WHEN an Admin_User grants an individual permission to a Target_User, THE Permission_Engine SHALL record the permission as an explicit grant for that user
2. THE Permission_Engine SHALL allow granting any valid permission codename that exists in the platform's permission registry
3. WHEN an individual permission is granted that already exists in the user's Permission_Group, THE Permission_Engine SHALL treat the operation as idempotent (no error, no duplicate)
4. IF an Admin_User attempts to grant a permission codename that does not exist, THEN THE Permission_Engine SHALL return a descriptive error message

### Requirement 3: Individual Permission Revocation

**User Story:** As an admin, I want to revoke specific permissions from a user's effective set, so that I can restrict access to specific functionality without removing their entire role.

#### Acceptance Criteria

1. WHEN an Admin_User revokes a permission from a Target_User, THE Permission_Engine SHALL record the permission as an explicit revocation for that user
2. WHEN a permission is explicitly revoked, THE Permission_Engine SHALL exclude that permission from the user's Effective_Permissions even if the permission exists in their assigned Permission_Group
3. IF an Admin_User attempts to revoke a permission that the Target_User does not have, THEN THE Permission_Engine SHALL treat the operation as idempotent (no error)
4. THE Permission_Engine SHALL support revoking permissions that were inherited from a Permission_Group assignment

### Requirement 4: Effective Permission Computation

**User Story:** As the system, I need to compute a user's effective permissions accurately, so that access control decisions reflect all grants and revocations.

#### Acceptance Criteria

1. THE Permission_Engine SHALL compute Effective_Permissions as: (permissions from all assigned Permission_Groups) UNION (individual grants) MINUS (individual revocations)
2. WHEN a user's roles or individual permissions change, THE Permission_Engine SHALL invalidate the cached permission set for that user
3. THE Permission_Engine SHALL cache computed Effective_Permissions using Redis with a configurable TTL
4. WHEN evaluating access, THE Permission_Engine SHALL use the cached Effective_Permissions when available and recompute only on cache miss

### Requirement 5: Permission Copying from Another User

**User Story:** As an admin, I want to copy all or specific permissions from an existing user to a new or existing user, so that I can quickly set up users with similar access patterns.

#### Acceptance Criteria

1. WHEN an Admin_User copies all permissions from a source user to a Target_User, THE Permission_Engine SHALL replicate the source user's Permission_Group assignments and individual grants to the Target_User
2. WHEN an Admin_User copies specific permissions from a source user, THE Permission_Engine SHALL grant only the selected permissions as individual grants to the Target_User
3. THE Permission_Engine SHALL NOT copy individual revocations when copying permissions (the Target_User starts with a clean override slate)
4. IF the source user does not exist, THEN THE Permission_Engine SHALL return a descriptive error message

### Requirement 6: Permission Escalation Prevention

**User Story:** As the system, I need to prevent permission escalation attacks, so that no admin can grant permissions they themselves do not possess.

#### Acceptance Criteria

1. WHEN an Admin_User attempts to grant a permission to a Target_User, THE Permission_Engine SHALL verify the Admin_User possesses that permission in their own Effective_Permissions
2. WHEN an Admin_User attempts to assign a Permission_Group to a Target_User, THE Permission_Engine SHALL verify the Admin_User's role hierarchy level is greater than or equal to the level associated with that Permission_Group
3. IF an Admin_User attempts to grant a permission they do not possess, THEN THE Permission_Engine SHALL reject the operation with a 403 Forbidden response
4. THE Permission_Engine SHALL allow platform_admin users to bypass escalation checks (full permission control)

### Requirement 7: Permission Listing and Querying

**User Story:** As an admin, I want to view a user's effective permissions and understand which came from groups vs. individual assignments, so that I can audit and manage access effectively.

#### Acceptance Criteria

1. WHEN an Admin_User queries a Target_User's permissions, THE Permission_Engine SHALL return the full Effective_Permissions set
2. THE Permission_Engine SHALL annotate each permission with its source: "group" (from Permission_Group), "grant" (individual), or "revoked" (explicitly revoked)
3. THE Permission_Engine SHALL return the list of Permission_Groups assigned to the Target_User
4. THE Permission_Engine SHALL support listing all available permissions in the platform registry for selection during assignment

### Requirement 8: Organization Scoping

**User Story:** As the system, I need permission overrides scoped to a specific brand/organization, so that per-user permission customization respects the multi-tenant architecture.

#### Acceptance Criteria

1. THE Permission_Engine SHALL scope all User_Permission_Overrides to a specific brand_account
2. WHEN evaluating permissions, THE Permission_Engine SHALL only consider overrides belonging to the current brand_account context
3. THE Permission_Engine SHALL prevent cross-tenant permission leakage by filtering overrides by brand_account on every query
4. WHEN a user has overrides in multiple organizations, THE Permission_Engine SHALL evaluate permissions independently per organization
