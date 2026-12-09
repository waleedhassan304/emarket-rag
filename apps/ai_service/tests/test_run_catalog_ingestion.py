"""Integration tests for ``apps.ai_service.tasks.run_catalog_ingestion``.

Exercises the stage-phase driver's status transitions and honest-failure
contract while mocking every external stage (Vertex/GCS) so no real service is
hit. After the deferred-index-push split, staging STOPS at GCS: it embeds,
formats a self-contained JSONL artifact, uploads shards, records
``staging_uri``, and performs NO Vertex index push and NO Datastore write.
Staging gates on ``embedding_available()`` only, never on
``vector_store_available()``.

The task imports its collaborators *inside* the function body via
``from apps.ai_service.<module> import <name>``, so the mocks patch the names on
their **source modules**:

- ``apps.ai_service.connection.embedding_available``
- ``apps.ai_service.embedder.embed_records``
- ``apps.ai_service.gcs_uploader.upload_shards``
- ``apps.ai_service.index_updater.IndexUpdater``

A real ``IngestionRun`` row (plus BrandAccount / Outlet / Product fixtures,
mirroring ``test_extractor.py``) is created so status/count persistence is
asserted against the database. The task is invoked eagerly via
``run_catalog_ingestion.run(...)`` (no broker).

Covers:
- (a) success path -> ``SUCCEEDED`` with started_at/finished_at + counts +
  ``staging_uri`` and no index/Datastore mutation,
- (b) honest failure when the embedding model is unavailable -> ``FAILED`` +
  error_detail, no upload,
- (c) honest failure when a stage raises -> ``FAILED`` + error_detail, exception
  propagates.

Validates Requirements 1.1, 1.2, 1.3, 1.4, 2.1, 2.2, 2.3, 8.5.
"""

from unittest.mock import MagicMock, patch

from django.test import TestCase

from apps.ai_service.gcs_uploader import GCSUploadError
from apps.ai_service.models import IngestionRun
from apps.ai_service.tasks import run_catalog_ingestion
from apps.catalog.models import Category, Product
from apps.identity.models import BrandAccount, Outlet, User


