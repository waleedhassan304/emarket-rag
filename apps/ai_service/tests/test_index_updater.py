"""Unit tests for ``apps.ai_service.index_updater.IndexUpdater``.

Covers the Vertex batch-index-update half of the ingestion pipeline with the
Vertex index handle mocked (never a real Vertex/GCS call):

- ``batch_update`` triggers ``index.update_embeddings`` with the exact
  ``contents_delta_uri`` passed in.
- ``batch_update`` surfaces an LRO/SDK error as :class:`IndexUpdateError`
  (both when ``update_embeddings`` raises and when the returned LRO
  ``.result()`` raises).
- ``remove_soft_deleted`` rebuilds deterministic ids for soft-deleted products
  and calls ``index.remove_datapoints`` with those ids.
- ``delta_queryset`` selects only products newer than the most recent succeeded
  ``IngestionRun`` finish time (watermark).

Validates Requirements 6.2, 6.3, 6.4, 6.5.
"""

from unittest.mock import MagicMock, patch

from django.test import TestCase
from django.utils import timezone

from apps.ai_service.extractor import CatalogExtractor
from apps.ai_service.index_updater import IndexUpdater, IndexUpdateError
from apps.ai_service.models import IngestionRun
from apps.catalog.models import Category, Product
from apps.identity.models import BrandAccount, Outlet, User


