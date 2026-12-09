# Design: Custom User Roles

## Overview

This feature extends the existing RBAC system in `apps/rbac/` with admin-defined custom roles that bundle permission groups and/or individual permissions under a custom name, scoped per brand_account. Custom roles integrate into the existing `PermissionEngine` effective-permission computation as an additional permission source, slotting between fixed-group permissions and individual overrides.

The design prioritizes:
- **Minimal disruption**: Extends `PermissionEngine` rather than replacing it
- **Live references**: Custom roles reference groups by FK, not frozen permission snapshots
- **Multi-tenant safety**: All queries and assignments are brand_account-scoped
- **Escalation prevention**: Reuses existing hierarchy checks from `ROLE_HIERARCHY`

## Architecture

```mermaid
graph TD
    subgraph "Permission Sources"
        FG[Fixed Permission Groups<br/>consumer, brand_staff, etc.]
        CR[Custom Roles<br/>admin-defined bundles]
        IO[Individual Overrides<br/>UserPermissionOverride]
    end

    subgraph "PermissionEngine._compute_effective_permissions"
        UNION[UNION]
        MINUS[MINUS revocations]
    end

    FG --> UNION
    CR --> UNION
    IO -->|grants| UNION
    UNION --> MINUS
    IO -->|revocations| MINUS
    MINUS --> EP[Effective Permissions]

    subgraph "Custom Role Internals"
        CRD[CustomRole model]
        CRG[attached_groups M2M → auth.Group]
        CRP[attached_permissions M2M → auth.Permission]
        CRA[CustomRoleAssignment → user]
    end

    CRD --> CRG
    CRD --> CRP
    CRA --> CRD
```

### Key Design Decision: Where Do Models Live?

New models are added to `apps/rbac/models.py` since they are tightly coupled to the RBAC domain and only used by `apps/rbac/services.py`. This follows the existing pattern where `UserOrganizationRole` and `UserPermissionOverride` already live in `apps/rbac/models.py`.

### Key Design Decision: Live References vs Frozen Snapshots

Custom roles store FK references to `auth.Group` and `auth.Permission` objects. This means if an admin adds a new permission to `brand_staff` group (via the PERMISSION_MATRIX seed migration), any custom role referencing `brand_staff` automatically picks up the change on next evaluation. No migration or manual update needed.

## Components and Interfaces

### Service Layer (`apps/rbac/services.py`)

A new `CustomRoleService` class handles CRUD operations for custom roles with escalation prevention. The existing `PermissionEngine` is extended to include custom role permissions in the computation.

```python
class CustomRoleService:
    """CRUD operations for custom roles with escalation checks."""

    @classmethod
    def create_role(cls, admin_user, brand_account, name, description="", groups=None, permissions=None) -> CustomRole:
        """Create a custom role. Validates name, checks escalation."""

    @classmethod
    def update_role(cls, admin_user, custom_role, name=None, description=None, groups=None, permissions=None) -> CustomRole:
        """Update a custom role's metadata and/or attachments."""

    @classmethod
    def delete_role(cls, admin_user, custom_role) -> None:
        """Soft-delete a custom role and remove all assignments."""

    @classmethod
    def assign_to_user(cls, admin_user, custom_role, target_user, brand_account) -> CustomRoleAssignment:
        """Assign a custom role to a user. Validates brand_account scoping."""

    @classmethod
    def unassign_from_user(cls, custom_role, target_user, brand_account) -> None:
        """Remove a custom role assignment from a user."""

    @classmethod
    def get_role_effective_permissions(cls, custom_role) -> set[str]:
        """Compute the effective permission set for a custom role (groups UNION individual perms)."""

    @classmethod
    def validate_role_name(cls, name, brand_account, exclude_role_id=None) -> None:
        """Validate name format, uniqueness, and non-collision with fixed roles."""

    @classmethod
    def check_escalation_groups(cls, admin_user, group_names) -> None:
        """Verify admin's hierarchy level >= each group's level. Raises PermissionDenied."""

    @classmethod
    def check_escalation_permissions(cls, admin_user, codenames, brand_account) -> None:
        """Verify admin holds each permission. Raises PermissionDenied. Platform_admin bypasses."""

    @classmethod
    def list_roles(cls, brand_account) -> QuerySet:
        """List all custom roles for a brand_account with prefetched groups/permissions."""

    @classmethod
    def get_role_users(cls, custom_role) -> QuerySet:
        """Return users assigned to a specific custom role."""

    @classmethod
    def get_user_custom_roles(cls, user, brand_account) -> QuerySet:
        """Return custom roles assigned to a user in a brand_account."""
```

