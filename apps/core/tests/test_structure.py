"""Property test for app module structure completeness."""
import importlib
import os
from pathlib import Path

import pytest

APPS = [
    "core", "identity", "rbac", "intent", "catalog", "offer",
    "transaction", "notification", "analytics", "ai_service",
    "gifting", "subscription", "tracking", "scheduler",
]

REQUIRED_FILES = [
    "__init__.py", "admin.py", "apps.py", "models.py",
    "serializers.py", "views.py", "urls.py", "permissions.py",
    "filters.py", "signals.py", "tasks.py", "services.py",
]

APPS_DIR = Path(__file__).resolve().parent.parent.parent


class TestAppStructure:
    """Property 1: App module structure completeness."""

    @pytest.mark.parametrize("app_name", APPS)
    def test_app_has_required_files(self, app_name):
        """Verify all apps have required files."""
        app_dir = APPS_DIR / app_name
        for filename in REQUIRED_FILES:
            assert (app_dir / filename).exists(), f"{app_name} missing {filename}"

    @pytest.mark.parametrize("app_name", APPS)
    def test_app_has_tests_directory(self, app_name):
        """Verify all apps have tests/ directory."""
        tests_dir = APPS_DIR / app_name / "tests"
        assert tests_dir.is_dir(), f"{app_name} missing tests/"
        assert (tests_dir / "__init__.py").exists()

    @pytest.mark.parametrize("app_name", APPS)
    def test_app_has_migrations_directory(self, app_name):
        """Verify all apps have migrations/ directory."""
        migrations_dir = APPS_DIR / app_name / "migrations"
        assert migrations_dir.is_dir(), f"{app_name} missing migrations/"
        assert (migrations_dir / "__init__.py").exists()

    @pytest.mark.parametrize("app_name", APPS)
    def test_app_config_name(self, app_name):
        """Verify correct AppConfig.name."""
        module = importlib.import_module(f"apps.{app_name}.apps")
        config_classes = [
            v for v in vars(module).values()
            if isinstance(v, type) and hasattr(v, "name") and v.__module__ == module.__name__
        ]
        assert len(config_classes) >= 1
        assert config_classes[0].name == f"apps.{app_name}"