"""Custom middleware for Pulse platform."""
import uuid

from django.db import connection
from django.utils.deprecation import MiddlewareMixin

from apps.core.logging import set_correlation_id


class CorrelationIdMiddleware(MiddlewareMixin):
    """Generate or preserve a correlation ID per request."""

    HEADER = "HTTP_X_CORRELATION_ID"
    RESPONSE_HEADER = "X-Correlation-ID"

    def process_request(self, request):
        """Attach correlation_id to request."""
        incoming = request.META.get(self.HEADER, "")
        try:
            correlation_id = str(uuid.UUID(incoming, version=4))
        except (ValueError, AttributeError):
            correlation_id = str(uuid.uuid4())
        request.correlation_id = correlation_id
        set_correlation_id(correlation_id)

    def process_response(self, request, response):
        """Include correlation_id in response headers."""
        correlation_id = getattr(request, "correlation_id", str(uuid.uuid4()))
        response[self.RESPONSE_HEADER] = correlation_id
        return response


class TenantScopeMiddleware(MiddlewareMixin):
    """Extract brand_account_id from JWT and set DB session variable for RLS."""

    def process_request(self, request):
        """Set tenant scope on DB connection for authenticated brand requests."""
        if not hasattr(request, "user") or not request.user.is_authenticated:
            return

        # Extract brand_account_id from JWT claims
        brand_account_id = None
        if hasattr(request, "auth") and isinstance(request.auth, dict):
            brand_account_id = request.auth.get("brand_account_id")
        elif hasattr(request.user, "brand_account_id"):
            brand_account_id = getattr(request.user, "brand_account_id", None)

        if not brand_account_id:
            return

        # Validate UUID format
        try:
            uuid.UUID(str(brand_account_id), version=4)
        except (ValueError, AttributeError):
            return

        # Set session variable for RLS
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL app.current_brand_id = %s", [str(brand_account_id)])


import logging
import time

_timing_logger = logging.getLogger("pulse.middleware")

SLOW_REQUEST_THRESHOLD_MS = 500


class RequestTimingMiddleware(MiddlewareMixin):
    """Measure request duration, add header, log slow requests."""

    def process_request(self, request):
        request._start_time = time.perf_counter()

    def process_response(self, request, response):
        start = getattr(request, "_start_time", None)
        if start is None:
            return response
        duration_ms = (time.perf_counter() - start) * 1000
        response["X-Request-Duration-Ms"] = f"{duration_ms:.1f}"
        if duration_ms > SLOW_REQUEST_THRESHOLD_MS:
            _timing_logger.warning(
                "Slow request: %s %s took %.1fms (status=%s)",
                request.method,
                request.path,
                duration_ms,
                response.status_code,
            )
        return response

# =============================================================================
# WBS-08: API Deprecation & Maintenance Mode Middleware
# =============================================================================

from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse


class APIDeprecationMiddleware(MiddlewareMixin):
    """Inject X-API-Deprecated and X-API-Sunset headers for deprecated versions.

    Reads API_DEPRECATION_SCHEDULE from settings (dict: version -> sunset date).
    Both headers appear together or neither — never independently.
    """

    def process_response(self, request, response):
        version = getattr(request, "version", None)
        schedule = getattr(settings, "API_DEPRECATION_SCHEDULE", {})
        if version and schedule and version in schedule:
            response["X-API-Deprecated"] = "true"
            response["X-API-Sunset"] = schedule[version]  # ISO 8601 date string
        return response


_maintenance_logger = logging.getLogger("pulse.maintenance")


