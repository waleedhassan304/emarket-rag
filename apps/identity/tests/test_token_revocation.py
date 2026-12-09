"""Property tests for token revocation on security events.

Feature: wbs-08-mobile-web-api
Properties: 13 (Token Revocation on Security Events), 14 (Revoked Token Rejection Idempotent)
"""
import pytest
from rest_framework.test import APIClient
from rest_framework_simplejwt.token_blacklist.models import (
    BlacklistedToken,
    OutstandingToken,
)

from apps.identity.models import TrustedDevice, User
from apps.identity.serializers import PulseTokenObtainSerializer


@pytest.mark.django_db
class TestTokenRevocationOnSecurityEvents:
    """Property 13: For any user with active refresh tokens and trusted devices,
    when a password change or permission downgrade occurs, ALL active refresh
    tokens and Device_Trust_Tokens for that user SHALL be revoked.

    **Validates: Requirements 9.2, 9.3**
    """

    def test_password_change_revokes_all_refresh_tokens(self):
        """Password change blacklists all outstanding refresh tokens."""
        user = User.objects.create_user(
            username="pwd_change@test.com",
            email="pwd_change@test.com",
            password="OldPass123!",
            role=User.ROLE_CONSUMER,
        )

        # Issue multiple refresh tokens
        for _ in range(3):
            PulseTokenObtainSerializer.get_token(user)

        # Verify outstanding tokens exist
        outstanding_before = OutstandingToken.objects.filter(user=user).count()
        assert outstanding_before >= 3

        # Change password (triggers signal)
        user.set_password("NewPass456!")
        user.save()

        # All outstanding tokens should be blacklisted
        blacklisted_count = BlacklistedToken.objects.filter(
            token__user=user
        ).count()
        assert blacklisted_count == outstanding_before

    def test_password_change_deactivates_trusted_devices(self):
        """Password change deactivates all trusted devices."""
        user = User.objects.create_user(
            username="pwd_device@test.com",
            email="pwd_device@test.com",
            password="OldPass123!",
            role=User.ROLE_BRAND,
        )

        # Create trusted devices
        for i in range(3):
            TrustedDevice.objects.create(
                user=user,
                device_id=f"device-{i}",
                public_key=f"-----BEGIN PUBLIC KEY-----\nkey{i}\n-----END PUBLIC KEY-----",
                key_fingerprint=f"abcdef{i:058d}",
                device_name=f"Test Device {i}",
                is_active=True,
            )

        active_before = TrustedDevice.objects.filter(user=user, is_active=True).count()
        assert active_before == 3

        # Change password
        user.set_password("NewPass789!")
        user.save()

        # All trusted devices should be deactivated
        active_after = TrustedDevice.objects.filter(user=user, is_active=True).count()
        assert active_after == 0

    def test_new_user_creation_does_not_trigger_revocation(self):
        """Creating a new user does not trigger token revocation logic."""
        # This should not raise any errors
        user = User.objects.create_user(
            username="new_user@test.com",
            email="new_user@test.com",
            password="NewUser123!",
            role=User.ROLE_CONSUMER,
        )

        # No outstanding tokens or blacklisted tokens for new user
        outstanding = OutstandingToken.objects.filter(user=user).count()
        blacklisted = BlacklistedToken.objects.filter(token__user=user).count()
        assert outstanding == 0
        assert blacklisted == 0


@pytest.mark.django_db
class TestRevokedTokenRejectionIdempotent:
    """Property 14: For any revoked refresh token, presenting it for refresh
    N times (N >= 1) SHALL always return HTTP 401 with a structured error
    response. The response SHALL be identical regardless of how many times
    the attempt is repeated.

    **Validates: Requirements 9.5**
    """

    @pytest.fixture
    def client(self):
        return APIClient()

    def test_revoked_token_always_returns_401(self, client):
        """A revoked token returns 401 on every attempt."""
        password = "RevokeTest123!"
        user = User.objects.create_user(
            username="revoke_idempotent@test.com",
            email="revoke_idempotent@test.com",
            password=password,
            role=User.ROLE_CONSUMER,
        )

        # Login and get refresh token
        login_response = client.post(
            "/api/v1/auth/login/",
            {"email": user.email, "password": password},
            format="json",
            HTTP_X_CLIENT_TYPE="mobile",
        )
        assert login_response.status_code == 200
        refresh_token = login_response.json()["refresh_token"]

        # Logout to blacklist the token
        client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {login_response.json()['access_token']}"
        )
        logout_response = client.post(
            "/api/v1/auth/logout/",
            {"refresh_token": refresh_token},
            format="json",
            HTTP_X_CLIENT_TYPE="mobile",
        )
        assert logout_response.status_code == 200

        # Attempt to use the revoked token multiple times
        client.credentials()  # Clear auth header
        for attempt in range(5):
            refresh_response = client.post(
                "/api/v1/auth/refresh/",
                {"refresh": refresh_token},
                format="json",
                HTTP_X_CLIENT_TYPE="mobile",
            )
            assert refresh_response.status_code == 401, (
                f"Attempt {attempt + 1}: expected 401, got {refresh_response.status_code}"
            )

    @pytest.mark.parametrize("num_attempts", [1, 3, 5])
    def test_revoked_token_response_consistent(self, client, num_attempts):
        """Response body is consistent across repeated revoked token attempts."""
        password = "ConsistentTest123!"
        user = User.objects.create_user(
            username=f"consistent_{num_attempts}@test.com",
            email=f"consistent_{num_attempts}@test.com",
            password=password,
            role=User.ROLE_CONSUMER,
        )

        # Login
        login_response = client.post(
            "/api/v1/auth/login/",
            {"email": user.email, "password": password},
            format="json",
            HTTP_X_CLIENT_TYPE="mobile",
        )
        refresh_token = login_response.json()["refresh_token"]

        # Blacklist by logging out
        client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {login_response.json()['access_token']}"
        )
        client.post(
            "/api/v1/auth/logout/",
            {"refresh_token": refresh_token},
            format="json",
            HTTP_X_CLIENT_TYPE="mobile",
        )

        # Collect responses
        client.credentials()
        responses = []
        for _ in range(num_attempts):
            resp = client.post(
                "/api/v1/auth/refresh/",
                {"refresh": refresh_token},
                format="json",
                HTTP_X_CLIENT_TYPE="mobile",
            )
            responses.append(resp)

        # All should be 401
        for resp in responses:
            assert resp.status_code == 401

        # All response bodies should be the same
        first_body = responses[0].json()
        for resp in responses[1:]:
            assert resp.json() == first_body
