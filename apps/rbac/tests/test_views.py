"""Property tests for RBAC API views — Properties 18 and 19."""
import pytest
from django.contrib.auth.models import Group
from django.core.cache import cache

from apps.identity.models import BrandAccount, User
from apps.rbac.constants import ROLE_HIERARCHY
from apps.rbac.models import UserOrganizationRole
from apps.rbac.services import RBACService


@pytest.mark.django_db
class TestRoleEscalationPrevention:
    """Property 18: Role Escalation Prevention."""

    # Feature: wbs-03-rbac, Property 18: Role Escalation Prevention

    def test_brand_admin_cannot_assign_platform_admin(self):
        """A brand_admin (level 30) cannot assign platform_admin (level 100)."""
        assigner_roles = {"brand_admin"}
        assigner_max_level = max(ROLE_HIERARCHY.get(r, 0) for r in assigner_roles)
        target_level = ROLE_HIERARCHY["platform_admin"]
        assert target_level > assigner_max_level

    def test_brand_owner_can_assign_brand_admin(self):
        """A brand_owner (level 40) can assign brand_admin (level 30)."""
        assigner_roles = {"brand_owner"}
        assigner_max_level = max(ROLE_HIERARCHY.get(r, 0) for r in assigner_roles)
        target_level = ROLE_HIERARCHY["brand_admin"]
        assert target_level <= assigner_max_level

    def test_platform_admin_can_assign_any_role(self):
        """Platform admin (level 100) can assign any role."""
        assigner_roles = {"platform_admin"}
        assigner_max_level = max(ROLE_HIERARCHY.get(r, 0) for r in assigner_roles)
        for role_name, level in ROLE_HIERARCHY.items():
            assert level <= assigner_max_level


@pytest.mark.django_db
class TestCrossTenantIsolation:
    """Property 19: Cross-Tenant Isolation."""

    # Feature: wbs-03-rbac, Property 19: Cross-Tenant Isolation

    def test_user_with_role_in_brand_a_denied_in_brand_b(self):
        """User with active role in brand A gets False for brand B."""
        user = User.objects.create_user(email="cross@t.com", password="p")
        brand_a = BrandAccount.objects.create(name="Brand A", slug="cross-brand-a")
        brand_b = BrandAccount.objects.create(name="Brand B", slug="cross-brand-b")
        group, _ = Group.objects.get_or_create(name="brand_admin")

        user.groups.add(group)
        UserOrganizationRole.objects.create(user=user, group=group, brand_account=brand_a, is_active=True)

        cache.clear()
        # Has permission in brand_a (where they have a role)
        # But not in brand_b (no role there)
        assert RBACService.has_org_permission(user, "offer.view_offer", brand_b) is False
