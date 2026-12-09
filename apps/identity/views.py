"""Identity views for JWT authentication, MFA, and device trust.

Feature: wbs-08-mobile-web-api
"""
import hashlib
import logging

from django.contrib.auth import authenticate
from django.core.signing import BadSignature, SignatureExpired, TimestampSigner
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.identity.models import TOTPDevice, TrustedDevice, User
from apps.identity.serializers import (
    DeviceTrustSerializer,
    LoginSerializer,
    MFAVerifySerializer,
)
from apps.identity.services.brute_force import BruteForceGuard
from apps.identity.services.mfa import TOTPService
from apps.identity.services.token_delivery import TokenDelivery

logger = logging.getLogger("pulse.auth")

# MFA token signer — short-lived (5min) signed token containing user_id
MFA_TOKEN_MAX_AGE = 300  # 5 minutes


def _get_client_ip(request) -> str:
    """Extract client IP from request, respecting X-Forwarded-For."""
    xff = request.META.get("HTTP_X_FORWARDED_FOR")
    if xff:
        return xff.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR", "127.0.0.1")


def _create_mfa_token(user_id: str) -> str:
    """Create a short-lived signed token for MFA verification."""
    signer = TimestampSigner()
    return signer.sign(str(user_id))


def _verify_mfa_token(token: str) -> str | None:
    """Verify and extract user_id from MFA token.

    Returns user_id string if valid, None if expired or tampered.
    """
    signer = TimestampSigner()
    try:
        value = signer.unsign(token, max_age=MFA_TOKEN_MAX_AGE)
        return value
    except (BadSignature, SignatureExpired):
        return None


