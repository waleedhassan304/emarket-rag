"""RBAC test factories."""
import factory
from django.contrib.auth import get_user_model

from apps.identity.models import BrandAccount

from django.contrib.auth.models import Group
from apps.rbac.models import UserOrganizationRole

User = get_user_model()


class UserFactory(factory.django.DjangoModelFactory):
    """Factory for User model."""

    class Meta:
        model = User

    username = factory.Sequence(lambda n: f"rbac_user{n}")
    email = factory.LazyAttribute(lambda o: f"{o.username}@test.com")
    role = "consumer"
    is_active = True
    is_staff = False
    password = factory.PostGenerationMethodCall("set_password", "testpass123")


class BrandAccountFactory(factory.django.DjangoModelFactory):
    """Factory for BrandAccount model."""

    class Meta:
        model = BrandAccount

    name = factory.Sequence(lambda n: f"Brand {n}")
    slug = factory.Sequence(lambda n: f"brand-{n}")
    is_active = True
    owner = factory.SubFactory(UserFactory)


class GroupFactory(factory.django.DjangoModelFactory):
    """Factory for Group model."""

    class Meta:
        model = Group

    name = factory.Sequence(lambda n: f"group_{n}")


class UserOrganizationRoleFactory(factory.django.DjangoModelFactory):
    """Factory for UserOrganizationRole model."""

    class Meta:
        model = UserOrganizationRole

    user = factory.SubFactory(UserFactory)
    group = factory.SubFactory(GroupFactory)
    brand_account = factory.SubFactory(BrandAccountFactory)
    is_active = True
    assigned_by = None
