"""Property test for escalation prevention."""
import uuid

import pytest
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from hypothesis import given, settings
from hypothesis import strategies as st

from apps.identity.models import BrandAccount, User
from apps.rbac.models import UserOrganizationRole, UserPermissionOverride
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
class TestEscalationPrevention:
    """Property 7: Escalation prevention."""

    # Feature: abac-user-permissions, Property 7: Escalation prevention

    @settings(max_examples=15, deadline=None)
    @given(admin_perms=st.sets(st.sampled_from(PERMISSION_POOL), max_size=7))
    def test_grant_beyond_own_effective_permissions_is_denied(self, admin_perms):
        """An Admin_User (not platform_admin) attempting to grant a permission they do
        not possess in their own Effective_Permissions is rejected with PermissionDenied
        and no override is created for the Target_User.

        Validates: Requirements 6.1, 6.2, 6.3
        """
        cache.clear()
        perms = _get_permissions()

        # Pick a codename the admin does NOT hold; guaranteed to exist since
        # admin_perms is capped below the full pool size.
        attempted_codename = next(c for c in PERMISSION_POOL if c not in admin_perms)

        unique = uuid.uuid4().hex[:10]
        admin_user = User.objects.create_user(email=f"prop7_admin_{unique}@t.com", password="p")
        target_user = User.objects.create_user(email=f"prop7_target_{unique}@t.com", password="p")
        brand = BrandAccount.objects.create(name=f"B{unique}", slug=f"b-{unique}")

        admin_group = Group.objects.create(name=f"ga_{unique}")
        for codename in admin_perms:
            admin_group.permissions.add(perms[codename])

        UserOrganizationRole.objects.create(
            user=admin_user, group=admin_group, brand_account=brand, is_active=True
        )

        full_attempted_codename = f"abactest.{attempted_codename}"

        with pytest.raises(PermissionDenied):
            PermissionEngine.grant_permission(
                admin_user, target_user, full_attempted_codename, brand
            )

        assert not UserPermissionOverride.objects.filter(
            user=target_user,
            brand_account=brand,
            permission=perms[attempted_codename],
        ).exists()
