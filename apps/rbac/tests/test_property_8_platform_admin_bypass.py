"""Property test for platform admin escalation bypass."""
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
class TestPlatformAdminBypass:
    """Property 8: Platform admin escalation bypass."""

    # Feature: abac-user-permissions, Property 8: Platform admin escalation bypass

    @settings(max_examples=15, deadline=None)
    @given(attempted_codename=st.sampled_from(PERMISSION_POOL))
    def test_platform_admin_grant_always_succeeds(self, attempted_codename):
        """A platform_admin user attempting to grant any permission always succeeds,
        regardless of the platform_admin's own Effective_Permissions being empty.

        Validates: Requirements 6.4
        """
        cache.clear()
        perms = _get_permissions()

        unique = uuid.uuid4().hex[:10]
        admin_user = User.objects.create_user(email=f"prop8_admin_{unique}@t.com", password="p")
        target_user = User.objects.create_user(email=f"prop8_target_{unique}@t.com", password="p")
        brand = BrandAccount.objects.create(name=f"B{unique}", slug=f"b-{unique}")

        # admin_user holds ONLY platform_admin — no other groups/permissions,
        # so their own effective permission set is empty.
        platform_admin_group, _ = Group.objects.get_or_create(name="platform_admin")
        admin_user.groups.add(platform_admin_group)

        full_attempted_codename = f"abactest.{attempted_codename}"

        # Should not raise, even though admin_user's own effective permissions are empty.
        PermissionEngine.grant_permission(
            admin_user, target_user, full_attempted_codename, brand
        )

        assert UserPermissionOverride.objects.filter(
            user=target_user,
            brand_account=brand,
            permission=perms[attempted_codename],
            action="grant",
        ).exists()
