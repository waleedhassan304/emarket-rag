"""Property test for data migration — Property 1."""
import pytest
from django.contrib.auth.models import Group, Permission

from apps.rbac.constants import PERMISSION_MATRIX


@pytest.mark.django_db
class TestPermissionMatrixIdempotence:
    """Property 1: Permission Matrix Idempotence."""

    # Feature: wbs-03-rbac, Property 1: Permission Matrix Idempotence

    def _apply_matrix(self):
        """Apply permission matrix (mirrors the data migration logic)."""
        from django.contrib.contenttypes.models import ContentType

        for group_name, perm_strings in PERMISSION_MATRIX.items():
            group, _ = Group.objects.get_or_create(name=group_name)
            group.permissions.clear()
            for perm_string in perm_strings:
                app_label, codename = perm_string.split(".")
                perm = Permission.objects.filter(
                    content_type__app_label=app_label, codename=codename
                ).first()
                if perm is None:
                    ct, _ = ContentType.objects.get_or_create(
                        app_label=app_label, model=app_label
                    )
                    perm, _ = Permission.objects.get_or_create(
                        codename=codename,
                        content_type=ct,
                        defaults={"name": f"Can {codename.replace('_', ' ')}"},
                    )
                group.permissions.add(perm)

    def test_applying_matrix_twice_produces_same_state(self):
        """Running the matrix twice produces identical permission state."""
        self._apply_matrix()
        state_1 = {
            g.name: sorted(g.permissions.values_list("codename", flat=True))
            for g in Group.objects.filter(name__in=PERMISSION_MATRIX.keys())
        }

        self._apply_matrix()
        state_2 = {
            g.name: sorted(g.permissions.values_list("codename", flat=True))
            for g in Group.objects.filter(name__in=PERMISSION_MATRIX.keys())
        }

        assert state_1 == state_2

    def test_matrix_creates_all_expected_groups(self):
        """All 5 groups exist after matrix application."""
        self._apply_matrix()
        for group_name in PERMISSION_MATRIX:
            assert Group.objects.filter(name=group_name).exists()
