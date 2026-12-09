"""Tests for the batch embed-and-ingest feature (ai_service app).

Covers:
- View: BatchEmbedIngestAPIView, POST /api/v1/ai/ingestion/batch/
  (happy path, store unavailable, no brand context, invalid body,
   GCS staging failure, unauthenticated).
- Task: batch_embed_and_ingest(run_id, items_gcs_ref)
  (success path counts + staging_uri, honest failure re-raise + failed run).

The view guards availability via ``connection.embedding_available()`` (the
embed-to-GCS path is gated on embedding readiness, not index reachability) and
delegates staging + enqueue to ``ai_service.services.stage_and_enqueue_batch``,
which resolves ``connection.get_bucket()`` and ``batch_embed_and_ingest.delay``.
Patches therefore target the availability check on the view module and the
staging/enqueue dependencies on the service module:
- ``apps.ai_service.views.connection.embedding_available``
- ``apps.ai_service.views.connection.embedding_model`` (for the 503 reason)
- ``apps.ai_service.services.connection.get_bucket``
- ``apps.ai_service.services.batch_embed_and_ingest.delay``

The task imports its dependencies inside the function body from their source
modules, so task patches target the source modules:
- ``apps.ai_service.connection.get_bucket``
- ``apps.ai_service.embedder.embed_records``
- ``apps.ai_service.gcs_uploader.upload_shards``
"""
import json
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from apps.ai_service.embedder import VectorStoreUnavailableError
from apps.ai_service.models import IngestionRun
from apps.ai_service.tasks import batch_embed_and_ingest
from apps.identity.models import BrandAccount

User = get_user_model()

BATCH_URL = "/api/v1/ai/ingestion/batch/"


class BatchEmbedAPITestBase(APITestCase):
    """Shared fixtures: an admin owner with an active brand account."""

    def setUp(self):
        super().setUp()
        self.owner = User.objects.create_user(
            email="batch_owner@test.com", password="pass12345", role=User.ROLE_ADMIN
        )
        self.brand = BrandAccount.objects.create(
            name="Batch Brand", slug="batch-brand", owner=self.owner, is_active=True
        )
        self.client = APIClient()

    def _auth(self, user, brand):
        self.client.force_authenticate(user=user)
        self.client.credentials(HTTP_X_BRAND_ACCOUNT_ID=str(brand.id))


class BatchEmbedHappyPathTests(BatchEmbedAPITestBase):
    @patch("apps.ai_service.services.batch_embed_and_ingest.delay")
    @patch("apps.ai_service.services.connection.get_bucket")
    @patch(
        "apps.ai_service.views.connection.embedding_available",
        return_value=True,
    )
    def test_happy_path_returns_202_stages_and_enqueues(
        self, _avail, mock_get_bucket, mock_delay
    ):
        # get_bucket() -> bucket.blob(key) -> blob with upload_from_string.
        mock_blob = MagicMock()
        mock_bucket = MagicMock()
        mock_bucket.blob.return_value = mock_blob
        mock_get_bucket.return_value = mock_bucket

        mock_delay.return_value = MagicMock(id="celery-task-123")

        self._auth(self.owner, self.brand)
        payload = {
            "items": [
                {
                    "id": "x:1",
                    "text": "hello",
                    "metadata": {"brand_uuid": str(self.brand.id)},
                }
            ]
        }
        resp = self.client.post(BATCH_URL, payload, format="json")

        self.assertEqual(resp.status_code, status.HTTP_202_ACCEPTED)
        body = resp.json()
        self.assertIn("run_id", body)
        self.assertEqual(body["task_id"], "celery-task-123")
        self.assertEqual(body["status"], IngestionRun.STATUS_PENDING)

        # Exactly one run created, scoped to the caller's brand.
        runs = IngestionRun.objects.filter(brand_account=self.brand)
        self.assertEqual(runs.count(), 1)
        run = runs.first()
        self.assertEqual(run.trigger_source, IngestionRun.TRIGGER_BATCH_API)
        self.assertEqual(run.task_id, "celery-task-123")
        self.assertEqual(str(run.id), body["run_id"])

        # Payload staged to GCS exactly once at the expected object key.
        expected_key = (
            f"catalog-ingestion/batch-input/{self.brand.id}/{run.id}.json"
        )
        mock_bucket.blob.assert_called_once_with(expected_key)
        mock_blob.upload_from_string.assert_called_once()

        # Task dispatched exactly once with the matching object key ref.
        mock_delay.assert_called_once_with(
            run_id=str(run.id),
            items_gcs_ref=expected_key,
        )