class RunCatalogIngestionTests(TestCase):
    """Status transitions and honest failure for run_catalog_ingestion."""

    @classmethod
    def setUpTestData(cls):
        cls.brand_owner = User.objects.create_user(
            username="owner", email="owner@example.com", password="pw"
        )
        cls.brand = BrandAccount.objects.create(
            name="Brand A", slug="brand-a", owner=cls.brand_owner
        )
        cls.outlet = cls._make_outlet(cls.brand, "a1")

        cls.category = Category.objects.create(
            brand_account=cls.brand, name="Shoes"
        )

        cls.product = Product.objects.create(
            brand_account=cls.brand,
            outlet=cls.outlet,
            category=cls.category,
            name="Runner X",
            description="A fast running shoe",
            external_key="SKU-001",
            in_stock=True,
            attributes={"color": "red"},
        )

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

    def _make_run(self, run_type=IngestionRun.RUN_TYPE_FULL):
        """Create a pending IngestionRun scoped to the fixture brand."""
        return IngestionRun.objects.create(
            brand_account=self.brand,
            run_type=run_type,
            trigger_source=IngestionRun.TRIGGER_MANUAL,
            status=IngestionRun.STATUS_PENDING,
        )

    @staticmethod
    def _embedded_one(brand_id, outlet_id):
        """One embedded record in the self-contained 4-tuple shape.

        ``(vector_id, embedding, page_content, metadata)`` — the shape
        ``embed_records`` now yields and ``BatchFormatter.shard`` consumes.
        """
        return [
            (
                f"{brand_id}:{outlet_id}:SKU-001",
                [0.1, 0.2, 0.3],
                "Runner X\nA fast running shoe",
                {
                    "brand_uuid": str(brand_id),
                    "outlet_uuid": str(outlet_id),
                    "category_top": "Shoes",
                    "category_path": "Shoes",
                    "in_stock": True,
                },
            )
        ]

    # ------------------------------------------------------------------
    # (a) Success path
    # ------------------------------------------------------------------

    def test_success_path_marks_succeeded_with_counts_and_staging_uri(self):
        """Embedding available + mocked stages -> SUCCEEDED, staging_uri set,
        and no index/Datastore mutation occurs."""
        run = self._make_run()

        embedded = self._embedded_one(self.brand.id, self.outlet.id)

        updater_instance = MagicMock()

        with patch(
            "apps.ai_service.connection.embedding_available", return_value=True
        ), patch(
            "apps.ai_service.embedder.embed_records", return_value=iter(embedded)
        ), patch(
            "apps.ai_service.gcs_uploader.upload_shards",
            return_value="gs://test-bucket/catalog-ingestion/x/1/",
        ) as mock_upload, patch(
            "apps.ai_service.index_updater.IndexUpdater",
            return_value=updater_instance,
        ):
            result = run_catalog_ingestion.run(
                run_id=str(run.id), run_type=IngestionRun.RUN_TYPE_FULL
            )

        run.refresh_from_db()
        self.assertEqual(run.status, IngestionRun.STATUS_SUCCEEDED)
        self.assertIsNotNone(run.started_at)
        self.assertIsNotNone(run.finished_at)
        # embed_records is mocked, so it never drains the extractor's record
        # generator (which is where extracted_count is incremented) -> 0.
        # embedded_count reflects the one mocked datapoint.
        self.assertEqual(run.extracted_count, 0)
        self.assertEqual(run.embedded_count, 1)
        self.assertEqual(run.staging_uri, "gs://test-bucket/catalog-ingestion/x/1/")
        self.assertEqual(run.error_detail, "")

        # Upload happened; NO index push and NO delete-sync during staging.
        mock_upload.assert_called_once()
        updater_instance.batch_update.assert_not_called()
        updater_instance.remove_soft_deleted.assert_not_called()

        self.assertEqual(result["status"], IngestionRun.STATUS_SUCCEEDED)
        self.assertEqual(
            result["staging_uri"], "gs://test-bucket/catalog-ingestion/x/1/"
        )

    def test_success_path_no_products_skips_upload(self):
        """No embedded records -> SUCCEEDED, upload never called, no index write."""
        run = self._make_run()

        updater_instance = MagicMock()

        with patch(
            "apps.ai_service.connection.embedding_available", return_value=True
        ), patch(
            "apps.ai_service.embedder.embed_records", return_value=iter([])
        ), patch(
            "apps.ai_service.gcs_uploader.upload_shards"
        ) as mock_upload, patch(
            "apps.ai_service.index_updater.IndexUpdater",
            return_value=updater_instance,
        ):
            run_catalog_ingestion.run(
                run_id=str(run.id), run_type=IngestionRun.RUN_TYPE_FULL
            )

        run.refresh_from_db()
        self.assertEqual(run.status, IngestionRun.STATUS_SUCCEEDED)
        self.assertEqual(run.embedded_count, 0)
        self.assertEqual(run.staging_uri, "")
        mock_upload.assert_not_called()
        updater_instance.batch_update.assert_not_called()
        updater_instance.remove_soft_deleted.assert_not_called()

    # ------------------------------------------------------------------
    # (b) Honest failure — embedding model unavailable
    # ------------------------------------------------------------------

    def test_unavailable_embedding_marks_failed_and_raises(self):
        """embedding_available False -> FAILED, error_detail set, no upload."""
        run = self._make_run()

        fake_embedding = MagicMock()
        fake_embedding.unavailable_reason = "dummy embedding model (no credentials)"

        with patch(
            "apps.ai_service.connection.embedding_available", return_value=False
        ), patch(
            "apps.ai_service.connection.embedding_model", fake_embedding
        ), patch(
            "apps.ai_service.gcs_uploader.upload_shards"
        ) as mock_upload:
            with self.assertRaises(RuntimeError):
                run_catalog_ingestion.run(
                    run_id=str(run.id), run_type=IngestionRun.RUN_TYPE_FULL
                )

        run.refresh_from_db()
        self.assertEqual(run.status, IngestionRun.STATUS_FAILED)
        self.assertIsNotNone(run.started_at)
        self.assertIsNotNone(run.finished_at)
        self.assertTrue(run.error_detail)
        self.assertIn("dummy embedding model", run.error_detail)
        # No GCS upload occurs when embedding is unavailable.
        mock_upload.assert_not_called()

    # ------------------------------------------------------------------
    # (c) Honest failure — a stage raises
    # ------------------------------------------------------------------

    def test_upload_error_marks_failed_and_propagates(self):
        """upload_shards raising GCSUploadError -> FAILED + error_detail, raises."""
        run = self._make_run()

        embedded = self._embedded_one(self.brand.id, self.outlet.id)

        with patch(
            "apps.ai_service.connection.embedding_available", return_value=True
        ), patch(
            "apps.ai_service.embedder.embed_records", return_value=iter(embedded)
        ), patch(
            "apps.ai_service.gcs_uploader.upload_shards",
            side_effect=GCSUploadError("shard 0 upload failed"),
        ), patch(
            "apps.ai_service.index_updater.IndexUpdater", return_value=MagicMock()
        ):
            with self.assertRaises(GCSUploadError):
                run_catalog_ingestion.run(
                    run_id=str(run.id), run_type=IngestionRun.RUN_TYPE_FULL
                )

        run.refresh_from_db()
        self.assertEqual(run.status, IngestionRun.STATUS_FAILED)
        self.assertIsNotNone(run.finished_at)
        self.assertIn("shard 0 upload failed", run.error_detail)
