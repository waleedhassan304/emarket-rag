"""Test factories for Pulse."""
import factory
from django.contrib.auth import get_user_model

User = get_user_model()


class UserFactory(factory.django.DjangoModelFactory):
    """Factory for User model."""

    class Meta:
        model = User

    username = factory.Sequence(lambda n: f"user{n}")
    email = factory.LazyAttribute(lambda o: f"{o.username}@example.com")
    role = "consumer"
    is_active = True
    is_staff = False
    password = factory.PostGenerationMethodCall("set_password", "testpass123")
