"""Property-based tests for EnvelopeRenderer and EnvelopeExceptionHandler.

# Feature: wbs-06-swagger, Property 1: Envelope structure invariant
# Feature: wbs-06-swagger, Property 2: Error envelope invariant
# Feature: wbs-06-swagger, Property 3: Field attribution in error responses
"""

import json
from unittest.mock import MagicMock

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from rest_framework.exceptions import (
    AuthenticationFailed,
    MethodNotAllowed,
    NotFound,
    PermissionDenied,
    Throttled,
    ValidationError,
)

from apps.core.exception_handlers import envelope_exception_handler
from apps.core.renderers import EnvelopeRenderer

# Strategy for JSON-serializable values
json_values = st.recursive(
    st.none()
    | st.booleans()
    | st.integers()
    | st.floats(allow_nan=False, allow_infinity=False)
    | st.text(),
    lambda children: st.lists(children) | st.dictionaries(st.text(min_size=1), children),
    max_leaves=10,
)


@settings(max_examples=100)
@given(data=json_values)
def test_envelope_structure_invariant(data):
    """Property 1: Envelope structure invariant.

    For any JSON-serializable value passed through EnvelopeRenderer,
    the rendered output SHALL contain exactly three top-level keys:
    data, meta, and errors, with errors set to null.
    """
    renderer = EnvelopeRenderer()

    mock_request = MagicMock()
    mock_request.correlation_id = "test-123"

    mock_response = MagicMock()
    mock_response.status_code = 200

    renderer_context = {"request": mock_request, "response": mock_response}

    result = renderer.render(data, renderer_context=renderer_context)
    parsed = json.loads(result)

    assert set(parsed.keys()) == {"data", "meta", "errors"}
    assert parsed["errors"] is None
    assert "request_id" in parsed["meta"]
    assert "timestamp" in parsed["meta"]


# DRF exception classes to test
exception_classes = st.sampled_from([
    ValidationError,
    NotFound,
    PermissionDenied,
    AuthenticationFailed,
    Throttled,
    MethodNotAllowed,
])


@settings(max_examples=100)
@given(
    exc_class=exception_classes,
    detail=st.text(min_size=1, max_size=100).filter(lambda t: t.strip()),
)
def test_error_envelope_invariant(exc_class, detail):
    """Property 2: Error envelope invariant.

    For any DRF exception type, the output SHALL have data set to null
    and errors as a non-empty list with code, message, and field keys.
    """
    # Create exception — MethodNotAllowed needs method arg
    if exc_class == MethodNotAllowed:
        exc = exc_class("GET")
    elif exc_class == Throttled:
        exc = exc_class(wait=60)
    else:
        exc = exc_class(detail=detail)

    mock_request = MagicMock()
    mock_request.correlation_id = "test-456"
    context = {"request": mock_request, "view": MagicMock()}

    response = envelope_exception_handler(exc, context)

    assert response is not None
    assert response.data["data"] is None
    assert isinstance(response.data["errors"], list)
    assert len(response.data["errors"]) > 0
    for error in response.data["errors"]:
        assert "code" in error
        assert "message" in error
        assert "field" in error


@settings(max_examples=100)
@given(
    fields=st.dictionaries(
        keys=st.from_regex(r"[a-z][a-z_]{1,15}", fullmatch=True),
        values=st.lists(st.text(min_size=1, max_size=50).filter(lambda t: t.strip()), min_size=1, max_size=3),
        min_size=1,
        max_size=5,
    )
)
def test_field_attribution_in_error_responses(fields):
    """Property 3: Field attribution in error responses.

    For any ValidationError with field-level errors, the handler SHALL produce
    one error entry per field with field attribute set to the field name.
    """
    exc = ValidationError(detail=fields)

    mock_request = MagicMock()
    mock_request.correlation_id = "test-789"
    context = {"request": mock_request, "view": MagicMock()}

    response = envelope_exception_handler(exc, context)

    assert response.data["data"] is None
    errors = response.data["errors"]

    # Each field should appear in errors with correct field name
    for field_name, messages in fields.items():
        field_errors = [e for e in errors if e["field"] == field_name]
        assert len(field_errors) == len(messages), (
            f"Expected {len(messages)} errors for field '{field_name}', got {len(field_errors)}"
        )


@settings(max_examples=100)
@given(detail=st.text(min_size=1, max_size=100).filter(lambda t: t.strip()))
def test_non_field_errors_have_null_field(detail):
    """Property 3 (complement): Non-field errors have field set to null."""
    exc = ValidationError(detail=[detail])

    mock_request = MagicMock()
    mock_request.correlation_id = "test-abc"
    context = {"request": mock_request, "view": MagicMock()}

    response = envelope_exception_handler(exc, context)

    for error in response.data["errors"]:
        assert error["field"] is None
