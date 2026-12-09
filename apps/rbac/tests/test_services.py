"""Property tests for RBACService — Properties 4-11."""
import uuid

import pytest
from django.contrib.auth.models import Group
from django.core.cache import cache
from django.core.exceptions import ValidationError
from hypothesis import given, settings
from hypothesis import strategies as st

from apps.identity.models import BrandAccount, User
from apps.rbac.constants import PERMISSION_MATRIX, VALID_ROLE_NAMES
from apps.rbac.models import UserOrganizationRole
from apps.rbac.services import RBACService


@pytest.mark.django_db
class TestAssignRevokeRoundTrip:
    """Property 4: Assign/Revoke Round-Trip."""

    # Feature: wbs-03-rbac, Property 4: Assign/Revoke Round-Trip

    @settings(max_examples=10, deadline=None)
    @given(group_name=st.sampled_from(list(VALID_ROLE_NAMES)))
    def test_assign_then_revoke_deactivates(self, group_name):
        """assign_role then revoke_role => is_active=False and user not in group."""
        Group.objects.get_or_create(name=group_name)
        user = User.objects.create_user(email=f"rt_{group_name}_{uuid.uuid4().hex[:8]}@t.com", password="p")
        brand = BrandAccount.objects.create(name=f"B{uuid.uuid4().hex[:6]}", slug=f"b-{uuid.uuid4().hex[:8]}")

        RBACService.assign_role(user, group_name, brand)
        RBACService.revoke_role(user, group_name, brand)

        role = UserOrganizationRole.all_objects.get(user=user, group__name=group_name, brand_account=brand)
        assert role.is_active is False
        assert not user.groups.filter(name=group_name).exists()


@pytest.mark.django_db
class TestGetUserRolesFiltering:
    """Property 5: get_user_roles Returns Correct Filtered Set."""

    # Feature: wbs-03-rbac, Property 5: get_user_roles Returns Correct Filtered Set

    def test_returns_active_roles_for_brand(self):
        """Returns only active roles matching brand or global."""
        user = User.objects.create_user(email="roles@t.com", password="p")
        brand_a = BrandAccount.objects.create(name="A", slug="brand-a")
        brand_b = BrandAccount.objects.create(name="B", slug="brand-b")
        g_consumer, _ = Group.objects.get_or_create(name="consumer")
        g_admin, _ = Group.objects.get_or_create(name="brand_admin")
        g_staff, _ = Group.objects.get_or_create(name="brand_staff")

        # Global role (no brand)
        UserOrganizationRole.objects.create(user=user, group=g_consumer, brand_account=None, is_active=True)
        # Active role in brand_a
        UserOrganizationRole.objects.create(user=user, group=g_admin, brand_account=brand_a, is_active=True)
        # Inactive role in brand_a
        UserOrganizationRole.objects.create(user=user, group=g_staff, brand_account=brand_a, is_active=False)
        # Active role in brand_b
        UserOrganizationRole.objects.create(user=user, group=g_staff, brand_account=brand_b, is_active=True)

        roles_a = RBACService.get_user_roles(user, brand_a)
        assert "consumer" in roles_a  # global
        assert "brand_admin" in roles_a  # brand_a active
        assert "brand_staff" not in roles_a  # brand_a inactive

        roles_b = RBACService.get_user_roles(user, brand_b)
        assert "consumer" in roles_b
        assert "brand_staff" in roles_b
        assert "brand_admin" not in roles_b


@pytest.mark.django_db
class TestHasOrgPermission:
    """Property 6: has_org_permission Evaluates Correctly."""

    # Feature: wbs-03-rbac, Property 6: has_org_permission Evaluates Correctly

    def test_permission_granted_when_role_active(self):
        """User with active role in brand gets correct permissions."""
        from django.contrib.contenttypes.models import ContentType

        user = User.objects.create_user(email="orgperm@t.com", password="p")
        brand = BrandAccount.objects.create(name="Perm Brand", slug="perm-brand")
        group, _ = Group.objects.get_or_create(name="brand_staff")

        # Assign a permission to the group
        ct, _ = ContentType.objects.get_or_create(app_label="offer", model="offer")
        from django.contrib.auth.models import Permission
        perm, _ = Permission.objects.get_or_create(codename="view_offer", content_type=ct, defaults={"name": "Can view offer"})
        group.permissions.add(perm)

        user.groups.add(group)
        UserOrganizationRole.objects.create(user=user, group=group, brand_account=brand, is_active=True)

        cache.clear()
        assert RBACService.has_org_permission(user, "offer.view_offer", brand) is True
        assert RBACService.has_org_permission(user, "offer.add_offer", brand) is False


