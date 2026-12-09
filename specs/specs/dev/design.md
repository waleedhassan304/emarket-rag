# Design: Brand Owner User & Permission Management

**Spec ID:** dev
**Date:** 2026-07-23
**Status:** Draft

## Overview

Add a set of Brand Owner-scoped API endpoints under `/api/v1/identity/brand/team/` for user CRUD, and reuse existing RBAC endpoints (with brand-owner-level access) for group/permission management. The design prioritizes reuse of `RBACService`, `PermissionEngine`, and existing serializers.

## Database Changes

**No new models required.** All data is stored in existing tables:

| Existing Model | Purpose |
|---|---|
| `identity.User` | Team member accounts (role=brand, groups=brand_admin/brand_staff) |
| `rbac.UserOrganizationRole` | Org-scoped group assignment |
| `rbac.UserPermissionOverride` | Individual permission grant/revoke per user per brand |
| `identity.BrandAccount` | Tenant entity (filter all queries by this) |

**One field addition to User model:**
- `brand_account` FK (nullable) on User — to associate team members with their brand for tenant-scoped queries.

Wait — let me check if this already exists via `UserOrganizationRole`. Yes — tenant scoping is done via `UserOrganizationRole.brand_account`. No model changes needed.

## API Changes

All new endpoints live in `apps/identity/` under the brand team namespace.

### Base URL: `/api/v1/identity/brand/team/`

| Method | Path | View | Description |
|--------|------|------|-------------|
| GET | `/api/v1/identity/brand/team/users/` | `BrandTeamListView` | List all users in the brand |
| POST | `/api/v1/identity/brand/team/users/` | `BrandTeamCreateView` | Create brand_admin or brand_staff |
| GET | `/api/v1/identity/brand/team/users/<uuid:user_id>/` | `BrandTeamDetailView` | Get user details |
| PATCH | `/api/v1/identity/brand/team/users/<uuid:user_id>/` | `BrandTeamUpdateView` | Edit user |
| POST | `/api/v1/identity/brand/team/users/<uuid:user_id>/deactivate/` | `BrandTeamDeactivateView` | Deactivate user |
| POST | `/api/v1/identity/brand/team/users/<uuid:user_id>/activate/` | `BrandTeamActivateView` | Activate user |
| GET | `/api/v1/identity/brand/team/groups/` | `BrandTeamGroupListView` | List available groups (excludes platform_admin) |
| POST | `/api/v1/identity/brand/team/users/<uuid:user_id>/groups/assign/` | `BrandTeamGroupAssignView` | Assign group to user |
| POST | `/api/v1/identity/brand/team/users/<uuid:user_id>/groups/remove/` | `BrandTeamGroupRemoveView` | Remove group from user |
| GET | `/api/v1/identity/brand/team/permissions/` | `BrandTeamPermissionListView` | List available permissions |
| POST | `/api/v1/identity/brand/team/users/<uuid:user_id>/permissions/grant/` | `BrandTeamPermissionGrantView` | Grant permission to user |
| POST | `/api/v1/identity/brand/team/users/<uuid:user_id>/permissions/revoke/` | `BrandTeamPermissionRevokeView` | Revoke permission from user |
| GET | `/api/v1/identity/brand/team/users/<uuid:user_id>/permissions/` | `BrandTeamUserPermissionsView` | Get user's effective permissions |

### Request/Response Examples

