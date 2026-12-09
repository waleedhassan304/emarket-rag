"""Integration test for grant-to-read end-to-end flow.

Tests the full lifecycle:
  PermissionGrantView → DB write → PermissionEngine.invalidate_cache →
  subsequent GET .../users/<id>/ reflects the grant through the API layer.

Validates: Requirements 4.2, 4.3, 4.4
"""
import pytest
from django.contrib.auth.models import Group, Permission
from rest_framework.test import APIRequestFactory

from apps.identity.models import BrandAccount, User
from apps.rbac.models import UserOrganizationRole
from apps.rbac.views import PermissionGrantView, UserEffectivePermissionsView


@pytest.fixture
def factory():
    return APIRequestFactory()


@pytest.fixture
def brand(db):
    owner = User.objects.create_user(email="owner-int@test.com", password="p")
    return BrandAccount.objects.create(name="Integration Brand", slug="int-brand", owner=owner)


@pytest.fixture
def platform_admin(db, brand):
    """Platform admin user (escalation bypass)."""
    user = User.objects.create_user(email="padmin-int@test.com", password="p")
    group, _ = Group.objects.get_or_create(name="platform_admin")
    user.groups.add(group)
    UserOrganizationRole.objects.create(user=user, group=group, brand_account=brand, is_active=True)
    return user


@pytest.fixture
def target_user(db):
    return User.objects.create_user(email="target-int@test.com", password="p")


@pytest.fixture
def valid_permission(db):
    """Return a real permission codename in app_label.codename format."""
    perm = Permission.objects.first()
    return f"{perm.content_type.app_label}.{perm.codename}"


def _attach_request_attrs(request, user, brand_account=None):
    """Attach user and brand_account attrs to a request, mimicking middleware + auth."""
    from rest_framework.test import force_authenticate

    force_authenticate(request, user=user)
    request.brand_account = brand_account
    request.user_roles = set(user.groups.values_list("name", flat=True))


# ─── Requirements 4.2, 4.3, 4.4: Grant → cache invalidation → read reflects grant ───


@pytest.mark.django_db
class TestGrantToReadEndToEnd:
    def test_grant_then_read_reflects_permission(
        self, factory, platform_admin, brand, target_user, valid_permission
    ):
        """
        End-to-end: POST grant → DB write + cache invalidation → GET effective
        permissions returns the newly granted codename with source 'grant'.
        """
        # Step 1: POST to PermissionGrantView — grant a valid permission
        grant_data = {"user_id": str(target_user.id), "codename": valid_permission}
        grant_request = factory.post(
            "/api/v1/rbac/permissions/grant/", grant_data, format="json"
        )
        _attach_request_attrs(grant_request, platform_admin, brand)

        grant_view = PermissionGrantView.as_view()
        grant_response = grant_view(grant_request)

        assert grant_response.status_code == 201, (
            f"Expected 201, got {grant_response.status_code}: {grant_response.data}"
        )

        # Step 2: GET to UserEffectivePermissionsView — verify grant is reflected
        get_request = factory.get(
            f"/api/v1/rbac/permissions/users/{target_user.id}/"
        )
        _attach_request_attrs(get_request, platform_admin, brand)

        effective_view = UserEffectivePermissionsView.as_view()
        get_response = effective_view(get_request, user_id=target_user.id)

        assert get_response.status_code == 200, (
            f"Expected 200, got {get_response.status_code}: {get_response.data}"
        )

        # Verify the granted permission appears in the permissions list with source "grant"
        permissions = get_response.data["permissions"]
        granted_entries = [
            p for p in permissions
            if p["codename"] == valid_permission and p["source"] == "grant"
        ]
        assert len(granted_entries) == 1, (
            f"Expected exactly 1 entry for '{valid_permission}' with source 'grant', "
            f"found {len(granted_entries)}. All permissions: {permissions}"
        )
