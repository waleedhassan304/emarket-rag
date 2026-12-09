# Design: ABAC User Permissions

**Spec ID:** abac-user-permissions
**Date:** 2025-06-09
**Status:** Draft

## Overview

The platform's existing RBAC implementation (`apps/rbac`) assigns users to Django `Group`s (`consumer`, `brand_staff`, `brand_admin`, `brand_owner`, `platform_admin`), scoped per `brand_account` via `UserOrganizationRole`, with a fixed `PERMISSION_MATRIX` per role and Redis-cached lookups in `RBACService`.

This feature adds an ABAC layer **on top of** RBAC without replacing it:

- Existing `Group` assignment (`UserOrganizationRole`) becomes the "Permission_Group" mechanism required by Requirement 1 — it already stores a *reference* to the group rather than copying permissions, and `RBACService.assign_role` / `revoke_role` already support it. No new model is needed for group assignment itself.
- A new model, `UserPermissionOverride`, records individual per-user, per-org grants and revocations (Requirements 2, 3).
- A new `PermissionEngine` service computes **Effective_Permissions** = (union of assigned groups' permissions) ∪ (individual grants) − (individual revocations), caches the result in Redis, and enforces escalation prevention (Requirement 6).

```mermaid
flowchart LR
    A[Admin_User request] --> B[PermissionEngine]
    B --> C{Escalation check}
    C -->|fail| D[403 Forbidden]
    C -->|pass| E[UserPermissionOverride / UserOrganizationRole]
    E --> F[invalidate_cache]
    G[Access check] --> H{Redis cache hit?}
    H -->|yes| I[Return cached Effective_Permissions]
    H -->|no| J[Compute: groups UNION grants MINUS revocations]
    J --> K[Cache in Redis with TTL]
    K --> I
```

`PermissionEngine` lives in `apps/rbac/services.py` alongside `RBACService` and reuses it for group-level lookups (`get_user_roles`, `assign_role`, `revoke_role`) — it does not duplicate that logic.

## Database Changes

### New model: `UserPermissionOverride` (`apps/rbac/models.py`)

```python
class UserPermissionOverride(BaseModel):
    """Individual per-user permission grant/revoke, scoped to a brand_account."""

    ACTION_GRANT = "grant"
    ACTION_REVOKE = "revoke"
    ACTION_CHOICES = [(ACTION_GRANT, "Grant"), (ACTION_REVOKE, "Revoke")]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name="permission_overrides",
    )
    brand_account = models.ForeignKey(
        "identity.BrandAccount", on_delete=models.CASCADE,
        related_name="permission_overrides",
    )
    permission = models.ForeignKey(
        "auth.Permission", on_delete=models.CASCADE,
        related_name="user_overrides",
    )
    action = models.CharField(max_length=10, choices=ACTION_CHOICES)
    granted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name="overrides_created",
    )

    class Meta:
        db_table = "rbac_user_permission_override"
        constraints = [
            models.UniqueConstraint(
                fields=["user", "brand_account", "permission"],
                name="unique_user_brand_permission_override",
            )
        ]
```

- `brand_account` is **required** (not nullable) — satisfies Requirement 8.1 (every override must be org-scoped).
- One row per `(user, brand_account, permission)` — `action` toggles grant vs. revoke. This makes grant/revoke naturally idempotent (`update_or_create`) and structurally prevents a permission from being simultaneously granted and revoked for the same user/org, satisfying Requirements 2.3 and 3.3.
- `permission` is a real FK to `auth.Permission`, so invalid codenames are rejected at the database/serializer layer (Requirements 2.4, 5.4 map to this validation), and Requirement 7.4 (list all available permissions) is a plain `Permission.objects.all()` query — no new registry table needed.
- No changes to `UserOrganizationRole` — it already satisfies Requirement 1 (group reference, multiple groups per user, org-scoped).
- Migration: standard `makemigrations`/`migrate` in `apps/rbac`; no data migration required.

## API Changes

All endpoints added to `apps/rbac` (service: wherever `rbac.urls` is mounted, e.g. `identity`/`core` gateway), under `/api/v1/rbac/permissions/`.

| Method | URL | View | Serializer | Requirements |
|---|---|---|---|---|
| POST | `/api/v1/rbac/permissions/grant/` | `PermissionGrantView` | `PermissionGrantSerializer` | 2.1–2.4, 6.1, 6.3, 6.4 |
| POST | `/api/v1/rbac/permissions/revoke/` | `PermissionRevokeView` | `PermissionRevokeSerializer` | 3.1–3.4 |
| POST | `/api/v1/rbac/permissions/copy/` | `PermissionCopyView` | `PermissionCopySerializer` | 5.1–5.4 |
| GET | `/api/v1/rbac/permissions/users/<uuid:user_id>/` | `UserEffectivePermissionsView` | `EffectivePermissionSerializer` | 4.1, 7.1–7.3 |
| GET | `/api/v1/rbac/permissions/registry/` | `PermissionRegistryView` | `PermissionRegistrySerializer` | 7.4 |

Notes:

- Group assignment/revocation reuse the **existing** `RoleAssignView` / `RoleRevokeView` (Requirement 1) — no new endpoint needed there.
- `PermissionGrantView` / `PermissionRevokeView` / `PermissionCopyView` require `X-Brand-Account-ID` (resolved by existing `RBACMiddleware` into `request.brand_account`) and reject the request with 400 if unresolved.
- `UserEffectivePermissionsView` response shape:
  ```json
  {
    "user_id": "...",
    "brand_account_id": "...",
    "groups": ["brand_admin"],
    "permissions": [
      {"codename": "offer.manage_automation", "source": "group"},
      {"codename": "analytics.view_all_data", "source": "grant"}
    ]
  }
  ```
  Revoked permissions are omitted from `permissions` but included in a separate `revoked` list for audit visibility (Requirement 7.2).
- `PermissionCopyView` accepts an optional `codenames` list; if omitted, performs a full copy (groups + grants); if present, performs a selective copy (individual grants only), per Requirement 5.1/5.2.

## Celery Tasks

Not applicable. All operations (grant, revoke, copy, cache invalidation) are single-row writes plus a cache delete — synchronous DB operations well under acceptable request latency. No async task is introduced.

## Elasticsearch Changes

Not applicable. Permission data is not indexed or searched.

## Integration Changes

Not applicable. No external service (Stripe, Tremendous, QBO, Dash) is involved in permission evaluation or management.

## Permissions & Auth

- Auth method: existing JWT auth (`common/authentication.py`), unchanged.
- Org scoping: enforced via existing `RBACMiddleware` (`request.brand_account`); every `PermissionEngine` method requires an explicit `brand_account` argument and every `UserPermissionOverride` query filters by it — no method may omit this filter (Requirements 8.1–8.4).
- New DRF permission class `HasMinimumRole(ROLE_HIERARCHY["brand_admin"])` (existing class, reused) gates all new views at the coarse "must be at least brand_admin" level; **fine-grained escalation prevention happens inside `PermissionEngine`**, not the permission class, because it depends on the specific permission/group being granted:
  - `PermissionEngine.grant_permission`: verifies `codename in PermissionEngine.get_effective_permissions(admin_user, brand_account)` before creating the grant, unless `admin_user` is in `platform_admin` (bypass). Returns 403 otherwise (Requirements 6.1, 6.3, 6.4).
  - Group assignment (existing `RoleAssignView`) already performs the equivalent hierarchy-level check; `PermissionEngine` reuses the same `ROLE_HIERARCHY` comparison for consistency (Requirement 6.2).
- Revocation is intentionally **not** escalation-checked — an admin who can grant/manage a user should always be able to revoke any of that user's permissions, matching Requirement 3's lack of an escalation clause on revoke.

## Backend Changes

### `PermissionEngine` (`apps/rbac/services.py`)

```python
class PermissionEngine:
    CACHE_PREFIX = "abac"
    CACHE_TTL = 300  # configurable via settings.ABAC_CACHE_TTL

    @classmethod
    def get_effective_permissions(cls, user, brand_account) -> set[str]:
        """Cached: (group perms) UNION (grants) MINUS (revocations)."""

    @classmethod
    def get_effective_permissions_detailed(cls, user, brand_account) -> list[dict]:
        """Uncached: same computation, annotated with source group/grant/revoked."""

    @classmethod
    def grant_permission(cls, admin_user, target_user, codename, brand_account):
        """Escalation-checked. Idempotent via update_or_create(action=grant)."""

    @classmethod
    def revoke_permission(cls, admin_user, target_user, codename, brand_account):
        """Idempotent via update_or_create(action=revoke)."""

    @classmethod
    def copy_permissions(cls, admin_user, source_user, target_user, brand_account, codenames=None):
        """Full copy (groups+grants) if codenames is None, else selective grant-only copy.
        Never copies revocations."""

    @classmethod
    def invalidate_cache(cls, user, brand_account):
        """Delete the abac:{user_id}:{brand_id} cache key."""
```

- `get_effective_permissions` cache key: `abac:{user_id}:{brand_account_id}` — distinct from `RBACService`'s `rbac:{user_id}:{brand_account_id}` key to avoid collisions, since the ABAC set includes overrides that the RBAC-only cache does not.
- Every mutating method (`grant_permission`, `revoke_permission`, `copy_permissions`, and the existing `RBACService.assign_role`/`revoke_role`) calls `PermissionEngine.invalidate_cache` at the end, satisfying Requirement 4.2. `RBACService.assign_role`/`revoke_role` gain one additional call to `PermissionEngine.invalidate_cache` alongside their existing `RBACService.invalidate_cache` call.
- `get_effective_permissions` computation:
  ```python
  group_perms = {f"{ct}.{cn}" for ct, cn in
      Permission.objects.filter(group__userorganizationrole__user=user,
                                 group__userorganizationrole__brand_account=brand_account,
                                 group__userorganizationrole__is_active=True)
      .values_list("content_type__app_label", "codename")}
  grants = {..from UserPermissionOverride action=grant, user, brand_account..}
  revokes = {..from UserPermissionOverride action=revoke, user, brand_account..}
  return (group_perms | grants) - revokes
  ```
- New serializers in `apps/rbac/serializers.py`: `PermissionGrantSerializer`, `PermissionRevokeSerializer`, `PermissionCopySerializer`, `EffectivePermissionSerializer`, `PermissionRegistrySerializer` — following the existing `Serializer` (not `ModelSerializer`) pattern used for `RoleAssignSerializer`.
- New views in `apps/rbac/views.py` following the existing `APIView` + `get_permissions()` pattern.
- Register new `UserPermissionOverride` in `apps/rbac/admin.py` (list/search/filter by user, brand_account, action) matching the existing `UserOrganizationRoleAdmin` pattern.

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Effective permission computation formula

For any user, brand_account, set of assigned Permission_Groups, set of individual grants, and set of individual revocations, the computed Effective_Permissions SHALL equal exactly (union of all assigned groups' permissions) ∪ (individual grants) − (individual revocations).

**Validates: Requirements 1.1, 1.3, 3.1, 3.2, 3.4, 4.1**

### Property 2: Group assignment is a live reference, not a copy

For any user with an assigned Permission_Group, if the group's underlying permission set changes after assignment, the user's next computed Effective_Permissions SHALL reflect the updated group permissions (not the permissions frozen at assignment time).

**Validates: Requirements 1.2**

### Property 3: Individual grant application

For any user and any valid permission codename drawn from the platform's permission registry, granting that permission to the user SHALL cause it to appear in the user's Effective_Permissions annotated with source "grant".

**Validates: Requirements 2.1, 2.2**

### Property 4: Idempotence of grant and revoke operations

For any user and permission, granting a permission the user already effectively has (via group or prior grant) SHALL NOT create a duplicate override or error, and revoking a permission the user does not currently hold SHALL NOT error — in both cases the operation SHALL be safely repeatable with no change beyond the first application.

**Validates: Requirements 2.3, 3.3**

### Property 5: Cache consistency and invalidation

For any user and brand_account, the Effective_Permissions returned from cache SHALL always equal the value that a fresh recomputation from the database would produce at that point in time; and for any sequence of grant, revoke, group-assign, or group-revoke operations, the very next read of Effective_Permissions for that user/brand_account SHALL reflect all prior operations (no stale cache read).

**Validates: Requirements 4.2, 4.3, 4.4**

### Property 6: Permission copy semantics

For any source user and target user, copying all permissions SHALL result in the target's Permission_Groups and individual grants exactly matching the source's (pre-copy) groups and grants; copying a specific subset of permissions SHALL result in the target holding exactly that subset as individual grants (regardless of whether the source held them via group or grant); and in neither case SHALL any of the source's individual revocations be copied to the target.

**Validates: Requirements 5.1, 5.2, 5.3**

### Property 7: Escalation prevention

For any Admin_User attempting to grant a permission they do not possess in their own Effective_Permissions, or assign a Permission_Group whose hierarchy level exceeds the Admin_User's own maximum role hierarchy level, the operation SHALL be rejected with a 403 Forbidden response and SHALL NOT modify the Target_User's overrides or group assignments.

**Validates: Requirements 6.1, 6.2, 6.3**

### Property 8: Platform admin escalation bypass

For any permission grant or Permission_Group assignment attempted by a user holding the platform_admin role, the escalation check SHALL always pass regardless of the platform_admin's own recorded Effective_Permissions or hierarchy level.

**Validates: Requirements 6.4**

### Property 9: Permission listing reflects effective state and sources

For any user and brand_account with an arbitrary combination of assigned Permission_Groups, individual grants, and individual revocations, querying that user's permissions SHALL return: the exact set of Effective_Permissions, each correctly annotated as "group", "grant", or "revoked" according to its actual origin, and the exact list of currently assigned Permission_Groups.

**Validates: Requirements 7.1, 7.2, 7.3**

### Property 10: Organization scoping isolation

For any user holding different (and independently varying) Permission_Group assignments and individual overrides across two distinct brand_accounts, computing Effective_Permissions scoped to one brand_account SHALL never include permissions, grants, or revocations that belong only to the other brand_account, and mutating overrides in one brand_account SHALL NOT change the computed Effective_Permissions for the other.

**Validates: Requirements 8.1, 8.2, 8.3, 8.4**

## Error Handling

- Invalid/non-existent Permission_Group name (Requirement 1.4): `RoleAssignView` already returns 400 with a descriptive message — unchanged.
- Invalid/non-existent permission codename (Requirements 2.4): `PermissionGrantSerializer` validates the codename against `Permission.objects` and raises a DRF `ValidationError` → 400 with a descriptive message before reaching `PermissionEngine`.
- Escalation violation (Requirement 6.3): `PermissionEngine.grant_permission` raises a `PermissionDenied`-style exception caught by the view and returned as `403 Forbidden` with a descriptive message; no partial state is written.
- Non-existent source user on copy (Requirement 5.4): `PermissionCopySerializer`/`PermissionCopyView` returns 400 with a descriptive message, mirroring the existing `User.DoesNotExist` handling pattern in `RoleAssignView`.
- Unresolvable `brand_account` (missing/invalid `X-Brand-Account-ID`): all new views return 400, consistent with `IsBrandMember`'s handling of missing `request.brand_account`.
- All idempotent operations (grant-already-granted, revoke-not-held) return success (200/201) rather than an error, per Requirements 2.3/3.3.

## Testing Strategy

**Property-based tests**: Python + `hypothesis` (already used in this repo — see `.hypothesis/` cache directory and existing test suite conventions). Each property above is implemented as a single Hypothesis test with `@settings(max_examples=100)` (minimum 100 iterations), tagged with a comment referencing its design property number:

```python
# Feature: abac-user-permissions, Property 1: Effective permission computation formula
@settings(max_examples=100)
@given(...)
def test_effective_permissions_formula(...):
    ...
```

Generators build randomized combinations of: Django Groups with randomized permission sets, `UserOrganizationRole` assignments across 1–3 brand_accounts, and `UserPermissionOverride` grant/revoke rows — mirroring the strategies already used in `apps/rbac/tests/test_services.py`.

**Unit tests** (examples/edge cases, not properties):
- Requirement 1.4: assigning a non-existent Permission_Group returns a descriptive 400.
- Requirement 2.4: granting a non-existent codename returns a descriptive 400.
- Requirement 5.4: copying from a non-existent source user returns a descriptive 400.
- Requirement 7.4: `PermissionRegistryView` returns the full `Permission.objects.all()` listing.
- Integration test: `PermissionGrantView` → DB write → `PermissionEngine.invalidate_cache` → subsequent `GET .../users/<id>/` reflects the grant end-to-end (through the API layer, not just the service layer).

Both test types are complementary: property tests cover the combinatorial space of groups/grants/revocations/orgs; unit tests cover the specific error paths and one end-to-end integration path.