### Extended PermissionEngine

```python
class PermissionEngine:
    # Existing methods unchanged...

    @classmethod
    def _custom_role_permissions(cls, user, brand_account) -> set[str]:
        """Permissions from all custom roles assigned to user in this brand_account."""

    @classmethod
    def _compute_effective_permissions(cls, user, brand_account) -> set[str]:
        """Updated formula: (group_perms) UNION (custom_role_perms) UNION (grants) MINUS (revocations)"""

    @classmethod
    def get_effective_permissions_detailed(cls, user, brand_account) -> list[dict]:
        """Updated: includes source='custom_role' with role_name annotation."""
```

### API Layer (`apps/rbac/views.py`)

New DRF views following existing patterns:

| Endpoint | Method | View Class | Purpose |
|----------|--------|-----------|---------|
| `/api/v1/rbac/custom-roles/` | GET | `CustomRoleListView` | List all custom roles in brand |
| `/api/v1/rbac/custom-roles/` | POST | `CustomRoleCreateView` | Create a custom role |
| `/api/v1/rbac/custom-roles/<uuid:role_id>/` | GET | `CustomRoleDetailView` | Get role with effective perms |
| `/api/v1/rbac/custom-roles/<uuid:role_id>/` | PATCH | `CustomRoleUpdateView` | Update role name/desc/attachments |
| `/api/v1/rbac/custom-roles/<uuid:role_id>/` | DELETE | `CustomRoleDeleteView` | Soft-delete role |
| `/api/v1/rbac/custom-roles/<uuid:role_id>/assign/` | POST | `CustomRoleAssignView` | Assign role to user |
| `/api/v1/rbac/custom-roles/<uuid:role_id>/unassign/` | POST | `CustomRoleUnassignView` | Unassign role from user |
| `/api/v1/rbac/custom-roles/<uuid:role_id>/users/` | GET | `CustomRoleUsersView` | List users with this role |
| `/api/v1/rbac/custom-roles/user/<uuid:user_id>/` | GET | `UserCustomRolesView` | List custom roles for a user |

All endpoints require `IsAuthenticated` + `HasMinimumRole(ROLE_HIERARCHY["brand_admin"])` and resolve `brand_account` from the `X-Brand-Account-ID` header (existing middleware pattern).

### Serializers (`apps/rbac/serializers.py`)

```python
class CustomRoleCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    description = serializers.CharField(required=False, default="", allow_blank=True)
    group_names = serializers.ListField(child=serializers.CharField(), required=False, default=list)
    permission_codenames = serializers.ListField(child=serializers.CharField(), required=False, default=list)

class CustomRoleUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100, required=False)
    description = serializers.CharField(required=False, allow_blank=True)
    group_names = serializers.ListField(child=serializers.CharField(), required=False)
    permission_codenames = serializers.ListField(child=serializers.CharField(), required=False)

class CustomRoleAssignSerializer(serializers.Serializer):
    user_id = serializers.UUIDField()

class CustomRoleDetailSerializer(serializers.Serializer):
    id = serializers.UUIDField(read_only=True)
    name = serializers.CharField(read_only=True)
    description = serializers.CharField(read_only=True)
    brand_account_id = serializers.UUIDField(read_only=True)
    attached_groups = serializers.ListField(child=serializers.CharField(), read_only=True)
    attached_permissions = serializers.ListField(child=serializers.CharField(), read_only=True)
    effective_permissions = serializers.ListField(child=serializers.CharField(), read_only=True)
    created_at = serializers.DateTimeField(read_only=True)
    updated_at = serializers.DateTimeField(read_only=True)
```

## Data Models

### New Models (`apps/rbac/models.py`)

