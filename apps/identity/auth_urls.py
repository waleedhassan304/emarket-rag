"""Authentication endpoint URL configuration."""
from django.urls import path

from apps.identity.views import (
    BrandRegisterAPIView,
    BrandResetPasswordAPIView,
    DeviceTrustAPIView,
    LoginAPIView,
    LogoutAPIView,
    MFAEnrollAPIView,
    MFAVerifyAPIView,
    TokenRefreshAPIView,
)

urlpatterns = [
    path("login/", LoginAPIView.as_view(), name="auth-login"),
    path("refresh/", TokenRefreshAPIView.as_view(), name="auth-refresh"),
    path("logout/", LogoutAPIView.as_view(), name="auth-logout"),
    path("mfa/enroll/", MFAEnrollAPIView.as_view(), name="auth-mfa-enroll"),
    path("mfa/verify/", MFAVerifyAPIView.as_view(), name="auth-mfa-verify"),
    path("device-trust/", DeviceTrustAPIView.as_view(), name="auth-device-trust"),
    path(
        "device-trust/<str:device_id>/",
        DeviceTrustAPIView.as_view(),
        name="auth-device-trust-detail",
    ),
    # Brand onboarding
    path("brand/register/", BrandRegisterAPIView.as_view(), name="auth-brand-register"),
    path("brand/reset-password/", BrandResetPasswordAPIView.as_view(), name="auth-brand-reset-password"),
]
