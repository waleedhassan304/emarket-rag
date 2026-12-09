"""Unit tests for ABAC API error handling paths.

Tests:
- Invalid permission codename on grant returns 400 (Requirement 2.4)
- Non-existent source user on copy returns 400 (Requirement 5.4)
- Missing/invalid X-Brand-Account-ID returns 400
- Idempotent grant-already-granted and revoke-not-held return success (Requirements 2.3, 3.3)
"""
import uuid

import pytest
from django.contrib.auth.models import Group, Permission
from rest_framework.test import APIRequestFactory

from apps.identity.models import BrandAccount, User
from apps.rbac.models import UserOrganizationRole
from apps.rbac.views import PermissionCopyView, PermissionGrantView, PermissionRevokeView


@pytest.fixture
def factory():
    return APIRequestFactory()


@pytest.fixture
def brand(db):
    owner = User.objects.create_user(email="owner@test.com", password="p")
    return BrandAccount.objects.create(name="Test Brand", slug="test-brand-err", owner=owner)


@pytest.fixture
def admin_user(db, brand):
    """Brand admin user with an org role scoped to the brand."""
    user = User.objects.create_user(email="admin@test.com", password="p")
    group, _ = Group.objects.get_or_create(name="brand_admin")
    user.groups.add(group)
    UserOrganizationRole.objects.create(user=user, group=group, brand_account=brand, is_active=True)
    return user


@pytest.fixture
def platform_admin(db, brand):
    """Platform admin user (escalation bypass)."""
    user = User.objects.create_user(email="padmin@test.com", password="p")
    group, _ = Group.objects.get_or_create(name="platform_admin")
    user.groups.add(group)
    UserOrganizationRole.objects.create(user=user, group=group, brand_account=brand, is_active=True)
    return user


@pytest.fixture
def target_user(db):
    return User.objects.create_user(email="target@test.com", password="p")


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


# ─── Requirement 2.4: Invalid permission codename on grant returns 400 ───


@pytest.mark.django_db
class TestInvalidCodename:
    def test_grant_invalid_codename_returns_400(self, factory, admin_user, brand, target_user):
        """Granting a non-existent permission codename returns 400."""
        request = factory.post(
            "/api/v1/rbac/permissions/grant/",
            {"user_id": str(target_user.id), "codename": "fake_app.nonexistent_perm"},
            format="json",
        )
        _attach_request_attrs(request, admin_user, brand)

        view = PermissionGrantView.as_view()
        response = view(request)

        assert response.status_code == 400
        assert "codename" in response.data or "does not exist" in str(response.data)

    def test_grant_malformed_codename_returns_400(self, factory, admin_user, brand, target_user):
        """Granting a codename without dot separator returns 400."""
        request = factory.post(
            "/api/v1/rbac/permissions/grant/",
            {"user_id": str(target_user.id), "codename": "no_dot_separator"},
            format="json",
        )
        _attach_request_attrs(request, admin_user, brand)

        view = PermissionGrantView.as_view()
        response = view(request)

        assert response.status_code == 400


# ─── Requirement 5.4: Non-existent source user on copy returns 400 ───


@pytest.mark.django_db
class TestNonExistentSourceUser:
    def test_copy_from_nonexistent_source_returns_400(self, factory, platform_admin, brand, target_user):
        """Copying permissions from a user that doesn't exist returns 400."""
        fake_user_id = str(uuid.uuid4())
        request = factory.post(
            "/api/v1/rbac/permissions/copy/",
            {"source_user_id": fake_user_id, "target_user_id": str(target_user.id)},
            format="json",
        )
        _attach_request_attrs(request, platform_admin, brand)

        view = PermissionCopyView.as_view()
        response = view(request)

        assert response.status_code == 400
        assert "source_user_id" in response.data or "does not exist" in str(response.data)


# ─── Missing/invalid X-Brand-Account-ID returns 400 ───


@pytest.mark.django_db
class TestMissingBrandAccount:
    def test_grant_without_brand_account_returns_400(self, factory, admin_user, target_user):
        """Grant request without resolved brand_account returns 400."""
        request = factory.post(
            "/api/v1/rbac/permissions/grant/",
            {"user_id": str(target_user.id), "codename": "auth.view_user"},
            format="json",
        )
        _attach_request_attrs(request, admin_user, brand_account=None)

        view = PermissionGrantView.as_view()
        response = view(request)

        assert response.status_code == 400
        assert "Brand account" in response.data.get("detail", "") or "X-Brand-Account-ID" in response.data.get("detail", "")

    def test_revoke_without_brand_account_returns_400(self, factory, admin_user, target_user):
        """Revoke request without resolved brand_account returns 400."""
        request = factory.post(
            "/api/v1/rbac/permissions/revoke/",
            {"user_id": str(target_user.id), "codename": "auth.view_user"},
            format="json",
        )
        _attach_request_attrs(request, admin_user, brand_account=None)

        view = PermissionRevokeView.as_view()
        response = view(request)

        assert response.status_code == 400

    def test_copy_without_brand_account_returns_400(self, factory, platform_admin, target_user):
        """Copy request without resolved brand_account returns 400."""
        request = factory.post(
            "/api/v1/rbac/permissions/copy/",
            {"source_user_id": str(target_user.id), "target_user_id": str(target_user.id)},
            format="json",
        )
        _attach_request_attrs(request, platform_admin, brand_account=None)

        view = PermissionCopyView.as_view()
        response = view(request)

        assert response.status_code == 400


# ─── Requirements 2.3, 3.3: Idempotent operations return success ───


@pytest.mark.django_db
class TestIdempotentOperations:
    def test_grant_already_granted_returns_success(
        self, factory, platform_admin, brand, target_user, valid_permission
    ):
        """Granting the same permission twice returns success (not error)."""
        data = {"user_id": str(target_user.id), "codename": valid_permission}

        # First grant
        request = factory.post("/api/v1/rbac/permissions/grant/", data, format="json")
        _attach_request_attrs(request, platform_admin, brand)
        view = PermissionGrantView.as_view()
        response = view(request)
        assert response.status_code == 201

        # Second grant (idempotent) — should succeed, not error
        request = factory.post("/api/v1/rbac/permissions/grant/", data, format="json")
        _attach_request_attrs(request, platform_admin, brand)
        response = view(request)
        assert response.status_code == 201

    def test_revoke_not_held_returns_success(
        self, factory, platform_admin, brand, target_user, valid_permission
    ):
        """Revoking a permission the user doesn't hold returns success (not error)."""
        data = {"user_id": str(target_user.id), "codename": valid_permission}

        request = factory.post("/api/v1/rbac/permissions/revoke/", data, format="json")
        _attach_request_attrs(request, platform_admin, brand)
        view = PermissionRevokeView.as_view()
        response = view(request)

        # Should return success (200) even though user never had it
        assert response.status_code == 200
