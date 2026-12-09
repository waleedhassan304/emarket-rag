# Design: Role-Based Access Control (RBAC)

**Spec ID:** wbs-03-rbac
**Date:** 2025-07-17
**Status:** Draft

## Overview

This design implements a hierarchical RBAC system for Pulse using Django's native `auth.Group` and `auth.Permission` framework, extended with organization-scoped role assignments. The architecture layers:

1. **Data layer** — Django Groups + Permissions via data migrations, plus a `UserOrganizationRole` bridge model
2. **Service layer** — `RBACService` class encapsulating all role logic with Redis caching
3. **Middleware layer** — Request enrichment with role context
4. **Permission layer** — Six DRF permission classes for declarative endpoint protection
5. **API layer** — REST endpoints for role management

The design leverages Django's existing `PermissionsMixin` on the User model (already has `groups` and `user_permissions` M2M fields) and the existing `TenantScopeMiddleware` for brand context extraction.

## Architecture

```mermaid
graph TD
    subgraph "Request Flow"
        A[HTTP Request] --> B[AuthenticationMiddleware]
        B --> C[TenantScopeMiddleware]
        C --> D[RBACMiddleware]
        D --> E[DRF View]
        E --> F[Permission Classes]
    end

    subgraph "RBAC Core"
        F --> G[RBACService]
        G --> H[Redis Cache]
        G --> I[UserOrganizationRole]
        G --> J[Django Groups/Permissions]
    end

    subgraph "Data Layer"
        I --> K[Brand_Account]
        I --> L[User]
        J --> M[auth_group]
        J --> N[auth_permission]
    end
```

### Design Decisions

1. **Django Groups over custom role model** — Reuses Django's battle-tested permission system. The `PermissionsMixin` on User already provides `has_perm()`, `groups` M2M, etc. No need to reinvent.

2. **Bridge model for org-scoping** — `UserOrganizationRole` adds the brand_account dimension that Django's native Groups lack. This allows the same user to have different roles in different organizations.

3. **Hierarchy via constants (not DB)** — Role hierarchy levels are defined as a Python dict constant rather than a DB field. This avoids migration churn for hierarchy changes and keeps the logic fast (dict lookup vs. DB query).

4. **Redis caching at permission-check level** — Caching at the `has_org_permission` level (not at the group lookup level) because that's the hot path in every request. 300s TTL balances freshness vs. performance.

5. **Middleware over signal-based enrichment** — Attaching role context in middleware ensures it's available to all permission classes without each one querying independently.

## Components and Interfaces

### Brand_Account Model (apps/identity/models.py)

Prerequisite model for org-scoped roles. Created in `apps/identity` since it represents an organizational identity.

```python
class BrandAccount(BaseModel):
    """Organization/tenant entity for multi-tenancy."""
    name = models.CharField(max_length=255)
    slug = models.SlugField(max_length=100, unique=True)
    is_active = models.BooleanField(default=True)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="owned_brands",
    )

    class Meta:
        db_table = "identity_brand_account"
```

### UserOrganizationRole Model (apps/rbac/models.py)

```python
class UserOrganizationRole(BaseModel):
    """Scopes a user's role assignment to a specific brand account."""
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="organization_roles",
    )
    group = models.ForeignKey(
        "auth.Group",
        on_delete=models.CASCADE,
        related_name="organization_assignments",
    )
    brand_account = models.ForeignKey(
        "identity.BrandAccount",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="role_assignments",
    )
    is_active = models.BooleanField(default=True)
    assigned_at = models.DateTimeField(auto_now_add=True)
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="roles_assigned",
    )

    class Meta:
        db_table = "rbac_user_organization_role"
        constraints = [
            models.UniqueConstraint(
                fields=["user", "group", "brand_account"],
                name="unique_user_group_brand",
            )
        ]
```

### Role Hierarchy Constants (apps/rbac/constants.py)

```python
ROLE_HIERARCHY = {
    "consumer": 10,
    "brand_staff": 20,
    "brand_admin": 30,
    "brand_owner": 40,
    "platform_admin": 100,
}

PERMISSION_MATRIX = {
    "consumer": [
        "intent.add_intent",
        "intent.view_intent",
        "offer.view_offer",
        "catalog.view_product",
    ],
    "brand_staff": [
        "offer.view_offer",
        "offer.add_offer",
        "catalog.view_product",
        "catalog.change_product",
        "analytics.view_analytics",
    ],
    "brand_admin": [
        # Inherits brand_staff +
        "offer.manage_automation",
        "identity.manage_brand_staff",
        "transaction.process_refund",
    ],
    "brand_owner": [
        # Inherits brand_admin +
        "identity.manage_brand_settings",
        "identity.manage_brand_billing",
    ],
    "platform_admin": [
        "identity.manage_users",
        "identity.manage_brands",
        "analytics.view_all_data",
    ],
}
```

