# Feature: custom-user-roles, Property 4: Escalation Prevention
"""PBT: non-platform_admin cannot attach perms/groups above their level; platform_admin can."""
import pytest
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied
from hypothesis import given, settings as h_settings
from hypothesis import strategies as st

from apps.rbac.services import CustomRoleService, PermissionEngine, RBACService
from apps.rbac.tests.factories import BrandAccountFactory, UserFactory

ESCALATION_GROUPS = ["brand_admin", "brand_owner", "platform_admin"]


@pytest.mark.django_db(transaction=True)
class TestEscalationPrevention:

    @h_settings(max_examples=10, deadline=None)
    @given(target_group=st.sampled_from(ESCALATION_GROUPS))
    def test_brand_staff_cannot_attach_higher_groups(self, target_group):
        brand = BrandAccountFactory()
        admin = UserFactory()
        group, _ = Group.objects.get_or_create(name="brand_staff")
        admin.groups.add(group)

        with pytest.raises(PermissionDenied):
            CustomRoleService.check_escalation_groups(admin, [target_group])

    def test_platform_admin_bypasses_escalation(self):
        admin = UserFactory()
        pa_group, _ = Group.objects.get_or_create(name="platform_admin")
        admin.groups.add(pa_group)
        CustomRoleService.check_escalation_groups(admin, ["brand_owner", "platform_admin"])

    @h_settings(max_examples=10, deadline=None)
    @given(perm_code=st.sampled_from(["esc_perm_0", "esc_perm_1", "esc_perm_2"]))
    def test_non_holder_cannot_attach_permission(self, perm_code):
        ct, _ = ContentType.objects.get_or_create(app_label="test_esc", model="dummy")
        Permission.objects.get_or_create(codename=perm_code, content_type=ct, defaults={"name": perm_code})

        brand = BrandAccountFactory()
        admin = UserFactory()
        group, _ = Group.objects.get_or_create(name="brand_admin")
        admin.groups.add(group)

        with pytest.raises(PermissionDenied):
            CustomRoleService.check_escalation_permissions(admin, [f"test_esc.{perm_code}"], brand)
