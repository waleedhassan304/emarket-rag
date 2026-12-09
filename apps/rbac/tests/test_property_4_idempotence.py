"""Property test for idempotence of grant and revoke operations."""
import uuid

import pytest
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache
from hypothesis import given, settings
from hypothesis import strategies as st

from apps.identity.models import BrandAccount, User
from apps.rbac.models import UserPermissionOverride
from apps.rbac.services import PermissionEngine

PERMISSION_POOL = [f"perm_{i}" for i in range(8)]


def _get_permissions():
    """Get-or-create a fixed pool of fake permissions to draw from."""
    ct, _ = ContentType.objects.get_or_create(app_label="abactest", model="resource")
    perms = {}
    for codename in PERMISSION_POOL:
        perm, _ = Permission.objects.get_or_create(
            codename=codename, content_type=ct, defaults={"name": codename}
        )
        perms[codename] = perm
    return perms


@pytest.mark.django_db
class TestIdempotence:
    """Property 4: Idempotence of grant and revoke operations."""

    # Feature: abac-user-permissions, Property 4: Idempotence of grant and revoke operations

    @settings(max_examples=15, deadline=None)
    @given(codename=st.sampled_from(PERMISSION_POOL))
    def test_grant_is_idempotent_no_duplicate_no_error(self, codename):
        """Granting a permission the user already effectively has (via prior grant)
        SHALL NOT create a duplicate override or error, and SHALL be safely repeatable.

        Validates: Requirements 2.3
        """
        cache.clear()
        _get_permissions()

        unique = uuid.uuid4().hex[:10]
        admin_user = User.objects.create_user(email=f"prop4_admin_{unique}@t.com", password="p")
        target_user = User.objects.create_user(email=f"prop4_target_{unique}@t.com", password="p")
        brand = BrandAccount.objects.create(name=f"B{unique}", slug=f"b-{unique}")

        platform_admin_group, _ = Group.objects.get_or_create(name="platform_admin")
        admin_user.groups.add(platform_admin_group)

        full_codename = f"abactest.{codename}"

        PermissionEngine.grant_permission(admin_user, target_user, full_codename, brand)
        count_after_first = UserPermissionOverride.objects.filter(
            user=target_user, brand_account=brand, permission__codename=codename
        ).count()

        # Re-grant the same permission the user already effectively has.
        PermissionEngine.grant_permission(admin_user, target_user, full_codename, brand)
        count_after_second = UserPermissionOverride.objects.filter(
            user=target_user, brand_account=brand, permission__codename=codename
        ).count()

        assert count_after_first == 1
        assert count_after_second == 1

    @settings(max_examples=15, deadline=None)
    @given(codename=st.sampled_from(PERMISSION_POOL))
    def test_revoke_is_idempotent_no_error(self, codename):
        """Revoking a permission the user does not currently hold SHALL NOT error,
        and SHALL be safely repeatable with no change beyond the first application.

        Validates: Requirements 3.3
        """
        cache.clear()
        _get_permissions()

        unique = uuid.uuid4().hex[:10]
        admin_user = User.objects.create_user(email=f"prop4_admin_{unique}@t.com", password="p")
        target_user = User.objects.create_user(email=f"prop4_target_{unique}@t.com", password="p")
        brand = BrandAccount.objects.create(name=f"B{unique}", slug=f"b-{unique}")

        platform_admin_group, _ = Group.objects.get_or_create(name="platform_admin")
        admin_user.groups.add(platform_admin_group)

        full_codename = f"abactest.{codename}"

        # target_user never held this permission; revoke it anyway.
        PermissionEngine.revoke_permission(admin_user, target_user, full_codename, brand)
        count_after_first = UserPermissionOverride.objects.filter(
            user=target_user, brand_account=brand, permission__codename=codename
        ).count()

        # Repeat the revoke on the still-unheld permission.
        PermissionEngine.revoke_permission(admin_user, target_user, full_codename, brand)
        count_after_second = UserPermissionOverride.objects.filter(
            user=target_user, brand_account=brand, permission__codename=codename
        ).count()

        assert count_after_first == 1
        assert count_after_second == 1
