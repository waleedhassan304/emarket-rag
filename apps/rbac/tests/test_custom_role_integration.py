"""Integration tests for custom roles — lifecycle, cache, live references."""
import pytest
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache

from apps.rbac.models import CustomRole, CustomRoleAssignment
from apps.rbac.services import CustomRoleService, PermissionEngine
from apps.rbac.tests.factories import BrandAccountFactory, UserFactory


@pytest.mark.django_db
class TestCustomRoleIntegration:

    def _setup(self):
        brand = BrandAccountFactory()
        admin = UserFactory()
        pa_group, _ = Group.objects.get_or_create(name="platform_admin")
        admin.groups.add(pa_group)
        return admin, brand

    def test_full_lifecycle(self):
        """Create → attach → assign → verify perms → unassign → verify removed."""
        admin, brand = self._setup()
        from django.contrib.contenttypes.models import ContentType
        ct, _ = ContentType.objects.get_or_create(app_label="intent", model="intent")
        perm, _ = Permission.objects.get_or_create(codename="add_intent", content_type=ct, defaults={"name": "add_intent"})
        group, _ = Group.objects.get_or_create(name="consumer")
        group.permissions.add(perm)

        role = CustomRoleService.create_role(admin, brand, "Lifecycle Role", groups=["consumer"])
        user = UserFactory()
        CustomRoleService.assign_to_user(admin, role, user, brand)

        perms = PermissionEngine.get_effective_permissions(user, brand)
        assert "intent.add_intent" in perms

        CustomRoleService.unassign_from_user(role, user, brand)
        PermissionEngine.invalidate_cache(user, brand)
        perms = PermissionEngine.get_effective_permissions(user, brand)
        assert "intent.add_intent" not in perms

    def test_cache_invalidation_on_role_update(self):
        """Updating role attachments invalidates affected users' caches."""
        admin, brand = self._setup()
        ct, _ = ContentType.objects.get_or_create(app_label="test_int", model="dummy")
        Permission.objects.get_or_create(codename="int_perm", content_type=ct, defaults={"name": "int_perm"})

        role = CustomRoleService.create_role(admin, brand, "Cache Role")
        user = UserFactory()
        CustomRoleService.assign_to_user(admin, role, user, brand)

        PermissionEngine.get_effective_permissions(user, brand)
        cache_key = PermissionEngine.get_cache_key(user.id, brand.id)
        assert cache.get(cache_key) is not None

        CustomRoleService.update_role(admin, role, permissions=["test_int.int_perm"])
        assert cache.get(cache_key) is None

    def test_soft_delete_and_name_reuse(self):
        """Soft-deleted role name can be reused."""
        admin, brand = self._setup()
        role = CustomRoleService.create_role(admin, brand, "Reuse Name")
        CustomRoleService.delete_role(admin, role)

        role2 = CustomRoleService.create_role(admin, brand, "Reuse Name")
        assert role2.id != role.id
        assert role2.name == "Reuse Name"

    def test_live_reference_group_change(self):
        """If group permissions change, custom role picks them up."""
        admin, brand = self._setup()
        group, _ = Group.objects.get_or_create(name="consumer")
        ct, _ = ContentType.objects.get_or_create(app_label="test_live", model="dummy")
        new_perm, _ = Permission.objects.get_or_create(
            codename="live_perm", content_type=ct, defaults={"name": "live_perm"}
        )

        role = CustomRoleService.create_role(admin, brand, "Live Ref Role", groups=["consumer"])
        user = UserFactory()
        CustomRoleService.assign_to_user(admin, role, user, brand)

        group.permissions.add(new_perm)
        PermissionEngine.invalidate_cache(user, brand)

        perms = PermissionEngine.get_effective_permissions(user, brand)
        assert "test_live.live_perm" in perms
