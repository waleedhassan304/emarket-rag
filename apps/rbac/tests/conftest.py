"""RBAC test fixtures."""
import pytest
from django.contrib.auth.models import Group

from apps.rbac.constants import ROLE_HIERARCHY
from apps.rbac.tests.factories import BrandAccountFactory, UserFactory, UserOrganizationRoleFactory


@pytest.fixture
def brand_account(db):
    """Create a brand account."""
    return BrandAccountFactory()


@pytest.fixture
def consumer_user(db):
    """Create a consumer user with the consumer group."""
    user = UserFactory(role="consumer")
    group, _ = Group.objects.get_or_create(name="consumer")
    user.groups.add(group)
    return user


@pytest.fixture
def brand_admin_user(db, brand_account):
    """Create a brand_admin user scoped to brand_account."""
    user = UserFactory(role="brand")
    group, _ = Group.objects.get_or_create(name="brand_admin")
    user.groups.add(group)
    UserOrganizationRoleFactory(user=user, group=group, brand_account=brand_account)
    return user


@pytest.fixture
def brand_owner_user(db, brand_account):
    """Create a brand_owner user scoped to brand_account."""
    user = UserFactory(role="brand")
    group, _ = Group.objects.get_or_create(name="brand_owner")
    user.groups.add(group)
    UserOrganizationRoleFactory(user=user, group=group, brand_account=brand_account)
    return user


@pytest.fixture
def platform_admin_user(db):
    """Create a platform_admin user (global role, no brand_account scope)."""
    user = UserFactory(role="admin")
    group, _ = Group.objects.get_or_create(name="platform_admin")
    user.groups.add(group)
    UserOrganizationRoleFactory(user=user, group=group, brand_account=None)
    return user
