"""Property tests for RBAC models — Properties 2 and 3."""
import pytest
from django.contrib.auth.models import Group
from django.db import IntegrityError
from hypothesis import given, settings
from hypothesis import strategies as st

from apps.identity.models import BrandAccount, User
from apps.rbac.models import UserOrganizationRole


@pytest.mark.django_db(transaction=True)
class TestUniqueConstraintProperty:
    """Property 2: Unique Constraint on Role Assignment."""

    # Feature: wbs-03-rbac, Property 2: Unique Constraint on Role Assignment

    @settings(max_examples=10, deadline=None)
    @given(group_name=st.sampled_from(["consumer", "brand_staff", "brand_admin", "brand_owner", "platform_admin"]))
    def test_duplicate_role_raises_integrity_error(self, group_name):
        """For any user/group/brand triple, a second record raises IntegrityError."""
        import uuid
        unique = uuid.uuid4().hex[:8]
        user = User.objects.create_user(
            email=f"prop2_{group_name}_{unique}@test.com", password="pass"
        )
        brand = BrandAccount.objects.create(
            name=f"Brand {unique}", slug=f"brand-{unique}-{group_name}"
        )
        group, _ = Group.objects.get_or_create(name=group_name)

        UserOrganizationRole.objects.create(user=user, group=group, brand_account=brand)

        with pytest.raises(IntegrityError):
            UserOrganizationRole.objects.create(user=user, group=group, brand_account=brand)


@pytest.mark.django_db
class TestCascadeDeleteProperty:
    """Property 3: Cascade Delete Preserves Data Integrity."""

    # Feature: wbs-03-rbac, Property 3: Cascade Delete Preserves Data Integrity

    def test_user_delete_cascades_roles(self):
        """Deleting a user removes all their UserOrganizationRole records."""
        user = User.objects.create_user(email="cascade1@test.com", password="pass")
        group, _ = Group.objects.get_or_create(name="consumer")
        brand = BrandAccount.objects.create(name="Cascade Brand", slug="cascade-brand")

        UserOrganizationRole.objects.create(user=user, group=group, brand_account=brand)
        UserOrganizationRole.objects.create(user=user, group=group, brand_account=None)

        user_id = user.id
        user.delete()

        assert UserOrganizationRole.all_objects.filter(user_id=user_id).count() == 0

    def test_brand_delete_cascades_roles(self):
        """Deleting a brand removes all UserOrganizationRole records for that brand."""
        user = User.objects.create_user(email="cascade2@test.com", password="pass")
        group, _ = Group.objects.get_or_create(name="brand_admin")
        brand = BrandAccount.objects.create(name="Delete Brand", slug="delete-brand")

        UserOrganizationRole.objects.create(user=user, group=group, brand_account=brand)

        brand_id = brand.id
        brand.delete()

        assert UserOrganizationRole.all_objects.filter(brand_account_id=brand_id).count() == 0
