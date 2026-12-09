from django.db import models

from apps.core.models import BaseModel


class IngestionRun(BaseModel):
    """Tracks a single execution of the catalog batch ingestion pipeline."""

    STATUS_PENDING = "pending"
    STATUS_RUNNING = "running"
    STATUS_SUCCEEDED = "succeeded"
    STATUS_FAILED = "failed"
    STATUS_CHOICES = [
        (STATUS_PENDING, "Pending"),
        (STATUS_RUNNING, "Running"),
        (STATUS_SUCCEEDED, "Succeeded"),
        (STATUS_FAILED, "Failed"),
    ]

    RUN_TYPE_FULL = "full"
    RUN_TYPE_DELTA = "delta"
    RUN_TYPE_CHOICES = [
        (RUN_TYPE_FULL, "Full"),
        (RUN_TYPE_DELTA, "Delta"),
    ]

    TRIGGER_MANUAL = "manual"
    TRIGGER_SCHEDULED = "scheduled"
    TRIGGER_BATCH_API = "batch_api"
    TRIGGER_FULL_MIRROR = "full_mirror"
    TRIGGER_SOURCE_CHOICES = [
        (TRIGGER_MANUAL, "Manual"),
        (TRIGGER_SCHEDULED, "Scheduled"),
        (TRIGGER_BATCH_API, "Batch API"),
        (TRIGGER_FULL_MIRROR, "Full Mirror"),
    ]

    brand_account = models.ForeignKey(
        "identity.BrandAccount",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="ingestion_runs",
    )
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_PENDING,
    )
    run_type = models.CharField(
        max_length=20,
        choices=RUN_TYPE_CHOICES,
        default=RUN_TYPE_FULL,
    )
    trigger_source = models.CharField(
        max_length=20,
        choices=TRIGGER_SOURCE_CHOICES,
    )
    extracted_count = models.PositiveIntegerField(default=0)
    embedded_count = models.PositiveIntegerField(default=0)
    upserted_count = models.PositiveIntegerField(default=0)
    removed_count = models.PositiveIntegerField(default=0)
    error_count = models.PositiveIntegerField(default=0)
    error_detail = models.TextField(blank=True)
    task_id = models.CharField(max_length=255, blank=True, default="")
    staging_uri = models.TextField(blank=True, default="")
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "ai_service_ingestion_run"

    def __str__(self):
        return f"IngestionRun {self.id} ({self.status})"
