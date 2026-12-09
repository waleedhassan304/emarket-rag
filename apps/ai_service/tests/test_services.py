"""Tests for the shared ingestion service (ai_service app).

Covers ``apps.ai_service.services.stage_and_enqueue_batch``: the single
staging+enqueue path used by both the batch API view and the brand portal UI.

The service resolves its dependencies through the module namespaces it imports
(``connection.get_bucket()`` and ``batch_embed_and_ingest.delay``), so patches
target the names as imported into ``apps.ai_service.services``:
- ``apps.ai_service.services.connection.get_bucket``
- ``apps.ai_service.services.batch_embed_and_ingest.delay``

Everything external (GCS + Celery) is mocked; no real bucket or task runs.
"""
import json
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.ai_service.models import IngestionRun
from apps.ai_service.services import BatchStagingError, stage_and_enqueue_batch
from apps.identity.models import BrandAccount

User = get_user_model()


class StageAndEnqueueBatchTestBase(TestCase):
    """Shared fixtures: an admin owner with an active brand account."""

    def setUp(self):
        super().setUp()
        self.owner = User.objects.create_user(
            email="service_owner@test.com",
            password="pass12345",
            role=User.ROLE_ADMIN,
        )
        self.brand = BrandAccount.objects.create(
            name="Service Brand",
            slug="service-brand",
            owner=self.owner,
            is_active=True,
        )
        self.items = [
            {
                "id": f"{self.brand.id}:sku-1",
                "text": "hello",
                "metadata": {"brand_uuid": str(self.brand.id)},
            }
        ]


class StageAndEnqueueBatchHappyPathTests(StageAndEnqueueBatchTestBase):
    @patch("apps.ai_service.services.batch_embed_and_ingest.delay")
    @patch("apps.ai_service.services.connection.get_bucket")
    def test_creates_run_stages_payload_and_enqueues(
        self, mock_get_bucket, mock_delay
    ):
        # get_bucket() -> bucket.blob(key) -> blob with upload_from_string.
        mock_blob = MagicMock()
        mock_bucket = MagicMock()
        mock_bucket.blob.return_value = mock_blob
        mock_get_bucket.return_value = mock_bucket

        mock_delay.return_value = MagicMock(id="task-123")

        run = stage_and_enqueue_batch(self.brand, self.items)

        # An IngestionRun was created with the batch-API trigger, scoped to
        # the supplied brand, full run type, and (initially) pending status.
        self.assertIsInstance(run, IngestionRun)
        self.assertEqual(run.brand_account, self.brand)
        self.assertEqual(run.trigger_source, IngestionRun.TRIGGER_BATCH_API)
        self.assertEqual(run.run_type, IngestionRun.RUN_TYPE_FULL)

        # Exactly one run persisted for this brand.
        runs = IngestionRun.objects.filter(brand_account=self.brand)
        self.assertEqual(runs.count(), 1)

        # Payload staged to GCS exactly once at the expected object key.
        expected_key = (
            f"catalog-ingestion/batch-input/{self.brand.id}/{run.id}.json"
        )
        mock_bucket.blob.assert_called_once_with(expected_key)
        mock_blob.upload_from_string.assert_called_once()

        # The uploaded payload is the JSON-serialised items list.
        uploaded_payload = mock_blob.upload_from_string.call_args[0][0]
        self.assertEqual(json.loads(uploaded_payload), self.items)

        # Task dispatched exactly once with run id + object key ref.
        mock_delay.assert_called_once_with(
            run_id=str(run.id),
            items_gcs_ref=expected_key,
        )

        # The returned celery task id is stored on the run.
        run.refresh_from_db()
        self.assertEqual(run.task_id, "task-123")


class StageAndEnqueueBatchFailurePathTests(StageAndEnqueueBatchTestBase):
    @patch("apps.ai_service.services.batch_embed_and_ingest.delay")
    @patch("apps.ai_service.services.connection.get_bucket")
    def test_upload_failure_marks_run_failed_and_raises_no_enqueue(
        self, mock_get_bucket, mock_delay
    ):
        mock_blob = MagicMock()
        mock_blob.upload_from_string.side_effect = Exception("gcs boom")
        mock_bucket = MagicMock()
        mock_bucket.blob.return_value = mock_blob
        mock_get_bucket.return_value = mock_bucket

        with self.assertRaises(BatchStagingError):
            stage_and_enqueue_batch(self.brand, self.items)

        # A run was created and then marked failed with the real reason.
        run = IngestionRun.objects.get(brand_account=self.brand)
        self.assertEqual(run.status, IngestionRun.STATUS_FAILED)
        self.assertIn("gcs boom", run.error_detail)

        # No task enqueued when staging fails.
        mock_delay.assert_not_called()
