"""Mobile lifecycle views for Pulse platform.

Feature: wbs-08-mobile-web-api
"""
import logging

from django.core.cache import cache
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.mobile.models import MobileAppConfig, parse_semver
from apps.mobile.serializers import MobileAppConfigSerializer

logger = logging.getLogger("pulse.mobile")

MOBILE_CONFIG_CACHE_KEY = "mobile_config_response"
MOBILE_CONFIG_CACHE_TTL = 60  # seconds


class MobileConfigAPIView(APIView):
    """GET /api/v1/config/ — Public mobile app configuration endpoint.

    Returns all MobileAppConfig records. If X-App-Version and X-App-Platform
    headers are present, includes `update_required` boolean indicating whether
    the client version is below min_supported_version.
    """

    permission_classes = [AllowAny]

    def get(self, request):
        # Try cache first
        cached = cache.get(MOBILE_CONFIG_CACHE_KEY)
        if cached is not None:
            platform_configs = cached
        else:
            configs = MobileAppConfig.objects.all()
            platform_configs = MobileAppConfigSerializer(configs, many=True).data
            cache.set(MOBILE_CONFIG_CACHE_KEY, platform_configs, MOBILE_CONFIG_CACHE_TTL)

        response_data = {"platform_configs": platform_configs}

        # Check if client version headers are present
        app_version = request.headers.get("X-App-Version", "").strip()
        app_platform = request.headers.get("X-App-Platform", "").strip().lower()

        if app_version and app_platform:
            # Find matching platform config
            matching_config = None
            for config in platform_configs:
                if config["platform"] == app_platform:
                    matching_config = config
                    break

            if matching_config:
                client_ver = parse_semver(app_version)
                min_ver = parse_semver(matching_config["min_supported_version"])

                if client_ver is not None and min_ver is not None:
                    response_data["update_required"] = client_ver < min_ver

        return Response(response_data)
