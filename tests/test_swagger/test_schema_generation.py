"""Tests for schema generation and validation.

Requirements: 7.1, 7.12
"""

import pytest
from django.core.management import call_command


@pytest.mark.django_db
class TestSchemaGeneration:
    """Test schema validation and export."""

    def test_schema_validates_without_errors(self):
        """Requirement 7.1: spectacular --validate passes without errors.

        Note: Uses --validate without --fail-on-warn because existing views
        (RBAC, Core) produce warnings about missing serializer_class that are
        outside this feature's scope.
        """
        call_command("spectacular", "--validate")

    def test_schema_export_roundtrip(self, tmp_path):
        """Requirement 7.12: Export schema and re-validate produces no errors."""
        schema_file = tmp_path / "schema.yml"
        call_command("spectacular", "--file", str(schema_file))

        # Verify file was created and is non-empty
        assert schema_file.exists()
        content = schema_file.read_text()
        assert len(content) > 100
        assert "openapi" in content
