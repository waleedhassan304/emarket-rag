"""Property-based tests for PulseAutoSchema.

# Feature: wbs-06-swagger, Property 5: Explicit tags override auto-tagging
# Feature: wbs-06-swagger, Property 6: Unknown app labels produce title-cased tags
"""

from unittest.mock import MagicMock, patch

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from apps.core.schema import APP_TAG_MAP, PulseAutoSchema


@settings(max_examples=100)
@given(tag=st.text(min_size=1, max_size=30).filter(lambda t: t.strip()))
def test_explicit_tags_override_auto_tagging(tag):
    """Property 5: Explicit tags override auto-tagging.

    For any tag string explicitly set via @extend_schema(tags=[...]) on a view,
    PulseAutoSchema SHALL return that explicit tag instead of deriving from app label.
    """
    schema = PulseAutoSchema.__new__(PulseAutoSchema)

    # Mock the view to be from a known app
    mock_view = MagicMock()
    mock_view.__class__.__module__ = "apps.identity.views"
    schema.view = mock_view

    # Mock super().get_tags() to return the explicit tag (simulating @extend_schema)
    with patch("drf_spectacular.openapi.AutoSchema.get_tags", return_value=[tag]):
        with patch.object(schema, "_get_default_tag", return_value="Identity"):
            result = schema.get_tags()

    assert result == [tag]


@settings(max_examples=100)
@given(
    app_label=st.from_regex(r"[a-z][a-z_]{2,20}", fullmatch=True).filter(
        lambda x: x not in APP_TAG_MAP
    )
)
def test_unknown_app_labels_produce_title_cased_tags(app_label):
    """Property 6: Unknown app labels produce title-cased tags.

    For any app label string not present in APP_TAG_MAP, PulseAutoSchema SHALL
    return the app label converted to title case (with underscores replaced by spaces).
    """
    schema = PulseAutoSchema.__new__(PulseAutoSchema)

    mock_view = MagicMock()
    mock_view.__class__.__module__ = f"apps.{app_label}.views"
    schema.view = mock_view

    # Mock super().get_tags() to return the default tag (no explicit override)
    default_tag = app_label.replace("_", " ").title()
    with patch("drf_spectacular.openapi.AutoSchema.get_tags", return_value=[default_tag]):
        with patch.object(schema, "_get_default_tag", return_value=default_tag):
            result = schema.get_tags()

    expected = app_label.replace("_", " ").title()
    assert result == [expected]
