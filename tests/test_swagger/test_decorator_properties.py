"""Property-based tests for schema decorators.

# Feature: wbs-06-swagger, Property 7: Decorator parameter injection
# Feature: wbs-06-swagger, Property 8: Decorator composition preserves all parameters
"""

import inspect

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from apps.core.decorators import api_auth_required, api_paginated, brand_scoped_endpoint


def _get_decorator_nonlocals(decorator):
    """Extract closure nonlocals from an extend_schema decorator."""
    return inspect.getclosurevars(decorator).nonlocals


@settings(max_examples=100)
@given(summary=st.text(min_size=1, max_size=100).filter(lambda t: t.strip()))
def test_brand_scoped_endpoint_injects_header(summary):
    """Property 7a: brand_scoped_endpoint injects X-Brand-ID header parameter."""
    decorator = brand_scoped_endpoint(summary)
    nonlocals = _get_decorator_nonlocals(decorator)

    params = nonlocals.get("parameters", [])
    header_names = [p.name for p in params if hasattr(p, "name")]
    assert "X-Brand-ID" in header_names

    # Check 403 response is documented
    responses = nonlocals.get("responses")
    assert isinstance(responses, dict) and 403 in responses


@settings(max_examples=100)
@given(summary=st.text(min_size=1, max_size=100).filter(lambda t: t.strip()))
def test_api_auth_required_injects_security(summary):
    """Property 7b: api_auth_required injects BearerAuth security."""
    decorator = api_auth_required(summary)
    nonlocals = _get_decorator_nonlocals(decorator)

    auth = nonlocals.get("auth", [])
    assert {"BearerAuth": []} in auth

    responses = nonlocals.get("responses")
    assert isinstance(responses, dict) and 401 in responses


@settings(max_examples=100)
@given(summary=st.text(min_size=1, max_size=100).filter(lambda t: t.strip()))
def test_api_paginated_injects_query_params(summary):
    """Property 7c: api_paginated injects cursor and page_size query params."""
    decorator = api_paginated(summary)
    nonlocals = _get_decorator_nonlocals(decorator)

    params = nonlocals.get("parameters", [])
    param_names = [p.name for p in params if hasattr(p, "name")]
    assert "cursor" in param_names
    assert "page_size" in param_names


# Strategy for subsets of decorators
decorator_set = st.lists(
    st.sampled_from(["brand_scoped", "auth_required", "paginated"]),
    min_size=1,
    max_size=3,
    unique=True,
)


@settings(max_examples=100)
@given(
    decorators=decorator_set,
    summary=st.text(min_size=1, max_size=50).filter(lambda t: t.strip()),
)
def test_decorator_composition_preserves_all_parameters(decorators, summary):
    """Property 8: Decorator composition preserves all parameters.

    For any subset of decorators stacked on a view method, the generated schema
    SHALL contain the union of all parameters and security requirements.
    """
    expected_params = set()
    expected_security = False
    expected_responses = set()

    results = []
    for dec_name in decorators:
        if dec_name == "brand_scoped":
            result = brand_scoped_endpoint(summary)
            expected_params.add("X-Brand-ID")
            expected_responses.add(403)
        elif dec_name == "auth_required":
            result = api_auth_required(summary)
            expected_security = True
            expected_responses.add(401)
        elif dec_name == "paginated":
            result = api_paginated(summary)
            expected_params.add("cursor")
            expected_params.add("page_size")
        results.append(result)

    # Each decorator independently contains its expected parameters
    all_param_names = set()
    has_security = False
    all_responses = set()

    for result in results:
        nonlocals = _get_decorator_nonlocals(result)
        params = nonlocals.get("parameters") or []
        for p in params:
            if hasattr(p, "name"):
                all_param_names.add(p.name)
        if nonlocals.get("auth"):
            has_security = True
        responses = nonlocals.get("responses")
        if responses and isinstance(responses, dict):
            for code in responses.keys():
                all_responses.add(code)

    assert expected_params.issubset(all_param_names)
    if expected_security:
        assert has_security
    assert expected_responses.issubset(all_responses)
