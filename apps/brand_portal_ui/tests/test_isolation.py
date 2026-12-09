"""Cross-brand isolation tests for the portal views (Property 1).

Property 1 (brand isolation): a session bound to brand A can only ever create
and see brand A ingestion runs. A form value claiming brand B has no effect,
the runs list is scoped to the session brand, and a run belonging to another
brand 404s.

These tests never touch GCS/Celery: the ingestion service is mocked and the
runs used for the list/404 assertions are created directly via the ORM.
"""
from unittest.mock import MagicMock, patch

from django.test import TestCase
from django.urls import reverse

from apps.ai_service.models import IngestionRun
from apps.rbac.tests.factories import BrandAccountFactory


class CrossBrandIsolationTests(TestCase):
    """Session bound to brand A never creates or sees brand B runs."""

    def setUp(self):
        self.brand_a = BrandAccountFactory()
        self.brand_b = BrandAccountFactory()

    def _authenticate_as(self, brand_account):
        """Put a valid brand-scoped session in place (post-MFA state)."""
        session = self.client.session
        session["access_token"] = "test-access-token"
        session["brand_account_id"] = str(brand_account.id)
        session.save()

    def _formset_post_data(self, **extra):
        """Minimal valid ProductEntryFormSet POST payload, plus spoof fields."""
        data = {
            "form-TOTAL_FORMS": "1",
            "form-INITIAL_FORMS": "0",
            "form-MIN_NUM_FORMS": "0",
            "form-MAX_NUM_FORMS": "1000",
            "form-0-name": "Cold Brew",
            "form-0-description": "Smooth and bold",
            "form-0-category_path": "Beverages > Coffee",
            "form-0-external_key": "SKU-1",
            "form-0-in_stock": "on",
            "form-0-attributes": "size: 12oz",
        }
        data.update(extra)
        return data

    @patch("apps.brand_portal_ui.views.stage_and_enqueue_batch")
    @patch("apps.brand_portal_ui.views.embedding_available", return_value=True)
    def test_brand_a_session_cannot_create_brand_b_run(
        self, _mock_available, mock_stage
    ):
        """A spoofed brand_account_id/brand form field is ignored.

        The run is staged for the session brand (A), never the form-supplied
        brand (B).
        """
        mock_run = MagicMock()
        mock_run.id = "00000000-0000-0000-0000-000000000000"
        mock_stage.return_value = mock_run

        self._authenticate_as(self.brand_a)

        # Spoof form fields attempting to target brand B.
        post_data = self._formset_post_data(
            brand_account_id=str(self.brand_b.id),
            brand=str(self.brand_b.id),
        )

        self.client.post(reverse("brand_portal_ui:products"), post_data)

        mock_stage.assert_called_once()
        called_brand = mock_stage.call_args.args[0]
        self.assertEqual(called_brand.id, self.brand_a.id)
        self.assertNotEqual(called_brand.id, self.brand_b.id)

    def test_runs_list_is_scoped_to_session_brand(self):
        """Only the session brand's runs appear in the products page list."""
        run_a = IngestionRun.objects.create(
            brand_account=self.brand_a,
            run_type=IngestionRun.RUN_TYPE_FULL,
            trigger_source=IngestionRun.TRIGGER_BATCH_API,
            status=IngestionRun.STATUS_PENDING,
        )
        run_b = IngestionRun.objects.create(
            brand_account=self.brand_b,
            run_type=IngestionRun.RUN_TYPE_FULL,
            trigger_source=IngestionRun.TRIGGER_BATCH_API,
            status=IngestionRun.STATUS_PENDING,
        )

        self._authenticate_as(self.brand_a)

        response = self.client.get(reverse("brand_portal_ui:products"))
        recent_run_ids = {r.id for r in response.context["recent_runs"]}

        self.assertIn(run_a.id, recent_run_ids)
        self.assertNotIn(run_b.id, recent_run_ids)

    def test_run_status_404s_for_another_brands_run(self):
        """RunStatusView 404s cross-brand and 200s for the session brand."""
        run_a = IngestionRun.objects.create(
            brand_account=self.brand_a,
            run_type=IngestionRun.RUN_TYPE_FULL,
            trigger_source=IngestionRun.TRIGGER_BATCH_API,
            status=IngestionRun.STATUS_PENDING,
        )
        run_b = IngestionRun.objects.create(
            brand_account=self.brand_b,
            run_type=IngestionRun.RUN_TYPE_FULL,
            trigger_source=IngestionRun.TRIGGER_BATCH_API,
            status=IngestionRun.STATUS_PENDING,
        )

        self._authenticate_as(self.brand_a)

        cross_brand = self.client.get(
            reverse("brand_portal_ui:run_status", kwargs={"run_id": run_b.id})
        )
        self.assertEqual(cross_brand.status_code, 404)

        own = self.client.get(
            reverse("brand_portal_ui:run_status", kwargs={"run_id": run_a.id})
        )
        self.assertEqual(own.status_code, 200)