**POST /api/v1/identity/brand/team/users/**
```json
Request:
{
    "email": "admin1@mybrand.com",
    "first_name": "John",
    "last_name": "Doe",
    "phone": "+923001234567",
    "role_name": "brand_admin"
}

Response (201):
{
    "status": "success",
    "data": {
        "id": "uuid",
        "username": "admin1",
        "email": "admin1@mybrand.com",
        "first_name": "John",
        "last_name": "Doe",
        "role_name": "brand_admin",
        "is_active": true,
        "groups": ["brand_admin"],
        "created_at": "2026-07-23T12:00:00Z"
    }
}
```

**POST /api/v1/identity/brand/team/users/{user_id}/groups/assign/**
```json
Request:
{
    "group_name": "brand_admin"
}

Response (200):
{
    "detail": "Group 'brand_admin' assigned to user."
}
```

**POST /api/v1/identity/brand/team/users/{user_id}/permissions/grant/**
```json
Request:
{
    "codename": "transaction.process_refund"
}

Response (200):
{
    "detail": "Permission 'transaction.process_refund' granted to user."
}
```

## Serializers

New serializers in `apps/identity/serializers.py` (or a new `apps/identity/serializers_team.py`):

```python
class BrandTeamCreateSerializer(serializers.Serializer):
    email = serializers.EmailField()
    first_name = serializers.CharField(max_length=150)
    last_name = serializers.CharField(max_length=150)
    phone = serializers.CharField(max_length=20, required=False)
    role_name = serializers.ChoiceField(choices=["brand_admin", "brand_staff"])

class BrandTeamUpdateSerializer(serializers.Serializer):
    first_name = serializers.CharField(max_length=150, required=False)
    last_name = serializers.CharField(max_length=150, required=False)
    phone = serializers.CharField(max_length=20, required=False)
    email = serializers.EmailField(required=False)

class BrandTeamUserSerializer(serializers.Serializer):
    """Read-only output serializer for team user list/detail."""
    id = serializers.UUIDField()
    username = serializers.CharField()
    email = serializers.EmailField()
    first_name = serializers.CharField()
    last_name = serializers.CharField()
    phone = serializers.CharField()
    is_active = serializers.BooleanField()
    groups = serializers.ListField(child=serializers.CharField())
    last_login = serializers.DateTimeField()
    created_at = serializers.DateTimeField()

class BrandTeamGroupActionSerializer(serializers.Serializer):
    group_name = serializers.CharField()

class BrandTeamPermissionActionSerializer(serializers.Serializer):
    codename = serializers.CharField()
```

## Service Layer

**No new services.** Views delegate directly to:

| Operation | Existing Service Method |
|-----------|------------------------|
| Assign group | `RBACService.assign_role(user, group_name, brand_account, assigned_by)` |
| Remove group | `RBACService.revoke_role(user, group_name, brand_account)` |
| Grant permission | `PermissionEngine.grant_permission(admin_user, target_user, codename, brand_account)` |
| Revoke permission | `PermissionEngine.revoke_permission(admin_user, target_user, codename, brand_account)` |
| Get effective perms | `PermissionEngine.get_effective_permissions_detailed(user, brand_account)` |
| Get user roles | `RBACService.get_user_roles(user, brand_account)` |

## Permissions & Auth

Every endpoint requires:

1. **Authentication:** JWT (via `IsAuthenticated`)
2. **Minimum Role:** `HasMinimumRole(ROLE_HIERARCHY["brand_owner"])` — level 40
3. **Brand Membership:** `IsBrandMember` — user has active `UserOrganizationRole` in this brand
4. **Brand Account Resolution:** `request.brand_account` set by `RBACMiddleware` (from JWT claim or `X-Brand-Account-ID` header)

### Authorization Guards (in each view)

```python
def _validate_target(self, request, target_user):
    """Common guard logic for all team management views."""
    brand_account = request.brand_account

    # 1. Target must belong to same brand
    if not UserOrganizationRole.objects.filter(
        user=target_user, brand_account=brand_account, is_active=True
    ).exists():
        raise PermissionDenied("User does not belong to your brand.")

    # 2. Cannot modify platform_admin
    if target_user.groups.filter(name="platform_admin").exists():
        raise PermissionDenied("Cannot modify platform admin users.")

    # 3. Cannot modify self
    if target_user == request.user:
        raise PermissionDenied("Cannot modify your own account.")

    # 4. Cannot modify other brand_owners
    if target_user.groups.filter(name="brand_owner").exists():
        raise PermissionDenied("Cannot modify another brand owner.")
```

### Escalation Prevention

- Group assignment: Cannot assign `platform_admin` or `brand_owner` groups
- Permission grant: Existing `PermissionEngine.grant_permission` already checks that admin_user holds the permission before granting it

## Backend Changes

### Files to Create

| File | Contents |
|------|----------|
| `apps/identity/views_team.py` | All 13 brand team views |
| `apps/identity/serializers_team.py` | Serializers listed above |

### Files to Modify

| File | Change |
|------|--------|
| `apps/identity/urls.py` | Add `brand/team/` URL patterns |

### View Base Class Pattern

```python
class BrandTeamBaseView(APIView):
    """Base view with common brand owner validation."""

    def get_permissions(self):
        return [IsAuthenticated(), HasMinimumRole(ROLE_HIERARCHY["brand_owner"])]

    def get_brand_account(self, request):
        brand_account = getattr(request, "brand_account", None)
        if not brand_account:
            raise PermissionDenied("Brand account not resolved.")
        return brand_account

    def get_team_users(self, brand_account):
        """Get all users with active roles in this brand (excludes platform_admin)."""
        user_ids = UserOrganizationRole.objects.filter(
            brand_account=brand_account, is_active=True
        ).exclude(
            group__name="platform_admin"
        ).values_list("user_id", flat=True)
        return User.objects.filter(id__in=user_ids, is_active=True)

    def validate_target(self, request, target_user, brand_account):
        # Guards as described above
        ...
```

## Tenant Isolation

All queries filter through `brand_account` from `request.brand_account`:
- User list: only users with `UserOrganizationRole(brand_account=X, is_active=True)`
- Group assign/remove: passes `brand_account` to `RBACService`
- Permission grant/revoke: passes `brand_account` to `PermissionEngine`
- Available groups: excludes `platform_admin`
- Available permissions: same as existing `PermissionRegistryView` (all Django permissions)

## Testing Strategy

### Manual Testing via API (curl/Postman)

**Prerequisites:**
1. Brand Owner user exists with `brand_owner` group in their brand
2. JWT token obtained via login
3. `X-Brand-Account-ID` header set to the brand's UUID

**Test Flow:**

1. **List users** — GET `/api/v1/identity/brand/team/users/` → expect only own brand's users
2. **Create staff** — POST with `role_name: "brand_staff"` → 201
3. **Create admin** — POST with `role_name: "brand_admin"` → 201
4. **Try create platform_admin** — POST with `role_name: "platform_admin"` → 400
5. **Assign group** — POST `/users/{id}/groups/assign/` with `group_name: "brand_admin"` → 200
6. **Try assign platform_admin group** — 403
7. **Grant permission** — POST `/users/{id}/permissions/grant/` with `codename: "catalog.view_product"` → 200
8. **Try grant unowned permission** — 403 (escalation prevention)
9. **Check effective perms** — GET `/users/{id}/permissions/` → includes granted permission
10. **Revoke permission** — POST `/users/{id}/permissions/revoke/` → 200
11. **Deactivate user** — POST `/users/{id}/deactivate/` → 200
12. **Try edit another brand's user** — 403
13. **Try edit self** — 403

### Automated Tests

Test file: `apps/identity/tests/test_brand_team.py`

Covers:
- Tenant isolation (Brand A owner cannot see Brand B users)
- Role escalation prevention (cannot assign platform_admin)
- Permission escalation prevention (cannot grant what you don't hold)
- Self-modification prevention
- CRUD happy paths
- Unauthorized access (consumer/staff cannot use these endpoints)