class MaintenanceModeMiddleware(MiddlewareMixin):
    """Return 503 for all /api/ requests when maintenance mode is active.

    Checks Redis cache (30s TTL) for maintenance status, falls back to DB.
    Excludes /api/v1/config/ and /health/ paths.
    """

    EXCLUDED_PATHS = ["/api/v1/config/", "/health/"]
    CACHE_KEY = "pulse:maintenance_mode"
    CACHE_TTL = 30  # seconds

    def process_request(self, request):
        # Only intercept /api/ paths
        if not request.path.startswith("/api/"):
            return None

        # Exclude config and health endpoints
        if any(request.path.startswith(p) for p in self.EXCLUDED_PATHS):
            return None

        if self._is_maintenance_mode():
            return JsonResponse(
                {
                    "status": "maintenance",
                    "message": "Service is temporarily unavailable for scheduled maintenance",
                    "retry_after": 300,
                },
                status=503,
            )
        return None

    def _is_maintenance_mode(self):
        """Check maintenance mode via Redis cache, fallback to DB."""
        cached = cache.get(self.CACHE_KEY)
        if cached is not None:
            return cached

        # Fallback to DB query
        try:
            from apps.mobile.models import MobileAppConfig

            is_maintenance = MobileAppConfig.objects.filter(
                maintenance_mode=True
            ).exists()
        except Exception:
            _maintenance_logger.warning(
                "Failed to query MobileAppConfig for maintenance mode"
            )
            is_maintenance = False

        # Cache the result
        cache.set(self.CACHE_KEY, is_maintenance, self.CACHE_TTL)
        return is_maintenance


# =============================================================================
# Brand Onboarding Gate Middleware
# =============================================================================


class OnboardingGateMiddleware(MiddlewareMixin):
    """Enforce brand onboarding gates: password reset → approval → outlet config.

    Returns 403 with a `gate` identifier for any blocked path, allowing
    the frontend to render the appropriate screen.
    """

    # Paths allowed during password reset gate
    ALLOWED_RESET_PATHS = {
        "/api/v1/auth/brand/reset-password/",
        "/api/v1/auth/logout/",
        "/api/v1/auth/refresh/",
    }

    # Paths allowed while pending approval
    ALLOWED_PENDING_PATHS = {
        "/api/v1/auth/brand/reset-password/",
        "/api/v1/auth/logout/",
        "/api/v1/auth/refresh/",
        "/api/v1/identity/me/",
    }

    # Paths allowed during outlet configuration gate
    ALLOWED_OUTLET_CONFIG_PATHS = {
        "/api/v1/auth/brand/reset-password/",
        "/api/v1/identity/brand/outlets/configure/",
        "/api/v1/identity/brand/outlets/",
        "/api/v1/auth/logout/",
        "/api/v1/auth/refresh/",
    }

    def process_request(self, request):
        if not hasattr(request, "user") or not request.user.is_authenticated:
            if hasattr(request, "_force_auth_user") and request._force_auth_user:
                request.user = request._force_auth_user
            else:
                from rest_framework_simplejwt.authentication import JWTAuthentication
                try:
                    auth = JWTAuthentication().authenticate(request)
                    if auth:
                        request.user, request.auth = auth
                except Exception:
                    pass

        if not hasattr(request, "user") or not request.user.is_authenticated:
            return None

        user = request.user

        # Only gate brand users
        if getattr(user, "role", None) != "brand":
            return None

        path = request.path

        # Gate 1: Force password reset
        if getattr(user, "requires_password_reset", False):
            if path not in self.ALLOWED_RESET_PATHS:
                return JsonResponse(
                    {
                        "detail": "Password reset required.",
                        "gate": "password_reset",
                    },
                    status=403,
                )
            return None

        # Gate 2: Pending admin approval
        from apps.identity.models import BrandAccount

        brand_account = BrandAccount.objects.filter(
            owner=user, is_active=True
        ).first()

        if brand_account and brand_account.onboarding_status == BrandAccount.ONBOARDING_PENDING:
            if path not in self.ALLOWED_PENDING_PATHS:
                return JsonResponse(
                    {
                        "detail": "Account pending approval.",
                        "gate": "approval_pending",
                    },
                    status=403,
                )
            return None

        # Gate 3: Outlets not configured
        if brand_account and not brand_account.outlets_configured:
            if path not in self.ALLOWED_OUTLET_CONFIG_PATHS:
                return JsonResponse(
                    {
                        "detail": "Outlet configuration required.",
                        "gate": "outlet_config",
                    },
                    status=403,
                )

        return None
