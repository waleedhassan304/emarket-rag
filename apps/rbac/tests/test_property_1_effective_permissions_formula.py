"""Property test for effective permission computation formula."""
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
class TestEffectivePermissionsFormula:
    """Property 1: Effective permission computation formula."""

    # Feature: abac-user-permissions, Property 1: Effective permission computation formula

    @settings(max_examples=5, deadline=None)
    @given(
        group_a_perms=st.sets(st.sampled_from(PERMISSION_POOL), max_size=4),
        group_b_perms=st.sets(st.sampled_from(PERMISSION_POOL), max_size=4),
        grants=st.sets(st.sampled_from(PERMISSION_POOL), max_size=4),
        revokes=st.sets(st.sampled_from(PERMISSION_POOL), max_size=4),
    )
    def test_effective_permissions_equal_union_minus_revocations(
        self, group_a_perms, group_b_perms, grants, revokes
    ):
        """Effective_Permissions == (union of assigned groups' perms) UNION grants MINUS revokes.

        Validates: Requirements 1.1, 1.3, 3.1, 3.2, 3.4, 4.1
        """
        cache.clear()
        perms = _get_permissions()

        # A permission cannot simultaneously be granted and revoked for the same
        # (user, brand_account) row (UniqueConstraint + single `action` field), so
        # resolve overlaps by letting the grant take precedence for both the
        # created rows and the expected value — this mirrors the only state the
        # system can actually represent.
        effective_revokes = revokes - grants

        unique = uuid.uuid4().hex[:10]
        user = User.objects.create_user(email=f"prop1_{unique}@t.com", password="p")
        brand = BrandAccount.objects.create(name=f"B{unique}", slug=f"b-{unique}")

        group_a = Group.objects.create(name=f"ga_{unique}")
        group_b = Group.objects.create(name=f"gb_{unique}")
        for codename in group_a_perms:
            group_a.permissions.add(perms[codename])
        for codename in group_b_perms:
            group_b.permissions.add(perms[codename])

        UserOrganizationRole.objects.create(
            user=user, group=group_a, brand_account=brand, is_active=True
        )
        UserOrganizationRole.objects.create(
            user=user, group=group_b, brand_account=brand, is_active=True
        )

        for codename in grants:
            UserPermissionOverride.objects.create(
                user=user,
                brand_account=brand,
                permission=perms[codename],
                action=UserPermissionOverride.ACTION_GRANT,
            )
        for codename in effective_revokes:
            UserPermissionOverride.objects.create(
                user=user,
                brand_account=brand,
                permission=perms[codename],
                action=UserPermissionOverride.ACTION_REVOKE,
            )

        expected_group_perms = {f"abactest.{c}" for c in (group_a_perms | group_b_perms)}
        expected_grants = {f"abactest.{c}" for c in grants}
        expected_revokes = {f"abactest.{c}" for c in effective_revokes}
        expected = (expected_group_perms | expected_grants) - expected_revokes

        actual = PermissionEngine.get_effective_permissions(user, brand)

        assert actual == expected
