"""Tests for documentation endpoints.

Requirements: 7.2, 7.3, 7.4, 7.9
"""

import pytest
from django.test import override_settings
from django.urls import clear_url_caches


@pytest.mark.django_db
class TestDocumentationEndpoints:
    """Test Swagger UI, ReDoc, and schema endpoints."""

    def test_swagger_ui_returns_200_with_html(self, client):
        """Requirement 7.2: GET /api/docs/ returns 200 with Swagger UI HTML."""
        response = client.get("/api/docs/")
        assert response.status_code == 200
        assert "text/html" in response["Content-Type"]
        assert b"swagger" in response.content.lower()

    def test_redoc_returns_200_with_html(self, client):
        """Requirement 7.3: GET /api/docs/redoc/ returns 200 with ReDoc HTML."""
        response = client.get("/api/docs/redoc/")
        assert response.status_code == 200
        assert "text/html" in response["Content-Type"]
        assert b"redoc" in response.content.lower()

    def test_schema_returns_200_with_openapi(self, client):
        """Requirement 7.4: GET /api/schema/ returns 200 with valid OpenAPI document."""
        import yaml

        response = client.get("/api/schema/")
        assert response.status_code == 200
        # drf-spectacular returns application/vnd.oai.openapi content type
        data = yaml.safe_load(response.content)
        assert data["info"]["title"] == "Pulse API"
        assert data["info"]["version"] in ("1.0.0", "1.0.0 (v1)")
        assert "openapi" in data


@pytest.mark.django_db
class TestConditionalServing:
    """Test conditional serving returns 404 in production."""

    @override_settings(ROOT_URLCONF="tests.test_swagger._urls_production")
    def test_swagger_ui_returns_404_in_production(self, client):
        """Requirement 7.9: Swagger UI returns 404 in production."""
        clear_url_caches()
        response = client.get("/api/docs/")
        assert response.status_code == 404

    @override_settings(ROOT_URLCONF="tests.test_swagger._urls_production")
    def test_redoc_returns_404_in_production(self, client):
        """Requirement 7.9: ReDoc returns 404 in production."""
        clear_url_caches()
        response = client.get("/api/docs/redoc/")
        assert response.status_code == 404

    @override_settings(ROOT_URLCONF="tests.test_swagger._urls_production")
    def test_schema_returns_404_in_production(self, client):
        """Requirement 7.9: Schema endpoint returns 404 in production."""
        clear_url_caches()
        response = client.get("/api/schema/")
        assert response.status_code == 404
