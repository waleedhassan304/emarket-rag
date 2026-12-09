# WBS-03: RBAC (Django Built-in Groups & Permissions)

**Scope**: RBAC using Django's native `auth.Group` + `auth.Permission` system, extended with an organization-scoped assignment model for multi-tenancy, DRF permission classes, and tenant-aware middleware.

---

## Design Rationale

Using Django's built-in RBAC:
- **`auth.Group`** = Roles (consumer, brand_staff, brand_admin, brand_owner, platform_admin)
- **`auth.Permission`** = Fine-grained permissions (auto-generated per model + custom)
- **`User.groups`** = Role assignment (M2M)
- **`User.user_permissions`** = Direct permission overrides

We extend this with a **thin bridge table** `UserOrganizationRole` to scope group assignments to specific brand accounts (multi-tenancy).

---

## 1. Django Groups as Roles

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 1.1 | Create data migration for groups | Create 5 `auth.Group` records: `consumer`, `brand_staff`, `brand_admin`, `brand_owner`, `platform_admin` | — | 15m |
| 1.2 | Define custom permissions | Add custom `Permission` entries beyond Django's auto-generated model permissions. Use `Meta.permissions` on models. | 1.1 | 30m |
| 1.3 | Assign permissions to groups | Data migration: each group gets its default permission set (see matrix below) | 1.2 | 20m |
| 1.4 | Create `UserOrganizationRole` model | Bridge table for brand-scoped role assignment: `id` UUID PK, `user` FK → User, `group` FK → Group, `brand_account` FK → BrandAccount (nullable — null for consumer, platform_admin), `is_active` bool, `assigned_at`, `assigned_by` FK → User (nullable). **unique_together**: `(user, group, brand_account)` | 1.1 | 20m |
| 1.5 | Create migrations | Generate RBAC migrations | 1.4 | 5m |

### Default Permissions Matrix

| Permission Codename | consumer | brand_staff | brand_admin | brand_owner | platform_admin |
|---------------------|----------|-------------|-------------|-------------|----------------|
| `intent.add_intent` | ✅ | — | — | — | ✅ |
| `intent.view_intent` | ✅ | — | — | — | ✅ |
| `offer.view_offer` | ✅ | ✅ | ✅ | ✅ | ✅ |
| `offer.add_offer` | — | ✅ | ✅ | ✅ | ✅ |
| `catalog.view_product` | ✅ | ✅ | ✅ | ✅ | ✅ |
| `catalog.change_product` | — | ✅ | ✅ | ✅ | ✅ |
| `offer.manage_automation` | — | — | ✅ | ✅ | ✅ |
| `analytics.view_analytics` | — | ✅ | ✅ | ✅ | ✅ |
| `identity.manage_brand_staff` | — | — | ✅ | ✅ | ✅ |
| `identity.manage_brand_settings` | — | — | — | ✅ | ✅ |
| `identity.manage_brand_billing` | — | — | — | ✅ | ✅ |
| `rbac.manage_users` | — | — | — | — | ✅ |
| `rbac.manage_brands` | — | — | — | — | ✅ |
| `rbac.view_all_data` | — | — | — | — | ✅ |
| `transaction.process_refund` | — | — | ✅ | ✅ | ✅ |

### Custom Permissions (added via model Meta)
```python
# In core/models.py or relevant app models
class Meta:
    permissions = [
        ("manage_automation", "Can manage automation rules"),
        ("view_analytics", "Can view analytics dashboard"),
        ("manage_brand_staff", "Can manage brand staff"),
        ("manage_brand_settings", "Can manage brand settings"),
        ("manage_brand_billing", "Can manage brand billing"),
        ("manage_users", "Can manage platform users"),
        ("manage_brands", "Can manage all brands"),
        ("view_all_data", "Can view all data across tenants"),
        ("process_refund", "Can process transaction refunds"),
    ]
```

---

## 2. Organization-Scoped Role Service

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 2.1 | `RBACService` utility class | `assign_role(user, group_name, brand_account=None)`, `revoke_role(user, group_name, brand_account=None)`, `get_user_roles(user, brand_account=None)`, `has_org_role(user, group_name, brand_account)` — wraps Django's group assignment + `UserOrganizationRole` | 1.4 | 30m |
| 2.2 | `has_perm_for_org()` helper | Check if user has a permission AND is scoped to the current brand_account. Combines `user.has_perm('app.codename')` with `UserOrganizationRole.exists(user, brand_account)` | 2.1 | 20m |
| 2.3 | Permission caching | Use Django's built-in permission caching (`user._perm_cache`). Add Redis cache for org-scoped permissions with key `rbac:{user_id}:{brand_id}`. TTL 300s. Invalidate on role change. | 2.1 | 20m |

### Service Example
```python
from django.contrib.auth.models import Group

class RBACService:
    ROLE_HIERARCHY = {
        'consumer': 10,
        'brand_staff': 20,
        'brand_admin': 30,
        'brand_owner': 40,
        'platform_admin': 100,
    }

    @staticmethod
    def assign_role(user, group_name, brand_account=None, assigned_by=None):
        """Assign a Django Group (role) to a user, optionally scoped to a brand."""
        group = Group.objects.get(name=group_name)
        user.groups.add(group)
        
        UserOrganizationRole.objects.get_or_create(
            user=user,
            group=group,
            brand_account=brand_account,
            defaults={'assigned_by': assigned_by, 'is_active': True},
        )
        # Invalidate cache
        cache.delete(f"rbac:{user.id}:{brand_account.id if brand_account else 'global'}")

    @staticmethod
    def has_org_permission(user, perm_codename, brand_account):
        """Check Django permission + org scope."""
        if not user.has_perm(perm_codename):
            return False
        if user.groups.filter(name='platform_admin').exists():
            return True  # Platform admin bypasses org scoping
        return UserOrganizationRole.objects.filter(
            user=user,
            brand_account=brand_account,
            is_active=True,
        ).exists()
```

