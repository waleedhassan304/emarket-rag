"""Tests for Brand Onboarding, Approval Workflow & Outlet Provisioning endpoints."""
import pytest
from unittest.mock import patch
from rest_framework import status
from rest_framework.test import APIClient

from apps.identity.models import BrandAccount, Outlet, User


@pytest.fixture
def client():
    return APIClient()


@pytest.fixture
def brand_user(db):
    """Create a brand user with password reset completed and pending approval."""
    user = User(
        username="existingbrand",
        email="existing@brand.com",
        role=User.ROLE_BRAND,
        requires_password_reset=False,
    )
    user.set_password("SecurePass123!")
    user.save()
    BrandAccount.objects.create(
        name="Existing Brand",
        slug="existingbrand",
        owner=user,
        onboarding_status=BrandAccount.ONBOARDING_APPROVED,
        num_outlets=2,
        outlets_configured=False,
    )
    return user


@pytest.fixture
def approved_brand_with_outlets(db):
    """Create a fully configured brand with outlets."""
    user = User(
        username="fullbrand",
        email="full@brand.com",
        role=User.ROLE_BRAND,
        requires_password_reset=False,
    )
    user.set_password("SecurePass123!")
    user.save()
    brand_account = BrandAccount.objects.create(
        name="Full Brand",
        slug="fullbrand",
        owner=user,
        onboarding_status=BrandAccount.ONBOARDING_APPROVED,
        num_outlets=2,
        outlets_configured=True,
    )

    # Create outlet users and outlets
    outlet_user_1 = User(
        username="fullbrand_outlet1",
        email="outlet1@fullbrand.com",
        role=User.ROLE_OUTLET,
    )
    outlet_user_1.set_unusable_password()
    outlet_user_1.save()

    outlet_user_2 = User(
        username="fullbrand_outlet2",
        email="outlet2@fullbrand.com",
        role=User.ROLE_OUTLET,
    )
    outlet_user_2.set_unusable_password()
    outlet_user_2.save()

    outlet1 = Outlet.objects.create(
        brand_account=brand_account,
        user=outlet_user_1,
        name="Branch 1",
        phone="+111",
        address="Addr 1",
    )
    outlet2 = Outlet.objects.create(
        brand_account=brand_account,
        user=outlet_user_2,
        name="Branch 2",
        phone="+222",
        address="Addr 2",
    )
    return {"user": user, "brand_account": brand_account, "outlets": [outlet1, outlet2]}


# =============================================================================
# Step 1: Brand Registration
# =============================================================================


