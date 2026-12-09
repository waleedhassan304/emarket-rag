"""Property tests for MaintenanceModeMiddleware.

Feature: wbs-08-mobile-web-api, Property 21: Maintenance Mode Blocks All API Requests
**Validates: Requirements 15.1**
"""
import json
from unittest.mock import patch

from django.http import JsonResponse
from django.test import RequestFactory
from hypothesis import given, settings
from hypothesis import strategies as st

from apps.core.middleware import MaintenanceModeMiddleware

# Strategy: generate paths starting with /api/ that are NOT excluded
# Excluded: /api/v1/config/ and /health/
api_path_suffix = st.from_regex(r"[a-z0-9/_-]{1,50}", fullmatch=True)

# Strategy for blocked API paths (must start with /api/ and not be excluded)
blocked_api_paths = st.builds(
    lambda suffix: f"/api/{suffix}",
    api_path_suffix,
).filter(
    lambda p: not p.startswith("/api/v1/config/") and not p.startswith("/health/")
)

# Strategy for excluded paths
excluded_paths = st.sampled_from([
    "/api/v1/config/",
    "/api/v1/config/extra/",
    "/health/",
    "/health/live",
    "/health/ready",
])

# Strategy for non-API paths
non_api_paths = st.one_of(
    st.just("/"),
    st.just("/admin/"),
    st.just("/static/file.css"),
    st.builds(lambda s: f"/{s}/", st.from_regex(r"[a-z]{3,10}", fullmatch=True)).filter(
        lambda p: not p.startswith("/api/")
    ),
)


def _get_response(request):
    """Dummy get_response for middleware."""
    return JsonResponse({"status": "ok"})


# Feature: wbs-08-mobile-web-api, Property 21: Maintenance Mode Blocks All API Requests
class TestMaintenanceModeBlocksAPIRequests:
    """Property 21: When maintenance mode is active, all /api/ paths (except
    /api/v1/config/ and /health/) return 503."""

    @settings(max_examples=100, deadline=None)
    @given(path=blocked_api_paths)
    def test_maintenance_mode_returns_503_for_api_paths(self, path):
        """Any /api/ path (not excluded) gets 503 during maintenance."""
        factory = RequestFactory()
        request = factory.get(path)

        middleware = MaintenanceModeMiddleware(_get_response)

        with patch.object(middleware, "_is_maintenance_mode", return_value=True):
            response = middleware.process_request(request)

        assert response is not None, f"Expected 503 response for path={path}"
        assert response.status_code == 503, f"Expected 503 for path={path}, got {response.status_code}"

        body = json.loads(response.content)
        assert body["status"] == "maintenance"
        assert "message" in body
        assert "retry_after" in body

    @settings(max_examples=100, deadline=None)
    @given(path=excluded_paths)
    def test_maintenance_mode_allows_excluded_paths(self, path):
        """Excluded paths (/api/v1/config/, /health/) pass through during maintenance."""
        factory = RequestFactory()
        request = factory.get(path)

        middleware = MaintenanceModeMiddleware(_get_response)

        with patch.object(middleware, "_is_maintenance_mode", return_value=True):
            response = middleware.process_request(request)

        assert response is None, f"Expected None (pass-through) for excluded path={path}, got {response}"

    @settings(max_examples=100, deadline=None)
    @given(path=non_api_paths)
    def test_maintenance_mode_ignores_non_api_paths(self, path):
        """Non-/api/ paths are never intercepted regardless of maintenance mode."""
        factory = RequestFactory()
        request = factory.get(path)

        middleware = MaintenanceModeMiddleware(_get_response)

        with patch.object(middleware, "_is_maintenance_mode", return_value=True):
            response = middleware.process_request(request)

        assert response is None, f"Expected None for non-API path={path}, got {response}"

    @settings(max_examples=100, deadline=None)
    @given(path=blocked_api_paths)
    def test_no_block_when_maintenance_disabled(self, path):
        """API paths pass through when maintenance mode is NOT active."""
        factory = RequestFactory()
        request = factory.get(path)

        middleware = MaintenanceModeMiddleware(_get_response)

        with patch.object(middleware, "_is_maintenance_mode", return_value=False):
            response = middleware.process_request(request)

        assert response is None, f"Expected None (pass-through) when maintenance disabled for path={path}"
