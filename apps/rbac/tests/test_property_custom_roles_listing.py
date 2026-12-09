# Feature: custom-user-roles, Property 6: Listing Completeness
"""PBT: listing returns all fields and effective permissions match union computation."""
import pytest
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from hypothesis import given, settings as h_settings
from hypothesis import strategies as st

from apps.rbac.services import CustomRoleService
from apps.rbac.tests.factories import BrandAccountFactory, UserFactory

PERM_POOL = [f"lst_perm_{i}" for i in range(4)]
GROUP_POOL = ["consumer", "brand_staff"]


def _ensure_perms():
    ct, _ = ContentType.objects.get_or_create(app_label="test_lst", model="dummy")
    for code in PERM_POOL:
        Permission.objects.get_or_create(codename=code, content_type=ct, defaults={"name": code})


@pytest.mark.django_db(transaction=True)
class TestListingCompleteness:

    @h_settings(max_examples=10, deadline=None)
    @given(
        groups=st.lists(st.sampled_from(GROUP_POOL), max_size=2, unique=True),
        perms=st.lists(st.sampled_from(PERM_POOL), max_size=3, unique=True),
    )
    def test_listing_has_all_fields(self, groups, perms):
        _ensure_perms()
        ct = ContentType.objects.get(app_label="test_lst", model="dummy")

        brand = BrandAccountFactory()
        admin = UserFactory()
        pa_group, _ = Group.objects.get_or_create(name="platform_admin")
        admin.groups.add(pa_group)

        for gn in GROUP_POOL:
            Group.objects.get_or_create(name=gn)

        role = CustomRoleService.create_role(
            admin, brand, f"list_{admin.id.hex[:8]}",
            groups=groups,
            permissions=[f"test_lst.{p}" for p in perms],
        )

        roles = CustomRoleService.list_roles(brand)
        assert roles.count() >= 1

        found = roles.get(id=role.id)
        assert found.name == role.name
        assert found.description == role.description

        effective = CustomRoleService.get_role_effective_permissions(found)
        for p in perms:
            assert f"test_lst.{p}" in effective
        for gn in groups:
            gp = Permission.objects.filter(group__name=gn).values_list("content_type__app_label", "codename")
            for app, code in gp:
                assert f"{app}.{code}" in effective
