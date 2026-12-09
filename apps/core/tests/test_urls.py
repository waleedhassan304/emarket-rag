"""Unit tests for URL resolution."""
import pytest
from django.urls import resolve, reverse
from django.urls.exceptions import Resolver404


@pytest.mark.django_db
class TestURLResolution:
    """Test all URL patterns resolve correctly."""

    def test_health_check_resolves(self):
        match = resolve("/health/")
        assert match.view_name == "health-check"

    def test_swagger_docs_resolves(self):
        match = resolve("/api/docs/")
        assert match.view_name == "swagger-ui"

    def test_redoc_resolves(self):
        match = resolve("/api/docs/redoc/")
        assert match.view_name == "redoc"

    def test_schema_resolves(self):
        match = resolve("/api/schema/")
        assert match.view_name == "schema"

    def test_admin_resolves(self):
        match = resolve("/admin/")
        assert match is not None