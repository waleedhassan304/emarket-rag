"""Property tests for CorrelationIdMiddleware."""
import uuid

import pytest
from django.test import RequestFactory
from hypothesis import given, settings
from hypothesis import strategies as st

from apps.core.middleware import CorrelationIdMiddleware


def get_response(request):
    """Dummy get_response callable."""
    from django.http import HttpResponse
    return HttpResponse("ok")


class TestCorrelationIdMiddleware:
    """Property 7: Correlation ID invariant."""

    def test_generates_uuid_when_no_header(self):
        """Response contains valid UUID4 when no header sent."""
        factory = RequestFactory()
        request = factory.get("/")
        middleware = CorrelationIdMiddleware(get_response)
        middleware.process_request(request)
        response = middleware.process_response(request, get_response(request))
        cid = response["X-Correlation-ID"]
        parsed = uuid.UUID(cid, version=4)
        assert parsed.version == 4

    def test_preserves_valid_uuid(self):
        """Valid UUID in header is preserved."""
        factory = RequestFactory()
        valid_uuid = str(uuid.uuid4())
        request = factory.get("/", HTTP_X_CORRELATION_ID=valid_uuid)
        middleware = CorrelationIdMiddleware(get_response)
        middleware.process_request(request)
        response = middleware.process_response(request, get_response(request))
        assert response["X-Correlation-ID"] == valid_uuid

    def test_generates_new_uuid_for_invalid_header(self):
        """Invalid UUID in header results in new UUID4."""
        factory = RequestFactory()
        request = factory.get("/", HTTP_X_CORRELATION_ID="not-a-uuid")
        middleware = CorrelationIdMiddleware(get_response)
        middleware.process_request(request)
        response = middleware.process_response(request, get_response(request))
        cid = response["X-Correlation-ID"]
        parsed = uuid.UUID(cid, version=4)
        assert parsed.version == 4
        assert cid != "not-a-uuid"

    @settings(max_examples=5, deadline=None)
    @given(data=st.text(min_size=1, max_size=50))
    def test_always_returns_valid_uuid(self, data):
        """Response always contains valid UUID4 regardless of input."""
        factory = RequestFactory()
        request = factory.get("/", HTTP_X_CORRELATION_ID=data)
        middleware = CorrelationIdMiddleware(get_response)
        middleware.process_request(request)
        response = middleware.process_response(request, get_response(request))
        cid = response["X-Correlation-ID"]
        parsed = uuid.UUID(cid, version=4)
        assert parsed.version == 4


import time
from unittest.mock import patch

from django.http import HttpResponse
from django.test import RequestFactory

from apps.core.middleware import RequestTimingMiddleware


def _get_response(request):
    return HttpResponse("ok")


class TestRequestTimingMiddleware:
    """Test RequestTimingMiddleware measures and logs."""

    def test_adds_duration_header(self):
        factory = RequestFactory()
        request = factory.get("/test/")
        middleware = RequestTimingMiddleware(_get_response)
        middleware.process_request(request)
        response = HttpResponse("ok")
        response = middleware.process_response(request, response)
        assert "X-Request-Duration-Ms" in response
        duration = float(response["X-Request-Duration-Ms"])
        assert duration >= 0

    def test_slow_request_logs_warning(self):
        factory = RequestFactory()
        request = factory.get("/slow/")
        middleware = RequestTimingMiddleware(_get_response)
        middleware.process_request(request)
        # Simulate slow request
        time.sleep(0.01)
        request._start_time = time.perf_counter() - 0.6  # 600ms ago
        response = HttpResponse("ok")
        response.status_code = 200
        with patch("apps.core.middleware._timing_logger") as mock_logger:
            middleware.process_response(request, response)
            mock_logger.warning.assert_called_once()

    def test_fast_request_no_warning(self):
        factory = RequestFactory()
        request = factory.get("/fast/")
        middleware = RequestTimingMiddleware(_get_response)
        middleware.process_request(request)
        response = HttpResponse("ok")
        response.status_code = 200
        with patch("apps.core.middleware._timing_logger") as mock_logger:
            middleware.process_response(request, response)
            mock_logger.warning.assert_not_called()
