"""Property test for group assignment being a live reference, not a copy."""
import uuid

import pytest
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache
from hypothesis import given, settings
from hypothesis import strategies as st

from apps.identity.models import BrandAccount, User
from apps.rbac.models import UserOrganizationRole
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
class TestGroupLiveReference:
    """Property 2: Group assignment is a live reference, not a copy."""

    # Feature: abac-user-permissions, Property 2: Group assignment is a live reference, not a copy

    @settings(max_examples=5, deadline=None)
    @given(
        initial_perms=st.sets(st.sampled_from(PERMISSION_POOL), max_size=4),
        updated_perms=st.sets(st.sampled_from(PERMISSION_POOL), max_size=4),
    )
    def test_group_permission_changes_reflect_in_next_computation(
        self, initial_perms, updated_perms
    ):
        """If a group's underlying permission set changes after assignment, the user's
        next computed Effective_Permissions reflects the updated group permissions,
        not the permissions frozen at assignment time.

        Validates: Requirements 1.2
        """
        cache.clear()
        perms = _get_permissions()

        unique = uuid.uuid4().hex[:10]
        user = User.objects.create_user(email=f"prop2_{unique}@t.com", password="p")
        brand = BrandAccount.objects.create(name=f"B{unique}", slug=f"b-{unique}")

        group = Group.objects.create(name=f"g_{unique}")
        for codename in initial_perms:
            group.permissions.add(perms[codename])

        UserOrganizationRole.objects.create(
            user=user, group=group, brand_account=brand, is_active=True
        )

        expected_initial = {f"abactest.{c}" for c in initial_perms}
        actual_initial = PermissionEngine.get_effective_permissions(user, brand)
        assert actual_initial == expected_initial

        # Mutate the group's underlying permission set directly (not the assignment).
        group.permissions.set([perms[c] for c in updated_perms])

        # Cache must be cleared to observe the next computation, mirroring how the
        # real system invalidates the abac cache key on any mutation.
        cache.delete(PermissionEngine.get_cache_key(user.id, brand.id))

        expected_updated = {f"abactest.{c}" for c in updated_perms}
        actual_updated = PermissionEngine.get_effective_permissions(user, brand)
        assert actual_updated == expected_updated
