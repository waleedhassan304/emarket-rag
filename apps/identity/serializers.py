"""Identity serializers for JWT authentication and MFA.

Feature: wbs-08-mobile-web-api
"""
from rest_framework import serializers
from rest_framework_simplejwt.serializers import (
    TokenObtainPairSerializer,
    TokenRefreshSerializer,
)

from apps.identity.models import User


class PulseTokenObtainSerializer(TokenObtainPairSerializer):
    """Custom token serializer that adds user claims to the access token.

    Adds user_id, role, and brand_account_id claims to the JWT access token
    payload for use by API consumers without additional DB lookups.
    """

    @classmethod
    def get_token(cls, user, active_outlet_id=None):
        token = super().get_token(user)

        # Custom claims
        token["user_id"] = str(user.id)
        token["role"] = user.role
        # brand_account_id from owned_brands relation if available
        brand = user.owned_brands.first()
        token["brand_account_id"] = str(brand.id) if brand else None

        # Outlet context claim (set during context switch)
        if active_outlet_id:
            token["active_outlet_id"] = str(active_outlet_id)

        return token


class PulseTokenRefreshSerializer(TokenRefreshSerializer):
    """Platform-aware refresh token serializer.

    Reads refresh token from cookie (web) or request body (mobile)
    based on X-Client-Type header.
    """

    refresh = serializers.CharField(required=False, allow_blank=True)

    def validate(self, attrs):
        request = self.context.get("request")

        if request:
            client_type = request.headers.get("X-Client-Type", "web").lower()
            if client_type not in ("web", "mobile"):
                client_type = "web"

            if client_type == "web":
                # Read refresh token from cookie
                refresh_token = request.COOKIES.get("refresh_token", "")
                if not refresh_token:
                    raise serializers.ValidationError(
                        {"detail": "Refresh token not found in cookie."}
                    )
                attrs["refresh"] = refresh_token
            else:
                # Mobile: token must be in request body
                if not attrs.get("refresh"):
                    raise serializers.ValidationError(
                        {"refresh": "This field is required for mobile clients."}
                    )

        return super().validate(attrs)


class LoginSerializer(serializers.Serializer):
    """Serializer for login credential validation."""

    email = serializers.EmailField(required=True)
    password = serializers.CharField(
        required=True,
        write_only=True,
        style={"input_type": "password"},
    )


class MFAEnrollSerializer(serializers.Serializer):
    """Read-only serializer that returns TOTP provisioning URI and backup codes."""

    provisioning_uri = serializers.CharField(read_only=True)
    backup_codes = serializers.ListField(
        child=serializers.CharField(),
        read_only=True,
    )


class MFAVerifySerializer(serializers.Serializer):
    """Validates MFA token and verification code."""

    mfa_token = serializers.CharField(required=True)
    code = serializers.CharField(required=True, min_length=6, max_length=8)


class DeviceTrustSerializer(serializers.Serializer):
    """Validates device attestation payload for trusted device registration."""

    device_id = serializers.CharField(required=True, max_length=255)
    public_key = serializers.CharField(required=True)
    device_name = serializers.CharField(required=True, max_length=255)


class DeviceRegisterSerializer(serializers.Serializer):
    """Validates FCM device registration fields."""

    device_id = serializers.CharField(required=True, max_length=255)
    fcm_token = serializers.CharField(required=True, max_length=4096)
    device_type = serializers.ChoiceField(
        required=True,
        choices=[("ios", "iOS"), ("android", "Android")],
    )


# =============================================================================
# Brand Onboarding Serializers
# =============================================================================


class BrandRegisterSerializer(serializers.Serializer):
    """Validates brand registration payload."""

    username = serializers.CharField(required=True, max_length=150)
    email = serializers.EmailField(required=True)
    num_outlets = serializers.IntegerField(required=True, min_value=1, max_value=50)

    def validate_username(self, value):
        if User.objects.filter(username=value).exists():
            raise serializers.ValidationError("A user with this username already exists.")
        return value

    def validate_email(self, value):
        if User.objects.filter(email=value).exists():
            raise serializers.ValidationError("A user with this email already exists.")
        return value


class BrandResetPasswordSerializer(serializers.Serializer):
    """Validates brand owner password reset."""

    new_password = serializers.CharField(required=True, write_only=True, min_length=8)
    confirm_password = serializers.CharField(required=True, write_only=True)

    def validate(self, attrs):
        if attrs["new_password"] != attrs["confirm_password"]:
            raise serializers.ValidationError({"confirm_password": "Passwords do not match."})

        # Run Django password validators
        from django.contrib.auth.password_validation import validate_password

        user = self.context.get("user")
        validate_password(attrs["new_password"], user=user)
        return attrs


class OutletItemSerializer(serializers.Serializer):
    """Validates a single outlet configuration."""

    name = serializers.CharField(required=True, max_length=255)
    email = serializers.EmailField(required=True)
    username = serializers.CharField(required=True, max_length=150)
    phone = serializers.CharField(required=True, max_length=20)
    address = serializers.CharField(required=True)
    operating_hours = serializers.JSONField(required=False, default=None)
    tax_id = serializers.CharField(required=False, max_length=100, default=None, allow_null=True)
    registration_id = serializers.CharField(required=False, max_length=100, default=None, allow_null=True)

    def validate_email(self, value):
        if User.objects.filter(email=value).exists():
            raise serializers.ValidationError("A user with this email already exists.")
        return value

    def validate_username(self, value):
        if User.objects.filter(username=value).exists():
            raise serializers.ValidationError("A user with this username already exists.")
        return value


class OutletConfigureSerializer(serializers.Serializer):
    """Validates batch outlet configuration."""

    outlets = OutletItemSerializer(many=True)

    def validate_outlets(self, value):
        expected_count = self.context.get("num_outlets")
        if expected_count and len(value) != expected_count:
            raise serializers.ValidationError(
                f"Expected {expected_count} outlets, got {len(value)}."
            )
        if len(value) > 50:
            raise serializers.ValidationError("Maximum 50 outlets per request.")

        # Check for duplicates within the batch
        emails = [o["email"] for o in value]
        usernames = [o["username"] for o in value]
        if len(emails) != len(set(emails)):
            raise serializers.ValidationError("Duplicate emails within the batch.")
        if len(usernames) != len(set(usernames)):
            raise serializers.ValidationError("Duplicate usernames within the batch.")

        return value


class OutletListSerializer(serializers.Serializer):
    """Read-only serializer for outlet listing."""

    id = serializers.UUIDField(read_only=True)
    name = serializers.CharField(read_only=True)
    email = serializers.SerializerMethodField()
    username = serializers.SerializerMethodField()
    phone = serializers.CharField(read_only=True)
    address = serializers.CharField(read_only=True)

    def get_email(self, obj):
        return obj.user.email if obj.user else None

    def get_username(self, obj):
        return obj.user.username if obj.user else None


class SwitchOutletSerializer(serializers.Serializer):
    """Validates outlet context switch."""

    outlet_id = serializers.UUIDField(required=True)

    def validate_outlet_id(self, value):
        from apps.identity.models import Outlet

        brand_account = self.context.get("brand_account")
        if not brand_account:
            raise serializers.ValidationError("No brand account found.")

        if not Outlet.objects.filter(id=value, brand_account=brand_account).exists():
            raise serializers.ValidationError("Outlet does not belong to your brand.")
        return value
