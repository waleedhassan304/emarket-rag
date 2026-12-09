"""Property test for organization scoping isolation."""
import uuid

import pytest
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache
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
class TestOrgScopingIsolation:
    """Property 10: Organization scoping isolation."""

    # Feature: abac-user-permissions, Property 10: Organization scoping isolation

    @settings(max_examples=5, deadline=None)
    @given(
        group_a_perms=st.sets(st.sampled_from(PERMISSION_POOL), max_size=4),
        group_b_perms=st.sets(st.sampled_from(PERMISSION_POOL), max_size=4),
        grants_a=st.sets(st.sampled_from(PERMISSION_POOL), max_size=4),
        revokes_a=st.sets(st.sampled_from(PERMISSION_POOL), max_size=4),
        grants_b=st.sets(st.sampled_from(PERMISSION_POOL), max_size=4),
        revokes_b=st.sets(st.sampled_from(PERMISSION_POOL), max_size=4),
        extra_codename=st.sampled_from(PERMISSION_POOL),
    )
    def test_brand_scoped_effective_permissions_never_cross_contaminate(
        self,
        group_a_perms,
        group_b_perms,
        grants_a,
        revokes_a,
        grants_b,
        revokes_b,
        extra_codename,
    ):
        """Effective_Permissions computed for one brand_account never includes
        permissions/grants/revocations that belong only to another brand_account,
        and mutating overrides in one brand_account does not change the computed
        Effective_Permissions for the other.

        Validates: Requirements 8.1, 8.2, 8.3, 8.4
        """
        cache.clear()
        perms = _get_permissions()

        # A permission cannot simultaneously be granted and revoked for the same
        # (user, brand_account) row (UniqueConstraint + single `action` field), so
        # resolve overlaps within each brand by letting the grant take precedence.
        effective_revokes_a = revokes_a - grants_a
        effective_revokes_b = revokes_b - grants_b

        unique = uuid.uuid4().hex[:10]
        user = User.objects.create_user(email=f"prop10_{unique}@t.com", password="p")
        brand_a = BrandAccount.objects.create(name=f"BA{unique}", slug=f"ba-{unique}")
        brand_b = BrandAccount.objects.create(name=f"BB{unique}", slug=f"bb-{unique}")

        group_a = Group.objects.create(name=f"ga_{unique}")
        group_b = Group.objects.create(name=f"gb_{unique}")
        for codename in group_a_perms:
            group_a.permissions.add(perms[codename])
        for codename in group_b_perms:
            group_b.permissions.add(perms[codename])

        UserOrganizationRole.objects.create(
            user=user, group=group_a, brand_account=brand_a, is_active=True
        )
        UserOrganizationRole.objects.create(
            user=user, group=group_b, brand_account=brand_b, is_active=True
        )

        for codename in grants_a:
            UserPermissionOverride.objects.create(
                user=user,
                brand_account=brand_a,
                permission=perms[codename],
                action=UserPermissionOverride.ACTION_GRANT,
            )
        for codename in effective_revokes_a:
            UserPermissionOverride.objects.create(
                user=user,
                brand_account=brand_a,
                permission=perms[codename],
                action=UserPermissionOverride.ACTION_REVOKE,
            )
        for codename in grants_b:
            UserPermissionOverride.objects.create(
                user=user,
                brand_account=brand_b,
                permission=perms[codename],
                action=UserPermissionOverride.ACTION_GRANT,
            )
        for codename in effective_revokes_b:
            UserPermissionOverride.objects.create(
                user=user,
                brand_account=brand_b,
                permission=perms[codename],
                action=UserPermissionOverride.ACTION_REVOKE,
            )

        expected_group_a = {f"abactest.{c}" for c in group_a_perms}
        expected_group_b = {f"abactest.{c}" for c in group_b_perms}
        expected_grants_a = {f"abactest.{c}" for c in grants_a}
        expected_grants_b = {f"abactest.{c}" for c in grants_b}
        expected_revokes_a = {f"abactest.{c}" for c in effective_revokes_a}
        expected_revokes_b = {f"abactest.{c}" for c in effective_revokes_b}

        expected_a = (expected_group_a | expected_grants_a) - expected_revokes_a
        expected_b = (expected_group_b | expected_grants_b) - expected_revokes_b

        actual_a = PermissionEngine.get_effective_permissions(user, brand_a)
        actual_b = PermissionEngine.get_effective_permissions(user, brand_b)

        assert actual_a == expected_a
        assert actual_b == expected_b

        # Anything belonging only to brand_b (group perms, grants, or revocations
        # that only apply there) must never leak into brand_a's effective set, and
        # vice versa.
        b_only_group_or_grant = (expected_group_b | expected_grants_b) - expected_a
        a_only_group_or_grant = (expected_group_a | expected_grants_a) - expected_b
        assert b_only_group_or_grant - actual_a == b_only_group_or_grant
        assert a_only_group_or_grant - actual_b == a_only_group_or_grant
        for codename in expected_revokes_b:
            if codename not in expected_group_a and codename not in expected_grants_a:
                assert codename not in actual_a
        for codename in expected_revokes_a:
            if codename not in expected_group_b and codename not in expected_grants_b:
                assert codename not in actual_b

        # Mutating overrides in brand_a must not change brand_b's computed result.
        UserPermissionOverride.objects.update_or_create(
            user=user,
            brand_account=brand_a,
            permission=perms[extra_codename],
            defaults={"action": UserPermissionOverride.ACTION_GRANT},
        )
        cache.clear()

        actual_b_after_mutation = PermissionEngine.get_effective_permissions(user, brand_b)
        assert actual_b_after_mutation == expected_b
