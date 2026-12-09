"""DRF APIClient tests for the full-mirror sync API and admin polling scope.

Covers optional tasks 6.2, 7.1, and 8.1 of the gcs-full-mirror-sync spec:

- 6.2 (Requirements 1.1, 1.2, 5.1, 8.1, 8.2, 8.3, 8.4): auth + availability
  response contract for ``FullMirrorSyncAPIView``.
- 7.1 (Requirement 1.1): the ``ingestion-full-mirror-sync`` route resolves and
  a POST reaches the view (401 for anonymous confirms wiring).
- 8.1 (Requirements 1.4, 9.3): admins can poll all-brand (brand_account=None)
  full-mirror runs; non-admin brand callers cannot see all-brand/cross-brand
  runs (404).

The full-mirror endpoint is at /api/v1/ai/ingestion/full-mirror-sync/ (name
``ingestion-full-mirror-sync``) and is gated on ``IsAuthenticated`` +
``IsAdminUser`` (DRF ``IsAdminUser`` checks ``user.is_staff``). The runs
endpoint is at /api/v1/ai/ingestion/runs/{id}/ and its admin polling branch
also checks ``request.user.is_staff``.

The view references dependencies through the module namespace, so patches
target the names imported into ``apps.ai_service.views``:
- ``apps.ai_service.views.connection.vector_store_available``
- ``apps.ai_service.views.full_mirror_sync.delay``
"""
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from apps.ai_service.models import IngestionRun
from apps.identity.models import BrandAccount

User = get_user_model()

FULL_MIRROR_URL = "/api/v1/ai/ingestion/full-mirror-sync/"
RUNS_URL = "/api/v1/ai/ingestion/runs/"


def _run_detail(pk):
    return f"{RUNS_URL}{pk}/"


class FullMirrorSyncAPITestBase(APITestCase):
    """Shared fixtures: an admin (is_staff=True) and a non-admin brand owner."""

    def setUp(self):
        super().setUp()
        # Admin: domain ROLE_ADMIN does not set Django is_staff, so set it
        # explicitly since the view gates on DRF IsAdminUser (user.is_staff).
        self.admin = User.objects.create_user(
            email="admin@test.com", password="pass12345", role=User.ROLE_ADMIN
        )
        self.admin.is_staff = True
        self.admin.save()
        self.admin_brand = BrandAccount.objects.create(
            name="Admin Brand", slug="admin-brand", owner=self.admin, is_active=True
        )

        # Non-admin brand owner (is_staff=False).
        self.owner = User.objects.create_user(
            email="owner@test.com", password="pass12345", role=User.ROLE_ADMIN
        )
        self.owner.is_staff = False
        self.owner.save()
        self.brand = BrandAccount.objects.create(
            name="Brand", slug="brand", owner=self.owner, is_active=True
        )

        self.client = APIClient()

    def _auth(self, user, brand):
        self.client.force_authenticate(user=user)
        self.client.credentials(HTTP_X_BRAND_ACCOUNT_ID=str(brand.id))


