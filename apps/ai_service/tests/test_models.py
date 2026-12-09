"""Tests for the ai_service models (IngestionRun)."""
from django.test import TestCase

from apps.ai_service.models import IngestionRun


class TriggerFullMirrorConstantTests(TestCase):
    """Covers the additive full-mirror trigger source on IngestionRun."""

    def test_trigger_full_mirror_constant_value(self):
        self.assertEqual(IngestionRun.TRIGGER_FULL_MIRROR, "full_mirror")

    def test_trigger_full_mirror_present_in_choices(self):
        self.assertIn(
            (IngestionRun.TRIGGER_FULL_MIRROR, "Full Mirror"),
            IngestionRun.TRIGGER_SOURCE_CHOICES,
        )

    def test_can_create_all_brand_full_mirror_run(self):
        run = IngestionRun.objects.create(
            brand_account=None,
            run_type=IngestionRun.RUN_TYPE_FULL,
            trigger_source=IngestionRun.TRIGGER_FULL_MIRROR,
            status=IngestionRun.STATUS_PENDING,
        )

        run.refresh_from_db()
        self.assertIsNone(run.brand_account)
        self.assertEqual(run.run_type, IngestionRun.RUN_TYPE_FULL)
        self.assertEqual(run.trigger_source, IngestionRun.TRIGGER_FULL_MIRROR)
        self.assertEqual(run.status, IngestionRun.STATUS_PENDING)
