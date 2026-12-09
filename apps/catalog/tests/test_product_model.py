"""Unit tests for the catalog Product model constraints and defaults.

Covers Requirements 1.2 and 1.3:
- UniqueConstraint on (brand_account, outlet, external_key)
- Field defaults (in_stock=True, attributes={})
- Same external_key allowed under a different outlet
"""
from django.db import IntegrityError, transaction
from django.test import TestCase

from apps.catalog.models import Product
from apps.identity.models import BrandAccount, Outlet, User


class ProductModelConstraintsTest(TestCase):
    """Test Product model unique constraint and field defaults."""

    @classmethod
    def setUpTestData(cls):
        cls.brand = BrandAccount.objects.create(
            name="Test Brand",
            slug="test-brand",
        )

        outlet_user_1 = User(
            username="prodmodel_outlet1",
            email="prodmodel_outlet1@test.com",
            role=User.ROLE_OUTLET,
        )
        outlet_user_1.set_unusable_password()
        outlet_user_1.save()
        cls.outlet = Outlet.objects.create(
            brand_account=cls.brand,
            user=outlet_user_1,
            name="Outlet One",
            phone="+111",
            address="Addr 1",
        )

        outlet_user_2 = User(
            username="prodmodel_outlet2",
            email="prodmodel_outlet2@test.com",
            role=User.ROLE_OUTLET,
        )
        outlet_user_2.set_unusable_password()
        outlet_user_2.save()
        cls.other_outlet = Outlet.objects.create(
            brand_account=cls.brand,
            user=outlet_user_2,
            name="Outlet Two",
            phone="+222",
            address="Addr 2",
        )

    def test_duplicate_brand_outlet_external_key_raises_integrity_error(self):
        """Two products sharing (brand_account, outlet, external_key) violate the unique constraint."""
        Product.objects.create(
            brand_account=self.brand,
            outlet=self.outlet,
            name="Product A",
            external_key="SKU-1",
        )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Product.objects.create(
                    brand_account=self.brand,
                    outlet=self.outlet,
                    name="Product A duplicate",
                    external_key="SKU-1",
                )

    def test_defaults_applied(self):
        """in_stock defaults to True and attributes defaults to an empty dict."""
        product = Product.objects.create(
            brand_account=self.brand,
            outlet=self.outlet,
            name="Default Product",
            external_key="SKU-DEFAULTS",
        )

        self.assertTrue(product.in_stock)
        self.assertEqual(product.attributes, {})

        # Reload from DB to confirm persisted defaults.
        reloaded = Product.objects.get(pk=product.pk)
        self.assertTrue(reloaded.in_stock)
        self.assertEqual(reloaded.attributes, {})

    def test_same_external_key_allowed_under_different_outlet(self):
        """The same external_key is allowed for a different outlet within the same brand."""
        Product.objects.create(
            brand_account=self.brand,
            outlet=self.outlet,
            name="Shared Key Product",
            external_key="SKU-SHARED",
        )

        # Should not raise: the unique constraint includes outlet, which differs.
        product = Product.objects.create(
            brand_account=self.brand,
            outlet=self.other_outlet,
            name="Shared Key Product Other Outlet",
            external_key="SKU-SHARED",
        )

        self.assertEqual(
            Product.objects.filter(
                brand_account=self.brand, external_key="SKU-SHARED"
            ).count(),
            2,
        )
        self.assertEqual(product.outlet, self.other_outlet)