class BatchEmbedEmbeddingUnavailableTests(BatchEmbedAPITestBase):
    @patch("apps.ai_service.services.batch_embed_and_ingest.delay")
    @patch(
        "apps.ai_service.views.connection.embedding_model",
        MagicMock(unavailable_reason="embedding service unavailable"),
    )
    @patch(
        "apps.ai_service.views.connection.embedding_available",
        return_value=False,
    )
    def test_returns_503_when_embedding_unavailable(self, _avail, mock_delay):
        self._auth(self.owner, self.brand)
        resp = self.client.post(
            BATCH_URL,
            {"items": [{"id": "x:1", "text": "hello"}]},
            format="json",
        )

        self.assertEqual(resp.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        # The 503 body surfaces the embedding model's honest reason.
        self.assertEqual(
            resp.json()["detail"], "embedding service unavailable"
        )
        self.assertFalse(IngestionRun.objects.exists())
        mock_delay.assert_not_called()

    @patch("apps.ai_service.services.batch_embed_and_ingest.delay")
    @patch("apps.ai_service.services.connection.get_bucket")
    @patch(
        "apps.ai_service.views.connection.embedding_available",
        return_value=True,
    )
    def test_enqueues_when_embedding_available_even_if_store_dummy(
        self, _avail, mock_get_bucket, mock_delay
    ):
        # Embedding is available; the vector store may still be a dummy (index
        # unreachable). The embed-to-GCS path must enqueue regardless.
        mock_blob = MagicMock()
        mock_bucket = MagicMock()
        mock_bucket.blob.return_value = mock_blob
        mock_get_bucket.return_value = mock_bucket
        mock_delay.return_value = MagicMock(id="celery-task-abc")

        self._auth(self.owner, self.brand)
        resp = self.client.post(
            BATCH_URL,
            {"items": [{"id": "x:1", "text": "hello"}]},
            format="json",
        )

        self.assertEqual(resp.status_code, status.HTTP_202_ACCEPTED)
        self.assertEqual(
            IngestionRun.objects.filter(brand_account=self.brand).count(), 1
        )
        mock_delay.assert_called_once()


class BatchEmbedNoBrandContextTests(BatchEmbedAPITestBase):
    @patch("apps.ai_service.services.batch_embed_and_ingest.delay")
    @patch(
        "apps.ai_service.views.connection.embedding_available",
        return_value=True,
    )
    def test_returns_400_when_no_brand_context(self, _avail, mock_delay):
        # Authenticate a user with no owned brand and do NOT send the
        # X-Brand-Account-ID header, so RBAC cannot resolve a brand and
        # request.brand_account is None.
        brandless = User.objects.create_user(
            email="brandless@test.com", password="pass12345", role=User.ROLE_ADMIN
        )
        self.client.force_authenticate(user=brandless)

        resp = self.client.post(
            BATCH_URL,
            {"items": [{"id": "x:1", "text": "hello"}]},
            format="json",
        )

        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(IngestionRun.objects.exists())
        mock_delay.assert_not_called()


class BatchEmbedInvalidBodyTests(BatchEmbedAPITestBase):
    @patch("apps.ai_service.services.batch_embed_and_ingest.delay")
    @patch(
        "apps.ai_service.views.connection.embedding_available",
        return_value=True,
    )
    def test_empty_items_returns_400(self, _avail, mock_delay):
        self._auth(self.owner, self.brand)
        resp = self.client.post(BATCH_URL, {"items": []}, format="json")
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(IngestionRun.objects.exists())
        mock_delay.assert_not_called()

    @patch("apps.ai_service.services.batch_embed_and_ingest.delay")
    @patch(
        "apps.ai_service.views.connection.embedding_available",
        return_value=True,
    )
    def test_missing_items_returns_400(self, _avail, mock_delay):
        self._auth(self.owner, self.brand)
        resp = self.client.post(BATCH_URL, {}, format="json")
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(IngestionRun.objects.exists())
        mock_delay.assert_not_called()


class BatchEmbedGCSStagingFailureTests(BatchEmbedAPITestBase):
    @patch("apps.ai_service.services.batch_embed_and_ingest.delay")
    @patch("apps.ai_service.services.connection.get_bucket")
    @patch(
        "apps.ai_service.views.connection.embedding_available",
        return_value=True,
    )
    def test_gcs_staging_failure_returns_502_and_marks_run_failed(
        self, _avail, mock_get_bucket, mock_delay
    ):
        mock_blob = MagicMock()
        mock_blob.upload_from_string.side_effect = Exception("gcs boom")
        mock_bucket = MagicMock()
        mock_bucket.blob.return_value = mock_blob
        mock_get_bucket.return_value = mock_bucket

        self._auth(self.owner, self.brand)
        resp = self.client.post(
            BATCH_URL,
            {"items": [{"id": "x:1", "text": "hello"}]},
            format="json",
        )

        self.assertEqual(resp.status_code, status.HTTP_502_BAD_GATEWAY)

        # A run was created and then marked failed with the error detail.
        run = IngestionRun.objects.get(brand_account=self.brand)
        self.assertEqual(run.status, IngestionRun.STATUS_FAILED)
        self.assertIn("gcs boom", run.error_detail)

        # No task enqueued when staging fails.
        mock_delay.assert_not_called()


class BatchEmbedAuthTests(BatchEmbedAPITestBase):
    def test_unauthenticated_post_rejected(self):
        resp = self.client.post(
            BATCH_URL,
            {"items": [{"id": "x:1", "text": "hello"}]},
            format="json",
        )
        self.assertIn(
            resp.status_code,
            (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN),
        )


class BatchEmbedTaskTests(TestCase):
    """Unit tests for the batch_embed_and_ingest Celery task body."""

    def setUp(self):
        super().setUp()
        self.owner = User.objects.create_user(
            email="task_owner@test.com", password="pass12345", role=User.ROLE_ADMIN
        )
        self.brand = BrandAccount.objects.create(
            name="Task Brand", slug="task-brand", owner=self.owner, is_active=True
        )

    @patch("apps.ai_service.gcs_uploader.upload_shards")
    @patch("apps.ai_service.embedder.embed_records")
    @patch("apps.ai_service.connection.get_bucket")
    def test_success_path_updates_run_counts_and_staging_uri(
        self, mock_get_bucket, mock_embed_records, mock_upload_shards
    ):
        run = IngestionRun.objects.create(
            brand_account=self.brand,
            run_type=IngestionRun.RUN_TYPE_FULL,
            trigger_source=IngestionRun.TRIGGER_BATCH_API,
            status=IngestionRun.STATUS_PENDING,
        )

        # Staged blob returns a JSON list of one item.
        staged_items = [
            {
                "id": "x:1",
                "text": "hello",
                "metadata": {"brand_uuid": str(self.brand.id)},
            }
        ]
        mock_blob = MagicMock()
        mock_blob.download_as_text.return_value = json.dumps(staged_items)
        mock_bucket = MagicMock()
        mock_bucket.blob.return_value = mock_blob
        mock_get_bucket.return_value = mock_bucket

        # embed_records yields one embedded record. Because it's mocked, the
        # task's internal _records() generator is never drained, so
        # extracted_count stays 0.
        mock_embed_records.return_value = iter(
            [("x:1", [0.1, 0.2], "hello", {"brand_uuid": str(self.brand.id)})]
        )
        mock_upload_shards.return_value = "gs://bucket/catalog-ingestion/x/"

        batch_embed_and_ingest.run(
            run_id=str(run.id), items_gcs_ref="some/key.json"
        )

        run.refresh_from_db()
        self.assertEqual(run.status, IngestionRun.STATUS_SUCCEEDED)
        self.assertEqual(run.embedded_count, 1)
        self.assertEqual(run.upserted_count, 1)
        self.assertEqual(run.staging_uri, "gs://bucket/catalog-ingestion/x/")
        # embed_records mocked -> the extraction generator never runs.
        self.assertEqual(run.extracted_count, 0)

    @patch("apps.ai_service.embedder.embed_records")
    @patch("apps.ai_service.connection.get_bucket")
    def test_honest_failure_marks_run_failed_and_reraises(
        self, mock_get_bucket, mock_embed_records
    ):
        run = IngestionRun.objects.create(
            brand_account=self.brand,
            run_type=IngestionRun.RUN_TYPE_FULL,
            trigger_source=IngestionRun.TRIGGER_BATCH_API,
            status=IngestionRun.STATUS_PENDING,
        )

        mock_blob = MagicMock()
        mock_blob.download_as_text.return_value = json.dumps(
            [{"id": "x:1", "text": "hello", "metadata": {}}]
        )
        mock_bucket = MagicMock()
        mock_bucket.blob.return_value = mock_blob
        mock_get_bucket.return_value = mock_bucket

        mock_embed_records.side_effect = VectorStoreUnavailableError("down")

        with self.assertRaises(VectorStoreUnavailableError):
            batch_embed_and_ingest.run(
                run_id=str(run.id), items_gcs_ref="some/key.json"
            )

        run.refresh_from_db()
        self.assertEqual(run.status, IngestionRun.STATUS_FAILED)
        self.assertIn("down", run.error_detail)
