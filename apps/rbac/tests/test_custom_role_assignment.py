"""Unit tests for CustomRole assignment operations."""
import pytest
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError

from apps.rbac.models import CustomRoleAssignment
from apps.rbac.services import CustomRoleService, PermissionEngine
from apps.rbac.tests.factories import BrandAccountFactory, UserFactory


@pytest.mark.django_db
class TestCustomRoleAssignment:
    """Test assign/unassign lifecycle."""

    def _setup(self):
        brand = BrandAccountFactory()
        admin = UserFactory()
        group, _ = Group.objects.get_or_create(name="platform_admin")
        admin.groups.add(group)
        role = CustomRoleService.create_role(admin, brand, "Assignable Role")
        return admin, brand, role

    def test_assign_unassign_lifecycle(self):
        admin, brand, role = self._setup()
        user = UserFactory()
        CustomRoleService.assign_to_user(admin, role, user, brand)
        assert CustomRoleAssignment.objects.filter(user=user, custom_role=role).exists()
        CustomRoleService.unassign_from_user(role, user, brand)
        assert not CustomRoleAssignment.objects.filter(user=user, custom_role=role).exists()

    def test_multiple_custom_roles_on_user(self):
        admin, brand, role1 = self._setup()
        role2 = CustomRoleService.create_role(admin, brand, "Second Role")
        user = UserFactory()
        CustomRoleService.assign_to_user(admin, role1, user, brand)
        CustomRoleService.assign_to_user(admin, role2, user, brand)
        roles = CustomRoleService.get_user_custom_roles(user, brand)
        assert roles.count() == 2

    def test_cross_tenant_assignment_rejected(self):
        admin, brand, role = self._setup()
        other_brand = BrandAccountFactory()
        user = UserFactory()
        with pytest.raises(ValidationError, match="different organization"):
            CustomRoleService.assign_to_user(admin, role, user, other_brand)

    def test_effective_permissions_include_custom_role(self):
        admin, brand, role = self._setup()
        from django.contrib.contenttypes.models import ContentType
        from django.contrib.auth.models import Permission
        ct, _ = ContentType.objects.get_or_create(app_label="intent", model="intent")
        perm, _ = Permission.objects.get_or_create(codename="add_intent", content_type=ct, defaults={"name": "add_intent"})
        group, _ = Group.objects.get_or_create(name="consumer")
        group.permissions.add(perm)

        CustomRoleService.update_role(admin, role, groups=["consumer"])
        user = UserFactory()
        CustomRoleService.assign_to_user(admin, role, user, brand)
        perms = PermissionEngine.get_effective_permissions(user, brand)
        assert "intent.add_intent" in perms