class FullMirrorSyncAuthAndContractTests(FullMirrorSyncAPITestBase):
    """Task 6.2 — auth and availability response contract."""

    @patch("apps.ai_service.views.full_mirror_sync.delay")
    def test_unauthenticated_returns_401_and_no_enqueue(self, mock_delay):
        resp = self.client.post(FULL_MIRROR_URL, {}, format="json")
        self.assertEqual(resp.status_code, status.HTTP_401_UNAUTHORIZED)
        mock_delay.assert_not_called()
        self.assertFalse(IngestionRun.objects.exists())

    @patch("apps.ai_service.views.full_mirror_sync.delay")
    def test_authenticated_non_admin_returns_403_and_no_enqueue(self, mock_delay):
        self._auth(self.owner, self.brand)
        resp = self.client.post(FULL_MIRROR_URL, {}, format="json")
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)
        mock_delay.assert_not_called()
        self.assertFalse(IngestionRun.objects.exists())

    @patch("apps.ai_service.views.full_mirror_sync.delay")
    @patch(
        "apps.ai_service.views.connection.vector_store_available",
        return_value=False,
    )
    def test_admin_unavailable_store_returns_503_no_run_no_enqueue(
        self, _avail, mock_delay
    ):
        self._auth(self.admin, self.admin_brand)
        with patch(
            "apps.ai_service.views.connection.vector_store"
        ) as mock_store:
            mock_store.unavailable_reason = "index endpoint not configured"
            resp = self.client.post(FULL_MIRROR_URL, {}, format="json")

        self.assertEqual(resp.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(resp.json()["detail"], "index endpoint not configured")
        mock_delay.assert_not_called()
        self.assertFalse(IngestionRun.objects.exists())

    @patch("apps.ai_service.views.full_mirror_sync.delay")
    @patch(
        "apps.ai_service.views.connection.vector_store_available",
        return_value=True,
    )
    def test_admin_available_store_returns_202_with_run_task_status(
        self, _avail, mock_delay
    ):
        mock_delay.return_value = MagicMock(id="task-abc-123")
        self._auth(self.admin, self.admin_brand)
        resp = self.client.post(FULL_MIRROR_URL, {}, format="json")

        self.assertEqual(resp.status_code, status.HTTP_202_ACCEPTED)

        # Exactly one all-brand full-mirror run was created.
        run = IngestionRun.objects.get()
        self.assertIsNone(run.brand_account)
        self.assertEqual(run.run_type, IngestionRun.RUN_TYPE_FULL)
        self.assertEqual(run.trigger_source, IngestionRun.TRIGGER_FULL_MIRROR)
        self.assertEqual(run.status, IngestionRun.STATUS_PENDING)

        body = resp.json()
        self.assertEqual(body["run_id"], str(run.id))
        self.assertEqual(body["task_id"], "task-abc-123")
        self.assertEqual(body["status"], run.status)

        mock_delay.assert_called_once_with(run_id=str(run.id))


class FullMirrorSyncRoutingTests(FullMirrorSyncAPITestBase):
    """Task 7.1 — URL routing wiring."""

    def test_reverse_resolves_and_post_reaches_view(self):
        url = reverse("ingestion-full-mirror-sync")
        self.assertEqual(url, FULL_MIRROR_URL)
        # Anonymous POST reaching the view yields 401 (not 404), confirming the
        # route is wired to FullMirrorSyncAPIView.
        resp = self.client.post(url, {}, format="json")
        self.assertEqual(resp.status_code, status.HTTP_401_UNAUTHORIZED)


class FullMirrorPollingScopeTests(FullMirrorSyncAPITestBase):
    """Task 8.1 — admin polling scope for all-brand runs."""

    def _make_all_brand_run(self):
        now = timezone.now()
        return IngestionRun.objects.create(
            brand_account=None,
            run_type=IngestionRun.RUN_TYPE_FULL,
            trigger_source=IngestionRun.TRIGGER_FULL_MIRROR,
            status=IngestionRun.STATUS_SUCCEEDED,
            upserted_count=42,
            removed_count=7,
            started_at=now,
            finished_at=now,
            error_detail="",
        )

    @patch(
        "apps.ai_service.views.connection.vector_store_available",
        return_value=True,
    )
    def test_admin_can_retrieve_all_brand_full_mirror_run(self, _avail):
        run = self._make_all_brand_run()
        self._auth(self.admin, self.admin_brand)
        resp = self.client.get(_run_detail(run.id))

        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        body = resp.json()
        self.assertEqual(body["id"], str(run.id))
        self.assertEqual(body["status"], IngestionRun.STATUS_SUCCEEDED)
        self.assertEqual(body["upserted_count"], 42)
        self.assertEqual(body["removed_count"], 7)
        self.assertIsNotNone(body["started_at"])
        self.assertIsNotNone(body["finished_at"])
        self.assertEqual(body["error_detail"], "")

    @patch(
        "apps.ai_service.views.connection.vector_store_available",
        return_value=True,
    )
    def test_non_admin_cannot_retrieve_all_brand_run(self, _avail):
        run = self._make_all_brand_run()
        self._auth(self.owner, self.brand)
        resp = self.client.get(_run_detail(run.id))
        self.assertEqual(resp.status_code, status.HTTP_404_NOT_FOUND)

    @patch(
        "apps.ai_service.views.connection.vector_store_available",
        return_value=True,
    )
    def test_non_admin_cannot_retrieve_cross_brand_run(self, _avail):
        other_owner = User.objects.create_user(
            email="other@test.com", password="pass12345", role=User.ROLE_ADMIN
        )
        other_brand = BrandAccount.objects.create(
            name="Other", slug="other", owner=other_owner, is_active=True
        )
        run_other = IngestionRun.objects.create(
            brand_account=other_brand,
            run_type=IngestionRun.RUN_TYPE_FULL,
            trigger_source=IngestionRun.TRIGGER_MANUAL,
            status=IngestionRun.STATUS_PENDING,
        )
        self._auth(self.owner, self.brand)
        resp = self.client.get(_run_detail(run_other.id))
        self.assertEqual(resp.status_code, status.HTTP_404_NOT_FOUND)
