"""Platform-aware token delivery service.

Handles the difference between web (HttpOnly cookies) and mobile (JSON body)
token delivery strategies. Inspects the X-Client-Type header to determine
the appropriate delivery method.
"""
import logging

from rest_framework.response import Response

logger = logging.getLogger("pulse.auth")

# Cookie configuration for web refresh tokens
REFRESH_COOKIE_NAME = "refresh_token"
REFRESH_COOKIE_PATH = "/api/v1/auth/"
REFRESH_COOKIE_MAX_AGE = 7 * 24 * 60 * 60  # 7 days in seconds
REFRESH_COOKIE_HTTPONLY = True
REFRESH_COOKIE_SECURE = True
REFRESH_COOKIE_SAMESITE = "Strict"


class TokenDelivery:
    """Deliver JWT tokens using platform-appropriate transport.

    Web clients (default):
        - Access token returned in JSON body
        - Refresh token set as HttpOnly/Secure/SameSite=Strict cookie

    Mobile clients:
        - Both access and refresh tokens returned in JSON body

    Detection:
        - X-Client-Type: web  → web delivery (default)
        - X-Client-Type: mobile → mobile delivery
        - Missing/unknown header → web delivery
    """

    CLIENT_TYPE_WEB = "web"
    CLIENT_TYPE_MOBILE = "mobile"

    def get_client_type(self, request) -> str:
        """Extract client type from request headers.

        Args:
            request: The DRF request object.

        Returns:
            'web' or 'mobile'. Defaults to 'web' for missing/unknown values.
        """
        client_type = request.META.get("HTTP_X_CLIENT_TYPE", self.CLIENT_TYPE_WEB)
        if client_type.lower() == self.CLIENT_TYPE_MOBILE:
            return self.CLIENT_TYPE_MOBILE
        return self.CLIENT_TYPE_WEB

    def deliver_tokens(
        self, request, access_token: str, refresh_token: str, extra_data: dict = None
    ) -> Response:
        """Build the appropriate response for the client type.

        Args:
            request: The DRF request object (used to detect client type).
            access_token: The JWT access token string.
            refresh_token: The JWT refresh token string.
            extra_data: Optional additional fields to include in response body.

        Returns:
            DRF Response with tokens delivered per platform strategy.
        """
        client_type = self.get_client_type(request)

        if client_type == self.CLIENT_TYPE_MOBILE:
            return self._deliver_mobile(access_token, refresh_token, extra_data)
        return self._deliver_web(access_token, refresh_token, extra_data)

    def _deliver_web(
        self, access_token: str, refresh_token: str, extra_data: dict = None
    ) -> Response:
        """Web delivery: access token in body, refresh token in cookie.

        Args:
            access_token: The JWT access token string.
            refresh_token: The JWT refresh token string.
            extra_data: Optional additional fields for response body.

        Returns:
            Response with access_token in body and refresh_token as cookie.
        """
        data = {"access_token": access_token}
        if extra_data:
            data.update(extra_data)

        response = Response(data)
        response.set_cookie(
            key=REFRESH_COOKIE_NAME,
            value=refresh_token,
            max_age=REFRESH_COOKIE_MAX_AGE,
            path=REFRESH_COOKIE_PATH,
            httponly=REFRESH_COOKIE_HTTPONLY,
            secure=REFRESH_COOKIE_SECURE,
            samesite=REFRESH_COOKIE_SAMESITE,
        )
        return response

    def _deliver_mobile(
        self, access_token: str, refresh_token: str, extra_data: dict = None
    ) -> Response:
        """Mobile delivery: both tokens in JSON body.

        Args:
            access_token: The JWT access token string.
            refresh_token: The JWT refresh token string.
            extra_data: Optional additional fields for response body.

        Returns:
            Response with both tokens in JSON body.
        """
        data = {
            "access_token": access_token,
            "refresh_token": refresh_token,
        }
        if extra_data:
            data.update(extra_data)

        return Response(data)

    def get_refresh_token_from_request(self, request) -> str | None:
        """Extract refresh token from the appropriate source per client type.

        Web: reads from HttpOnly cookie.
        Mobile: reads from request body.

        Args:
            request: The DRF request object.

        Returns:
            The refresh token string, or None if not found.
        """
        client_type = self.get_client_type(request)

        if client_type == self.CLIENT_TYPE_MOBILE:
            return request.data.get("refresh_token")
        return request.COOKIES.get(REFRESH_COOKIE_NAME)

    def validate_delivery_consistency(self, request) -> str | None:
        """Validate that token delivery method matches client type.

        Web clients must NOT send refresh tokens in the request body — they
        must use cookies. This prevents token leakage via body logging.

        Args:
            request: The DRF request object.

        Returns:
            Error message string if validation fails, None if valid.
        """
        client_type = self.get_client_type(request)

        if client_type == self.CLIENT_TYPE_WEB:
            # Web clients must not send refresh token in body
            if request.data.get("refresh_token"):
                return "Invalid token delivery method for web client"

        return None

    def clear_refresh_cookie(self, response: Response) -> Response:
        """Clear the refresh token cookie (used on logout for web clients).

        Args:
            response: The response object to modify.

        Returns:
            The response with the cookie deletion header set.
        """
        response.delete_cookie(
            key=REFRESH_COOKIE_NAME,
            path=REFRESH_COOKIE_PATH,
            samesite=REFRESH_COOKIE_SAMESITE,
        )
        return response
