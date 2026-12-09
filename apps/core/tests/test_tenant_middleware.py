"""Property tests for TenantScopeMiddleware."""
import uuid
from unittest.mock import MagicMock, patch

import pytest
from django.test import RequestFactory

from apps.core.middleware import TenantScopeMiddleware


def get_response(request):
    """Dummy get_response callable."""
    from django.http import HttpResponse
    return HttpResponse("ok")


class TestTenantScopeMiddleware:
    """Property 8: Tenant scope middleware correctness."""

    def test_skips_unauthenticated(self):
        """Skips silently for unauthenticated requests."""
        factory = RequestFactory()
        request = factory.get("/")
        request.user = MagicMock(is_authenticated=False)
        middleware = TenantScopeMiddleware(get_response)
        # Should not raise
        middleware.process_request(request)

    def test_skips_no_brand_id(self):
        """Skips when no brand_account_id in claims."""
        factory = RequestFactory()
        request = factory.get("/")
        request.user = MagicMock(is_authenticated=True)
        request.auth = {}
        middleware = TenantScopeMiddleware(get_response)
        middleware.process_request(request)

    @pytest.mark.django_db
    def test_sets_local_for_valid_brand_id(self):
        """SET LOCAL called for valid UUID brand_account_id."""
        factory = RequestFactory()
        request = factory.get("/")
        request.user = MagicMock(is_authenticated=True)
        brand_id = str(uuid.uuid4())
        request.auth = {"brand_account_id": brand_id}

        middleware = TenantScopeMiddleware(get_response)
        with patch("apps.core.middleware.connection") as mock_conn:
            mock_cursor = MagicMock()
            mock_conn.cursor.return_value.__enter__ = MagicMock(return_value=mock_cursor)
            mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)
            middleware.process_request(request)
            mock_cursor.execute.assert_called_once_with(
                "SET LOCAL app.current_brand_id = %s", [brand_id]
            )

    def test_skips_invalid_uuid_brand_id(self):
        """Skips for invalid UUID brand_account_id."""
        factory = RequestFactory()
        request = factory.get("/")
        request.user = MagicMock(is_authenticated=True)
        request.auth = {"brand_account_id": "not-a-uuid"}
        middleware = TenantScopeMiddleware(get_response)
        # Should not raise
        middleware.process_request(request)