### RBACService (apps/rbac/services.py)

```python
class RBACService:
    """Centralized RBAC operations with Redis caching."""

    CACHE_PREFIX = "rbac"
    CACHE_TTL = 300  # seconds

    @classmethod
    def assign_role(cls, user, group_name, brand_account=None, assigned_by=None):
        """Assign a role to a user, scoped to a brand_account."""
        ...

    @classmethod
    def revoke_role(cls, user, group_name, brand_account=None):
        """Revoke a role from a user."""
        ...

    @classmethod
    def get_user_roles(cls, user, brand_account=None):
        """Return active roles for a user, optionally filtered by brand."""
        ...

    @classmethod
    def has_org_permission(cls, user, perm_codename, brand_account):
        """Check permission with org-scope validation. Platform admins bypass."""
        ...

    @classmethod
    def get_cache_key(cls, user_id, brand_account_id):
        """Generate cache key: rbac:{user_id}:{brand_account_id}"""
        ...

    @classmethod
    def invalidate_cache(cls, user):
        """Delete all cached permission entries for a user."""
        ...
```

### Permission Classes (apps/rbac/permissions.py)

| Class | Logic |
|-------|-------|
| `HasDjangoPermission(codename)` | `request.user.has_perm(codename)` |
| `HasOrgPermission(codename)` | `RBACService.has_org_permission(user, codename, request.brand_account)` |
| `IsInGroup(group_name)` | `group_name in request.user_roles` |
| `HasMinimumRole(min_level)` | `max(ROLE_HIERARCHY[r] for r in request.user_roles) >= min_level` |
| `IsOwnerOrAdmin` | `obj.user == request.user or max_role_level >= ROLE_HIERARCHY["brand_admin"]` |
| `IsBrandMember` | `UserOrganizationRole.objects.filter(user=user, brand_account=brand_account, is_active=True).exists()` |

Each class returns a DRF `PermissionDenied` (403) with a descriptive `message` attribute on failure.

### RBACMiddleware (apps/rbac/middleware.py)

```python
class RBACMiddleware(MiddlewareMixin):
    """Attach role context to authenticated requests."""

    def process_request(self, request):
        if not hasattr(request, "user") or not request.user.is_authenticated:
            request.user_roles = set()
            request.brand_account = None
            return

        # Get user's group names
        request.user_roles = set(
            request.user.groups.values_list("name", flat=True)
        )

        # Resolve brand_account from JWT claim or header
        brand_account_id = self._extract_brand_account_id(request)
        request.brand_account = self._resolve_brand_account(brand_account_id)
```

Positioned in MIDDLEWARE after `AuthenticationMiddleware` and `TenantScopeMiddleware`.

### API Endpoints (apps/rbac/views.py)

| Method | URL | View | Permission |
|--------|-----|------|------------|
| GET | `/api/v1/rbac/roles/` | `RoleListView` | `HasMinimumRole(100)` (platform_admin) |
| POST | `/api/v1/rbac/assign/` | `RoleAssignView` | `HasMinimumRole(40)` (brand_owner+) |
| POST | `/api/v1/rbac/revoke/` | `RoleRevokeView` | `HasMinimumRole(40)` (brand_owner+) |
| GET | `/api/v1/rbac/me/` | `CurrentUserRolesView` | `IsAuthenticated` |

### Serializers (apps/rbac/serializers.py)

```python
class RoleSerializer(serializers.Serializer):
    name = serializers.CharField()
    hierarchy_level = serializers.IntegerField()
    permissions = serializers.ListField(child=serializers.CharField())

class RoleAssignSerializer(serializers.Serializer):
    user_id = serializers.UUIDField()
    role_name = serializers.CharField()
    brand_account_id = serializers.UUIDField(required=False, allow_null=True)

class RoleRevokeSerializer(serializers.Serializer):
    user_id = serializers.UUIDField()
    role_name = serializers.CharField()
    brand_account_id = serializers.UUIDField(required=False, allow_null=True)

class UserRoleDetailSerializer(serializers.Serializer):
    roles = RoleSerializer(many=True)
    permissions = serializers.ListField(child=serializers.CharField())
    org_assignments = serializers.ListField()
```

### Django Admin (apps/rbac/admin.py)