```python
class CustomRole(BaseModel):
    """Admin-defined role template that bundles permission groups and individual permissions."""

    name = models.CharField(max_length=100)
    description = models.TextField(blank=True, default="")
    brand_account = models.ForeignKey(
        "identity.BrandAccount",
        on_delete=models.CASCADE,
        related_name="custom_roles",
    )
    attached_groups = models.ManyToManyField(
        "auth.Group",
        blank=True,
        related_name="custom_roles",
    )
    attached_permissions = models.ManyToManyField(
        "auth.Permission",
        blank=True,
        related_name="custom_roles",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="custom_roles_created",
    )

    class Meta:
        db_table = "rbac_custom_role"
        constraints = [
            models.UniqueConstraint(
                fields=["name", "brand_account"],
                condition=models.Q(deleted_at__isnull=True),
                name="unique_custom_role_name_per_brand",
            )
        ]

    def __str__(self):
        return f"{self.name} @ {self.brand_account}"


class CustomRoleAssignment(BaseModel):
    """Associates a user with a custom role within a brand_account."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="custom_role_assignments",
    )
    custom_role = models.ForeignKey(
        "rbac.CustomRole",
        on_delete=models.CASCADE,
        related_name="assignments",
    )
    brand_account = models.ForeignKey(
        "identity.BrandAccount",
        on_delete=models.CASCADE,
        related_name="custom_role_assignments",
    )
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="custom_role_assignments_made",
    )

    class Meta:
        db_table = "rbac_custom_role_assignment"
        constraints = [
            models.UniqueConstraint(
                fields=["user", "custom_role", "brand_account"],
                condition=models.Q(deleted_at__isnull=True),
                name="unique_user_custom_role_brand",
            )
        ]

    def __str__(self):
        return f"{self.user} - {self.custom_role.name} @ {self.brand_account}"
```

### Entity Relationship

```mermaid
erDiagram
    BrandAccount ||--o{ CustomRole : "scopes"
    CustomRole }o--o{ Group : "attached_groups (M2M)"
    CustomRole }o--o{ Permission : "attached_permissions (M2M)"
    CustomRole ||--o{ CustomRoleAssignment : "assignments"
    User ||--o{ CustomRoleAssignment : "has"
    BrandAccount ||--o{ CustomRoleAssignment : "scopes"
    User ||--o{ UserOrganizationRole : "fixed roles"
    User ||--o{ UserPermissionOverride : "individual overrides"
```

### Soft Delete Behavior

Both `CustomRole` and `CustomRoleAssignment` inherit from `BaseModel` which includes `SoftDeleteModel`:
- `.objects` excludes soft-deleted records (default queries)
- `.all_objects` includes soft-deleted records (audit/history queries)
- The unique constraint uses `condition=Q(deleted_at__isnull=True)` so names can be reused after deletion

### Cache Invalidation Strategy

When a custom role's attachments change or an assignment is created/removed:
1. Find all users affected (via `CustomRoleAssignment.objects.filter(custom_role=role)`)
2. Invalidate `PermissionEngine` cache for each affected user+brand_account pair
3. Use the existing `PermissionEngine.invalidate_cache(user, brand_account)` method

For bulk operations (role deletion affecting many users), invalidation iterates over affected assignments. This is acceptable for the expected cardinality (tens of users per role, not thousands).

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Effective Permission Formula

