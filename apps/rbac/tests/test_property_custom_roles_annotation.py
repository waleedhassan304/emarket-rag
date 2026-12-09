# Feature: custom-user-roles, Property 5: Source Annotation Correctness
"""PBT: permissions from custom roles annotated with source='custom_role' and role_name."""
import pytest
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from hypothesis import given, settings as h_settings
from hypothesis import strategies as st

from apps.rbac.services import CustomRoleService, PermissionEngine
from apps.rbac.tests.factories import BrandAccountFactory, UserFactory

PERM_POOL = [f"ann_perm_{i}" for i in range(4)]


def _ensure_perms():
    ct, _ = ContentType.objects.get_or_create(app_label="test_ann", model="dummy")
    for code in PERM_POOL:
        Permission.objects.get_or_create(codename=code, content_type=ct, defaults={"name": code})


@pytest.mark.django_db(transaction=True)
class TestSourceAnnotation:

    @h_settings(max_examples=10, deadline=None)
    @given(perms=st.lists(st.sampled_from(PERM_POOL), min_size=1, max_size=3, unique=True))
    def test_custom_role_annotations(self, perms):
        _ensure_perms()
        ct = ContentType.objects.get(app_label="test_ann", model="dummy")

        brand = BrandAccountFactory()
        admin = UserFactory()
        pa_group, _ = Group.objects.get_or_create(name="platform_admin")
        admin.groups.add(pa_group)

        role_name = f"annotated_{admin.id.hex[:8]}"
        role = CustomRoleService.create_role(admin, brand, role_name)
        perm_objs = [Permission.objects.get(codename=c, content_type=ct) for c in perms]
        role.attached_permissions.set(perm_objs)

        user = UserFactory()
        CustomRoleService.assign_to_user(admin, role, user, brand)

        detailed = PermissionEngine.get_effective_permissions_detailed(user, brand)
        cr_entries = [e for e in detailed if e.get("source") == "custom_role"]

        for p in perms:
            codename = f"test_ann.{p}"
            matches = [e for e in cr_entries if e["codename"] == codename]
            assert len(matches) == 1, f"Missing annotation for {codename}"
            assert matches[0]["role_name"] == role_name
