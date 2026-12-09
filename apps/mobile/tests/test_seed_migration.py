"""Unit tests for mobile seed migration (0002_seed_app_config)."""
import os
from unittest.mock import patch

import pytest
from django.apps import apps as django_apps

import importlib

migration_module = importlib.import_module("apps.mobile.migrations.0002_seed_app_config")
reverse_mobile_config = migration_module.reverse_mobile_config
seed_mobile_config = migration_module.seed_mobile_config
from apps.mobile.models import MobileAppConfig


@pytest.mark.django_db
class TestSeedMobileConfig:
    """Test seed_mobile_config forward function."""

    def setup_method(self):
        """Clean pre-seeded records before testing migration function."""
        MobileAppConfig.objects.all().delete()

    def test_creates_ios_and_android_configs(self):
        seed_mobile_config(django_apps, None)
        assert MobileAppConfig.objects.filter(platform="ios").exists()
        assert MobileAppConfig.objects.filter(platform="android").exists()
        ios = MobileAppConfig.objects.get(platform="ios")
        assert ios.min_supported_version == "1.0.0"
        assert ios.latest_version == "1.0.0"
        assert ios.maintenance_mode is False

    def test_idempotent_skips_existing_configs(self):
        MobileAppConfig.objects.create(
            platform="ios", min_supported_version="2.0.0", latest_version="2.0.0", maintenance_mode=False,
        )
        seed_mobile_config(django_apps, None)
        assert MobileAppConfig.objects.filter(platform="ios").count() == 1
        ios = MobileAppConfig.objects.get(platform="ios")
        assert ios.min_supported_version == "2.0.0"  # not overwritten

    @patch.dict(os.environ, {"DJANGO_ENV": "production"})
    def test_skipped_entirely_in_production(self):
        seed_mobile_config(django_apps, None)
        assert MobileAppConfig.objects.count() == 0


@pytest.mark.django_db
class TestReverseMobileConfig:
    """Test reverse_mobile_config function."""

    def test_reverse_deletes_seeded_configs(self):
        seed_mobile_config(django_apps, None)
        reverse_mobile_config(django_apps, None)
        assert not MobileAppConfig.objects.filter(platform__in=["ios", "android"]).exists()

    def test_reverse_safe_when_records_missing(self):
        # Should not raise
        reverse_mobile_config(django_apps, None)
