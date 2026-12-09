"""Property test for permission listing reflecting effective state and sources."""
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
class TestPermissionListingReflectsEffectiveStateAndSources:
    """Property 9: Permission listing reflects effective state and sources."""

    # Feature: abac-user-permissions, Property 9: Permission listing reflects effective state and sources

    @settings(max_examples=10, deadline=None)
    @given(
        group_a_perms=st.sets(st.sampled_from(PERMISSION_POOL), max_size=4),
        group_b_perms=st.sets(st.sampled_from(PERMISSION_POOL), max_size=4),
        grants=st.sets(st.sampled_from(PERMISSION_POOL), max_size=4),
        revokes=st.sets(st.sampled_from(PERMISSION_POOL), max_size=4),
    )
    def test_detailed_listing_matches_effective_state_and_sources(
        self, group_a_perms, group_b_perms, grants, revokes
    ):
        """For any combination of groups/grants/revokes, get_effective_permissions_detailed
        returns the exact set of Effective_Permissions annotated correctly by source,
        and RBACService.get_user_roles returns the assigned groups.

        Validates: Requirements 7.1, 7.2, 7.3
        """
        cache.clear()
        perms = _get_permissions()

        # A permission cannot simultaneously be granted and revoked (UniqueConstraint).
        # Resolve overlaps by letting grant take precedence for created rows.
        effective_revokes = revokes - grants

        unique = uuid.uuid4().hex[:10]
        user = User.objects.create_user(email=f"prop9_{unique}@t.com", password="p")
        brand = BrandAccount.objects.create(name=f"B{unique}", slug=f"b-{unique}")

        # Create two groups with different permission sets
        group_a = Group.objects.create(name=f"ga_{unique}")
        group_b = Group.objects.create(name=f"gb_{unique}")
        for codename in group_a_perms:
            group_a.permissions.add(perms[codename])
        for codename in group_b_perms:
            group_b.permissions.add(perms[codename])

        # Assign groups to user
        UserOrganizationRole.objects.create(
            user=user, group=group_a, brand_account=brand, is_active=True
        )
        UserOrganizationRole.objects.create(
            user=user, group=group_b, brand_account=brand, is_active=True
        )

        # Create individual grants
        for codename in grants:
            UserPermissionOverride.objects.create(
                user=user,
                brand_account=brand,
                permission=perms[codename],
                action=UserPermissionOverride.ACTION_GRANT,
            )

        # Create individual revocations (excluding those already granted)
        for codename in effective_revokes:
            UserPermissionOverride.objects.create(
                user=user,
                brand_account=brand,
                permission=perms[codename],
                action=UserPermissionOverride.ACTION_REVOKE,
            )

        # --- Compute expected state ---
        all_group_perms = group_a_perms | group_b_perms

        # The detailed listing shows ALL group permissions (even revoked ones)
        # annotated as "group", grants NOT already in groups annotated as "grant",
        # and revoked permissions separately annotated as "revoked".
        expected_group_source = {f"abactest.{c}" for c in all_group_perms}
        # Individual grants that are NOT already in group perms (annotated "grant")
        expected_grant_source = {
            f"abactest.{c}" for c in grants if c not in all_group_perms
        }
        # Revoked permissions (annotated "revoked")
        expected_revoked = {f"abactest.{c}" for c in effective_revokes}

        # --- Call the detailed listing ---
        detailed = PermissionEngine.get_effective_permissions_detailed(user, brand)

        # Parse results by source
        actual_group = {
            entry["codename"] for entry in detailed if entry["source"] == "group"
        }
        actual_grant = {
            entry["codename"] for entry in detailed if entry["source"] == "grant"
        }
        actual_revoked = {
            entry["codename"] for entry in detailed if entry["source"] == "revoked"
        }

        # Assert annotations match expected sources (Requirement 7.2)
        assert actual_group == expected_group_source, (
            f"Group-sourced mismatch: expected {expected_group_source}, got {actual_group}"
        )
        assert actual_grant == expected_grant_source, (
            f"Grant-sourced mismatch: expected {expected_grant_source}, got {actual_grant}"
        )
        assert actual_revoked == expected_revoked, (
            f"Revoked mismatch: expected {expected_revoked}, got {actual_revoked}"
        )

        # Effective permissions = (group + grant) - revoked (Requirement 7.1)
        effective_from_detailed = (actual_group | actual_grant) - actual_revoked
        expected_effective = (
            {f"abactest.{c}" for c in all_group_perms}
            | {f"abactest.{c}" for c in grants}
        ) - expected_revoked
        assert effective_from_detailed == expected_effective, (
            f"Effective set mismatch: expected {expected_effective}, got {effective_from_detailed}"
        )

        # Verify assigned groups are returned correctly (Requirement 7.3)
        from apps.rbac.services import RBACService

        assigned_groups = RBACService.get_user_roles(user, brand)
        assert group_a.name in assigned_groups
        assert group_b.name in assigned_groups
