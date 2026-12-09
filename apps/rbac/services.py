"""RBAC Service — centralized role operations with Redis caching."""
import re

from django.conf import settings
from django.contrib.auth.models import Group, Permission
from django.core.cache import cache
from django.core.exceptions import PermissionDenied, ValidationError

from apps.rbac.constants import ROLE_HIERARCHY, VALID_ROLE_NAMES
from apps.rbac.models import CustomRole, CustomRoleAssignment, UserOrganizationRole, UserPermissionOverride


class RBACService:
    """Centralized RBAC operations with Redis caching."""

    CACHE_PREFIX = "rbac"
    CACHE_TTL = 300  # seconds

    @classmethod
    def assign_role(cls, user, group_name, brand_account=None, assigned_by=None):
        """Assign a role to a user, scoped to a brand_account."""
        if group_name not in VALID_ROLE_NAMES:
            raise ValidationError(f"Role '{group_name}' does not exist.")

        group = Group.objects.get(name=group_name)
        user.groups.add(group)

        UserOrganizationRole.objects.get_or_create(
            user=user,
            group=group,
            brand_account=brand_account,
            defaults={
                "is_active": True,
                "assigned_by": assigned_by,
            },
        )
        cls.invalidate_cache(user)
        if brand_account is not None:
            PermissionEngine.invalidate_cache(user, brand_account)

    @classmethod
    def revoke_role(cls, user, group_name, brand_account=None):
        """Revoke a role from a user."""
        if group_name not in VALID_ROLE_NAMES:
            raise ValidationError(f"Role '{group_name}' does not exist.")

        group = Group.objects.get(name=group_name)
        user.groups.remove(group)

        UserOrganizationRole.objects.filter(
            user=user,
            group=group,
            brand_account=brand_account,
        ).update(is_active=False)

        cls.invalidate_cache(user)
        if brand_account is not None:
            PermissionEngine.invalidate_cache(user, brand_account)

    @classmethod
    def get_user_roles(cls, user, brand_account=None):
        """Return active roles for a user, optionally filtered by brand."""
        qs = UserOrganizationRole.objects.filter(user=user, is_active=True)
        if brand_account is not None:
            from django.db.models import Q
            qs = qs.filter(Q(brand_account=brand_account) | Q(brand_account__isnull=True))
        return set(qs.values_list("group__name", flat=True))

    @classmethod
    def has_org_permission(cls, user, perm_codename, brand_account):
        """Check permission with org-scope validation. Platform admins bypass."""
        # Platform admin bypass
        if user.groups.filter(name="platform_admin").exists():
            return True

        if brand_account is None:
            return False

        # Check cache
        cache_key = cls.get_cache_key(user.id, brand_account.id)
        cached = cache.get(cache_key)
        if cached is not None:
            return perm_codename in cached

        # Compute from DB
        active_roles = UserOrganizationRole.objects.filter(
            user=user,
            brand_account=brand_account,
            is_active=True,
        ).select_related("group")

        # Gather all permissions from user's active groups in this org
        permissions = set()
        for role in active_roles:
            perms = role.group.permissions.values_list(
                "content_type__app_label", "codename"
            )
            for app_label, codename in perms:
                permissions.add(f"{app_label}.{codename}")

        # Cache the permission set
        cache.set(cache_key, permissions, cls.CACHE_TTL)

        return perm_codename in permissions

    @classmethod
    def get_cache_key(cls, user_id, brand_account_id):
        """Generate cache key: rbac:{user_id}:{brand_account_id}"""
        return f"{cls.CACHE_PREFIX}:{user_id}:{brand_account_id}"

    @classmethod
    def invalidate_cache(cls, user):
        """Delete all cached permission entries for a user."""
        # Get all brand_account_ids for this user
        brand_ids = UserOrganizationRole.objects.filter(
            user=user
        ).values_list("brand_account_id", flat=True).distinct()

        for brand_id in brand_ids:
            cache_key = cls.get_cache_key(user.id, brand_id)
            cache.delete(cache_key)


