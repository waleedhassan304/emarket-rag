"""Tests for schema decorators.

Requirements: 7.10, 7.11
"""

import inspect

import pytest

from apps.core.decorators import api_auth_required, api_paginated, brand_scoped_endpoint


def _get_decorator_nonlocals(decorator):
    """Extract closure nonlocals from an extend_schema decorator."""
    return inspect.getclosurevars(decorator).nonlocals


class TestSchemaDecorators:
    """Test schema decorator parameter injection."""

    def test_brand_scoped_adds_x_brand_id_parameter(self):
        """Requirement 7.10: brand_scoped_endpoint adds X-Brand-ID to schema."""
        decorator = brand_scoped_endpoint("List items")
        nonlocals = _get_decorator_nonlocals(decorator)

        params = nonlocals.get("parameters", [])
        param_names = [p.name for p in params if hasattr(p, "name")]
        assert "X-Brand-ID" in param_names

        # Verify it's a required header parameter
        brand_param = next(p for p in params if p.name == "X-Brand-ID")
        assert brand_param.required is True
        assert brand_param.location == "header"

    def test_stacking_multiple_decorators_produces_all_params(self):
        """Requirement 7.11: Stacking decorators produces all expected params and security."""
        brand_dec = brand_scoped_endpoint("Create item")
        auth_dec = api_auth_required("Create item")
        paginated_dec = api_paginated("List items")

        # Collect all parameters
        all_params = set()
        for dec in [brand_dec, auth_dec, paginated_dec]:
            nonlocals = _get_decorator_nonlocals(dec)
            for p in nonlocals.get("parameters") or []:
                if hasattr(p, "name"):
                    all_params.add(p.name)

        assert "X-Brand-ID" in all_params
        assert "cursor" in all_params
        assert "page_size" in all_params

        # Check security
        auth_nonlocals = _get_decorator_nonlocals(auth_dec)
        assert {"BearerAuth": []} in auth_nonlocals.get("auth", [])

        # Check responses
        brand_nonlocals = _get_decorator_nonlocals(brand_dec)
        assert 403 in (brand_nonlocals.get("responses") or {})
        assert 401 in (auth_nonlocals.get("responses") or {})

    def test_api_auth_required_adds_bearer_security(self):
        """api_auth_required adds BearerAuth security requirement."""
        decorator = api_auth_required("Get profile")
        nonlocals = _get_decorator_nonlocals(decorator)

        auth = nonlocals.get("auth", [])
        assert {"BearerAuth": []} in auth

    def test_api_paginated_adds_cursor_and_page_size(self):
        """api_paginated adds cursor and page_size query parameters."""
        decorator = api_paginated("List records")
        nonlocals = _get_decorator_nonlocals(decorator)

        params = nonlocals.get("parameters", [])
        param_names = [p.name for p in params if hasattr(p, "name")]
        assert "cursor" in param_names
        assert "page_size" in param_names
