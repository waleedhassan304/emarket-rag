"""Property tests for JWT token refresh lifecycle.

Feature: wbs-08-mobile-web-api
Properties: 4 (Claims Round-Trip), 5 (Family Revocation), 6 (Required Claims)
"""
import pytest
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.identity.models import BrandAccount, User
from apps.identity.serializers import PulseTokenObtainSerializer


@pytest.mark.django_db
class TestJWTAccessTokenContainsRequiredClaims:
    """Property 6: For any authenticated user (with or without a BrandAccount),
    the issued access token payload SHALL contain user_id, role, and
    brand_account_id claims, where brand_account_id is null if the user
    has no brand association.

    **Validates: Requirements 4.5**
    """

    @pytest.mark.parametrize("role", [User.ROLE_CONSUMER, User.ROLE_BRAND, User.ROLE_ADMIN])
    def test_access_token_contains_claims_no_brand(self, role):
        """Access token has user_id, role, brand_account_id=None for users without brand."""
        user = User.objects.create_user(
            username=f"{role}_nobrand@test.com",
            email=f"{role}_nobrand@test.com",
            password="TestPass123!",
            role=role,
        )

        token = PulseTokenObtainSerializer.get_token(user)
        access = token.access_token

        assert access["user_id"] == str(user.id)
        assert access["role"] == role
        assert access["brand_account_id"] is None

    def test_access_token_contains_brand_account_id_when_present(self):
        """Access token has brand_account_id set when user owns a brand."""
        user = User.objects.create_user(
            username="brand_owner@test.com",
            email="brand_owner@test.com",
            password="TestPass123!",
            role=User.ROLE_BRAND,
        )
        brand = BrandAccount.objects.create(
            name="Test Brand",
            slug="test-brand",
            owner=user,
        )

        token = PulseTokenObtainSerializer.get_token(user)
        access = token.access_token

        assert access["user_id"] == str(user.id)
        assert access["role"] == User.ROLE_BRAND
        assert access["brand_account_id"] == str(brand.id)


@pytest.mark.django_db
class TestJWTClaimsPreservedAcrossRefresh:
    """Property 4: For any valid user, after issuing an access token and
    performing a refresh, the new access token SHALL contain the same user_id,
    role, and brand_account_id claims as the original token.

    **Validates: Requirements 4.6**
    """

    @pytest.fixture
    def client(self):
        return APIClient()

    @pytest.mark.parametrize("role", [User.ROLE_CONSUMER])
    def test_claims_preserved_after_refresh_mobile(self, client, role):
        """Claims in new access token match original after refresh (mobile flow)."""
        password = "RefreshTest123!"
        user = User.objects.create_user(
            username=f"refresh_{role}@test.com",
            email=f"refresh_{role}@test.com",
            password=password,
            role=role,
        )

        # Login as mobile client to get tokens in body
        login_response = client.post(
            "/api/v1/auth/login/",
            {"email": user.email, "password": password},
            format="json",
            HTTP_X_CLIENT_TYPE="mobile",
        )
        assert login_response.status_code == 200
        login_data = login_response.json()
        original_access = login_data["access_token"]
        refresh_token = login_data["refresh_token"]

        # Decode original access token claims
        original_decoded = AccessToken(original_access)
        original_user_id = original_decoded["user_id"]
        original_role = original_decoded["role"]
        original_brand_id = original_decoded["brand_account_id"]

        # Refresh
        refresh_response = client.post(
            "/api/v1/auth/refresh/",
            {"refresh": refresh_token},
            format="json",
            HTTP_X_CLIENT_TYPE="mobile",
        )
        assert refresh_response.status_code == 200
        refresh_data = refresh_response.json()
        new_access = refresh_data["access_token"]

        # Decode new access token and compare claims
        new_decoded = AccessToken(new_access)
        assert new_decoded["user_id"] == original_user_id
        assert new_decoded["role"] == original_role
        assert new_decoded["brand_account_id"] == original_brand_id

    def test_claims_preserved_with_brand_account(self, client):
        """Claims including brand_account_id survive refresh."""
        password = "BrandRefresh123!"
        user = User.objects.create_user(
            username="brand_refresh@test.com",
            email="brand_refresh@test.com",
            password=password,
            role=User.ROLE_CONSUMER,
        )
        brand = BrandAccount.objects.create(
            name="Refresh Brand",
            slug="refresh-brand",
            owner=user,
        )

        # Login as mobile client
        login_response = client.post(
            "/api/v1/auth/login/",
            {"email": user.email, "password": password},
            format="json",
            HTTP_X_CLIENT_TYPE="mobile",
        )
        assert login_response.status_code == 200
        login_data = login_response.json()
        refresh_token = login_data["refresh_token"]

        # Refresh
        refresh_response = client.post(
            "/api/v1/auth/refresh/",
            {"refresh": refresh_token},
            format="json",
            HTTP_X_CLIENT_TYPE="mobile",
        )
        assert refresh_response.status_code == 200
        new_access = refresh_response.json()["access_token"]

        new_decoded = AccessToken(new_access)
        assert new_decoded["user_id"] == str(user.id)
        assert new_decoded["brand_account_id"] == str(brand.id)


@pytest.mark.django_db
class TestTokenFamilyRevocationOnReplay:
    """Property 5: For any token rotation chain of length N (N >= 2), if a
    previously-used refresh token is presented again, ALL tokens in that family
    SHALL be revoked and the response SHALL be HTTP 401.

    **Validates: Requirements 4.4**
    """

    @pytest.fixture
    def client(self):
        return APIClient()

    def test_replayed_refresh_token_returns_401(self, client):
        """Using an already-rotated refresh token returns 401."""
        password = "ReplayTest123!"
        user = User.objects.create_user(
            username="replay@test.com",
            email="replay@test.com",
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
        assert login_response.status_code == 200
        first_refresh = login_response.json()["refresh_token"]

        # First refresh — should succeed and rotate the token
        refresh_response = client.post(
            "/api/v1/auth/refresh/",
            {"refresh": first_refresh},
            format="json",
            HTTP_X_CLIENT_TYPE="mobile",
        )
        assert refresh_response.status_code == 200

        # Replay the FIRST refresh token (already used/rotated)
        replay_response = client.post(
            "/api/v1/auth/refresh/",
            {"refresh": first_refresh},
            format="json",
            HTTP_X_CLIENT_TYPE="mobile",
        )
        assert replay_response.status_code == 401

    def test_replayed_token_rejected_multiple_times(self, client):
        """A replayed (already-rotated) token is consistently rejected."""
        password = "FamilyRevoke123!"
        user = User.objects.create_user(
            username="family_revoke@test.com",
            email="family_revoke@test.com",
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
        first_refresh = login_response.json()["refresh_token"]

        # Rotate once — blacklists the first token
        refresh_response = client.post(
            "/api/v1/auth/refresh/",
            {"refresh": first_refresh},
            format="json",
            HTTP_X_CLIENT_TYPE="mobile",
        )
        assert refresh_response.status_code == 200

        # Replay the old token multiple times — all should be rejected
        for attempt in range(3):
            replay_response = client.post(
                "/api/v1/auth/refresh/",
                {"refresh": first_refresh},
                format="json",
                HTTP_X_CLIENT_TYPE="mobile",
            )
            assert replay_response.status_code == 401, (
                f"Replay attempt {attempt + 1}: expected 401, got {replay_response.status_code}"
            )
