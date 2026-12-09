"""RBAC + ABAC API Integration Tests — full HTTP endpoint coverage."""
import pytest
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from rest_framework import status
from rest_framework.test import APIClient

from apps.rbac.models import UserOrganizationRole
from apps.rbac.services import CustomRoleService, PermissionEngine
from apps.rbac.tests.factories import BrandAccountFactory, UserFactory


@pytest.fixture
def client():
    return APIClient()


@pytest.fixture
def setup_groups(db):
    """Create required Django Groups."""
    for name in ("consumer", "brand_staff", "brand_admin", "brand_owner", "platform_admin"):
        Group.objects.get_or_create(name=name)


@pytest.fixture
def test_permission(db):
    """Create a test permission we can grant/revoke."""
    ct, _ = ContentType.objects.get_or_create(app_label="testapp", model="testmodel")
    perm, _ = Permission.objects.get_or_create(
        codename="test_action", content_type=ct, defaults={"name": "Can test action"}
    )
    return perm


@pytest.fixture
def platform_admin(db, setup_groups, test_permission):
    """Platform admin — bypasses escalation checks."""
    user = UserFactory(role="admin")
    group = Group.objects.get(name="platform_admin")
    user.groups.add(group)
    return user


@pytest.fixture
def brand_owner(db, setup_groups):
    """Brand owner with brand_account."""
    user = UserFactory(role="brand")
    group = Group.objects.get(name="brand_owner")
    user.groups.add(group)
    brand = BrandAccountFactory(owner=user)
    UserOrganizationRole.objects.create(
        user=user, group=group, brand_account=brand, is_active=True
    )
    return {"user": user, "brand": brand}


@pytest.fixture
def brand_admin(db, setup_groups, brand_owner):
    """Brand admin in same brand as brand_owner."""
    user = UserFactory(role="brand")
    group = Group.objects.get(name="brand_admin")
    user.groups.add(group)
    UserOrganizationRole.objects.create(
        user=user, group=group, brand_account=brand_owner["brand"], is_active=True
    )
    return user


@pytest.fixture
def target_user(db, setup_groups, brand_owner):
    """A brand_staff user to be target of permission operations."""
    user = UserFactory(role="brand")
    group = Group.objects.get(name="brand_staff")
    user.groups.add(group)
    UserOrganizationRole.objects.create(
        user=user, group=group, brand_account=brand_owner["brand"], is_active=True
    )
    return user


def _auth(client, user, brand=None):
    """Force authenticate and set brand header."""
    client.force_authenticate(user=user)
    if brand:
        client.credentials(HTTP_X_BRAND_ACCOUNT_ID=str(brand.id))


# =============================================================================
# Permission Grant API
# =============================================================================


