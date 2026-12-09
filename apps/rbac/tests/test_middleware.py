"""Tests for RBACMiddleware."""
import pytest
from django.contrib.auth.models import Group
from django.test import RequestFactory

from apps.identity.models import BrandAccount, User
from apps.rbac.middleware import RBACMiddleware


@pytest.mark.django_db
class TestRBACMiddleware:
    """Test RBACMiddleware request enrichment."""

    def setup_method(self):
        self.factory = RequestFactory()
        self.middleware = RBACMiddleware(get_response=lambda r: r)

    def test_unauthenticated_request_gets_empty_roles(self):
        """Unauthenticated requests get empty user_roles and None brand_account."""
        from django.contrib.auth.models import AnonymousUser

        request = self.factory.get("/")
        request.user = AnonymousUser()
        self.middleware.process_request(request)

        assert request.user_roles == set()
        assert request.brand_account is None

    def test_authenticated_user_gets_roles(self):
        """Authenticated user gets their group names in user_roles."""
        user = User.objects.create_user(email="mw@test.com", password="pass123")
        group, _ = Group.objects.get_or_create(name="brand_admin")
        user.groups.add(group)

        request = self.factory.get("/")
        request.user = user
        request.auth = None
        self.middleware.process_request(request)

        assert "brand_admin" in request.user_roles

    def test_brand_account_resolved_from_header(self):
        """Brand account resolved from X-Brand-Account-ID header."""
        user = User.objects.create_user(email="mw2@test.com", password="pass123")
        brand = BrandAccount.objects.create(name="Test Brand", slug="test-brand", owner=user)

        request = self.factory.get("/", HTTP_X_BRAND_ACCOUNT_ID=str(brand.id))
        request.user = user
        request.auth = None
        self.middleware.process_request(request)

        assert request.brand_account == brand

    def test_invalid_brand_account_id_returns_none(self):
        """Invalid brand_account_id sets brand_account to None."""
        user = User.objects.create_user(email="mw3@test.com", password="pass123")

        request = self.factory.get("/", HTTP_X_BRAND_ACCOUNT_ID="invalid-uuid")
        request.user = user
        request.auth = None
        self.middleware.process_request(request)

        assert request.brand_account is None