class PermissionEngine:
    """ABAC layer on top of RBACService — computes effective permissions per user/brand_account."""

    CACHE_PREFIX = "abac"

    @classmethod
    def get_effective_permissions(cls, user, brand_account):
        """Cached: (group perms) UNION (grants) MINUS (revocations), scoped to brand_account."""
        cache_key = cls.get_cache_key(user.id, brand_account.id)
        cached = cache.get(cache_key)
        if cached is not None:
            return cached

        permissions = cls._compute_effective_permissions(user, brand_account)
        ttl = getattr(settings, "ABAC_CACHE_TTL", 300)
        cache.set(cache_key, permissions, ttl)

        return permissions

    @classmethod
    def get_effective_permissions_detailed(cls, user, brand_account):
        """Uncached: same computation, annotated with source group/custom_role/grant/revoked."""
        group_perms = cls._group_permissions(user, brand_account)
        grants, revokes = cls._overrides(user, brand_account)

        # Custom role permissions with role name annotations
        custom_role_perms = {}  # codename -> role_name
        assignments = CustomRoleAssignment.objects.filter(
            user=user, brand_account=brand_account
        ).select_related("custom_role")
        for assignment in assignments:
            role = assignment.custom_role
            gp = Permission.objects.filter(
                group__in=role.attached_groups.all()
            ).values_list("content_type__app_label", "codename")
            for app, code in gp:
                cn = f"{app}.{code}"
                if cn not in custom_role_perms:
                    custom_role_perms[cn] = role.name
            ip = role.attached_permissions.values_list(
                "content_type__app_label", "codename"
            )
            for app, code in ip:
                cn = f"{app}.{code}"
                if cn not in custom_role_perms:
                    custom_role_perms[cn] = role.name

        detailed = [{"codename": codename, "source": "group"} for codename in group_perms]
        detailed += [
            {"codename": codename, "source": "custom_role", "role_name": custom_role_perms[codename]}
            for codename in custom_role_perms
            if codename not in group_perms
        ]
        detailed += [
            {"codename": codename, "source": "grant"}
            for codename in grants
            if codename not in group_perms and codename not in custom_role_perms
        ]
        detailed += [{"codename": codename, "source": "revoked"} for codename in revokes]

        return detailed

    @classmethod
    def _group_permissions(cls, user, brand_account):
        """Permissions from all of the user's active Permission_Groups in this brand_account."""
        role_names = RBACService.get_user_roles(user, brand_account)
        perms = Permission.objects.filter(group__name__in=role_names).values_list(
            "content_type__app_label", "codename"
        )
        return {f"{app_label}.{codename}" for app_label, codename in perms}

    @classmethod
    def _overrides(cls, user, brand_account):
        """Return (grants, revokes) codename sets for the user scoped to brand_account."""
        overrides = UserPermissionOverride.objects.filter(
            user=user, brand_account=brand_account
        ).values_list("action", "permission__content_type__app_label", "permission__codename")

        grants = set()
        revokes = set()
        for action, app_label, codename in overrides:
            full_codename = f"{app_label}.{codename}"
            if action == UserPermissionOverride.ACTION_GRANT:
                grants.add(full_codename)
            elif action == UserPermissionOverride.ACTION_REVOKE:
                revokes.add(full_codename)

        return grants, revokes

    @classmethod
    def _custom_role_permissions(cls, user, brand_account):
        """Permissions from all custom roles assigned to user in this brand_account."""
        assignments = CustomRoleAssignment.objects.filter(
            user=user, brand_account=brand_account
        ).select_related("custom_role")
        perms = set()
        for assignment in assignments:
            role = assignment.custom_role
            gp = Permission.objects.filter(
                group__in=role.attached_groups.all()
            ).values_list("content_type__app_label", "codename")
            perms |= {f"{app}.{code}" for app, code in gp}
            ip = role.attached_permissions.values_list(
                "content_type__app_label", "codename"
            )
            perms |= {f"{app}.{code}" for app, code in ip}
        return perms

    @classmethod
    def _compute_effective_permissions(cls, user, brand_account):
        group_perms = cls._group_permissions(user, brand_account)
        custom_role_perms = cls._custom_role_permissions(user, brand_account)
        grants, revokes = cls._overrides(user, brand_account)
        return (group_perms | custom_role_perms | grants) - revokes

    @classmethod
    def get_cache_key(cls, user_id, brand_account_id):
        """Generate cache key: abac:{user_id}:{brand_account_id}"""
        return f"{cls.CACHE_PREFIX}:{user_id}:{brand_account_id}"

    @classmethod
    def grant_permission(cls, admin_user, target_user, codename, brand_account):
        """Grant a single permission override to target_user, scoped to brand_account.

        Escalation check: admin_user must already hold `codename` in this brand_account,
        unless admin_user is a platform_admin (bypass). Idempotent via update_or_create.
        """
        if not admin_user.groups.filter(name="platform_admin").exists():
            if codename not in cls.get_effective_permissions(admin_user, brand_account):
                raise PermissionDenied(
                    f"Cannot grant '{codename}': you do not hold this permission."
                )

        app_label, perm_codename = codename.split(".", 1)
        permission = Permission.objects.get(
            content_type__app_label=app_label, codename=perm_codename
        )

        override, _ = UserPermissionOverride.objects.update_or_create(
            user=target_user,
            brand_account=brand_account,
            permission=permission,
            defaults={
                "action": UserPermissionOverride.ACTION_GRANT,
                "granted_by": admin_user,
            },
        )

        cls.invalidate_cache(target_user, brand_account)

        return override

    @classmethod
    def revoke_permission(cls, admin_user, target_user, codename, brand_account):
        """Revoke a single permission override from target_user, scoped to brand_account.

        Idempotent via update_or_create. No escalation check required.
        """
        app_label, perm_codename = codename.split(".", 1)
        permission = Permission.objects.get(
            content_type__app_label=app_label, codename=perm_codename
        )

        override, _ = UserPermissionOverride.objects.update_or_create(
            user=target_user,
            brand_account=brand_account,
            permission=permission,
            defaults={
                "action": UserPermissionOverride.ACTION_REVOKE,
                "granted_by": admin_user,
            },
        )

        cls.invalidate_cache(target_user, brand_account)

        return override

    @classmethod
    def copy_permissions(cls, admin_user, source_user, target_user, brand_account, codenames=None):
        """Copy permissions from source_user to target_user, scoped to brand_account.

        Full copy (codenames=None): replicates source's active Permission_Group
        assignments (via RBACService.assign_role) and individual grants (via
        cls.grant_permission) to target_user.
        Selective copy (codenames provided): grants only the listed codenames as
        individual grants to target_user.
        Individual revocations are never copied in either mode.
        """
        if codenames is None:
            # Copy group assignments directly (bypass VALID_ROLE_NAMES validation
            # since the source's assignments are already valid in the DB).
            source_roles = UserOrganizationRole.objects.filter(
                user=source_user, brand_account=brand_account, is_active=True
            ).select_related("group")
            for role in source_roles:
                target_user.groups.add(role.group)
                UserOrganizationRole.objects.get_or_create(
                    user=target_user,
                    group=role.group,
                    brand_account=brand_account,
                    defaults={"is_active": True, "assigned_by": admin_user},
                )

            grants, _revokes = cls._overrides(source_user, brand_account)
            for codename in grants:
                cls.grant_permission(admin_user, target_user, codename, brand_account)
        else:
            for codename in codenames:
                cls.grant_permission(admin_user, target_user, codename, brand_account)

    @classmethod
    def invalidate_cache(cls, user, brand_account):
        """Delete the cached effective-permissions entry for user/brand_account."""
        cache.delete(cls.get_cache_key(user.id, brand_account.id))


