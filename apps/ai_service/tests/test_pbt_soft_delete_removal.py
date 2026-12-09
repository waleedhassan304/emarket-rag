"""Property-based test for IndexUpdater soft-delete removal.

# Feature: catalog-batch-ingestion, Property 9: Product soft-delete removes from index

For any set of products, after some are soft-deleted, ``IndexUpdater``
``remove_soft_deleted()`` computes the removal id set as exactly the
deterministic ids of the soft-deleted in-scope products -- and no id of a
still-active product.

Validates: Requirements 6.3, 6.4
"""

from unittest.mock import MagicMock, patch

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from hypothesis.extra.django import TestCase

from apps.ai_service.extractor import CatalogExtractor
from apps.ai_service.index_updater import IndexUpdater
from apps.catalog.models import Product
from apps.identity.models import BrandAccount, Outlet, User


# One product spec within the single scope under test: whether it is
# soft-deleted after creation. ``in_stock`` is varied to confirm that removal
# is driven by ``deleted_at`` alone (soft-deleted stock or non-stock products
# are all removed; active ones are never removed regardless of stock).
_product_spec = st.fixed_dictionaries(
    {
        "soft_deleted": st.booleans(),
        "in_stock": st.booleans(),
    }
)


class SoftDeleteRemovalProperty(TestCase):
    """Property 9 -- removal id set is exactly the soft-deleted in-scope ids."""

    @staticmethod
    def _make_brand(label):
        """Create a BrandAccount with its required owner user."""
        owner = User.objects.create_user(
            username=f"sd_owner_{label}",
            email=f"sd_owner_{label}@example.com",
            password="pw",
        )
        return BrandAccount.objects.create(
            name=f"Brand {label}", slug=f"sd-brand-{label}", owner=owner
        )

    @staticmethod
    def _make_outlet(brand, label):
        """Create an Outlet with its required OneToOne outlet user."""
        outlet_user = User.objects.create_user(
            username=f"sd_outlet_{brand.slug}_{label}",
            email=f"sd_outlet_{brand.slug}_{label}@example.com",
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

    @settings(
        max_examples=100,
        deadline=None,
        suppress_health_check=[HealthCheck.too_slow],
    )
    @given(specs=st.lists(_product_spec, min_size=0, max_size=12))
    def test_remove_soft_deleted_matches_deleted_id_set(self, specs):
        brand = self._make_brand("A")
        outlet = self._make_outlet(brand, "A0")

        expected_removed = set()
        active_ids = set()
        for i, spec in enumerate(specs):
            product = Product.objects.create(
                brand_account=brand,
                outlet=outlet,
                category=None,
                name=f"Product {i}",
                description="",
                external_key=f"SKU-{i}",
                in_stock=spec["in_stock"],
                attributes={},
            )
            vector_id = CatalogExtractor.build_id(
                str(brand.id), str(outlet.id), product.external_key
            )
            if spec["soft_deleted"]:
                product.soft_delete()
                expected_removed.add(vector_id)
            else:
                active_ids.add(vector_id)

        mock_index = MagicMock()
        # Patch the prefix fallback to a no-op so the empty case asserts cleanly
        # (no in-DB soft-deleted ids => no removal, not a prefix search hit).
        with patch.object(
            IndexUpdater, "_get_index", return_value=mock_index
        ), patch(
            "apps.ai_service.connection.search_ids_by_prefix",
            return_value=[],
            create=True,
        ):
            updater = IndexUpdater(brand, outlet=outlet)
            removed_count = updater.remove_soft_deleted()

        if expected_removed:
            self.assertEqual(removed_count, len(expected_removed))
            mock_index.remove_datapoints.assert_called_once()
            _, kwargs = mock_index.remove_datapoints.call_args
            removed_ids = set(kwargs["datapoint_ids"])
            # The removal set equals exactly the soft-deleted in-scope ids.
            self.assertEqual(removed_ids, expected_removed)
            # No still-active product's id appears in the removal set.
            self.assertTrue(removed_ids.isdisjoint(active_ids))
        else:
            # No soft-deleted products => no-op: remove_datapoints not called.
            self.assertEqual(removed_count, 0)
            mock_index.remove_datapoints.assert_not_called()