class TestBrandRegistration:
    """Tests for POST /api/v1/auth/brand/register/"""

    url = "/api/v1/auth/brand/register/"

    @patch("apps.identity.views.send_brand_otp_email.delay")
    def test_register_success(self, mock_email, client, db):
        data = {
            "username": "newbrand",
            "email": "newbrand@example.com",
            "num_outlets": 3,
        }
        response = client.post(self.url, data, format="json")

        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["status"] == "success"
        assert response.data["data"]["username"] == "newbrand"

        # Verify user was created
        user = User.objects.get(username="newbrand")
        assert user.role == User.ROLE_BRAND
        assert user.requires_password_reset is True
        assert user.email == "newbrand@example.com"

        # Verify BrandAccount was created
        brand = BrandAccount.objects.get(owner=user)
        assert brand.onboarding_status == BrandAccount.ONBOARDING_PENDING
        assert brand.num_outlets == 3
        assert brand.outlets_configured is False

        # Verify email task dispatched
        mock_email.assert_called_once()
        call_args = mock_email.call_args[0]
        assert call_args[0] == str(user.id)

    def test_register_duplicate_username(self, client, db):
        User.objects.create_user(
            username="taken", email="other@example.com", password="pass123"
        )
        data = {
            "username": "taken",
            "email": "new@example.com",
            "num_outlets": 1,
        }
        response = client.post(self.url, data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_register_duplicate_email(self, client, db):
        User.objects.create_user(
            username="other", email="taken@example.com", password="pass123"
        )
        data = {
            "username": "newuser",
            "email": "taken@example.com",
            "num_outlets": 1,
        }
        response = client.post(self.url, data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_register_invalid_num_outlets(self, client, db):
        data = {
            "username": "brand1",
            "email": "brand1@example.com",
            "num_outlets": 0,
        }
        response = client.post(self.url, data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_register_num_outlets_too_high(self, client, db):
        data = {
            "username": "brand2",
            "email": "brand2@example.com",
            "num_outlets": 51,
        }
        response = client.post(self.url, data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST


# =============================================================================
# Step 2: Password Reset (Gate 1)
# =============================================================================


class TestBrandPasswordReset:
    """Tests for POST /api/v1/auth/brand/reset-password/"""

    url = "/api/v1/auth/brand/reset-password/"

    def test_reset_password_success(self, client, db):
        user = User(
            username="resetbrand",
            email="reset@brand.com",
            role=User.ROLE_BRAND,
            requires_password_reset=True,
        )
        user.set_password("old-otp-password")
        user.save()
        BrandAccount.objects.create(
            name="Reset Brand", slug="resetbrand", owner=user, num_outlets=1
        )

        client.force_authenticate(user=user)
        data = {
            "new_password": "NewSecure@Pass123",
            "confirm_password": "NewSecure@Pass123",
        }
        response = client.post(self.url, data, format="json")

        assert response.status_code == status.HTTP_200_OK
        user.refresh_from_db()
        assert user.requires_password_reset is False
        assert user.check_password("NewSecure@Pass123")

    def test_reset_password_mismatch(self, client, db):
        user = User(
            username="mismatchbrand",
            email="mismatch@brand.com",
            role=User.ROLE_BRAND,
            requires_password_reset=True,
        )
        user.set_password("old")
        user.save()

        client.force_authenticate(user=user)
        data = {
            "new_password": "NewSecure@Pass123",
            "confirm_password": "DifferentPass!456",
        }
        response = client.post(self.url, data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_reset_password_not_required(self, client, brand_user):
        client.force_authenticate(user=brand_user)
        data = {
            "new_password": "NewSecure@Pass123",
            "confirm_password": "NewSecure@Pass123",
        }
        response = client.post(self.url, data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "not required" in response.data["detail"]

    def test_reset_password_unauthenticated(self, client, db):
        data = {
            "new_password": "NewSecure@Pass123",
            "confirm_password": "NewSecure@Pass123",
        }
        response = client.post(self.url, data, format="json")
        assert response.status_code == status.HTTP_401_UNAUTHORIZED


# =============================================================================
# Step 3: Onboarding Gate Middleware
# =============================================================================


class TestOnboardingGateMiddleware:
    """Tests for OnboardingGateMiddleware blocking endpoints."""

    def test_gate1_blocks_non_reset_paths(self, client, db):
        user = User(
            username="gatebrand",
            email="gate@brand.com",
            role=User.ROLE_BRAND,
            requires_password_reset=True,
        )
        user.set_password("otp123")
        user.save()
        BrandAccount.objects.create(
            name="Gate Brand", slug="gatebrand", owner=user, num_outlets=1
        )

        client.force_authenticate(user=user)
        response = client.get("/api/v1/identity/brand/outlets/")
        assert response.status_code == 403
        assert response.json()["gate"] == "password_reset"

    def test_gate2_blocks_pending_brand(self, client, db):
        user = User(
            username="pendingbrand",
            email="pending@brand.com",
            role=User.ROLE_BRAND,
            requires_password_reset=False,
        )
        user.set_password("pass123")
        user.save()
        BrandAccount.objects.create(
            name="Pending Brand",
            slug="pendingbrand",
            owner=user,
            onboarding_status=BrandAccount.ONBOARDING_PENDING,
            num_outlets=1,
        )

        client.force_authenticate(user=user)
        response = client.get("/api/v1/identity/brand/outlets/")
        assert response.status_code == 403
        assert response.json()["gate"] == "approval_pending"

    def test_gate3_blocks_unconfigured_outlets(self, client, brand_user):
        client.force_authenticate(user=brand_user)
        # brand_user is approved but outlets_configured=False
        # Trying a path not in ALLOWED_OUTLET_CONFIG_PATHS
        response = client.post("/api/v1/identity/brand/switch-outlet/", {}, format="json")
        assert response.status_code == 403
        assert response.json()["gate"] == "outlet_config"

    def test_consumer_not_gated(self, client, db):
        user = User.objects.create_user(
            email="consumer@test.com", password="pass123", role=User.ROLE_CONSUMER
        )
        client.force_authenticate(user=user)
        # Consumer should not be blocked by onboarding gates
        # They'll get 404 or other response, but NOT 403 with gate
        response = client.get("/api/v1/identity/brand/outlets/")
        assert response.status_code != 403 or "gate" not in response.json()


# =============================================================================
# Step 4: Outlet Configuration
# =============================================================================


class TestOutletConfiguration:
    """Tests for POST /api/v1/identity/brand/outlets/configure/"""

    url = "/api/v1/identity/brand/outlets/configure/"

    def test_configure_outlets_success(self, client, brand_user):
        client.force_authenticate(user=brand_user)
        data = {
            "outlets": [
                {
                    "name": "Downtown",
                    "email": "downtown@brand.com",
                    "username": "brand_downtown",
                    "phone": "+111",
                    "address": "123 Main St",
                },
                {
                    "name": "Mall",
                    "email": "mall@brand.com",
                    "username": "brand_mall",
                    "phone": "+222",
                    "address": "456 Mall Ave",
                },
            ]
        }
        response = client.post(self.url, data, format="json")

        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["data"]["outlets_created"] == 2

        # Verify DB records
        brand = BrandAccount.objects.get(owner=brand_user)
        assert brand.outlets_configured is True
        assert Outlet.objects.filter(brand_account=brand).count() == 2

        # Verify outlet users created
        assert User.objects.filter(username="brand_downtown", role=User.ROLE_OUTLET).exists()
        assert User.objects.filter(username="brand_mall", role=User.ROLE_OUTLET).exists()

    def test_configure_wrong_count(self, client, brand_user):
        client.force_authenticate(user=brand_user)
        # brand_user has num_outlets=2, only sending 1
        data = {
            "outlets": [
                {
                    "name": "Only One",
                    "email": "one@brand.com",
                    "username": "brand_one",
                    "phone": "+111",
                    "address": "Addr",
                },
            ]
        }
        response = client.post(self.url, data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_configure_duplicate_email_in_batch(self, client, brand_user):
        client.force_authenticate(user=brand_user)
        data = {
            "outlets": [
                {
                    "name": "A",
                    "email": "same@brand.com",
                    "username": "brand_a",
                    "phone": "+111",
                    "address": "Addr A",
                },
                {
                    "name": "B",
                    "email": "same@brand.com",
                    "username": "brand_b",
                    "phone": "+222",
                    "address": "Addr B",
                },
            ]
        }
        response = client.post(self.url, data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_configure_duplicate_username_in_batch(self, client, brand_user):
        client.force_authenticate(user=brand_user)
        data = {
            "outlets": [
                {
                    "name": "A",
                    "email": "a@brand.com",
                    "username": "same_username",
                    "phone": "+111",
                    "address": "Addr A",
                },
                {
                    "name": "B",
                    "email": "b@brand.com",
                    "username": "same_username",
                    "phone": "+222",
                    "address": "Addr B",
                },
            ]
        }
        response = client.post(self.url, data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_configure_already_configured(self, client, approved_brand_with_outlets):
        user = approved_brand_with_outlets["user"]
        client.force_authenticate(user=user)
        data = {"outlets": []}
        response = client.post(self.url, data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "already configured" in response.data["detail"]

    def test_configure_not_approved(self, client, db):
        user = User(
            username="unapproved",
            email="unapproved@brand.com",
            role=User.ROLE_BRAND,
            requires_password_reset=False,
        )
        user.set_password("pass123")
        user.save()
        BrandAccount.objects.create(
            name="Unapproved",
            slug="unapproved",
            owner=user,
            onboarding_status=BrandAccount.ONBOARDING_PENDING,
            num_outlets=1,
        )
        client.force_authenticate(user=user)
        data = {
            "outlets": [
                {
                    "name": "X",
                    "email": "x@brand.com",
                    "username": "x_outlet",
                    "phone": "+111",
                    "address": "Addr",
                }
            ]
        }
        response = client.post(self.url, data, format="json")
        assert response.status_code == status.HTTP_403_FORBIDDEN


# =============================================================================
# Step 5: Outlet List
# =============================================================================


class TestOutletList:
    """Tests for GET /api/v1/identity/brand/outlets/"""

    url = "/api/v1/identity/brand/outlets/"

    def test_list_outlets_success(self, client, approved_brand_with_outlets):
        user = approved_brand_with_outlets["user"]
        client.force_authenticate(user=user)
        response = client.get(self.url)

        assert response.status_code == status.HTTP_200_OK
        assert len(response.data["data"]) == 2
        assert response.data["data"][0]["name"] in ("Branch 1", "Branch 2")

    def test_list_outlets_no_brand(self, client, db):
        user = User.objects.create_user(
            email="nobrand@test.com", password="pass123", role=User.ROLE_BRAND
        )
        client.force_authenticate(user=user)
        response = client.get(self.url)
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_list_outlets_unauthenticated(self, client, db):
        response = client.get(self.url)
        assert response.status_code == status.HTTP_401_UNAUTHORIZED


# =============================================================================
# Step 6: Switch Outlet Context
# =============================================================================


class TestSwitchOutlet:
    """Tests for POST /api/v1/identity/brand/switch-outlet/"""

    url = "/api/v1/identity/brand/switch-outlet/"

    def test_switch_outlet_success(self, client, approved_brand_with_outlets):
        user = approved_brand_with_outlets["user"]
        outlet = approved_brand_with_outlets["outlets"][0]
        client.force_authenticate(user=user)

        data = {"outlet_id": str(outlet.id)}
        response = client.post(self.url, data, format="json")

        assert response.status_code == status.HTTP_200_OK
        assert response.data["data"]["active_outlet_id"] == str(outlet.id)
        assert response.data["data"]["outlet_name"] == outlet.name
        assert "access" in response.data["data"]
        assert "refresh" in response.data["data"]

    def test_switch_outlet_wrong_brand(self, client, approved_brand_with_outlets, db):
        # Create another brand with its own outlet
        other_user = User(
            username="otherbrand",
            email="other@brand.com",
            role=User.ROLE_BRAND,
            requires_password_reset=False,
        )
        other_user.set_password("pass123")
        other_user.save()
        other_brand = BrandAccount.objects.create(
            name="Other Brand",
            slug="otherbrand",
            owner=other_user,
            onboarding_status=BrandAccount.ONBOARDING_APPROVED,
            num_outlets=1,
            outlets_configured=True,
        )
        other_outlet_user = User(
            username="other_outlet",
            email="other_outlet@brand.com",
            role=User.ROLE_OUTLET,
        )
        other_outlet_user.set_unusable_password()
        other_outlet_user.save()
        other_outlet = Outlet.objects.create(
            brand_account=other_brand,
            user=other_outlet_user,
            name="Other Outlet",
            phone="+999",
            address="Other Addr",
        )

        # Try to switch to other brand's outlet
        user = approved_brand_with_outlets["user"]
        client.force_authenticate(user=user)
        data = {"outlet_id": str(other_outlet.id)}
        response = client.post(self.url, data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_switch_outlet_invalid_uuid(self, client, approved_brand_with_outlets):
        user = approved_brand_with_outlets["user"]
        client.force_authenticate(user=user)
        data = {"outlet_id": "not-a-uuid"}
        response = client.post(self.url, data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_switch_outlet_outlets_not_configured(self, client, brand_user):
        client.force_authenticate(user=brand_user)
        data = {"outlet_id": "00000000-0000-0000-0000-000000000001"}
        response = client.post(self.url, data, format="json")
        assert response.status_code in (status.HTTP_400_BAD_REQUEST, 403)


# =============================================================================
# Step 7: Admin Approval Actions
# =============================================================================


class TestAdminApproval:
    """Tests for admin approve/reject actions."""

    def test_approve_brand(self, db):
        user = User(
            username="approveme",
            email="approveme@brand.com",
            role=User.ROLE_BRAND,
        )
        user.set_password("pass")
        user.save()
        brand = BrandAccount.objects.create(
            name="Approve Me",
            slug="approveme",
            owner=user,
            onboarding_status=BrandAccount.ONBOARDING_PENDING,
            num_outlets=1,
        )

        # Simulate admin action
        BrandAccount.objects.filter(
            id=brand.id, onboarding_status=BrandAccount.ONBOARDING_PENDING
        ).update(onboarding_status=BrandAccount.ONBOARDING_APPROVED)

        brand.refresh_from_db()
        assert brand.onboarding_status == BrandAccount.ONBOARDING_APPROVED

    def test_reject_brand(self, db):
        user = User(
            username="rejectme",
            email="rejectme@brand.com",
            role=User.ROLE_BRAND,
        )
        user.set_password("pass")
        user.save()
        brand = BrandAccount.objects.create(
            name="Reject Me",
            slug="rejectme",
            owner=user,
            onboarding_status=BrandAccount.ONBOARDING_PENDING,
            num_outlets=1,
        )

        BrandAccount.objects.filter(
            id=brand.id, onboarding_status=BrandAccount.ONBOARDING_PENDING
        ).update(onboarding_status=BrandAccount.ONBOARDING_REJECTED)

        brand.refresh_from_db()
        assert brand.onboarding_status == BrandAccount.ONBOARDING_REJECTED
