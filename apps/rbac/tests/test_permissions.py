"""Property tests for DRF permission classes — Properties 12-16."""
import pytest
from django.contrib.auth.models import Group
from django.test import RequestFactory

from apps.identity.models import BrandAccount, User
from apps.rbac.models import UserOrganizationRole
from apps.rbac.permissions import (
    HasDjangoPermission,
    HasMinimumRole,
    IsBrandMember,
    IsInGroup,
    IsOwnerOrAdmin,
)


@pytest.mark.django_db
class TestHasDjangoPermission:
    """Property 12: HasDjangoPermission Evaluates Correctly."""

    # Feature: wbs-03-rbac, Property 12: HasDjangoPermission Evaluates Correctly

    def test_returns_true_when_user_has_perm(self):
        """User with the permission gets True."""
        from django.contrib.auth.models import Permission
        from django.contrib.contenttypes.models import ContentType

        user = User.objects.create_user(email="dp@t.com", password="p")
        ct, _ = ContentType.objects.get_or_create(app_label="offer", model="offer")
        perm, _ = Permission.objects.get_or_create(codename="view_offer", content_type=ct, defaults={"name": "View"})
        user.user_permissions.add(perm)

        # Clear permission cache
        user = User.objects.get(pk=user.pk)

        request = RequestFactory().get("/")
        request.user = user
        permission = HasDjangoPermission("offer.view_offer")
        assert permission.has_permission(request, None) is True

    def test_returns_false_when_user_lacks_perm(self):
        """User without the permission gets False."""
        user = User.objects.create_user(email="dp2@t.com", password="p")
        request = RequestFactory().get("/")
        request.user = user
        permission = HasDjangoPermission("offer.view_offer")
        assert permission.has_permission(request, None) is False


@pytest.mark.django_db
class TestIsInGroup:
    """Property 13: IsInGroup Evaluates Correctly."""

    # Feature: wbs-03-rbac, Property 13: IsInGroup Evaluates Correctly

    def test_returns_true_when_in_group(self):
        """User in the target group gets True."""
        request = RequestFactory().get("/")
        user = User.objects.create_user(email="ig@t.com", password="p")
        request.user = user
        request.user_roles = {"brand_admin", "consumer"}
        permission = IsInGroup("brand_admin")
        assert permission.has_permission(request, None) is True

    def test_returns_false_when_not_in_group(self):
        """User not in the target group gets False."""
        request = RequestFactory().get("/")
        user = User.objects.create_user(email="ig2@t.com", password="p")
        request.user = user
        request.user_roles = {"consumer"}
        permission = IsInGroup("platform_admin")
        assert permission.has_permission(request, None) is False


@pytest.mark.django_db
class TestHasMinimumRole:
    """Property 14: HasMinimumRole Evaluates Correctly."""

    # Feature: wbs-03-rbac, Property 14: HasMinimumRole Evaluates Correctly

    def test_returns_true_when_level_met(self):
        """User with sufficient level gets True."""
        request = RequestFactory().get("/")
        user = User.objects.create_user(email="mr@t.com", password="p")
        request.user = user
        request.user_roles = {"brand_owner"}  # level 40
        permission = HasMinimumRole(30)
        assert permission.has_permission(request, None) is True

    def test_returns_false_when_level_not_met(self):
        """User with insufficient level gets False."""
        request = RequestFactory().get("/")
        user = User.objects.create_user(email="mr2@t.com", password="p")
        request.user = user
        request.user_roles = {"consumer"}  # level 10
        permission = HasMinimumRole(30)
        assert permission.has_permission(request, None) is False


@pytest.mark.django_db
class TestIsOwnerOrAdmin:
    """Property 15: IsOwnerOrAdmin Evaluates Correctly."""

    # Feature: wbs-03-rbac, Property 15: IsOwnerOrAdmin Evaluates Correctly

    def test_returns_true_for_owner(self):
        """Object owner gets True."""
        user = User.objects.create_user(email="own@t.com", password="p")
        request = RequestFactory().get("/")
        request.user = user
        request.user_roles = {"consumer"}

        class FakeObj:
            pass

        obj = FakeObj()
        obj.user = user
        permission = IsOwnerOrAdmin()
        assert permission.has_object_permission(request, None, obj) is True

    def test_returns_true_for_admin(self):
        """brand_admin+ gets True even if not owner."""
        user = User.objects.create_user(email="adm@t.com", password="p")
        other = User.objects.create_user(email="other@t.com", password="p")
        request = RequestFactory().get("/")
        request.user = user
        request.user_roles = {"brand_admin"}

        class FakeObj:
            pass

        obj = FakeObj()
        obj.user = other
        permission = IsOwnerOrAdmin()
        assert permission.has_object_permission(request, None, obj) is True

    def test_returns_false_for_non_owner_non_admin(self):
        """Non-owner consumer gets False."""
        user = User.objects.create_user(email="no@t.com", password="p")
        other = User.objects.create_user(email="no2@t.com", password="p")
        request = RequestFactory().get("/")
        request.user = user
        request.user_roles = {"consumer"}

        class FakeObj:
            pass

        obj = FakeObj()
        obj.user = other
        permission = IsOwnerOrAdmin()
        assert permission.has_object_permission(request, None, obj) is False


@pytest.mark.django_db
class TestIsBrandMember:
    """Property 16: IsBrandMember Evaluates Correctly."""

    # Feature: wbs-03-rbac, Property 16: IsBrandMember Evaluates Correctly

    def test_returns_true_when_active_role_exists(self):
        """User with active role in brand gets True."""
        user = User.objects.create_user(email="bm@t.com", password="p")
        brand = BrandAccount.objects.create(name="BM Brand", slug="bm-brand")
        group, _ = Group.objects.get_or_create(name="brand_staff")
        UserOrganizationRole.objects.create(user=user, group=group, brand_account=brand, is_active=True)

        request = RequestFactory().get("/")
        request.user = user
        request.brand_account = brand
        permission = IsBrandMember()
        assert permission.has_permission(request, None) is True

    def test_returns_false_when_no_role(self):
        """User with no role in brand gets False."""
        user = User.objects.create_user(email="bm2@t.com", password="p")
        brand = BrandAccount.objects.create(name="BM2 Brand", slug="bm2-brand")

        request = RequestFactory().get("/")
        request.user = user
        request.brand_account = brand
        permission = IsBrandMember()
        assert permission.has_permission(request, None) is False