@pytest.mark.django_db
class TestPlatformAdminBypass:
    """Property 7: Platform Admin Bypasses Org Scope."""

    # Feature: wbs-03-rbac, Property 7: Platform Admin Bypasses Org Scope

    def test_platform_admin_always_has_permission(self):
        """Platform admin gets True for any permission and brand."""
        user = User.objects.create_user(email="padmin@t.com", password="p")
        group, _ = Group.objects.get_or_create(name="platform_admin")
        user.groups.add(group)
        brand = BrandAccount.objects.create(name="Any Brand", slug="any-brand")

        assert RBACService.has_org_permission(user, "anything.any_perm", brand) is True


@pytest.mark.django_db
class TestCacheInvalidation:
    """Property 8: Role Change Invalidates Cache."""

    # Feature: wbs-03-rbac, Property 8: Role Change Invalidates Cache

    def test_cache_cleared_on_assign(self):
        """After assign_role, cached data is invalidated."""
        user = User.objects.create_user(email="cacheinv@t.com", password="p")
        brand = BrandAccount.objects.create(name="Cache Brand", slug="cache-brand")
        Group.objects.get_or_create(name="consumer")

        # Prime cache
        cache_key = RBACService.get_cache_key(user.id, brand.id)
        cache.set(cache_key, {"old.perm"}, 300)

        RBACService.assign_role(user, "consumer", brand)

        assert cache.get(cache_key) is None


@pytest.mark.django_db
class TestInvalidGroupName:
    """Property 9: Invalid Group Name Raises Error."""

    # Feature: wbs-03-rbac, Property 9: Invalid Group Name Raises Error

    @settings(max_examples=10, deadline=None)
    @given(bad_name=st.text(min_size=1, max_size=20).filter(lambda s: s not in VALID_ROLE_NAMES))
    def test_invalid_name_raises_validation_error(self, bad_name):
        """Any string not in VALID_ROLE_NAMES raises ValidationError."""
        user = User.objects.create_user(email=f"bad_{uuid.uuid4().hex[:8]}@t.com", password="p")
        with pytest.raises(ValidationError):
            RBACService.assign_role(user, bad_name)


@pytest.mark.django_db
class TestCacheKeyPattern:
    """Property 10: Cache Key Follows Pattern."""

    # Feature: wbs-03-rbac, Property 10: Cache Key Follows Pattern

    @settings(max_examples=100)
    @given(
        user_id=st.uuids(),
        brand_id=st.uuids(),
    )
    def test_cache_key_format(self, user_id, brand_id):
        """Cache key equals f'rbac:{user_id}:{brand_account_id}'."""
        key = RBACService.get_cache_key(user_id, brand_id)
        assert key == f"rbac:{user_id}:{brand_id}"


@pytest.mark.django_db
class TestCacheAsidePattern:
    """Property 11: Cache-Aside Pattern."""

    # Feature: wbs-03-rbac, Property 11: Cache-Aside Pattern

    def test_cache_populated_after_miss(self):
        """After a cache miss, has_org_permission populates the cache."""
        from django.contrib.contenttypes.models import ContentType
        from django.contrib.auth.models import Permission

        user = User.objects.create_user(email="aside@t.com", password="p")
        brand = BrandAccount.objects.create(name="Aside Brand", slug="aside-brand")
        group, _ = Group.objects.get_or_create(name="brand_staff")
        ct, _ = ContentType.objects.get_or_create(app_label="catalog", model="catalog")
        perm, _ = Permission.objects.get_or_create(codename="view_product", content_type=ct, defaults={"name": "Can view product"})
        group.permissions.add(perm)
        user.groups.add(group)
        UserOrganizationRole.objects.create(user=user, group=group, brand_account=brand, is_active=True)

        cache.clear()
        cache_key = RBACService.get_cache_key(user.id, brand.id)
        assert cache.get(cache_key) is None

        RBACService.has_org_permission(user, "catalog.view_product", brand)

        assert cache.get(cache_key) is not None
