"""Root conftest.py with test fixtures and hypothesis profiles."""
import os

import django
import pytest
from hypothesis import HealthCheck, settings

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pulse.settings.testing")

# Hypothesis profiles
settings.register_profile("dev", max_examples=10, suppress_health_check=[HealthCheck.too_slow])
settings.register_profile("ci", max_examples=200)
settings.load_profile("dev")


@pytest.fixture
def api_client():
    """DRF API client fixture."""
    from rest_framework.test import APIClient

    return APIClient()


@pytest.fixture
def authenticated_user(db):
    """Create and return an authenticated user."""
    from apps.identity.models import User

    user = User.objects.create_user(email="test@example.com", password="testpass123", role="consumer")
    return user


@pytest.fixture
def brand_account(db):
    """Create and return a brand user."""
    from apps.identity.models import User

    user = User.objects.create_user(email="brand@example.com", password="testpass123", role="brand")
    return user


@pytest.fixture
def consumer_profile(db):
    """Create and return a consumer user."""
    from apps.identity.models import User

    user = User.objects.create_user(email="consumer@example.com", password="testpass123", role="consumer")
    return user