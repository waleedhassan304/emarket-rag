"""Property-based test for IndexUpdater delta selection by watermark.

# Feature: catalog-batch-ingestion, Property 7: Delta selection by watermark

For any set of products and a last-successful run finish time ``T``, a
delta-scoped run selects exactly the products whose ``updated_at`` is strictly
greater than ``T`` (products updated at or before the watermark are excluded).
With no prior succeeded run there is no watermark, so all in-scope in-stock
products are selected.

Validates: Requirements 6.4
"""

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from hypothesis.extra.django import TestCase

from django.utils import timezone

from apps.ai_service.index_updater import IndexUpdater
from apps.ai_service.models import IngestionRun
from apps.catalog.models import Product
from apps.identity.models import BrandAccount, Outlet, User


# One product spec: where its updated_at falls relative to the watermark and
# an offset (in seconds) so distinct products land at distinct timestamps.
_product_spec = st.fixed_dictionaries(
    {
        # "before" = strictly before T, "at" = exactly T, "after" = strictly after T
        "position": st.sampled_from(["before", "at", "after"]),
        "offset_seconds": st.integers(min_value=1, max_value=86_400),
    }
)


class DeltaWatermarkProperty(TestCase):
    """Property 7 — delta_queryset selects exactly updated_at > watermark."""

    @staticmethod
    def _make_brand(label):
        """Create a BrandAccount with its required owner user."""
        owner = User.objects.create_user(
            username=f"dw_owner_{label}",
            email=f"dw_owner_{label}@example.com",
            password="pw",
        )
        return BrandAccount.objects.create(
            name=f"DW Brand {label}", slug=f"dw-brand-{label}", owner=owner
        )

    @staticmethod
    def _make_outlet(brand, label):
        """Create an Outlet with its required OneToOne outlet user."""
        outlet_user = User.objects.create_user(
            username=f"dw_outlet_{brand.slug}_{label}",
            email=f"dw_outlet_{brand.slug}_{label}@example.com",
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
    def test_delta_selects_exactly_products_after_watermark(self, specs):
        brand = self._make_brand("A")
        outlet = self._make_outlet(brand, "A0")

        # A succeeded run establishes the watermark T.
        watermark = timezone.now()
        IngestionRun.objects.create(
            brand_account=brand,
            status=IngestionRun.STATUS_SUCCEEDED,
            run_type=IngestionRun.RUN_TYPE_FULL,
            trigger_source=IngestionRun.TRIGGER_MANUAL,
            finished_at=watermark,
        )

        expected_after = set()
        for i, spec in enumerate(specs):
            product = Product.objects.create(
                brand_account=brand,
                outlet=outlet,
                category=None,
                name=f"Product {i}",
                description="",
                external_key=f"SKU-{i}",
                in_stock=True,
                attributes={},
            )

            delta = timezone.timedelta(seconds=spec["offset_seconds"])
            if spec["position"] == "before":
                new_updated = watermark - delta
                included = False
            elif spec["position"] == "at":
                new_updated = watermark
                included = False  # strictly greater — exactly-at is excluded
            else:  # "after"
                new_updated = watermark + delta
                included = True

            # updated_at is auto_now; bypass it via update() after creation.
            Product.objects.filter(pk=product.pk).update(updated_at=new_updated)

            if included:
                expected_after.add(product.pk)

        updater = IndexUpdater(brand, outlet=outlet)
        selected = set(updater.delta_queryset().values_list("id", flat=True))

        # Exactly the strictly-after products are selected; before AND
        # exactly-at products are excluded.
        self.assertEqual(selected, expected_after)

    @settings(
        max_examples=100,
        deadline=None,
        suppress_health_check=[HealthCheck.too_slow],
    )
    @given(count=st.integers(min_value=0, max_value=12))
    def test_no_watermark_selects_all_in_scope_in_stock_products(self, count):
        """With no succeeded run, delta returns all in-scope in-stock products."""
        brand = self._make_brand("B")
        outlet = self._make_outlet(brand, "B0")

        expected = set()
        for i in range(count):
            product = Product.objects.create(
                brand_account=brand,
                outlet=outlet,
                category=None,
                name=f"Product {i}",
                description="",
                external_key=f"SKU-{i}",
                in_stock=True,
                attributes={},
            )
            expected.add(product.pk)

        # Sanity: no succeeded run exists for this scope, so no watermark.
        self.assertIsNone(IndexUpdater(brand, outlet=outlet).last_success_watermark())

        updater = IndexUpdater(brand, outlet=outlet)
        selected = set(updater.delta_queryset().values_list("id", flat=True))

        self.assertEqual(selected, expected)