class TestPermissionGrantAPI:
    url = "/api/v1/rbac/permissions/grant/"

    def test_grant_success_as_platform_admin(
        self, client, platform_admin, brand_owner, target_user, test_permission
    ):
        _auth(client, platform_admin, brand_owner["brand"])
        resp = client.post(
            self.url,
            {"user_id": str(target_user.id), "codename": "testapp.test_action"},
            format="json",
        )
        assert resp.status_code == status.HTTP_201_CREATED

    def test_escalation_blocked(self, client, brand_owner, target_user, test_permission):
        """brand_owner cannot grant a permission they don't hold."""
        _auth(client, brand_owner["user"], brand_owner["brand"])
        resp = client.post(
            self.url,
            {"user_id": str(target_user.id), "codename": "testapp.test_action"},
            format="json",
        )
        assert resp.status_code == status.HTTP_403_FORBIDDEN
        assert "do not hold" in resp.json()["detail"]

    def test_invalid_codename_format(self, client, platform_admin, brand_owner, target_user):
        _auth(client, platform_admin, brand_owner["brand"])
        resp = client.post(
            self.url,
            {"user_id": str(target_user.id), "codename": "no_dot_format"},
            format="json",
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    def test_nonexistent_permission(self, client, platform_admin, brand_owner, target_user):
        _auth(client, platform_admin, brand_owner["brand"])
        resp = client.post(
            self.url,
            {"user_id": str(target_user.id), "codename": "fake.nonexistent"},
            format="json",
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    def test_missing_brand_header(self, client, platform_admin, target_user, test_permission):
        client.force_authenticate(user=platform_admin)
        # No X-Brand-Account-ID header
        resp = client.post(
            self.url,
            {"user_id": str(target_user.id), "codename": "testapp.test_action"},
            format="json",
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    def test_unauthenticated(self, client):
        resp = client.post(self.url, {}, format="json")
        assert resp.status_code == status.HTTP_401_UNAUTHORIZED

    def test_consumer_cannot_grant(self, client, brand_owner, target_user, setup_groups):
        consumer = UserFactory(role="consumer")
        consumer.groups.add(Group.objects.get(name="consumer"))
        _auth(client, consumer, brand_owner["brand"])
        resp = client.post(
            self.url,
            {"user_id": str(target_user.id), "codename": "testapp.test_action"},
            format="json",
        )
        assert resp.status_code == status.HTTP_403_FORBIDDEN


# =============================================================================
# Permission Revoke API
# =============================================================================


class TestPermissionRevokeAPI:
    url = "/api/v1/rbac/permissions/revoke/"

    def test_revoke_success(
        self, client, platform_admin, brand_owner, target_user, test_permission
    ):
        _auth(client, platform_admin, brand_owner["brand"])
        resp = client.post(
            self.url,
            {"user_id": str(target_user.id), "codename": "testapp.test_action"},
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK

    def test_revocation_overrides_group_permission(
        self, client, platform_admin, brand_owner, target_user, test_permission
    ):
        """A revoked permission should NOT appear in effective permissions."""
        brand = brand_owner["brand"]
        # Grant the permission to the group first
        staff_group = Group.objects.get(name="brand_staff")
        staff_group.permissions.add(test_permission)

        # Revoke it individually
        _auth(client, platform_admin, brand)
        client.post(
            self.url,
            {"user_id": str(target_user.id), "codename": "testapp.test_action"},
            format="json",
        )

        # Check effective permissions — should NOT include the revoked one
        effective = PermissionEngine.get_effective_permissions(target_user, brand)
        assert "testapp.test_action" not in effective

        # Cleanup
        staff_group.permissions.remove(test_permission)

    def test_unauthenticated(self, client):
        resp = client.post(self.url, {}, format="json")
        assert resp.status_code == status.HTTP_401_UNAUTHORIZED


# =============================================================================
# Permission Copy API
# =============================================================================


class TestPermissionCopyAPI:
    url = "/api/v1/rbac/permissions/copy/"

    def test_selective_copy(
        self, client, platform_admin, brand_owner, target_user, test_permission
    ):
        brand = brand_owner["brand"]
        # Grant a permission to brand_owner first
        PermissionEngine.grant_permission(
            platform_admin, brand_owner["user"], "testapp.test_action", brand
        )

        _auth(client, platform_admin, brand)
        resp = client.post(
            self.url,
            {
                "source_user_id": str(brand_owner["user"].id),
                "target_user_id": str(target_user.id),
                "codenames": ["testapp.test_action"],
            },
            format="json",
        )
        assert resp.status_code == status.HTTP_201_CREATED

    def test_nonexistent_source_user(self, client, platform_admin, brand_owner, target_user):
        _auth(client, platform_admin, brand_owner["brand"])
        resp = client.post(
            self.url,
            {
                "source_user_id": "00000000-0000-0000-0000-000000000000",
                "target_user_id": str(target_user.id),
            },
            format="json",
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    def test_missing_brand_header(self, client, platform_admin, target_user):
        client.force_authenticate(user=platform_admin)
        resp = client.post(
            self.url,
            {"source_user_id": str(target_user.id), "target_user_id": str(target_user.id)},
            format="json",
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST


# =============================================================================
# Effective Permissions API
# =============================================================================


class TestEffectivePermissionsAPI:
    def _url(self, user_id):
        return f"/api/v1/rbac/permissions/users/{user_id}/"

    def test_response_structure(
        self, client, platform_admin, brand_owner, target_user
    ):
        _auth(client, platform_admin, brand_owner["brand"])
        resp = client.get(self._url(target_user.id))
        assert resp.status_code == status.HTTP_200_OK
        data = resp.json()
        assert "user_id" in data
        assert "brand_account_id" in data
        assert "groups" in data
        assert "permissions" in data
        assert "revoked" in data

    def test_includes_group_permissions(
        self, client, platform_admin, brand_owner, target_user, test_permission
    ):
        staff_group = Group.objects.get(name="brand_staff")
        staff_group.permissions.add(test_permission)

        _auth(client, platform_admin, brand_owner["brand"])
        resp = client.get(self._url(target_user.id))
        data = resp.json()
        codenames = [p["codename"] for p in data["permissions"]]
        assert "testapp.test_action" in codenames

        staff_group.permissions.remove(test_permission)

    def test_includes_grant(
        self, client, platform_admin, brand_owner, target_user, test_permission
    ):
        brand = brand_owner["brand"]
        PermissionEngine.grant_permission(
            platform_admin, target_user, "testapp.test_action", brand
        )

        _auth(client, platform_admin, brand)
        resp = client.get(self._url(target_user.id))
        data = resp.json()
        grants = [p for p in data["permissions"] if p["source"] == "grant"]
        assert any(p["codename"] == "testapp.test_action" for p in grants)

    def test_includes_revoked(
        self, client, platform_admin, brand_owner, target_user, test_permission
    ):
        brand = brand_owner["brand"]
        PermissionEngine.revoke_permission(
            platform_admin, target_user, "testapp.test_action", brand
        )

        _auth(client, platform_admin, brand)
        resp = client.get(self._url(target_user.id))
        data = resp.json()
        assert any(r["codename"] == "testapp.test_action" for r in data["revoked"])

    def test_consumer_cannot_access(self, client, brand_owner, target_user, setup_groups):
        consumer = UserFactory(role="consumer")
        consumer.groups.add(Group.objects.get(name="consumer"))
        _auth(client, consumer, brand_owner["brand"])
        resp = client.get(self._url(target_user.id))
        assert resp.status_code == status.HTTP_403_FORBIDDEN


# =============================================================================
# Role Assign / Revoke API
# =============================================================================


class TestRoleAssignRevokeAPI:
    assign_url = "/api/v1/rbac/assign/"
    revoke_url = "/api/v1/rbac/revoke/"
    me_url = "/api/v1/rbac/me/"

    def test_assign_role(self, client, brand_owner, target_user):
        _auth(client, brand_owner["user"], brand_owner["brand"])
        resp = client.post(
            self.assign_url,
            {
                "user_id": str(target_user.id),
                "role_name": "brand_admin",
                "brand_account_id": str(brand_owner["brand"].id),
            },
            format="json",
        )
        assert resp.status_code == status.HTTP_201_CREATED

    def test_revoke_role(self, client, brand_owner, target_user):
        _auth(client, brand_owner["user"], brand_owner["brand"])
        # Assign first
        client.post(
            self.assign_url,
            {
                "user_id": str(target_user.id),
                "role_name": "brand_admin",
                "brand_account_id": str(brand_owner["brand"].id),
            },
            format="json",
        )
        # Revoke
        resp = client.post(
            self.revoke_url,
            {
                "user_id": str(target_user.id),
                "role_name": "brand_admin",
                "brand_account_id": str(brand_owner["brand"].id),
            },
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK

    def test_escalation_blocked(self, client, brand_owner, target_user):
        """brand_owner (level 40) cannot assign platform_admin (level 100)."""
        _auth(client, brand_owner["user"], brand_owner["brand"])
        resp = client.post(
            self.assign_url,
            {
                "user_id": str(target_user.id),
                "role_name": "platform_admin",
                "brand_account_id": str(brand_owner["brand"].id),
            },
            format="json",
        )
        assert resp.status_code == status.HTTP_403_FORBIDDEN

    def test_me_shows_roles(self, client, brand_owner):
        _auth(client, brand_owner["user"], brand_owner["brand"])
        resp = client.get(self.me_url)
        assert resp.status_code == status.HTTP_200_OK
        data = resp.json()
        role_names = [r["name"] for r in data["roles"]]
        assert "brand_owner" in role_names

    def test_unauthenticated(self, client):
        resp = client.post(self.assign_url, {}, format="json")
        assert resp.status_code == status.HTTP_401_UNAUTHORIZED


# =============================================================================
# Roles List (platform_admin gate)
# =============================================================================


class TestRolesListAPI:
    url = "/api/v1/rbac/roles/"

    def test_platform_admin_can_list(self, client, platform_admin):
        _auth(client, platform_admin)
        resp = client.get(self.url)
        assert resp.status_code == status.HTTP_200_OK
        assert isinstance(resp.json(), list)

    def test_brand_owner_blocked(self, client, brand_owner):
        _auth(client, brand_owner["user"], brand_owner["brand"])
        resp = client.get(self.url)
        assert resp.status_code == status.HTTP_403_FORBIDDEN

    def test_consumer_blocked(self, client, setup_groups):
        consumer = UserFactory(role="consumer")
        consumer.groups.add(Group.objects.get(name="consumer"))
        _auth(client, consumer)
        resp = client.get(self.url)
        assert resp.status_code == status.HTTP_403_FORBIDDEN


# =============================================================================
# Permission Registry API
# =============================================================================


class TestPermissionRegistryAPI:
    url = "/api/v1/rbac/permissions/registry/"

    def test_brand_admin_can_access(self, client, brand_admin, brand_owner):
        _auth(client, brand_admin, brand_owner["brand"])
        resp = client.get(self.url)
        assert resp.status_code == status.HTTP_200_OK
        assert isinstance(resp.json(), list)
        if len(resp.json()) > 0:
            assert "app_label" in resp.json()[0]
            assert "codename" in resp.json()[0]

    def test_consumer_blocked(self, client, brand_owner, setup_groups):
        consumer = UserFactory(role="consumer")
        consumer.groups.add(Group.objects.get(name="consumer"))
        _auth(client, consumer, brand_owner["brand"])
        resp = client.get(self.url)
        assert resp.status_code == status.HTTP_403_FORBIDDEN


# =============================================================================
# Custom Role Full Lifecycle API
# =============================================================================


class TestCustomRoleFullLifecycleAPI:
    create_url = "/api/v1/rbac/custom-roles/create/"
    list_url = "/api/v1/rbac/custom-roles/"

    def test_full_lifecycle(self, client, platform_admin, brand_owner, target_user):
        brand = brand_owner["brand"]
        _auth(client, platform_admin, brand)

        # Create
        resp = client.post(
            self.create_url,
            {"name": "API Test Role", "description": "Testing", "group_names": ["brand_staff"]},
            format="json",
        )
        assert resp.status_code == status.HTTP_201_CREATED
        role_id = resp.json()["id"]

        # List
        resp = client.get(self.list_url)
        assert resp.status_code == status.HTTP_200_OK
        assert any(r["id"] == role_id for r in resp.json())

        # Detail
        resp = client.get(f"/api/v1/rbac/custom-roles/{role_id}/")
        assert resp.status_code == status.HTTP_200_OK
        assert resp.json()["name"] == "API Test Role"

        # Update
        resp = client.patch(
            f"/api/v1/rbac/custom-roles/{role_id}/update/",
            {"name": "Updated Role", "description": "Updated"},
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK
        assert resp.json()["name"] == "Updated Role"

        # Assign to user
        resp = client.post(
            f"/api/v1/rbac/custom-roles/{role_id}/assign/",
            {"user_id": str(target_user.id)},
            format="json",
        )
        assert resp.status_code == status.HTTP_201_CREATED

        # List users with this role
        resp = client.get(f"/api/v1/rbac/custom-roles/{role_id}/users/")
        assert resp.status_code == status.HTTP_200_OK
        assert any(u["id"] == str(target_user.id) for u in resp.json())

        # User custom roles
        resp = client.get(f"/api/v1/rbac/custom-roles/user/{target_user.id}/")
        assert resp.status_code == status.HTTP_200_OK
        assert any(r["id"] == role_id for r in resp.json())

        # Unassign
        resp = client.post(
            f"/api/v1/rbac/custom-roles/{role_id}/unassign/",
            {"user_id": str(target_user.id)},
            format="json",
        )
        assert resp.status_code == status.HTTP_204_NO_CONTENT

        # Delete
        resp = client.delete(f"/api/v1/rbac/custom-roles/{role_id}/delete/")
        assert resp.status_code == status.HTTP_204_NO_CONTENT

        # Verify deleted (404)
        resp = client.get(f"/api/v1/rbac/custom-roles/{role_id}/")
        assert resp.status_code == status.HTTP_404_NOT_FOUND

    def test_consumer_cannot_create(self, client, brand_owner, setup_groups):
        consumer = UserFactory(role="consumer")
        consumer.groups.add(Group.objects.get(name="consumer"))
        _auth(client, consumer, brand_owner["brand"])
        resp = client.post(
            self.create_url,
            {"name": "Hacker Role", "group_names": ["brand_staff"]},
            format="json",
        )
        assert resp.status_code == status.HTTP_403_FORBIDDEN

    def test_duplicate_name_rejected(self, client, platform_admin, brand_owner):
        brand = brand_owner["brand"]
        _auth(client, platform_admin, brand)

        client.post(
            self.create_url,
            {"name": "Dup Role", "group_names": ["brand_staff"]},
            format="json",
        )
        resp = client.post(
            self.create_url,
            {"name": "Dup Role", "group_names": ["brand_staff"]},
            format="json",
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