class LoginAPIView(APIView):
    """POST /api/v1/auth/login/ — Credential login with brute force protection.

    Consumer users receive tokens directly. Brand/admin users receive an
    MFA challenge token requiring TOTP verification before tokens are issued.
    """

    permission_classes = [AllowAny]

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        email = serializer.validated_data["email"]
        password = serializer.validated_data["password"]
        ip = _get_client_ip(request)

        guard = BruteForceGuard()

        # Check lockout before attempting authentication
        is_locked, retry_after = guard.check_lockout(email, ip)
        if is_locked:
            return Response(
                {"detail": "Too many login attempts. Please try again later."},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
                headers={"Retry-After": str(retry_after)},
            )

        # Authenticate (support lookup by email or username)
        user = authenticate(request, username=email, password=password)
        if user is None:
            try:
                from django.db.models import Q
                target_user = User.objects.filter(
                    Q(email__iexact=email) | Q(username__iexact=email)
                ).first()
                if target_user and target_user.check_password(password):
                    user = target_user
            except Exception:
                pass

        if user is None:
            guard.record_failure(email, ip)
            return Response(
                {"detail": "Invalid credentials."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        # Successful authentication — reset brute force
        guard.reset(email)

        # Brand/admin users require MFA
        if user.role in (User.ROLE_BRAND, User.ROLE_ADMIN):
            mfa_token = _create_mfa_token(user.id)
            return Response(
                {"mfa_required": True, "mfa_token": mfa_token},
                status=status.HTTP_200_OK,
            )

        # Consumer users — issue tokens directly
        from apps.identity.serializers import PulseTokenObtainSerializer

        delivery = TokenDelivery()
        token = PulseTokenObtainSerializer.get_token(user)
        access_token = str(token.access_token)
        refresh_token = str(token)

        return delivery.deliver_tokens(request, access_token, refresh_token)


class TokenRefreshAPIView(APIView):
    """POST /api/v1/auth/refresh/ — Platform-aware token refresh.

    Reads refresh token from cookie (web) or body (mobile) per X-Client-Type.
    Validates delivery consistency and detects token reuse/compromise.
    """

    permission_classes = [AllowAny]

    def post(self, request):
        from apps.identity.serializers import PulseTokenRefreshSerializer

        delivery = TokenDelivery()

        # Validate delivery consistency
        error = delivery.validate_delivery_consistency(request)
        if error:
            return Response(
                {"detail": error},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = PulseTokenRefreshSerializer(
            data=request.data, context={"request": request}
        )

        try:
            serializer.is_valid(raise_exception=True)
        except Exception:
            # Token reuse / compromise / invalid token → 401
            return Response(
                {"detail": "Token is invalid or has been revoked."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        # simplejwt returns 'access' in validated_data; with rotation also a new refresh
        access_token = str(serializer.validated_data.get("access", ""))
        refresh_token = str(serializer.validated_data.get("refresh", ""))

        return delivery.deliver_tokens(request, access_token, refresh_token)


class LogoutAPIView(APIView):
    """POST /api/v1/auth/logout/ — Blacklist refresh token and clear cookie."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        from rest_framework_simplejwt.exceptions import TokenError
        from rest_framework_simplejwt.tokens import RefreshToken

        delivery = TokenDelivery()
        refresh_token = delivery.get_refresh_token_from_request(request)

        if refresh_token:
            try:
                token = RefreshToken(refresh_token)
                token.blacklist()
            except TokenError:
                pass  # Token already blacklisted or invalid — still logout

        response = Response(
            {"detail": "Successfully logged out."},
            status=status.HTTP_200_OK,
        )

        # Clear cookie for web clients
        client_type = delivery.get_client_type(request)
        if client_type == TokenDelivery.CLIENT_TYPE_WEB:
            delivery.clear_refresh_cookie(response)

        return response


class MFAEnrollAPIView(APIView):
    """POST /api/v1/auth/mfa/enroll/ — Generate TOTP secret and backup codes.

    Requires JWT authentication. Creates or replaces the user's TOTPDevice.
    Returns provisioning URI for authenticator app and plaintext backup codes.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        user = request.user
        totp_service = TOTPService()

        # Generate secret and backup codes
        secret = totp_service.generate_secret()
        provisioning_uri = totp_service.generate_provisioning_uri(
            secret, user.email or user.username
        )
        backup_codes = totp_service.generate_backup_codes()
        hashed_codes = totp_service.hash_backup_codes(backup_codes)

        # Create or replace TOTPDevice
        TOTPDevice.objects.update_or_create(
            user=user,
            defaults={
                "secret": secret,
                "is_confirmed": False,
                "backup_codes": hashed_codes,
                "failed_attempts": 0,
                "last_failed_at": None,
            },
        )

        return Response(
            {
                "provisioning_uri": provisioning_uri,
                "backup_codes": backup_codes,
            },
            status=status.HTTP_200_OK,
        )


class MFAVerifyAPIView(APIView):
    """POST /api/v1/auth/mfa/verify/ — Verify TOTP code and issue tokens.

    Validates the short-lived mfa_token, verifies the TOTP code (or backup code),
    and issues JWT tokens on success. Rate-limited to 5 attempts per 15min window.
    """

    permission_classes = [AllowAny]

    def post(self, request):
        serializer = MFAVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        mfa_token = serializer.validated_data["mfa_token"]
        code = serializer.validated_data["code"]

        # Verify MFA token
        user_id = _verify_mfa_token(mfa_token)
        if user_id is None:
            return Response(
                {"detail": "MFA token is invalid or expired."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        # Get user
        try:
            user = User.objects.get(id=user_id)
        except User.DoesNotExist:
            return Response(
                {"detail": "User not found."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        # Get TOTP device
        try:
            totp_device = user.totp_device
        except TOTPDevice.DoesNotExist:
            # User has not enrolled TOTP device yet — issue tokens so user can complete onboarding / enroll MFA
            from apps.identity.serializers import PulseTokenObtainSerializer

            token = PulseTokenObtainSerializer.get_token(user)
            delivery = TokenDelivery()
            return delivery.deliver_tokens(
                request, str(token.access_token), str(token)
            )

        totp_service = TOTPService()

        # Check rate limit
        is_locked, retry_after = totp_service.check_rate_limit(totp_device)
        if is_locked:
            return Response(
                {"detail": "Too many failed MFA attempts. Please try again later."},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
                headers={"Retry-After": str(retry_after)},
            )

        # Try TOTP code first
        if totp_service.verify_code(totp_device.secret, code):
            # Success — mark confirmed if first time
            if not totp_device.is_confirmed:
                totp_device.is_confirmed = True
                totp_device.save(update_fields=["is_confirmed"])

            totp_service.reset_failed_attempts(totp_device)

            # Issue tokens
            from apps.identity.serializers import PulseTokenObtainSerializer

            token = PulseTokenObtainSerializer.get_token(user)
            delivery = TokenDelivery()
            return delivery.deliver_tokens(
                request, str(token.access_token), str(token)
            )

        # Try backup code
        is_valid, updated_codes = totp_service.verify_backup_code(
            code, totp_device.backup_codes
        )
        if is_valid:
            totp_device.backup_codes = updated_codes
            totp_device.save(update_fields=["backup_codes"])
            totp_service.reset_failed_attempts(totp_device)

            # Issue tokens
            from apps.identity.serializers import PulseTokenObtainSerializer

            token = PulseTokenObtainSerializer.get_token(user)
            delivery = TokenDelivery()
            return delivery.deliver_tokens(
                request, str(token.access_token), str(token)
            )

        # Invalid code — record failure
        totp_service.record_failed_attempt(totp_device)
        return Response(
            {"detail": "Invalid verification code."},
            status=status.HTTP_401_UNAUTHORIZED,
        )


class DeviceTrustAPIView(APIView):
    """POST/DELETE /api/v1/auth/device-trust/ — Manage trusted devices.

    POST: Register a new trusted device (max 5 active per user).
    DELETE: Deregister a device by device_id.
    """

    permission_classes = [IsAuthenticated]
    MAX_TRUSTED_DEVICES = 5

    def post(self, request):
        serializer = DeviceTrustSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = request.user
        device_id = serializer.validated_data["device_id"]
        public_key = serializer.validated_data["public_key"]
        device_name = serializer.validated_data["device_name"]

        # Enforce 5-device limit
        active_count = TrustedDevice.objects.filter(
            user=user, is_active=True
        ).count()
        if active_count >= self.MAX_TRUSTED_DEVICES:
            return Response(
                {
                    "detail": f"Maximum of {self.MAX_TRUSTED_DEVICES} trusted "
                    "devices reached. Please remove a device first."
                },
                status=status.HTTP_409_CONFLICT,
            )

        # Compute key fingerprint
        key_fingerprint = hashlib.sha256(
            public_key.encode("utf-8")
        ).hexdigest()

        # Create or reactivate device
        device, created = TrustedDevice.objects.update_or_create(
            user=user,
            device_id=device_id,
            defaults={
                "public_key": public_key,
                "key_fingerprint": key_fingerprint,
                "device_name": device_name,
                "is_active": True,
            },
        )

        return Response(
            {
                "device_id": device.device_id,
                "device_name": device.device_name,
                "key_fingerprint": device.key_fingerprint,
                "registered": True,
            },
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    def delete(self, request, device_id=None):
        if not device_id:
            return Response(
                {"detail": "device_id is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user = request.user
        try:
            device = TrustedDevice.objects.get(
                user=user, device_id=device_id, is_active=True
            )
        except TrustedDevice.DoesNotExist:
            return Response(
                {"detail": "Device not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        device.is_active = False
        device.save(update_fields=["is_active"])

        return Response(
            {"detail": "Device deregistered successfully."},
            status=status.HTTP_200_OK,
        )


# =============================================================================
# Brand Onboarding Views
# =============================================================================

import secrets

from django.db import transaction
from django.utils.text import slugify

from apps.identity.models import BrandAccount, Outlet, User
from apps.identity.serializers import (
    BrandRegisterSerializer,
    BrandResetPasswordSerializer,
    OutletConfigureSerializer,
    OutletListSerializer,
    SwitchOutletSerializer,
)
from apps.identity.tasks import send_brand_otp_email


class BrandRegisterAPIView(APIView):
    """POST /api/v1/auth/brand/register/ — Public brand registration.

    Creates a brand user + BrandAccount, generates OTP, dispatches email async.
    """

    permission_classes = [AllowAny]

    def post(self, request):
        serializer = BrandRegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        username = serializer.validated_data["username"]
        email = serializer.validated_data["email"]
        num_outlets = serializer.validated_data["num_outlets"]

        # Generate secure OTP
        otp = secrets.token_urlsafe(12)

        with transaction.atomic():
            # Create brand user
            user = User(
                username=username,
                email=email,
                role=User.ROLE_BRAND,
                requires_password_reset=True,
            )
            user.set_password(otp)
            user.save()

            # Create BrandAccount
            slug = slugify(username)
            base_slug = slug
            counter = 1
            while BrandAccount.objects.filter(slug=slug).exists():
                slug = f"{base_slug}-{counter}"
                counter += 1

            BrandAccount.objects.create(
                name=username,
                slug=slug,
                owner=user,
                onboarding_status=BrandAccount.ONBOARDING_PENDING,
                num_outlets=num_outlets,
            )

        # Dispatch OTP email async
        send_brand_otp_email.delay(str(user.id), otp)

        return Response(
            {
                "status": "success",
                "data": {
                    "message": "Registration successful. Check your email for login credentials.",
                    "username": username,
                },
            },
            status=status.HTTP_201_CREATED,
        )


class BrandResetPasswordAPIView(APIView):
    """POST /api/v1/auth/brand/reset-password/ — Forced password reset (Gate 1).

    Only accessible when user.requires_password_reset is True.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        user = request.user

        if not user.requires_password_reset:
            return Response(
                {"detail": "Password reset not required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = BrandResetPasswordSerializer(
            data=request.data, context={"user": user}
        )
        serializer.is_valid(raise_exception=True)

        user.set_password(serializer.validated_data["new_password"])
        user.requires_password_reset = False
        user.save(update_fields=["password", "requires_password_reset", "updated_at"])

        return Response(
            {
                "status": "success",
                "data": {"message": "Password updated. Awaiting admin approval."},
            },
            status=status.HTTP_200_OK,
        )


class OutletConfigureAPIView(APIView):
    """POST /api/v1/identity/brand/outlets/configure/ — Batch outlet creation.

    Creates User + Outlet records for each outlet in an atomic transaction.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        user = request.user

        # Verify brand owner, approved, outlets not yet configured
        brand_account = BrandAccount.objects.filter(
            owner=user, is_active=True
        ).first()

        if not brand_account:
            return Response(
                {"detail": "No brand account found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        if brand_account.onboarding_status != BrandAccount.ONBOARDING_APPROVED:
            return Response(
                {"detail": "Brand account not yet approved."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if brand_account.outlets_configured:
            return Response(
                {"detail": "Outlets already configured."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = OutletConfigureSerializer(
            data=request.data,
            context={"num_outlets": brand_account.num_outlets},
        )
        serializer.is_valid(raise_exception=True)

        outlets_data = serializer.validated_data["outlets"]
        created_outlets = []

        with transaction.atomic():
            for outlet_data in outlets_data:
                # Create outlet user
                outlet_user = User(
                    username=outlet_data["username"],
                    email=outlet_data["email"],
                    role=User.ROLE_OUTLET,
                    phone=outlet_data["phone"],
                )
                outlet_user.set_unusable_password()
                outlet_user.save()

                # Create outlet record
                outlet = Outlet.objects.create(
                    brand_account=brand_account,
                    user=outlet_user,
                    name=outlet_data["name"],
                    phone=outlet_data["phone"],
                    address=outlet_data["address"],
                    operating_hours=outlet_data.get("operating_hours"),
                    tax_id=outlet_data.get("tax_id"),
                    registration_id=outlet_data.get("registration_id"),
                )
                created_outlets.append(outlet)

            brand_account.outlets_configured = True
            brand_account.save(update_fields=["outlets_configured", "updated_at"])

        return Response(
            {
                "status": "success",
                "data": {
                    "outlets_created": len(created_outlets),
                    "outlets": [
                        {
                            "id": str(o.id),
                            "name": o.name,
                            "username": o.user.username,
                        }
                        for o in created_outlets
                    ],
                },
            },
            status=status.HTTP_201_CREATED,
        )


class OutletListAPIView(APIView):
    """GET /api/v1/identity/brand/outlets/ — List all outlets for the brand."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        brand_account = BrandAccount.objects.filter(
            owner=user, is_active=True
        ).first()

        if not brand_account:
            return Response(
                {"detail": "No brand account found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        outlets = Outlet.objects.filter(brand_account=brand_account).select_related("user")
        serializer = OutletListSerializer(outlets, many=True)

        return Response(
            {"status": "success", "data": serializer.data},
            status=status.HTTP_200_OK,
        )


class SwitchOutletAPIView(APIView):
    """POST /api/v1/identity/brand/switch-outlet/ — Switch active outlet context.

    Issues a new JWT with active_outlet_id claim without re-authentication.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        user = request.user
        brand_account = BrandAccount.objects.filter(
            owner=user, is_active=True
        ).first()

        if not brand_account:
            return Response(
                {"detail": "No brand account found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        if not brand_account.outlets_configured:
            return Response(
                {"detail": "Outlets not yet configured."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = SwitchOutletSerializer(
            data=request.data, context={"brand_account": brand_account}
        )
        serializer.is_valid(raise_exception=True)

        outlet_id = serializer.validated_data["outlet_id"]
        outlet = Outlet.objects.get(id=outlet_id, brand_account=brand_account)

        # Issue new token with outlet context
        from apps.identity.serializers import PulseTokenObtainSerializer

        token = PulseTokenObtainSerializer.get_token(user)
        token["active_outlet_id"] = str(outlet_id)

        from apps.identity.services.token_delivery import TokenDelivery

        delivery = TokenDelivery()
        access_token = str(token.access_token)
        refresh_token = str(token)

        return Response(
            {
                "status": "success",
                "data": {
                    "active_outlet_id": str(outlet_id),
                    "outlet_name": outlet.name,
                    "access": access_token,
                    "refresh": refresh_token,
                },
            },
            status=status.HTTP_200_OK,
        )
