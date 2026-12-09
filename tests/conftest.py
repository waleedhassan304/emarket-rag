"""Test fixtures for WBS-02 database tests.

Feature: wbs-02-database, Task 6.3: Pytest fixtures.
"""
import pytest
from rest_framework.test import APIClient

from tests.factories import UserFactory


@pytest.fixture
def brand_admin_user(db):
    """Create a brand admin user."""
    return UserFactory(brand_admin=True)


@pytest.fixture
def platform_admin_user(db):
    """Create a platform admin user."""
    return UserFactory(platform_admin=True)


@pytest.fixture
def consumer_user(db):
    """Create a consumer user."""
    return UserFactory(role="consumer")


@pytest.fixture
def authenticated_brand_client(brand_admin_user):
    """API client authenticated as a brand admin."""
    client = APIClient()
    client.force_authenticate(user=brand_admin_user)
    return client


@pytest.fixture
def authenticated_admin_client(platform_admin_user):
    """API client authenticated as a platform admin."""
    client = APIClient()
    client.force_authenticate(user=platform_admin_user)
    return client