CUSTOM_ROLE_NAME_REGEX = re.compile(r"^[a-zA-Z0-9 _-]+$")


class CustomRoleService:
    """CRUD operations for custom roles with escalation checks."""

    @classmethod
    def validate_role_name(cls, name, brand_account, exclude_role_id=None):
        """Validate name format, uniqueness, and non-collision with fixed roles."""
        if not name or len(name) > 100:
            raise ValidationError(
                "Role name must contain only letters, numbers, spaces, hyphens, and underscores (max 100 chars)."
            )
        if not CUSTOM_ROLE_NAME_REGEX.match(name):
            raise ValidationError(
                "Role name must contain only letters, numbers, spaces, hyphens, and underscores (max 100 chars)."
            )
        if name.lower().replace(" ", "_") in VALID_ROLE_NAMES or name in VALID_ROLE_NAMES:
            raise ValidationError(f"Role name '{name}' conflicts with a system role.")

        qs = CustomRole.objects.filter(name=name, brand_account=brand_account)
        if exclude_role_id:
            qs = qs.exclude(id=exclude_role_id)
        if qs.exists():
            raise ValidationError(
                "A custom role with this name already exists in this organization."
            )

    @classmethod
    def check_escalation_groups(cls, admin_user, group_names):
        """Verify admin's hierarchy level >= each group's level. Raises PermissionDenied."""
        if admin_user.groups.filter(name="platform_admin").exists():
            return
        admin_roles = set(admin_user.groups.values_list("name", flat=True))
        admin_max_level = max((ROLE_HIERARCHY.get(r, 0) for r in admin_roles), default=0)
        for gname in group_names:
            target_level = ROLE_HIERARCHY.get(gname, 0)
            if target_level > admin_max_level:
                raise PermissionDenied(
                    f"Cannot attach group '{gname}': your role level is insufficient."
                )

    @classmethod
    def check_escalation_permissions(cls, admin_user, codenames, brand_account):
        """Verify admin holds each permission. Raises PermissionDenied. Platform_admin bypasses."""
        if admin_user.groups.filter(name="platform_admin").exists():
            return
        admin_perms = PermissionEngine.get_effective_permissions(admin_user, brand_account)
        for codename in codenames:
            if codename not in admin_perms:
                raise PermissionDenied(
                    f"Cannot attach '{codename}': you do not hold this permission."
                )

    @classmethod
    def create_role(cls, admin_user, brand_account, name, description="", groups=None, permissions=None):
        """Create a custom role. Validates name, checks escalation."""
        cls.validate_role_name(name, brand_account)

        group_names = groups or []
        perm_codenames = permissions or []

        if group_names:
            cls.check_escalation_groups(admin_user, group_names)
            existing = set(Group.objects.filter(name__in=group_names).values_list("name", flat=True))
            for gn in group_names:
                if gn not in existing:
                    raise ValidationError(f"Permission group '{gn}' does not exist.")

        if perm_codenames:
            cls.check_escalation_permissions(admin_user, perm_codenames, brand_account)
            for codename in perm_codenames:
                app_label, perm_code = codename.split(".", 1)
                if not Permission.objects.filter(
                    content_type__app_label=app_label, codename=perm_code
                ).exists():
                    raise ValidationError(f"Permission '{codename}' does not exist.")

        role = CustomRole.objects.create(
            name=name,
            description=description,
            brand_account=brand_account,
            created_by=admin_user,
        )

        if group_names:
            grps = Group.objects.filter(name__in=group_names)
            role.attached_groups.set(grps)

        if perm_codenames:
            perm_objs = []
            for codename in perm_codenames:
                app_label, perm_code = codename.split(".", 1)
                perm_objs.append(
                    Permission.objects.get(content_type__app_label=app_label, codename=perm_code)
                )
            role.attached_permissions.set(perm_objs)

        return role

    @classmethod
    def update_role(cls, admin_user, custom_role, name=None, description=None, groups=None, permissions=None):
        """Update a custom role's metadata and/or attachments."""
        if name is not None and name != custom_role.name:
            cls.validate_role_name(name, custom_role.brand_account, exclude_role_id=custom_role.id)
            custom_role.name = name

        if description is not None:
            custom_role.description = description

        if groups is not None:
            cls.check_escalation_groups(admin_user, groups)
            existing = set(Group.objects.filter(name__in=groups).values_list("name", flat=True))
            for gn in groups:
                if gn not in existing:
                    raise ValidationError(f"Permission group '{gn}' does not exist.")
            grps = Group.objects.filter(name__in=groups)
            custom_role.attached_groups.set(grps)

        if permissions is not None:
            cls.check_escalation_permissions(admin_user, permissions, custom_role.brand_account)
            perm_objs = []
            for codename in permissions:
                app_label, perm_code = codename.split(".", 1)
                perm_obj = Permission.objects.filter(
                    content_type__app_label=app_label, codename=perm_code
                ).first()
                if not perm_obj:
                    raise ValidationError(f"Permission '{codename}' does not exist.")
                perm_objs.append(perm_obj)
            custom_role.attached_permissions.set(perm_objs)

        custom_role.save()
        cls._invalidate_role_users(custom_role)
        return custom_role

    @classmethod
    def delete_role(cls, admin_user, custom_role):
        """Soft-delete a custom role and remove all assignments."""
        assignments = CustomRoleAssignment.objects.filter(custom_role=custom_role)
        affected_users = list(assignments.values_list("user_id", "brand_account_id"))
        assignments.delete()
        custom_role.delete()

        for user_id, ba_id in affected_users:
            cache.delete(PermissionEngine.get_cache_key(user_id, ba_id))

    @classmethod
    def assign_to_user(cls, admin_user, custom_role, target_user, brand_account):
        """Assign a custom role to a user. Validates brand_account scoping."""
        if custom_role.brand_account_id != brand_account.id:
            raise ValidationError("Cannot assign a role from a different organization.")

        assignment, created = CustomRoleAssignment.objects.get_or_create(
            user=target_user,
            custom_role=custom_role,
            brand_account=brand_account,
            defaults={"assigned_by": admin_user},
        )
        PermissionEngine.invalidate_cache(target_user, brand_account)
        return assignment

    @classmethod
    def unassign_from_user(cls, custom_role, target_user, brand_account):
        """Remove a custom role assignment from a user."""
        CustomRoleAssignment.objects.filter(
            user=target_user,
            custom_role=custom_role,
            brand_account=brand_account,
        ).delete()
        PermissionEngine.invalidate_cache(target_user, brand_account)

    @classmethod
    def get_role_effective_permissions(cls, custom_role):
        """Compute the effective permission set for a custom role."""
        group_perms = Permission.objects.filter(
            group__in=custom_role.attached_groups.all()
        ).values_list("content_type__app_label", "codename")
        perms = {f"{app}.{code}" for app, code in group_perms}

        ind_perms = custom_role.attached_permissions.values_list(
            "content_type__app_label", "codename"
        )
        perms |= {f"{app}.{code}" for app, code in ind_perms}
        return perms

    @classmethod
    def list_roles(cls, brand_account):
        """List all custom roles for a brand_account with prefetched groups/permissions."""
        return CustomRole.objects.filter(
            brand_account=brand_account
        ).prefetch_related("attached_groups", "attached_permissions")

    @classmethod
    def get_role_users(cls, custom_role):
        """Return users assigned to a specific custom role."""
        from apps.identity.models import User
        user_ids = CustomRoleAssignment.objects.filter(
            custom_role=custom_role
        ).values_list("user_id", flat=True)
        return User.objects.filter(id__in=user_ids)

    @classmethod
    def get_user_custom_roles(cls, user, brand_account):
        """Return custom roles assigned to a user in a brand_account."""
        role_ids = CustomRoleAssignment.objects.filter(
            user=user, brand_account=brand_account
        ).values_list("custom_role_id", flat=True)
        return CustomRole.objects.filter(id__in=role_ids)

    @classmethod
    def _invalidate_role_users(cls, custom_role):
        """Invalidate cache for all users assigned to this role."""
        assignments = CustomRoleAssignment.objects.filter(custom_role=custom_role)
        for user_id, ba_id in assignments.values_list("user_id", "brand_account_id"):
            cache.delete(PermissionEngine.get_cache_key(user_id, ba_id))