*For any* user with any combination of fixed permission groups, custom role assignments (each with arbitrary attached groups and individual permissions), individual grants, and individual revocations within a brand_account, the computed effective permissions SHALL equal: (permissions from fixed groups) UNION (permissions from all assigned custom roles' attached groups and individual permissions) UNION (individual grants) MINUS (individual revocations).

**Validates: Requirements 7.1, 7.3, 4.1, 4.2, 4.3, 2.1, 2.2, 3.1, 3.3, 5.3, 5.4, 6.2**

### Property 2: Name Validation

*For any* string, the custom role name validation function SHALL accept the string if and only if it matches `^[a-zA-Z0-9 _-]+$`, has length between 1 and 100 characters (inclusive), and does not match any of the 5 fixed role names.

**Validates: Requirements 1.4, 1.5**

### Property 3: Tenant Isolation

*For any* user with custom role assignments in brand_account A, computing effective permissions in brand_account B (where B ≠ A) SHALL NOT include any permissions sourced from custom roles in brand_account A.

**Validates: Requirements 9.1, 9.2, 9.3, 9.4, 4.4**

### Property 4: Escalation Prevention

*For any* admin user (who is not a platform_admin), attempting to attach a permission they do not hold to a custom role SHALL be rejected, AND attempting to attach a permission group whose hierarchy level exceeds their own SHALL be rejected. *For any* platform_admin user, all attachment operations SHALL succeed regardless of their effective permissions.

**Validates: Requirements 8.1, 8.2, 8.3, 8.4**

### Property 5: Source Annotation Correctness

*For any* user with custom role assignments, calling `get_effective_permissions_detailed` SHALL annotate every permission that originates exclusively from a custom role (not from fixed groups or individual grants) with `source="custom_role"` and the correct `role_name`.

**Validates: Requirements 7.4**

### Property 6: Listing Completeness

*For any* custom role in a brand_account, listing that brand's custom roles SHALL include the role's name, description, all attached group names, all attached permission codenames, and the computed effective permission set matching the union of attached groups' permissions and attached individual permissions.

**Validates: Requirements 10.1, 10.4**

## Error Handling

| Scenario | Response | HTTP Status |
|----------|----------|-------------|
| Duplicate role name in brand_account | `{"detail": "A custom role with this name already exists in this organization."}` | 400 |
| Invalid role name format | `{"detail": "Role name must contain only letters, numbers, spaces, hyphens, and underscores (max 100 chars)."}` | 400 |
| Name matches fixed role | `{"detail": "Role name '{name}' conflicts with a system role."}` | 400 |
| Non-existent permission codename | `{"detail": "Permission '{codename}' does not exist."}` | 400 |
| Non-existent group name | `{"detail": "Permission group '{name}' does not exist."}` | 400 |
| Escalation — missing permission | `{"detail": "Cannot attach '{codename}': you do not hold this permission."}` | 403 |
| Escalation — insufficient role level | `{"detail": "Cannot attach group '{name}': your role level is insufficient."}` | 403 |
| Cross-tenant role assignment | `{"detail": "Cannot assign a role from a different organization."}` | 400 |
| Role not found | `{"detail": "Custom role not found."}` | 404 |
| User not found | `{"detail": "User not found."}` | 400 |
| Brand account not resolved | `{"detail": "Brand account not resolved. Provide X-Brand-Account-ID header."}` | 400 |

All error responses follow existing `common/api_responses.py` conventions. Validation errors use DRF's `serializers.ValidationError` pattern. Permission errors use `django.core.exceptions.PermissionDenied` caught by the view layer.

## Testing Strategy

### Property-Based Tests (Hypothesis)

The project already uses Hypothesis (evidenced by `.hypothesis/` directory). Each correctness property gets a dedicated property-based test with minimum 100 iterations:

| Test File | Property | Iterations |
|-----------|----------|------------|
| `apps/rbac/tests/test_property_custom_roles_formula.py` | Property 1: Effective Permission Formula | 200 |
| `apps/rbac/tests/test_property_custom_roles_validation.py` | Property 2: Name Validation | 200 |
| `apps/rbac/tests/test_property_custom_roles_isolation.py` | Property 3: Tenant Isolation | 100 |
| `apps/rbac/tests/test_property_custom_roles_escalation.py` | Property 4: Escalation Prevention | 100 |
| `apps/rbac/tests/test_property_custom_roles_annotation.py` | Property 5: Source Annotation | 100 |
| `apps/rbac/tests/test_property_custom_roles_listing.py` | Property 6: Listing Completeness | 100 |

Each test is tagged with: `# Feature: custom-user-roles, Property {N}: {property_text}`

### Unit Tests (Example-Based)

| Test File | Coverage |
|-----------|----------|
| `apps/rbac/tests/test_custom_role_crud.py` | Create, update, rename, soft-delete lifecycle |
| `apps/rbac/tests/test_custom_role_assignment.py` | Assign/unassign, multiple assignments, deletion cascade |
| `apps/rbac/tests/test_custom_role_api.py` | API endpoint responses, auth checks, serializer validation |

### Integration Tests

| Test | Coverage |
|------|----------|
| Cache invalidation on role change | Verify Redis cache cleared for affected users |
| Live reference behavior | Modify group permissions, verify custom role reflects change |
| Soft delete + unique constraint | Delete role, create new role with same name |

### PBT Library Configuration

```python
from hypothesis import given, settings, strategies as st

@settings(max_examples=200, deadline=None)
@given(...)
def test_effective_permission_formula(self, ...):
    # Feature: custom-user-roles, Property 1: Effective Permission Formula
    ...
```
