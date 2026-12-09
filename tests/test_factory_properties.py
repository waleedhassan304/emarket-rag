"""Property tests for test factories."""
import pytest
from tests.factories import UserFactory


class TestUserFactory:
    """Test UserFactory produces valid users."""

    @pytest.mark.django_db
    def test_user_factory_creates_valid_user(self):
        """Factory creates a user with expected defaults."""
        user = UserFactory()
        assert user.role == "consumer"
        assert user.is_staff is False
        assert user.username is not None
        assert user.email is not None

    @pytest.mark.django_db
    def test_user_factory_unique_usernames(self):
        """Each factory call produces a unique username."""
        users = [UserFactory() for _ in range(5)]
        usernames = [u.username for u in users]
        assert len(set(usernames)) == 5

    @pytest.mark.django_db
    def test_user_factory_password_works(self):
        """Factory user can authenticate with set password."""
        user = UserFactory()
        assert user.check_password("testpass123")
