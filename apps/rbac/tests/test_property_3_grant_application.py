"""Property test for individual grant application."""
import uuid

import pytest
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache
from hypothesis import given, settings
from hypothesis import strategies as st

from apps.identity.models import BrandAccount, User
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
class TestGrantApplication:
    """Property 3: Individual grant application."""

    # Feature: abac-user-permissions, Property 3: Individual grant application

    @settings(max_examples=15, deadline=None)
    @given(codename=st.sampled_from(PERMISSION_POOL))
    def test_grant_appears_in_effective_permissions_with_source_grant(self, codename):
        """Granting a permission to a user causes it to appear in that user's
        Effective_Permissions annotated with source "grant".

        Validates: Requirements 2.1, 2.2
        """
        cache.clear()
        _get_permissions()

        unique = uuid.uuid4().hex[:10]
        admin_user = User.objects.create_user(email=f"prop3_admin_{unique}@t.com", password="p")
        target_user = User.objects.create_user(email=f"prop3_target_{unique}@t.com", password="p")
        brand = BrandAccount.objects.create(name=f"B{unique}", slug=f"b-{unique}")

        platform_admin_group, _ = Group.objects.get_or_create(name="platform_admin")
        admin_user.groups.add(platform_admin_group)

        full_codename = f"abactest.{codename}"

        PermissionEngine.grant_permission(admin_user, target_user, full_codename, brand)

        detailed = PermissionEngine.get_effective_permissions_detailed(target_user, brand)

        matching = [entry for entry in detailed if entry["codename"] == full_codename]
        assert len(matching) == 1
        assert matching[0]["source"] == "grant"
