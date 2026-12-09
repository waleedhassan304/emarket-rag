"""DRF APIClient tests for the catalog ingestion trigger/poll API.

Covers task 9.7 (Requirements 8.1, 8.2, 8.3, 8.4, 8.5, 9.2):
- POST create returns 202 and enqueues the Celery task when the vector store
  is available; the created IngestionRun is scoped to the caller's brand.
- POST create returns 503 when the vector store is unavailable.
- GET list is scoped to ``request.brand_account`` (no cross-brand leakage).
- GET retrieve of another brand's run returns 404.
- Unauthenticated requests are rejected (401/403).

Endpoints are mounted at /api/v1/ai/ingestion/runs/ via IngestionRunViewSet
(list+create) and /api/v1/ai/ingestion/runs/{id}/ (retrieve). The view scopes
by ``request.brand_account`` (resolved by RBACMiddleware from the
``X-Brand-Account-ID`` header), requires ``IsAuthenticated``, and returns an
honest 503 when ``connection.vector_store_available()`` is False.

The view references both dependencies through the module namespace
(``connection.vector_store_available()`` and ``run_catalog_ingestion.delay``),
so patches target the names as imported into ``apps.ai_service.views``:
- ``apps.ai_service.views.connection.vector_store_available``
- ``apps.ai_service.views.run_catalog_ingestion.delay``
"""
from unittest.mock import patch

from django.contrib.auth import get_user_model
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from apps.ai_service.models import IngestionRun
from apps.identity.models import BrandAccount

User = get_user_model()

RUNS_URL = "/api/v1/ai/ingestion/runs/"


def _run_detail(pk):
    return f"{RUNS_URL}{pk}/"


class IngestionAPITestBase(APITestCase):
    """Shared fixtures: two brands with admin owners for scoping tests."""

    def setUp(self):
        super().setUp()
        self.owner_a = User.objects.create_user(
            email="owner_a@test.com", password="pass12345", role=User.ROLE_ADMIN
        )
        self.brand_a = BrandAccount.objects.create(
            name="Brand A", slug="brand-a", owner=self.owner_a, is_active=True
        )

        self.owner_b = User.objects.create_user(
            email="owner_b@test.com", password="pass12345", role=User.ROLE_ADMIN
        )
        self.brand_b = BrandAccount.objects.create(
            name="Brand B", slug="brand-b", owner=self.owner_b, is_active=True
        )

        self.client = APIClient()

    def _auth(self, user, brand):
        """Authenticate and set the brand context header.

        Mirrors the established APIClient pattern: force_authenticate for the
        user plus the X-Brand-Account-ID header so RBACMiddleware resolves
        ``request.brand_account``.
        """
        self.client.force_authenticate(user=user)
        self.client.credentials(HTTP_X_BRAND_ACCOUNT_ID=str(brand.id))


