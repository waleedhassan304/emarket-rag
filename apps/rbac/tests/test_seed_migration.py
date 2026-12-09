"""Unit tests for RBAC seed migration (0002_seed_groups_and_roles)."""
import os
from unittest.mock import patch

import pytest
from django.apps import apps as django_apps
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group

import importlib

identity_migration = importlib.import_module("apps.identity.migrations.0003_seed_superuser_and_brand")
reverse_identity = identity_migration.reverse_identity
seed_identity = identity_migration.seed_identity

rbac_migration = importlib.import_module("apps.rbac.migrations.0002_seed_groups_and_roles")
RBAC_GROUPS = rbac_migration.RBAC_GROUPS
reverse_rbac = rbac_migration.reverse_rbac
seed_rbac = rbac_migration.seed_rbac
from apps.rbac.models import UserOrganizationRole

User = get_user_model()


@pytest.mark.django_db
class TestSeedRbac:
    """Test seed_rbac forward function."""

    def setup_method(self):
        """Pre-seed identity records needed by RBAC seed."""
        reverse_rbac(django_apps, None)
        reverse_identity(django_apps, None)
        seed_identity(django_apps, None)

    def test_creates_all_five_groups(self):
        seed_rbac(django_apps, None)
        for name in RBAC_GROUPS:
            assert Group.objects.filter(name=name).exists()

    def test_idempotent_skips_existing_groups(self):
        Group.objects.create(name="platform_admin")
        seed_rbac(django_apps, None)
        assert Group.objects.filter(name="platform_admin").count() == 1

    def test_creates_user_organization_role(self):
        seed_rbac(django_apps, None)
        assert UserOrganizationRole.objects.filter(
            user__username="admin",
            group__name="platform_admin",
        ).exists()

    @patch.dict(os.environ, {"DJANGO_ENV": "production"})
    def test_role_assignment_skipped_in_production(self):
        seed_rbac(django_apps, None)
        # Groups still created
        assert Group.objects.filter(name="platform_admin").exists()
        # Role assignment skipped
        assert not UserOrganizationRole.objects.filter(
            user__username="admin",
            group__name="platform_admin",
        ).exists()


@pytest.mark.django_db
class TestReverseRbac:
    """Test reverse_rbac function."""

    def test_reverse_deletes_groups_and_role(self):
        seed_identity(django_apps, None)
        seed_rbac(django_apps, None)
        reverse_rbac(django_apps, None)
        assert Group.objects.filter(name__in=RBAC_GROUPS).count() == 0
        assert not UserOrganizationRole.objects.filter(
            user__username="admin",
            group__name="platform_admin",
        ).exists()

    def test_reverse_safe_when_records_missing(self):
        # Should not raise
        reverse_rbac(django_apps, None)
