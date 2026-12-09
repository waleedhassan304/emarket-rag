"""Property tests for APIDeprecationMiddleware.

Feature: wbs-08-mobile-web-api
"""
import re

import pytest
from django.http import HttpResponse
from django.test import RequestFactory, override_settings
from hypothesis import given, settings
from hypothesis import strategies as st

from apps.core.middleware import APIDeprecationMiddleware

ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _get_response(request):
    return HttpResponse("ok")


def _make_request_with_version(version):
    """Create a request and attach a version attribute."""
    factory = RequestFactory()
    request = factory.get("/api/v1/test/")
    request.version = version
    return request


# Strategy: version strings like "v1", "v2", "v3" etc.
version_strategy = st.from_regex(r"v[1-9][0-9]{0,2}", fullmatch=True)

# Strategy: ISO date strings
iso_date_strategy = st.dates().map(lambda d: d.isoformat())


# Feature: wbs-08-mobile-web-api, Property 1: Deprecation Header Pairing Invariant
class TestDeprecationHeaderPairingInvariant:
    """Property 1: For any request, either both X-API-Deprecated and X-API-Sunset
    headers are present or neither is present. They never appear independently."""

    @settings(max_examples=100, deadline=None)
    @given(
        version=version_strategy,
        schedule_versions=st.lists(version_strategy, min_size=0, max_size=5, unique=True),
        schedule_dates=st.lists(iso_date_strategy, min_size=0, max_size=5),
    )
    def test_both_headers_present_or_neither(self, version, schedule_versions, schedule_dates):
        """Both deprecation headers appear together or neither appears."""
        # Build a random deprecation schedule
        pairs = zip(schedule_versions, schedule_dates)
        schedule = dict(pairs)

        with override_settings(API_DEPRECATION_SCHEDULE=schedule):
            request = _make_request_with_version(version)
            response = HttpResponse("ok")
            middleware = APIDeprecationMiddleware(_get_response)
            response = middleware.process_response(request, response)

            has_deprecated = "X-API-Deprecated" in response
            has_sunset = "X-API-Sunset" in response
            assert has_deprecated == has_sunset, (
                f"Header pairing violated: X-API-Deprecated={has_deprecated}, "
                f"X-API-Sunset={has_sunset} for version={version}, schedule={schedule}"
            )

    @settings(max_examples=100, deadline=None)
    @given(version=version_strategy)
    def test_no_headers_when_schedule_empty(self, version):
        """No deprecation headers when schedule is empty."""
        with override_settings(API_DEPRECATION_SCHEDULE={}):
            request = _make_request_with_version(version)
            response = HttpResponse("ok")
            middleware = APIDeprecationMiddleware(_get_response)
            response = middleware.process_response(request, response)

            assert "X-API-Deprecated" not in response
            assert "X-API-Sunset" not in response

    def test_no_headers_when_version_not_in_schedule(self):
        """No headers when version is not deprecated."""
        with override_settings(API_DEPRECATION_SCHEDULE={"v1": "2025-12-31"}):
            request = _make_request_with_version("v2")
            response = HttpResponse("ok")
            middleware = APIDeprecationMiddleware(_get_response)
            response = middleware.process_response(request, response)

            assert "X-API-Deprecated" not in response
            assert "X-API-Sunset" not in response

    def test_both_headers_when_version_in_schedule(self):
        """Both headers present when version is deprecated."""
        with override_settings(API_DEPRECATION_SCHEDULE={"v1": "2025-12-31"}):
            request = _make_request_with_version("v1")
            response = HttpResponse("ok")
            middleware = APIDeprecationMiddleware(_get_response)
            response = middleware.process_response(request, response)

            assert response["X-API-Deprecated"] == "true"
            assert response["X-API-Sunset"] == "2025-12-31"


# Feature: wbs-08-mobile-web-api, Property 2: Deprecated Version Headers Contain Valid ISO Date
class TestDeprecatedVersionHeadersValidISODate:
    """Property 2: When version is in schedule, X-API-Sunset matches YYYY-MM-DD."""

    @settings(max_examples=100, deadline=None)
    @given(
        version=version_strategy,
        sunset_date=iso_date_strategy,
    )
    def test_sunset_header_is_valid_iso_date(self, version, sunset_date):
        """X-API-Sunset contains a valid ISO 8601 YYYY-MM-DD date."""
        schedule = {version: sunset_date}

        with override_settings(API_DEPRECATION_SCHEDULE=schedule):
            request = _make_request_with_version(version)
            response = HttpResponse("ok")
            middleware = APIDeprecationMiddleware(_get_response)
            response = middleware.process_response(request, response)

            assert response["X-API-Deprecated"] == "true"
            sunset_value = response["X-API-Sunset"]
            assert ISO_DATE_RE.match(sunset_value), (
                f"X-API-Sunset '{sunset_value}' does not match YYYY-MM-DD"
            )
            assert sunset_value == sunset_date

    @settings(max_examples=100, deadline=None)
    @given(
        version=version_strategy,
        sunset_date=iso_date_strategy,
        other_versions=st.lists(version_strategy, min_size=0, max_size=3, unique=True),
        other_dates=st.lists(iso_date_strategy, min_size=0, max_size=3),
    )
    def test_correct_date_for_version(self, version, sunset_date, other_versions, other_dates):
        """Each version maps to its own sunset date."""
        schedule = dict(zip(other_versions, other_dates))
        schedule[version] = sunset_date  # ensure our version is in schedule

        with override_settings(API_DEPRECATION_SCHEDULE=schedule):
            request = _make_request_with_version(version)
            response = HttpResponse("ok")
            middleware = APIDeprecationMiddleware(_get_response)
            response = middleware.process_response(request, response)

            assert response["X-API-Sunset"] == sunset_date