class IngestionTriggerTests(IngestionAPITestBase):
    @patch("apps.ai_service.views.run_catalog_ingestion.delay")
    @patch(
        "apps.ai_service.views.connection.vector_store_available",
        return_value=True,
    )
    def test_create_returns_202_and_enqueues_task(self, _avail, mock_delay):
        self._auth(self.owner_a, self.brand_a)
        resp = self.client.post(RUNS_URL, {"run_type": "full"}, format="json")

        self.assertEqual(resp.status_code, status.HTTP_202_ACCEPTED)

        # A run row was created, scoped to the caller's brand.
        runs = IngestionRun.objects.filter(brand_account=self.brand_a)
        self.assertEqual(runs.count(), 1)
        run = runs.first()
        self.assertEqual(run.trigger_source, IngestionRun.TRIGGER_MANUAL)
        self.assertEqual(run.status, IngestionRun.STATUS_PENDING)
        self.assertEqual(run.run_type, IngestionRun.RUN_TYPE_FULL)

        # No run leaked into another brand.
        self.assertFalse(
            IngestionRun.objects.filter(brand_account=self.brand_b).exists()
        )

        # The Celery task was dispatched exactly once with the run's identifiers.
        mock_delay.assert_called_once_with(
            run_id=str(run.id),
            run_type=IngestionRun.RUN_TYPE_FULL,
            brand_account_id=str(self.brand_a.id),
        )

    @patch("apps.ai_service.views.run_catalog_ingestion.delay")
    @patch(
        "apps.ai_service.views.connection.vector_store_available",
        return_value=True,
    )
    def test_create_defaults_run_type_to_full(self, _avail, mock_delay):
        self._auth(self.owner_a, self.brand_a)
        resp = self.client.post(RUNS_URL, {}, format="json")

        self.assertEqual(resp.status_code, status.HTTP_202_ACCEPTED)
        run = IngestionRun.objects.get(brand_account=self.brand_a)
        self.assertEqual(run.run_type, IngestionRun.RUN_TYPE_FULL)
        mock_delay.assert_called_once()

    @patch("apps.ai_service.views.run_catalog_ingestion.delay")
    @patch(
        "apps.ai_service.views.connection.vector_store_available",
        return_value=False,
    )
    def test_create_returns_503_when_store_unavailable(self, _avail, mock_delay):
        self._auth(self.owner_a, self.brand_a)
        resp = self.client.post(RUNS_URL, {"run_type": "full"}, format="json")

        self.assertEqual(resp.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        # No run created and no task enqueued when unavailable.
        self.assertFalse(IngestionRun.objects.exists())
        mock_delay.assert_not_called()


class IngestionListScopingTests(IngestionAPITestBase):
    @patch(
        "apps.ai_service.views.connection.vector_store_available",
        return_value=True,
    )
    def test_list_scoped_to_callers_brand(self, _avail):
        run_a = IngestionRun.objects.create(
            brand_account=self.brand_a,
            run_type=IngestionRun.RUN_TYPE_FULL,
            trigger_source=IngestionRun.TRIGGER_MANUAL,
            status=IngestionRun.STATUS_PENDING,
        )
        IngestionRun.objects.create(
            brand_account=self.brand_b,
            run_type=IngestionRun.RUN_TYPE_FULL,
            trigger_source=IngestionRun.TRIGGER_MANUAL,
            status=IngestionRun.STATUS_PENDING,
        )

        self._auth(self.owner_a, self.brand_a)
        resp = self.client.get(RUNS_URL)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)

        body = resp.json()
        results = body["data"] if isinstance(body, dict) and "data" in body else body
        ids = [r["id"] for r in results]
        self.assertEqual(ids, [str(run_a.id)])

    @patch(
        "apps.ai_service.views.connection.vector_store_available",
        return_value=False,
    )
    def test_list_returns_503_when_store_unavailable(self, _avail):
        self._auth(self.owner_a, self.brand_a)
        resp = self.client.get(RUNS_URL)
        self.assertEqual(resp.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)


class IngestionRetrieveScopingTests(IngestionAPITestBase):
    @patch(
        "apps.ai_service.views.connection.vector_store_available",
        return_value=True,
    )
    def test_retrieve_own_run_returns_200_with_counts(self, _avail):
        run = IngestionRun.objects.create(
            brand_account=self.brand_a,
            run_type=IngestionRun.RUN_TYPE_FULL,
            trigger_source=IngestionRun.TRIGGER_MANUAL,
            status=IngestionRun.STATUS_SUCCEEDED,
            extracted_count=5,
            embedded_count=5,
            upserted_count=5,
        )
        self._auth(self.owner_a, self.brand_a)
        resp = self.client.get(_run_detail(run.id))
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        body = resp.json()
        self.assertEqual(body["id"], str(run.id))
        self.assertEqual(body["extracted_count"], 5)

    @patch(
        "apps.ai_service.views.connection.vector_store_available",
        return_value=True,
    )
    def test_retrieve_cross_brand_run_returns_404(self, _avail):
        run_b = IngestionRun.objects.create(
            brand_account=self.brand_b,
            run_type=IngestionRun.RUN_TYPE_FULL,
            trigger_source=IngestionRun.TRIGGER_MANUAL,
            status=IngestionRun.STATUS_PENDING,
        )
        self._auth(self.owner_a, self.brand_a)
        resp = self.client.get(_run_detail(run_b.id))
        self.assertEqual(resp.status_code, status.HTTP_404_NOT_FOUND)


class IngestionAuthTests(IngestionAPITestBase):
    def test_unauthenticated_list_rejected(self):
        resp = self.client.get(RUNS_URL)
        self.assertIn(
            resp.status_code,
            (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN),
        )

    def test_unauthenticated_create_rejected(self):
        resp = self.client.post(RUNS_URL, {"run_type": "full"}, format="json")
        self.assertIn(
            resp.status_code,
            (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN),
        )
