"""Property-based test for CatalogExtractor tenant/outlet scoping.

# Feature: catalog-batch-ingestion, Property 2: Extraction tenant/outlet scoping

For any set of products across multiple brands and outlets, extraction scoped
to a given ``(brand_account, outlet)`` returns only products belonging to that
brand and outlet, and never a soft-deleted or out-of-stock product.

Validates: Requirements 1.4, 3.1, 3.4, 9.2
"""

from hypothesis import given, settings, HealthCheck
from hypothesis import strategies as st
from hypothesis.extra.django import TestCase

from apps.ai_service.extractor import CatalogExtractor
from apps.catalog.models import Product
from apps.identity.models import BrandAccount, Outlet, User


# One product spec: which brand ("A"/"B"), which outlet index within that brand,
# and its in_stock / soft-deleted flags.
_product_spec = st.fixed_dictionaries(
    {
        "brand": st.sampled_from(["A", "B"]),
        "outlet_index": st.integers(min_value=0, max_value=1),
        "in_stock": st.booleans(),
        "soft_deleted": st.booleans(),
    }
)


class ExtractionScopingProperty(TestCase):
    """Property 2 — extraction never leaks cross-tenant/outlet/stock data."""

    @staticmethod
    def _make_brand(label):
        """Create a BrandAccount with its required owner user."""
        owner = User.objects.create_user(
            username=f"owner_{label}",
            email=f"owner_{label}@example.com",
            password="pw",
        )
        return BrandAccount.objects.create(
            name=f"Brand {label}", slug=f"brand-{label}", owner=owner
        )

    @staticmethod
    def _make_outlet(brand, label):
        """Create an Outlet with its required OneToOne outlet user."""
        outlet_user = User.objects.create_user(
            username=f"outlet_{brand.slug}_{label}",
            email=f"outlet_{brand.slug}_{label}@example.com",
            password="pw",
            role=User.ROLE_OUTLET,
        )
        return Outlet.objects.create(
            brand_account=brand,
            user=outlet_user,
            name=f"Outlet {label}",
            phone="+1000",
            address="123 St",
        )

    @settings(max_examples=100, deadline=None,
              suppress_health_check=[HealthCheck.too_slow])
    @given(specs=st.lists(_product_spec, min_size=0, max_size=12))
    def test_extraction_scoped_to_brand_and_outlet(self, specs):
        # Two brands, each with two outlets.
        brand_a = self._make_brand("A")
        brand_b = self._make_brand("B")
        outlets = {
            "A": [self._make_outlet(brand_a, "A0"), self._make_outlet(brand_a, "A1")],
            "B": [self._make_outlet(brand_b, "B0"), self._make_outlet(brand_b, "B1")],
        }
        brands = {"A": brand_a, "B": brand_b}

        # Scope under test: brand A, outlet A0.
        scoped_brand = brand_a
        scoped_outlet = outlets["A"][0]

        expected_in_scope = set()
        for i, spec in enumerate(specs):
            brand = brands[spec["brand"]]
            outlet = outlets[spec["brand"]][spec["outlet_index"]]
            product = Product.objects.create(
                brand_account=brand,
                outlet=outlet,
                category=None,
                name=f"Product {i}",
                description="",
                # external_key unique within (brand, outlet) — index makes it so.
                external_key=f"SKU-{i}",
                in_stock=spec["in_stock"],
                attributes={},
            )
            if spec["soft_deleted"]:
                product.soft_delete()

            in_scope = (
                brand.id == scoped_brand.id
                and outlet.id == scoped_outlet.id
                and spec["in_stock"]
                and not spec["soft_deleted"]
            )
            if in_scope:
                expected_in_scope.add(
                    CatalogExtractor.build_id(
                        str(brand.id), str(outlet.id), product.external_key
                    )
                )

        # Run extraction scoped to brand A / outlet A0.
        records = list(CatalogExtractor(scoped_brand, outlet=scoped_outlet).extract())

        yielded_ids = set()
        for vector_id, _text, metadata in records:
            # Every yielded record carries the scoped brand + outlet.
            self.assertEqual(metadata["brand_uuid"], str(scoped_brand.id))
            self.assertEqual(metadata["outlet_uuid"], str(scoped_outlet.id))
            # Every yielded record is in-stock (out-of-stock never surfaces).
            self.assertTrue(metadata["in_stock"])
            yielded_ids.add(vector_id)

        # The yielded set equals exactly the expected in-scope set: no
        # cross-brand, cross-outlet, out-of-stock, or soft-deleted product
        # appears, and every in-scope product does.
        self.assertEqual(yielded_ids, expected_in_scope)
