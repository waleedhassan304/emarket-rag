# Feature: custom-user-roles, Property 1: Effective Permission Formula
"""PBT: effective perms = (group_perms UNION custom_role_perms UNION grants) MINUS revocations."""
import pytest
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from hypothesis import given, settings as h_settings
from hypothesis import strategies as st

from apps.rbac.models import CustomRole, CustomRoleAssignment, UserPermissionOverride
from apps.rbac.services import CustomRoleService, PermissionEngine, RBACService
from apps.rbac.tests.factories import BrandAccountFactory, UserFactory


def _ensure_perms(codenames):
    ct, _ = ContentType.objects.get_or_create(app_label="test_pbt", model="dummy")
    for code in codenames:
        Permission.objects.get_or_create(codename=code, content_type=ct, defaults={"name": code})


PERM_POOL = [f"perm_{i}" for i in range(6)]
GROUP_POOL = ["consumer", "brand_staff"]


@pytest.mark.django_db(transaction=True)
class TestEffectivePermissionFormula:

    @h_settings(max_examples=5, deadline=None)
    @given(
        fixed_groups=st.lists(st.sampled_from(GROUP_POOL), max_size=2, unique=True),
        cr_groups=st.lists(st.sampled_from(GROUP_POOL), max_size=2, unique=True),
        cr_perms=st.lists(st.sampled_from(PERM_POOL), max_size=3, unique=True),
        grants=st.lists(st.sampled_from(PERM_POOL), max_size=2, unique=True),
        revokes=st.lists(st.sampled_from(PERM_POOL), max_size=2, unique=True),
    )
    def test_formula(self, fixed_groups, cr_groups, cr_perms, grants, revokes):
        _ensure_perms(PERM_POOL)
        ct = ContentType.objects.get(app_label="test_pbt", model="dummy")

        # Ensure groups exist
        for gn in GROUP_POOL:
            Group.objects.get_or_create(name=gn)

        brand = BrandAccountFactory()
        admin = UserFactory()
        pa_group, _ = Group.objects.get_or_create(name="platform_admin")
        admin.groups.add(pa_group)

        user = UserFactory()
        for gn in fixed_groups:
            RBACService.assign_role(user, gn, brand, admin)

        role = CustomRoleService.create_role(admin, brand, f"cr_{user.id.hex[:8]}")
        if cr_groups:
            CustomRoleService.update_role(admin, role, groups=cr_groups)
        if cr_perms:
            perm_objs = [Permission.objects.get(codename=c, content_type=ct) for c in cr_perms]
            role.attached_permissions.set(perm_objs)
        CustomRoleService.assign_to_user(admin, role, user, brand)

        for g in grants:
            perm = Permission.objects.get(codename=g, content_type=ct)
            UserPermissionOverride.objects.update_or_create(
                user=user, brand_account=brand, permission=perm,
                defaults={"action": "grant", "granted_by": admin},
            )
        for r in revokes:
            perm = Permission.objects.get(codename=r, content_type=ct)
            UserPermissionOverride.objects.update_or_create(
                user=user, brand_account=brand, permission=perm,
                defaults={"action": "revoke", "granted_by": admin},
            )

        PermissionEngine.invalidate_cache(user, brand)
        actual = PermissionEngine.get_effective_permissions(user, brand)

        group_perms = set()
        for gn in fixed_groups:
            gp = Permission.objects.filter(group__name=gn).values_list("content_type__app_label", "codename")
            group_perms |= {f"{a}.{c}" for a, c in gp}
        cr_group_perms = set()
        for gn in cr_groups:
            gp = Permission.objects.filter(group__name=gn).values_list("content_type__app_label", "codename")
            cr_group_perms |= {f"{a}.{c}" for a, c in gp}
        cr_ind_perms = {f"test_pbt.{c}" for c in cr_perms}
        grant_set = {f"test_pbt.{c}" for c in grants}
        revoke_set = {f"test_pbt.{c}" for c in revokes}

        expected = (group_perms | cr_group_perms | cr_ind_perms | grant_set) - revoke_set
        assert actual == expected
