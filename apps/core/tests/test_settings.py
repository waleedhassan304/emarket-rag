"""Unit tests for settings loading."""
import importlib
import os

import pytest


class TestSettingsLoading:
    """Test each settings file loads without error."""

    def test_base_settings_import(self):
        os.environ.setdefault("SECRET_KEY", "test-key")
        mod = importlib.import_module("pulse.settings.base")
        assert hasattr(mod, "SECRET_KEY")

    def test_development_settings_debug(self):
        os.environ.setdefault("SECRET_KEY", "test-key")
        mod = importlib.import_module("pulse.settings.development")
        assert mod.DEBUG is True

    def test_production_settings_hsts(self):
        os.environ.setdefault("SECRET_KEY", "test-key")
        mod = importlib.import_module("pulse.settings.production")
        assert mod.SECURE_HSTS_SECONDS > 0

    def test_staging_settings_no_debug(self):
        os.environ.setdefault("SECRET_KEY", "test-key")
        mod = importlib.import_module("pulse.settings.staging")
        assert mod.DEBUG is False