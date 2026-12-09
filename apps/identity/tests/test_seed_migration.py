"""Unit tests for identity seed migration (0003_seed_superuser_and_brand)."""
import os
from unittest.mock import patch

import pytest
from django.apps import apps as django_apps
from django.contrib.auth import get_user_model

import importlib

migration_module = importlib.import_module("apps.identity.migrations.0003_seed_superuser_and_brand")
reverse_identity = migration_module.reverse_identity
seed_identity = migration_module.seed_identity

User = get_user_model()
BrandAccount = django_apps.get_model("identity", "BrandAccount")


@pytest.mark.django_db
class TestSeedIdentity:
    """Test seed_identity forward function."""

    def setup_method(self):
        """Clean pre-seeded records before testing migration function."""
        reverse_identity(django_apps, None)

    def test_creates_superuser_with_correct_attributes(self):
        seed_identity(django_apps, None)
        user = User.objects.get(username="admin")
        assert user.email == "admin@pulse.local"
        assert user.is_superuser is True
        assert user.is_staff is True
        assert user.role == "admin"
        assert user.check_password("PulseAdmin123!")

    def test_idempotent_skips_existing_user(self):
        User.objects.create_user(username="admin", email="existing@test.com", password="other")
        seed_identity(django_apps, None)
        assert User.objects.filter(username="admin").count() == 1
        user = User.objects.get(username="admin")
        assert user.email == "existing@test.com"  # not overwritten

    @patch.dict(os.environ, {"DJANGO_ENV": "production"})
    def test_brand_account_skipped_in_production(self):
        seed_identity(django_apps, None)
        assert User.objects.filter(username="admin").exists()
        assert not BrandAccount.objects.filter(slug="pulse-default").exists()

    def test_creates_brand_account_in_development(self):
        seed_identity(django_apps, None)
        brand = BrandAccount.objects.get(slug="pulse-default")
        assert brand.name == "Pulse Default"
        assert brand.is_active is True
        assert brand.owner.username == "admin"

    @patch.dict(os.environ, {"SEED_SUPERUSER_PASSWORD": "CustomPass99!", "SEED_BRAND_NAME": "My Org"})
    def test_env_var_overrides(self):
        seed_identity(django_apps, None)
        user = User.objects.get(username="admin")
        assert user.check_password("CustomPass99!")
        brand = BrandAccount.objects.get(slug="pulse-default")
        assert brand.name == "My Org"


@pytest.mark.django_db
class TestReverseIdentity:
    """Test reverse_identity function."""

    def test_reverse_deletes_seeded_records(self):
        seed_identity(django_apps, None)
        reverse_identity(django_apps, None)
        assert not User.objects.filter(username="admin").exists()
        assert not BrandAccount.objects.filter(slug="pulse-default").exists()

    def test_reverse_safe_when_records_missing(self):
        # Should not raise
        reverse_identity(django_apps, None)
