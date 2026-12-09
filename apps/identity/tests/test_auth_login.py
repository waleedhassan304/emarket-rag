"""Property tests for login endpoint — MFA gating for brand/admin users.

Feature: wbs-08-mobile-web-api
"""
import pytest
from rest_framework.test import APIClient

from apps.identity.models import User


# Feature: wbs-08-mobile-web-api, Property 7: MFA Required for Brand/Admin Users
@pytest.mark.django_db
class TestMFARequiredForBrandAdminUsers:
    """Property 7: For any user with role 'brand' or 'admin', successful
    credential authentication SHALL return mfa_required=true with an mfa_token
    and SHALL NOT issue access or refresh tokens.

    **Validates: Requirements 6.1**
    """

    @pytest.fixture
    def client(self):
        return APIClient()

    @pytest.mark.parametrize("role", [User.ROLE_BRAND, User.ROLE_ADMIN])
    def test_mfa_required_for_elevated_roles(self, client, role):
        """Brand/admin users get mfa_required=true, no tokens issued."""
        password = "SecurePass123!"
        user = User.objects.create_user(
            username=f"{role}_user@example.com",
            email=f"{role}_user@example.com",
            password=password,
            role=role,
        )

        response = client.post(
            "/api/v1/auth/login/",
            {"email": user.email, "password": password},
            format="json",
        )

        assert response.status_code == 200
        data = response.json()
        assert data["mfa_required"] is True
        assert "mfa_token" in data
        assert len(data["mfa_token"]) > 0
        # Must NOT contain tokens
        assert "access_token" not in data
        assert "refresh_token" not in data

    def test_consumer_does_not_get_mfa_challenge(self, client):
        """Consumer users get tokens directly, no MFA challenge."""
        password = "SecurePass123!"
        user = User.objects.create_user(
            username="consumer@example.com",
            email="consumer@example.com",
            password=password,
            role=User.ROLE_CONSUMER,
        )

        response = client.post(
            "/api/v1/auth/login/",
            {"email": user.email, "password": password},
            format="json",
        )

        assert response.status_code == 200
        data = response.json()
        assert "mfa_required" not in data
        assert "access_token" in data

    @pytest.mark.parametrize("role", [User.ROLE_BRAND, User.ROLE_ADMIN])
    def test_mfa_token_is_signed_and_nonempty(self, client, role):
        """The mfa_token returned for brand/admin is a non-empty signed string."""
        password = "TestPass456!"
        user = User.objects.create_user(
            username=f"{role}_mfa@example.com",
            email=f"{role}_mfa@example.com",
            password=password,
            role=role,
        )

        response = client.post(
            "/api/v1/auth/login/",
            {"email": user.email, "password": password},
            format="json",
        )

        data = response.json()
        mfa_token = data["mfa_token"]
        # Django TimestampSigner produces tokens with ':' separator
        assert ":" in mfa_token

    @pytest.mark.parametrize("role", [User.ROLE_BRAND, User.ROLE_ADMIN])
    def test_invalid_credentials_no_mfa_challenge(self, client, role):
        """Invalid credentials return 401, not an MFA challenge."""
        password = "RealPass789!"
        User.objects.create_user(
            username=f"{role}_invalid@example.com",
            email=f"{role}_invalid@example.com",
            password=password,
            role=role,
        )

        response = client.post(
            "/api/v1/auth/login/",
            {"email": f"{role}_invalid@example.com", "password": "WrongPassword"},
            format="json",
        )

        assert response.status_code == 401
        data = response.json()
        assert "mfa_required" not in data
        assert "mfa_token" not in data
