"""Property tests for MobileConfigAPIView — update_required correctness.

Feature: wbs-08-mobile-web-api, Property 20: Config Endpoint update_required Correctness
**Validates: Requirements 14.3**
"""
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from rest_framework.test import APIRequestFactory

from apps.mobile.models import MobileAppConfig
from apps.mobile.views import MobileConfigAPIView

# Strategy: valid semver component (non-negative integer)
semver_component = st.integers(min_value=0, max_value=999)

# Strategy: platform choices
platform_strategy = st.sampled_from(["ios", "android"])


# Feature: wbs-08-mobile-web-api, Property 20: Config Endpoint update_required Correctness
@pytest.mark.django_db
class TestConfigEndpointUpdateRequired:
    """Property 20: For any X-App-Version and matching X-App-Platform config,
    update_required is true iff client version < min_supported_version."""

    @settings(max_examples=100, deadline=None)
    @given(
        client_major=semver_component,
        client_minor=semver_component,
        client_patch=semver_component,
        min_major=semver_component,
        min_minor=semver_component,
        min_patch=semver_component,
        latest_major=semver_component,
        latest_minor=semver_component,
        latest_patch=semver_component,
        platform=platform_strategy,
    )
    def test_update_required_reflects_version_comparison(
        self,
        client_major,
        client_minor,
        client_patch,
        min_major,
        min_minor,
        min_patch,
        latest_major,
        latest_minor,
        latest_patch,
        platform,
    ):
        """update_required is true iff client version < min_supported_version."""
        min_ver = (min_major, min_minor, min_patch)
        latest_ver = (latest_major, latest_minor, latest_patch)

        # Ensure min <= latest (valid config)
        if min_ver > latest_ver:
            min_major, min_minor, min_patch = latest_major, latest_minor, latest_patch
            min_ver = latest_ver

        min_version_str = f"{min_major}.{min_minor}.{min_patch}"
        latest_version_str = f"{latest_major}.{latest_minor}.{latest_patch}"
        client_version_str = f"{client_major}.{client_minor}.{client_patch}"

        # Clean existing configs to avoid unique constraint violations
        MobileAppConfig.objects.all().delete()
        from django.core.cache import cache
        cache.clear()

        MobileAppConfig.objects.create(
            platform=platform,
            min_supported_version=min_version_str,
            latest_version=latest_version_str,
        )

        factory = APIRequestFactory()
        request = factory.get(
            "/api/v1/config/",
            HTTP_X_APP_VERSION=client_version_str,
            HTTP_X_APP_PLATFORM=platform,
        )

        view = MobileConfigAPIView.as_view()
        response = view(request)

        client_ver = (client_major, client_minor, client_patch)
        expected_update_required = client_ver < min_ver

        assert "update_required" in response.data, (
            f"update_required missing for platform={platform}, "
            f"client={client_version_str}, min={min_version_str}"
        )
        assert response.data["update_required"] == expected_update_required, (
            f"Expected update_required={expected_update_required} for "
            f"client={client_version_str} vs min={min_version_str}"
        )