---

## 3. DRF Permission Classes

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 3.1 | `HasDjangoPermission` class | DRF `BasePermission`. Wraps `request.user.has_perm(codename)`. | — | 15m |
| 3.2 | `HasOrgPermission` class | DRF `BasePermission`. Checks `RBACService.has_org_permission(user, perm, request.brand_account)`. | 2.2 | 15m |
| 3.3 | `IsInGroup` class | DRF `BasePermission`. Checks `user.groups.filter(name=group_name).exists()`. | — | 10m |
| 3.4 | `HasMinimumRole` class | Checks user's highest role hierarchy_level >= required. | — | 15m |
| 3.5 | `IsOwnerOrAdmin` class | Object-level: allows if `obj.user == request.user` OR user is brand_admin+. | — | 10m |
| 3.6 | `IsBrandMember` class | Checks `UserOrganizationRole.exists(user, brand_account)`. | 1.4 | 10m |

### Usage
```python
from rbac.permissions import HasOrgPermission, IsInGroup

class OfferCreateView(CreateAPIView):
    permission_classes = [IsAuthenticated, HasOrgPermission('offer.add_offer'), IsBrandMember]

class PlatformUserListView(ListAPIView):
    permission_classes = [IsAuthenticated, IsInGroup('platform_admin')]
```

---

## 4. Middleware

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 4.1 | `RBACMiddleware` | Attach `request.user_groups` (set of group names) and `request.brand_account` to every authenticated request. Extract brand context from JWT claim or request header. | 2.1 | 25m |
| 4.2 | Integration with TenantScopeMiddleware | RBAC middleware runs after tenant middleware. Tenant sets DB `SET LOCAL`. RBAC attaches role info. | WBS-02 | 10m |

---

## 5. Django Admin Integration

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 5.1 | Register `UserOrganizationRole` in Admin | Filters: by group, brand, active status. Inline on User admin page. | 1.4 | 15m |
| 5.2 | Custom User admin | Show groups, org roles, last login. Actions: activate/deactivate roles. | 5.1 | 15m |

---

## 6. API Endpoints

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 6.1 | `GET /api/v1/rbac/roles/` | List all groups/roles (platform_admin only) | 3.1-3.6 | 10m |
| 6.2 | `POST /api/v1/rbac/assign/` | Assign role to user: `{user_id, role_name, brand_account_id?}` | 2.1 | 15m |
| 6.3 | `POST /api/v1/rbac/revoke/` | Revoke role from user | 2.1 | 10m |
| 6.4 | `GET /api/v1/rbac/me/` | Current user's roles + permissions + org-scoped roles | 2.1 | 10m |
| 6.5 | Serializers | `RoleSerializer`, `UserOrganizationRoleSerializer`, `RoleAssignmentSerializer` | 1.4 | 15m |

---

## 7. Tests

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 7.1 | Model tests | Test `UserOrganizationRole` creation, unique constraint, active/inactive toggle, cascade on user/brand delete | 1.4 | 3h |
| 7.2 | Service tests | Test `assign_role`, `revoke_role`, `has_org_permission`, `get_user_roles`. Test permission inheritance across multiple roles. Test cache invalidation on role change. Test concurrent role assignments. | 2.1-2.3 | 4h |
| 7.3 | Permission class tests | Test each DRF permission class (6 classes × granted + denied + edge cases). Test chained permission classes. Test object-level permissions. | 3.1-3.6 | 4h |
| 7.4 | Cross-tenant isolation tests | **Critical**: brand_admin of Brand A CANNOT access Brand B data. Test with direct API calls. Test with forged brand_account_id. Test role escalation attempts. Test inactive role doesn't grant access. | 3.1-3.6 | 6h |
| 7.5 | API endpoint tests | Test all RBAC endpoints (CRUD + edge cases). Test authorization rules (who can assign/revoke). Test input validation. Test error responses. | 6.1-6.5 | 4h |
| 7.6 | Data migration tests | Verify all 5 groups created with correct permissions. Verify permission matrix matches spec. Test migration rollback. | 1.1-1.3 | 2h |
| 7.7 | Middleware integration tests | Test RBACMiddleware with real HTTP requests. Test middleware ordering with TenantScope. Test unauthenticated, consumer, brand, admin flows end-to-end. | 4.1-4.2 | 3h |
| 7.8 | Performance & stress tests | Test permission checks under 1000 concurrent users. Verify Redis cache reduces DB queries. Benchmark has_permission() latency. | 2.3 | 3h |
| 7.9 | Code review & documentation | Review all permission logic for security holes. Document RBAC usage guide for other developers. Write permission troubleshooting guide. | All | 4h |

---

## Summary

| Phase | Tasks | Estimated Time |
|-------|-------|---------------|
| Groups & permissions setup | 1.1–1.5 | 1 day |
| Service layer & caching | 2.1–2.3 | 0.5 day |
| DRF permission classes | 3.1–3.6 | 0.5 day |
| Middleware & admin | 4.1–4.2, 5.1–5.2 | 0.5 day |
| API endpoints & serializers | 6.1–6.5 | 0.5 day |
| Unit & integration tests | 7.1–7.3, 7.5–7.7 | 1.5 days |
| Security & cross-tenant tests | 7.4, 7.8 | 1 day |
| Code review & docs | 7.9 | 0.5 day |
| **Total** | **38 tasks** | **~6 days (5–7 days)** |