class IndexUpdaterTests(TestCase):
    """Exercise IndexUpdater batch update, LRO handling, removal, and delta."""

    @classmethod
    def setUpTestData(cls):
        cls.brand_owner = User.objects.create_user(
            username="iu_owner", email="iu_owner@example.com", password="pw"
        )
        cls.brand = BrandAccount.objects.create(
            name="IU Brand", slug="iu-brand", owner=cls.brand_owner
        )
        cls.outlet = cls._make_outlet(cls.brand, "iu1")

        cls.cat = Category.objects.create(brand_account=cls.brand, name="Shoes")

    @staticmethod
    def _make_outlet(brand_account, suffix):
        """Create an Outlet with its required OneToOne outlet user."""
        outlet_user = User.objects.create_user(
            username=f"outlet_{brand_account.slug}_{suffix}",
            email=f"outlet_{brand_account.slug}_{suffix}@example.com",
            password="pw",
            role=User.ROLE_OUTLET,
        )
        return Outlet.objects.create(
            brand_account=brand_account,
            user=outlet_user,
            name=f"Outlet {suffix}",
            phone="+1000",
            address="123 St",
        )

    # ------------------------------------------------------------------
    # batch_update — contents_delta_uri (Req 6.2)
    # ------------------------------------------------------------------

    def test_batch_update_passes_exact_contents_delta_uri(self):
        """update_embeddings is called with the exact contents_delta_uri."""
        mock_index = MagicMock()
        # update_embeddings returns an object whose .result() is a no-op success.
        mock_index.update_embeddings.return_value = MagicMock()

        uri = "gs://bucket/catalog-ingestion/iu-brand/run-123/"
        with patch.object(IndexUpdater, "_get_index", return_value=mock_index):
            updater = IndexUpdater(self.brand, outlet=self.outlet)
            updater.batch_update(uri)

        mock_index.update_embeddings.assert_called_once_with(
            contents_delta_uri=uri, is_complete_overwrite=False
        )

    def test_batch_update_complete_overwrite_passes_flag(self):
        """is_complete_overwrite=True is forwarded to update_embeddings."""
        mock_index = MagicMock()
        mock_index.update_embeddings.return_value = MagicMock()

        uri = "gs://bucket/catalog-ingestion/iu-brand/run-123/"
        with patch.object(IndexUpdater, "_get_index", return_value=mock_index):
            updater = IndexUpdater(self.brand, outlet=self.outlet)
            updater.batch_update(uri, is_complete_overwrite=True)

        mock_index.update_embeddings.assert_called_once_with(
            contents_delta_uri=uri, is_complete_overwrite=True
        )

    # ------------------------------------------------------------------
    # batch_update — LRO / SDK failure handling (Req 6.5)
    # ------------------------------------------------------------------

    def test_batch_update_raises_when_update_embeddings_raises(self):
        """An error from update_embeddings surfaces as IndexUpdateError."""
        mock_index = MagicMock()
        mock_index.update_embeddings.side_effect = RuntimeError("boom")

        with patch.object(IndexUpdater, "_get_index", return_value=mock_index):
            updater = IndexUpdater(self.brand, outlet=self.outlet)
            with self.assertRaises(IndexUpdateError):
                updater.batch_update("gs://bucket/prefix/")

    def test_batch_update_raises_when_lro_result_raises(self):
        """An error from the returned LRO .result() surfaces as IndexUpdateError."""
        mock_index = MagicMock()
        lro = MagicMock()
        lro.result.side_effect = RuntimeError("lro failed")
        mock_index.update_embeddings.return_value = lro

        with patch.object(IndexUpdater, "_get_index", return_value=mock_index):
            updater = IndexUpdater(self.brand, outlet=self.outlet)
            with self.assertRaises(IndexUpdateError):
                updater.batch_update("gs://bucket/prefix/")

    # ------------------------------------------------------------------
    # remove_soft_deleted — deterministic ids (Req 6.3, 6.5)
    # ------------------------------------------------------------------

    def test_remove_soft_deleted_removes_deterministic_ids(self):
        """Soft-deleted products' deterministic ids are removed from the index."""
        deleted_product = Product.objects.create(
            brand_account=self.brand,
            outlet=self.outlet,
            category=self.cat,
            name="Gone",
            description="removed",
            external_key="SKU-DEL-1",
            in_stock=True,
        )
        deleted_product.soft_delete()

        # An active product must NOT be scheduled for removal.
        Product.objects.create(
            brand_account=self.brand,
            outlet=self.outlet,
            category=self.cat,
            name="Alive",
            description="active",
            external_key="SKU-ALIVE-1",
            in_stock=True,
        )

        expected_id = CatalogExtractor.build_id(
            str(self.brand.id), str(self.outlet.id), "SKU-DEL-1"
        )

        mock_index = MagicMock()
        with patch.object(IndexUpdater, "_get_index", return_value=mock_index):
            updater = IndexUpdater(self.brand, outlet=self.outlet)
            removed = updater.remove_soft_deleted()

        self.assertEqual(removed, 1)
        mock_index.remove_datapoints.assert_called_once()
        _, kwargs = mock_index.remove_datapoints.call_args
        self.assertIn(expected_id, kwargs["datapoint_ids"])
        # The active product's id must not be in the removal set.
        alive_id = CatalogExtractor.build_id(
            str(self.brand.id), str(self.outlet.id), "SKU-ALIVE-1"
        )
        self.assertNotIn(alive_id, kwargs["datapoint_ids"])

    # ------------------------------------------------------------------
    # delta_queryset — watermark selection (Req 6.4)
    # ------------------------------------------------------------------

    def test_delta_queryset_selects_only_products_newer_than_watermark(self):
        """delta_queryset returns only products updated after the last run finish."""
        # A succeeded run finished at a fixed watermark.
        watermark = timezone.now()
        IngestionRun.objects.create(
            brand_account=self.brand,
            status=IngestionRun.STATUS_SUCCEEDED,
            run_type=IngestionRun.RUN_TYPE_FULL,
            trigger_source=IngestionRun.TRIGGER_MANUAL,
            finished_at=watermark,
        )

        # A product last updated before the watermark (stale) — excluded.
        stale = Product.objects.create(
            brand_account=self.brand,
            outlet=self.outlet,
            category=self.cat,
            name="Stale",
            description="old",
            external_key="SKU-STALE",
            in_stock=True,
        )
        before = watermark - timezone.timedelta(hours=1)
        Product.objects.filter(pk=stale.pk).update(updated_at=before)

        # A product updated after the watermark (fresh) — included.
        fresh = Product.objects.create(
            brand_account=self.brand,
            outlet=self.outlet,
            category=self.cat,
            name="Fresh",
            description="new",
            external_key="SKU-FRESH",
            in_stock=True,
        )
        after = watermark + timezone.timedelta(hours=1)
        Product.objects.filter(pk=fresh.pk).update(updated_at=after)

        updater = IndexUpdater(self.brand, outlet=self.outlet)
        ids = set(updater.delta_queryset().values_list("id", flat=True))

        self.assertIn(fresh.pk, ids)
        self.assertNotIn(stale.pk, ids)

    def test_delta_queryset_returns_full_scope_when_no_watermark(self):
        """With no prior succeeded run, delta behaves like a full extraction."""
        product = Product.objects.create(
            brand_account=self.brand,
            outlet=self.outlet,
            category=self.cat,
            name="Only",
            description="any",
            external_key="SKU-ONLY",
            in_stock=True,
        )

        updater = IndexUpdater(self.brand, outlet=self.outlet)
        ids = set(updater.delta_queryset().values_list("id", flat=True))

        self.assertIn(product.pk, ids)
