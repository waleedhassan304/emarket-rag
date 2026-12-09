"""Unit tests for CustomRole API endpoints."""
import pytest
from django.contrib.auth.models import Group
from rest_framework.test import APIClient
from unittest.mock import patch

from apps.rbac.models import CustomRole
from apps.rbac.services import CustomRoleService
from apps.rbac.tests.factories import BrandAccountFactory, UserFactory, UserOrganizationRoleFactory


@pytest.mark.django_db
class TestCustomRoleAPI:
    """Test API endpoints for custom roles."""

    def _setup(self):
        brand = BrandAccountFactory()
        admin = UserFactory()
        pa_group, _ = Group.objects.get_or_create(name="platform_admin")
        ba_group, _ = Group.objects.get_or_create(name="brand_admin")
        admin.groups.add(pa_group, ba_group)
        UserOrganizationRoleFactory(user=admin, group=ba_group, brand_account=brand)
        client = APIClient()
        client.force_authenticate(user=admin)
        return client, admin, brand

    @patch("apps.rbac.permissions.HasMinimumRole.has_permission", return_value=True)
    def test_create_role_201(self, mock_perm):
        client, admin, brand = self._setup()
        resp = client.post(
            "/api/v1/rbac/custom-roles/create/",
            {"name": "API Role", "description": "test"},
            format="json",
            HTTP_X_BRAND_ACCOUNT_ID=str(brand.id),
        )
        assert resp.status_code == 201
        assert resp.data["name"] == "API Role"

    @patch("apps.rbac.permissions.HasMinimumRole.has_permission", return_value=True)
    def test_list_roles_200(self, mock_perm):
        client, admin, brand = self._setup()
        CustomRoleService.create_role(admin, brand, "Listed Role")
        resp = client.get(
            "/api/v1/rbac/custom-roles/",
            HTTP_X_BRAND_ACCOUNT_ID=str(brand.id),
        )
        assert resp.status_code == 200
        assert len(resp.data) == 1

    @patch("apps.rbac.permissions.HasMinimumRole.has_permission", return_value=True)
    def test_detail_role_200(self, mock_perm):
        client, admin, brand = self._setup()
        role = CustomRoleService.create_role(admin, brand, "Detail Role")
        resp = client.get(f"/api/v1/rbac/custom-roles/{role.id}/")
        assert resp.status_code == 200
        assert resp.data["name"] == "Detail Role"

    @patch("apps.rbac.permissions.HasMinimumRole.has_permission", return_value=True)
    def test_update_role_200(self, mock_perm):
        client, admin, brand = self._setup()
        role = CustomRoleService.create_role(admin, brand, "Update Me")
        resp = client.patch(
            f"/api/v1/rbac/custom-roles/{role.id}/update/",
            {"name": "Updated"},
            format="json",
        )
        assert resp.status_code == 200
        assert resp.data["name"] == "Updated"

    @patch("apps.rbac.permissions.HasMinimumRole.has_permission", return_value=True)
    def test_delete_role_204(self, mock_perm):
        client, admin, brand = self._setup()
        role = CustomRoleService.create_role(admin, brand, "Delete Me")
        resp = client.delete(f"/api/v1/rbac/custom-roles/{role.id}/delete/")
        assert resp.status_code == 204

    def test_unauthenticated_401(self):
        client = APIClient()
        resp = client.get("/api/v1/rbac/custom-roles/")
        assert resp.status_code in (401, 403)

    @patch("apps.rbac.permissions.HasMinimumRole.has_permission", return_value=True)
    def test_missing_brand_header_400(self, mock_perm):
        client, admin, brand = self._setup()
        resp = client.get("/api/v1/rbac/custom-roles/")
        assert resp.status_code == 400