```python
class UserOrganizationRoleInline(admin.TabularInline):
    model = UserOrganizationRole
    extra = 0

class UserOrganizationRoleAdmin(admin.ModelAdmin):
    list_display = ["user", "group", "brand_account", "is_active", "assigned_at"]
    list_filter = ["group", "brand_account", "is_active"]
    actions = ["activate_roles", "deactivate_roles"]
```

## Data Models

### Entity Relationship Diagram

```mermaid
erDiagram
    User ||--o{ UserOrganizationRole : "has roles"
    BrandAccount ||--o{ UserOrganizationRole : "scopes roles"
    Group ||--o{ UserOrganizationRole : "defines role"
    Group }o--o{ Permission : "has permissions"
    User }o--o{ Group : "member of (Django M2M)"

    User {
        uuid id PK
        string email_hash UK
        string role
        boolean is_active
    }

    BrandAccount {
        uuid id PK
        string name
        string slug UK
        boolean is_active
        uuid owner_id FK
    }

    UserOrganizationRole {
        uuid id PK
        uuid user_id FK
        int group_id FK
        uuid brand_account_id FK "nullable"
        boolean is_active
        datetime assigned_at
        uuid assigned_by_id FK "nullable"
    }
```

### Migration Strategy

1. **Migration 0001** — Create `BrandAccount` model in `apps/identity`
2. **Migration 0001** — Create `UserOrganizationRole` model in `apps/rbac`
3. **Migration 0002** (data) — Create 5 Django Groups, create custom permissions, apply permission matrix
4. Idempotent: migration checks existing state before creating

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Permission Matrix Idempotence

*For any* initial permission state (empty, partial, or full), applying the permission matrix function should produce exactly the canonical permission state defined in `PERMISSION_MATRIX`, regardless of how many times it is applied.

**Validates: Requirements 3.6**

### Property 2: Unique Constraint on Role Assignment

*For any* user, group, and brand_account combination, creating a second `UserOrganizationRole` with the same triple should raise an integrity error, ensuring no duplicate role assignments exist.

**Validates: Requirements 4.2**

### Property 3: Cascade Delete Preserves Data Integrity

*For any* user with N role assignments across M organizations, deleting the user should result in zero `UserOrganizationRole` records referencing that user. Similarly, *for any* brand_account with K role assignments, deleting the brand should result in zero records referencing that brand.

**Validates: Requirements 4.4, 4.5**

### Property 4: Assign/Revoke Round-Trip

*For any* valid user, group_name, and brand_account, calling `assign_role` followed by `revoke_role` should result in the `UserOrganizationRole` being deactivated (`is_active=False`) and the user no longer being a member of the Django Group.

**Validates: Requirements 5.1, 5.2**

### Property 5: get_user_roles Returns Correct Filtered Set

*For any* user with a set of active and inactive role assignments across multiple organizations, `get_user_roles(user, brand_account)` should return exactly the set of group names where `is_active=True` and (brand_account matches OR brand_account is null on the record).

**Validates: Requirements 5.3**

### Property 6: has_org_permission Evaluates Correctly

*For any* non-platform_admin user, permission codename, and brand_account, `has_org_permission` returns True if and only if the user has an active `UserOrganizationRole` for that brand_account whose group contains the specified permission.

**Validates: Requirements 5.4, 10.2, 10.3**

### Property 7: Platform Admin Bypasses Org Scope

*For any* permission codename and *for any* brand_account (including ones the platform_admin has no explicit role in), `has_org_permission` returns True when the user is a platform_admin.

**Validates: Requirements 5.5**

### Property 8: Role Change Invalidates Cache

*For any* user and brand_account combination with cached permission data, calling `assign_role` or `revoke_role` should result in a cache miss on the subsequent `has_org_permission` call (forcing re-computation from database).

**Validates: Requirements 5.6, 6.3**

### Property 9: Invalid Group Name Raises Error

*For any* string that is not in the set `{consumer, brand_staff, brand_admin, brand_owner, platform_admin}`, calling `assign_role` with that string as `group_name` should raise a `ValidationError`.

**Validates: Requirements 5.7**

### Property 10: Cache Key Follows Pattern

*For any* UUID `user_id` and UUID `brand_account_id`, the generated cache key should equal `f"rbac:{user_id}:{brand_account_id}"`.

**Validates: Requirements 6.1**

### Property 11: Cache-Aside Pattern

*For any* permission query where the cache is empty, the system should compute the result from the database, return the correct result, and populate the cache so the next identical query returns from cache without a database hit.

**Validates: Requirements 6.4**

### Property 12: HasDjangoPermission Evaluates Correctly

