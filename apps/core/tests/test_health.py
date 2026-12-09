"""Unit tests for health check endpoints."""
from unittest.mock import MagicMock, patch

import pytest
from rest_framework.test import APIClient


@pytest.mark.django_db
class TestHealthCheckView:
    """Test /health/ endpoint."""

    def test_returns_200_when_healthy(self):
        client = APIClient()
        with patch("apps.core.views.connection") as mock_conn, \
             patch("django.core.cache.cache") as mock_cache, \
             patch("pulse.celery.app") as mock_app:
            mock_conn.ensure_connection = MagicMock()
            mock_cache.set = MagicMock()
            mock_inspector = MagicMock()
            mock_inspector.ping.return_value = {"worker1": {"ok": "pong"}}
            mock_app.control.inspect.return_value = mock_inspector
            response = client.get("/health/")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "healthy"
        assert "checks" in data
        assert "version" in data
        assert "timestamp" in data

    def test_returns_503_when_db_down(self):
        client = APIClient()
        with patch("apps.core.views.connection") as mock_conn:
            mock_conn.ensure_connection.side_effect = Exception("DB down")
            response = client.get("/health/")
        assert response.status_code == 503
        assert response.json()["status"] == "unhealthy"
        assert response.json()["checks"]["database"] == "error"


@pytest.mark.django_db
class TestLivenessView:
    """Test /health/live endpoint."""

    def test_returns_200_always(self):
        client = APIClient()
        response = client.get("/health/live")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "healthy"
        assert "timestamp" in data

    def test_no_auth_required(self):
        client = APIClient()
        response = client.get("/health/live")
        assert response.status_code == 200


@pytest.mark.django_db
class TestReadinessView:
    """Test /health/ready endpoint."""

    def test_returns_200_when_all_healthy(self):
        client = APIClient()
        with patch("apps.core.views.connection") as mock_conn, \
             patch("django.core.cache.cache") as mock_cache, \
             patch("pulse.celery.app") as mock_app:
            mock_conn.ensure_connection = MagicMock()
            mock_cache.set = MagicMock()
            mock_inspector = MagicMock()
            mock_inspector.ping.return_value = {"worker1": {"ok": "pong"}}
            mock_app.control.inspect.return_value = mock_inspector
            response = client.get("/health/ready")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "healthy"

    def test_returns_503_when_db_down(self):
        client = APIClient()
        with patch("apps.core.views.connection") as mock_conn:
            mock_conn.ensure_connection.side_effect = Exception("DB down")
            response = client.get("/health/ready")
        assert response.status_code == 503
        assert response.json()["checks"]["database"] == "error"

    def test_degraded_when_redis_down(self):
        client = APIClient()
        with patch("apps.core.views.connection") as mock_conn, \
             patch("django.core.cache.cache") as mock_cache, \
             patch("pulse.celery.app") as mock_app:
            mock_conn.ensure_connection = MagicMock()
            mock_cache.set.side_effect = Exception("Redis down")
            mock_inspector = MagicMock()
            mock_inspector.ping.return_value = {"worker1": {"ok": "pong"}}
            mock_app.control.inspect.return_value = mock_inspector
            response = client.get("/health/ready")
        assert response.status_code == 200
        assert response.json()["status"] == "degraded"
        assert response.json()["checks"]["redis"] == "error"

    def test_degraded_when_no_celery_workers(self):
        client = APIClient()
        with patch("apps.core.views.connection") as mock_conn, \
             patch("django.core.cache.cache") as mock_cache, \
             patch("pulse.celery.app") as mock_app:
            mock_conn.ensure_connection = MagicMock()
            mock_cache.set = MagicMock()
            mock_inspector = MagicMock()
            mock_inspector.ping.return_value = None
            mock_app.control.inspect.return_value = mock_inspector
            response = client.get("/health/ready")
        assert response.status_code == 200
        assert response.json()["status"] == "degraded"
        assert response.json()["checks"]["celery"] == "no_workers"
