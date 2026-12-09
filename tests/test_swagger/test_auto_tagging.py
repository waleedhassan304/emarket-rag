"""Tests for PulseAutoSchema auto-tagging.

Requirements: 7.7, 7.8
"""

from unittest.mock import MagicMock, patch

import pytest

from apps.core.schema import APP_TAG_MAP, PulseAutoSchema


class TestAutoTagging:
    """Test PulseAutoSchema assigns correct tags."""

    @pytest.mark.parametrize(
        "app_label,expected_tag",
        list(APP_TAG_MAP.items()),
    )
    def test_assigns_correct_tag_from_app_tag_map(self, app_label, expected_tag):
        """Requirement 7.7: Correct tags assigned based on APP_TAG_MAP."""
        schema = PulseAutoSchema.__new__(PulseAutoSchema)

        mock_view = MagicMock()
        mock_view.__class__.__module__ = f"apps.{app_label}.views"
        schema.view = mock_view

        default_tag = app_label.replace("_", " ").title()
        with patch("drf_spectacular.openapi.AutoSchema.get_tags", return_value=[default_tag]):
            with patch.object(schema, "_get_default_tag", return_value=default_tag):
                result = schema.get_tags()

        assert result == [expected_tag]

    def test_explicit_extend_schema_tags_override(self):
        """Requirement 7.8: Explicit @extend_schema(tags=[...]) overrides auto-tagging."""
        schema = PulseAutoSchema.__new__(PulseAutoSchema)

        mock_view = MagicMock()
        mock_view.__class__.__module__ = "apps.identity.views"
        schema.view = mock_view

        explicit_tag = "CustomTag"
        with patch("drf_spectacular.openapi.AutoSchema.get_tags", return_value=[explicit_tag]):
            with patch.object(schema, "_get_default_tag", return_value="Identity"):
                result = schema.get_tags()

        assert result == [explicit_tag]

    def test_unknown_app_label_uses_title_case(self):
        """Requirement 4.6: Unknown app labels fall back to title case."""
        schema = PulseAutoSchema.__new__(PulseAutoSchema)

        mock_view = MagicMock()
        mock_view.__class__.__module__ = "apps.custom_app.views"
        schema.view = mock_view

        default_tag = "Custom App"
        with patch("drf_spectacular.openapi.AutoSchema.get_tags", return_value=[default_tag]):
            with patch.object(schema, "_get_default_tag", return_value=default_tag):
                result = schema.get_tags()

        assert result == ["Custom App"]
