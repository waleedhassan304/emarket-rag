"""Property tests for User model."""
import pytest
from hypothesis import given, settings, HealthCheck
from hypothesis import strategies as st

from apps.identity.models import User


email_strategy = st.emails()
role_strategy = st.sampled_from(["consumer", "brand", "admin"])


@pytest.mark.django_db
class TestUserCreation:
    """Property 6: User creation round-trip."""

    @settings(max_examples=3, deadline=None, suppress_health_check=[HealthCheck.too_slow])
    @given(email=email_strategy, role=role_strategy)
    def test_user_creation_round_trip(self, email, role):
        """Create user, read back, verify fields match."""
        user = User.objects.create_user(email=email, password="TestPass123!", role=role)
        retrieved = User.all_objects.get(pk=user.pk)

        assert retrieved.role == role
        assert retrieved.is_active is True
        assert retrieved.is_staff is False
        assert retrieved.check_password("TestPass123!")
        assert retrieved.password != "TestPass123!"

        # Cleanup
        user.delete()

    def test_create_user_without_email_raises(self):
        """Verify ValueError when no email."""
        with pytest.raises(ValueError, match="email"):
            User.objects.create_user(email="", password="test123")

    def test_create_superuser_sets_staff_and_superuser(self):
        """Verify superuser has is_staff=True and is_superuser=True."""
        user = User.objects.create_superuser(email="admin@test.com", password="admin123")
        assert user.is_staff is True
        assert user.is_superuser is True
        assert user.role == "admin"