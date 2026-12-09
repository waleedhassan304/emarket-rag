"""Property test for permission copy semantics."""
import uuid

import pytest
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache
from hypothesis import given, settings
from hypothesis import strategies as st

from apps.identity.models import BrandAccount, User
from apps.rbac.models import UserOrganizationRole, UserPermissionOverride
from apps.rbac.services import PermissionEngine, RBACService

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
class TestCopySemantics:
    """Property 6: Permission copy semantics."""

    # Feature: abac-user-permissions, Property 6: Permission copy semantics

    @settings(max_examples=10, deadline=None)
    @given(
        group_perms=st.sets(st.sampled_from(PERMISSION_POOL), max_size=8),
        grants=st.sets(st.sampled_from(PERMISSION_POOL), max_size=8),
        revokes=st.sets(st.sampled_from(PERMISSION_POOL), max_size=8),
        selective_subset=st.sets(st.sampled_from(PERMISSION_POOL), max_size=8),
    )
    def test_copy_permissions_semantics(
        self, group_perms, grants, revokes, selective_subset
    ):
        """Full copy replicates source's Permission_Groups and individual grants
        (never revocations); selective copy grants exactly the given subset as
        individual grants to the target (never revocations).

        Validates: Requirements 5.1, 5.2, 5.3
        """
        cache.clear()
        perms = _get_permissions()

        # A permission cannot be simultaneously granted and revoked for the same
        # (user, brand_account) row (UniqueConstraint + single `action` field) —
        # resolve overlap by letting the grant take precedence, mirroring the
        # only state the system can actually represent.
        effective_revokes = revokes - grants

        unique = uuid.uuid4().hex[:10]
        admin_user = User.objects.create_user(email=f"prop6_admin_{unique}@t.com", password="p")
        source_user = User.objects.create_user(email=f"prop6_src_{unique}@t.com", password="p")
        target_user = User.objects.create_user(email=f"prop6_tgt1_{unique}@t.com", password="p")
        target2_user = User.objects.create_user(email=f"prop6_tgt2_{unique}@t.com", password="p")
        brand = BrandAccount.objects.create(name=f"B{unique}", slug=f"b-{unique}")

        # admin_user is platform_admin so the grant_permission calls performed
        # during copy bypass the escalation check.
        platform_admin_group, _ = Group.objects.get_or_create(name="platform_admin")
        admin_user.groups.add(platform_admin_group)

        group = Group.objects.create(name=f"g_{unique}")
        for codename in group_perms:
            group.permissions.add(perms[codename])

        UserOrganizationRole.objects.create(
            user=source_user, group=group, brand_account=brand, is_active=True
        )

        for codename in grants:
            UserPermissionOverride.objects.create(
                user=source_user,
                brand_account=brand,
                permission=perms[codename],
                action=UserPermissionOverride.ACTION_GRANT,
            )
        for codename in effective_revokes:
            UserPermissionOverride.objects.create(
                user=source_user,
                brand_account=brand,
                permission=perms[codename],
                action=UserPermissionOverride.ACTION_REVOKE,
            )

        # --- Full copy case ---
        PermissionEngine.copy_permissions(admin_user, source_user, target_user, brand, codenames=None)

        assert RBACService.get_user_roles(target_user, brand) == RBACService.get_user_roles(
            source_user, brand
        )

        target_grants = set(
            UserPermissionOverride.objects.filter(
                user=target_user, brand_account=brand, action=UserPermissionOverride.ACTION_GRANT
            ).values_list("permission__codename", flat=True)
        )
        assert target_grants == grants

        assert not UserPermissionOverride.objects.filter(
            user=target_user, brand_account=brand, action=UserPermissionOverride.ACTION_REVOKE
        ).exists()

        # --- Selective copy case ---
        PermissionEngine.copy_permissions(
            admin_user,
            source_user,
            target2_user,
            brand,
            codenames=[f"abactest.{c}" for c in selective_subset],
        )

        target2_grants = set(
            UserPermissionOverride.objects.filter(
                user=target2_user, brand_account=brand, action=UserPermissionOverride.ACTION_GRANT
            ).values_list("permission__codename", flat=True)
        )
        assert target2_grants == selective_subset

        assert not UserPermissionOverride.objects.filter(
            user=target2_user, brand_account=brand, action=UserPermissionOverride.ACTION_REVOKE
        ).exists()

        # Selective copy never copies group assignments.
        assert RBACService.get_user_roles(target2_user, brand) == set()
