# Feature: custom-user-roles, Property 3: Tenant Isolation
"""PBT: custom role perms in brand A do not leak into brand B computation."""
import pytest
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from hypothesis import given, settings as h_settings
from hypothesis import strategies as st

from apps.rbac.services import CustomRoleService, PermissionEngine
from apps.rbac.tests.factories import BrandAccountFactory, UserFactory

PERM_POOL = [f"iso_perm_{i}" for i in range(4)]


def _ensure_perms():
    ct, _ = ContentType.objects.get_or_create(app_label="test_iso", model="dummy")
    for code in PERM_POOL:
        Permission.objects.get_or_create(codename=code, content_type=ct, defaults={"name": code})


@pytest.mark.django_db(transaction=True)
class TestTenantIsolation:

    @h_settings(max_examples=10, deadline=None)
    @given(perms=st.lists(st.sampled_from(PERM_POOL), min_size=1, max_size=3, unique=True))
    def test_no_cross_tenant_leakage(self, perms):
        _ensure_perms()
        ct = ContentType.objects.get(app_label="test_iso", model="dummy")

        brand_a = BrandAccountFactory()
        brand_b = BrandAccountFactory()
        admin = UserFactory()
        pa_group, _ = Group.objects.get_or_create(name="platform_admin")
        admin.groups.add(pa_group)

        role = CustomRoleService.create_role(admin, brand_a, f"iso_{admin.id.hex[:8]}")
        perm_objs = [Permission.objects.get(codename=c, content_type=ct) for c in perms]
        role.attached_permissions.set(perm_objs)

        user = UserFactory()
        CustomRoleService.assign_to_user(admin, role, user, brand_a)

        perms_b = PermissionEngine.get_effective_permissions(user, brand_b)
        for p in perms:
            assert f"test_iso.{p}" not in perms_b
