"""Property test for cache consistency and invalidation."""
import uuid

import pytest
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache
from hypothesis import given, settings
from hypothesis import strategies as st

from apps.identity.models import BrandAccount, User
from apps.rbac.constants import VALID_ROLE_NAMES
from apps.rbac.services import PermissionEngine, RBACService

PERMISSION_POOL = [f"perm_{i}" for i in range(6)]
ROLE_POOL = sorted(VALID_ROLE_NAMES - {"platform_admin"})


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


operation_strategy = st.tuples(
    st.sampled_from(["grant", "revoke", "assign_role", "revoke_role"]),
    st.sampled_from(PERMISSION_POOL),
    st.sampled_from(ROLE_POOL),
)


@pytest.mark.django_db
class TestCacheConsistency:
    """Property 5: Cache consistency and invalidation."""

    # Feature: abac-user-permissions, Property 5: Cache consistency and invalidation

    @settings(max_examples=5, deadline=None)
    @given(operations=st.lists(operation_strategy, min_size=1, max_size=4))
    def test_cache_matches_fresh_computation_after_each_operation(self, operations):
        """For any sequence of grant, revoke, group-assign, or group-revoke operations,
        the very next read of Effective_Permissions for that user/brand_account SHALL
        equal a fresh recomputation from the database — no stale cache read.

        Validates: Requirements 4.2, 4.3, 4.4
        """
        cache.clear()
        _get_permissions()

        unique = uuid.uuid4().hex[:10]
        admin_user = User.objects.create_user(email=f"prop5_admin_{unique}@t.com", password="p")
        target_user = User.objects.create_user(email=f"prop5_target_{unique}@t.com", password="p")
        brand = BrandAccount.objects.create(name=f"B{unique}", slug=f"b-{unique}")

        platform_admin_group, _ = Group.objects.get_or_create(name="platform_admin")
        admin_user.groups.add(platform_admin_group)
        for role_name in ROLE_POOL:
            Group.objects.get_or_create(name=role_name)

        for op_type, codename, role in operations:
            full_codename = f"abactest.{codename}"

            if op_type == "grant":
                PermissionEngine.grant_permission(admin_user, target_user, full_codename, brand)
            elif op_type == "revoke":
                PermissionEngine.revoke_permission(admin_user, target_user, full_codename, brand)
            elif op_type == "assign_role":
                RBACService.assign_role(target_user, role, brand_account=brand)
            elif op_type == "revoke_role":
                RBACService.revoke_role(target_user, role, brand_account=brand)

            # cached path (may recompute-and-cache if this is the first read post-invalidation)
            cached_result = PermissionEngine.get_effective_permissions(target_user, brand)
            # fresh, uncached recomputation directly from the database
            fresh_result = PermissionEngine._compute_effective_permissions(target_user, brand)

            assert cached_result == fresh_result

            # A second cached read (now definitely served from cache) must still match.
            cached_result_again = PermissionEngine.get_effective_permissions(target_user, brand)
            assert cached_result_again == fresh_result