*For any* user with a set of assigned permissions and *for any* queried codename, `HasDjangoPermission` returns True if and only if the codename is in the user's permission set.

**Validates: Requirements 7.1**

### Property 13: IsInGroup Evaluates Correctly

*For any* user with a set of group memberships and *for any* target group name, `IsInGroup` returns True if and only if the user is a member of that group.

**Validates: Requirements 7.3**

### Property 14: HasMinimumRole Evaluates Correctly

*For any* user whose highest role has hierarchy level L and *for any* required threshold T, `HasMinimumRole` returns True if and only if L >= T.

**Validates: Requirements 7.4**

### Property 15: IsOwnerOrAdmin Evaluates Correctly

*For any* user and *for any* object with a `user` field, `IsOwnerOrAdmin` returns True if and only if `obj.user == request.user` OR the user's highest role level >= `ROLE_HIERARCHY["brand_admin"]`.

**Validates: Requirements 7.5**

### Property 16: IsBrandMember Evaluates Correctly

*For any* user and *for any* brand_account, `IsBrandMember` returns True if and only if an active `UserOrganizationRole` record exists for that user and brand_account.

**Validates: Requirements 7.6**

### Property 17: Middleware Enriches Request

*For any* authenticated user with group memberships G and *for any* valid brand_account_id in the request context, after `RBACMiddleware` processes the request, `request.user_roles` equals G and `request.brand_account` is the corresponding `BrandAccount` instance.

**Validates: Requirements 8.1, 8.2**

### Property 18: Role Escalation Prevention

*For any* assigning user at hierarchy level L and *for any* target role at hierarchy level T where T > L, the assignment operation should be rejected. Only users with level >= target role level can assign that role.

**Validates: Requirements 9.7**

### Property 19: Cross-Tenant Isolation

*For any* user with an active role in brand_account A and *for any* different brand_account B where the user has no active role, `has_org_permission` for brand B should return False regardless of what permissions the user's groups contain.

**Validates: Requirements 10.1**

## Error Handling

| Scenario | Response | HTTP Status |
|----------|----------|-------------|
| Permission check fails | `{"detail": "You do not have permission to perform this action."}` | 403 |
| Invalid group_name in assign_role | `{"detail": "Role 'xyz' does not exist."}` | 400 |
| Invalid user_id in assign/revoke | `{"detail": "User not found."}` | 400 |
| Duplicate role assignment | `{"detail": "User already has this role in this organization."}` | 409 |
| Role escalation attempt | `{"detail": "Cannot assign a role higher than your own."}` | 403 |
| Invalid brand_account_id | `{"detail": "Brand account not found."}` | 400 |
| Self-assignment to unowned org | `{"detail": "Cannot assign roles to organizations you do not administer."}` | 403 |
| Unauthenticated request to protected endpoint | `{"detail": "Authentication credentials were not provided."}` | 401 |

All error responses follow DRF's standard `{"detail": "message"}` format. Validation errors from serializers return `{"field_name": ["error messages"]}` format with 400 status.

## Testing Strategy

### Property-Based Testing

This feature is well-suited for property-based testing because the RBAC service layer contains pure logic functions with clear input/output behavior, large input spaces (any user × any permission × any org), and universal properties.

**Library:** [hypothesis](https://hypothesis.readthedocs.io/) (Python PBT library)

**Configuration:** Minimum 100 examples per property test.

**Tag format:** `# Feature: wbs-03-rbac, Property {N}: {property_text}`

Each correctness property (1–19) maps to a single property-based test that exercises the property across randomly generated inputs.

### Unit Tests (Example-Based)

- Permission matrix correctness (each group has exact expected permissions)
- Role hierarchy level mapping
- API endpoint authorization (correct users get access, others get 403)
- Serializer validation (valid/invalid payloads)
- Middleware behavior for unauthenticated requests
- Admin registration and inline configuration
- 403/400 error response format

### Integration Tests

- Data migration creates groups and permissions correctly
- Migration rollback doesn't destroy other data
- Full request flow: authenticate → middleware enriches → permission class allows/denies
- Redis cache integration (actual cache read/write/invalidate)
- Cascade delete behavior with real DB

### Test File Structure

```
apps/rbac/tests/
├── __init__.py
├── test_models.py          # UserOrganizationRole model tests
├── test_services.py        # RBACService unit + property tests
├── test_permissions.py     # Permission class property tests
├── test_middleware.py      # RBACMiddleware property tests
├── test_views.py           # API endpoint integration tests
├── test_admin.py           # Admin registration smoke tests
└── test_migrations.py      # Data migration verification
```
