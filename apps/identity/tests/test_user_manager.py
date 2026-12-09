"""Unit tests for User model."""
import pytest
from django.contrib.auth import get_user_model

User = get_user_model()


@pytest.mark.django_db
class TestUserModel:
    """Test User model methods."""

    def test_create_user(self):
        user = User.objects.create_user(username="testuser", email="test@example.com", password="pass123")
        assert user.username == "testuser"
        assert user.email == "test@example.com"
        assert user.is_staff is False
        assert user.is_superuser is False
        assert user.check_password("pass123")

    def test_create_superuser(self):
        user = User.objects.create_superuser(username="admin", email="admin@example.com", password="pass123")
        assert user.is_staff is True
        assert user.is_superuser is True

    def test_create_user_without_username_raises(self):
        with pytest.raises(ValueError):
            User.objects.create_user(username="", email="test@example.com", password="pass123")
