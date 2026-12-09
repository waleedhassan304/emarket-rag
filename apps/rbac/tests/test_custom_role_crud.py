"""Unit tests for CustomRole CRUD operations."""
import pytest
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError

from apps.rbac.models import CustomRole, CustomRoleAssignment
from apps.rbac.services import CustomRoleService
from apps.rbac.tests.factories import BrandAccountFactory, UserFactory


@pytest.mark.django_db
class TestCustomRoleCRUD:
    """Test create, update, rename, soft-delete lifecycle."""

    def _setup_admin(self):
        brand = BrandAccountFactory()
        admin = UserFactory()
        group, _ = Group.objects.get_or_create(name="platform_admin")
        admin.groups.add(group)
        return admin, brand

    def test_create_role_valid(self):
        admin, brand = self._setup_admin()
        role = CustomRoleService.create_role(admin, brand, "Test Role")
        assert role.name == "Test Role"
        assert role.brand_account == brand

    def test_create_role_duplicate_name_rejected(self):
        admin, brand = self._setup_admin()
        CustomRoleService.create_role(admin, brand, "Dup Role")
        with pytest.raises(ValidationError, match="already exists"):
            CustomRoleService.create_role(admin, brand, "Dup Role")

    def test_create_role_invalid_name_format(self):
        admin, brand = self._setup_admin()
        with pytest.raises(ValidationError, match="letters, numbers"):
            CustomRoleService.create_role(admin, brand, "bad!@#name")

    def test_create_role_fixed_name_collision(self):
        admin, brand = self._setup_admin()
        with pytest.raises(ValidationError, match="conflicts with a system role"):
            CustomRoleService.create_role(admin, brand, "brand_admin")

    def test_update_role_name(self):
        admin, brand = self._setup_admin()
        role = CustomRoleService.create_role(admin, brand, "Old Name")
        role = CustomRoleService.update_role(admin, role, name="New Name")
        assert role.name == "New Name"

    def test_update_role_groups(self):
        admin, brand = self._setup_admin()
        Group.objects.get_or_create(name="consumer")
        role = CustomRoleService.create_role(admin, brand, "GRole")
        role = CustomRoleService.update_role(admin, role, groups=["consumer"])
        assert "consumer" in list(role.attached_groups.values_list("name", flat=True))

    def test_soft_delete_role(self):
        admin, brand = self._setup_admin()
        role = CustomRoleService.create_role(admin, brand, "Del Role")
        role_id = role.id
        user = UserFactory()
        CustomRoleService.assign_to_user(admin, role, user, brand)
        CustomRoleService.delete_role(admin, role)
        assert CustomRole.objects.filter(id=role_id).count() == 0
        assert CustomRoleAssignment.objects.filter(custom_role_id=role_id).count() == 0

    def test_name_reuse_after_soft_delete(self):
        admin, brand = self._setup_admin()
        role = CustomRoleService.create_role(admin, brand, "Reusable")
        CustomRoleService.delete_role(admin, role)
        role2 = CustomRoleService.create_role(admin, brand, "Reusable")
        assert role2.name == "Reusable"
