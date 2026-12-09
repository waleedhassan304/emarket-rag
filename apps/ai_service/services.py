"""Shared ingestion services for the AI service app.

Houses the single staging+enqueue implementation used by both the batch
ingestion API view and the brand portal UI, so there is exactly one path that
creates an ``IngestionRun``, stages the payload to GCS, and enqueues the
``batch_embed_and_ingest`` Celery task.
"""

import json

from apps.ai_service import connection
from apps.ai_service.models import IngestionRun
from apps.ai_service.tasks import batch_embed_and_ingest


class BatchStagingError(Exception):
    """Raised when staging the batch payload to GCS fails.

    Callers map this to an honest failure (e.g. the API view returns 502). The
    associated ``IngestionRun`` is marked ``FAILED`` with the real reason in
    ``error_detail`` before the exception propagates.
    """


def stage_and_enqueue_batch(brand_account, items) -> IngestionRun:
    """Create a run, stage the batch payload to GCS, and enqueue ingestion.

    Creates an ``IngestionRun`` (``trigger_source=TRIGGER_BATCH_API``,
    ``status=PENDING``) scoped to ``brand_account``, uploads the validated
    ``items`` as a single JSON blob to
    ``catalog-ingestion/batch-input/{brand}/{run}.json`` via
    ``connection.get_bucket()``, enqueues ``batch_embed_and_ingest.delay`` with
    the object key, and records the Celery ``task_id`` on the run.

    On storage failure the run is marked ``FAILED`` with the real reason and a
    ``BatchStagingError`` is raised (no task is enqueued).

    Args:
        brand_account: the resolved ``BrandAccount`` owning this run. Always
            supplied server-side, never from client input.
        items: an iterable of validated ``{"id", "text", "metadata"}`` items.

    Returns:
        The created ``IngestionRun`` with ``task_id`` set.

    Raises:
        BatchStagingError: if uploading the payload blob to storage fails.
    """
    run = IngestionRun.objects.create(
        brand_account=brand_account,
        run_type=IngestionRun.RUN_TYPE_FULL,
        trigger_source=IngestionRun.TRIGGER_BATCH_API,
        status=IngestionRun.STATUS_PENDING,
    )

    object_key = (
        f"catalog-ingestion/batch-input/{brand_account.id}/{run.id}.json"
    )
    try:
        bucket = connection.get_bucket()
        blob = bucket.blob(object_key)
        payload = json.dumps([dict(i) for i in items])
        blob.upload_from_string(payload, content_type="application/json")
    except Exception as exc:  # noqa: BLE001 - surface storage failure honestly
        run.status = IngestionRun.STATUS_FAILED
        run.error_detail = str(exc)
        run.save(update_fields=["status", "error_detail", "updated_at"])
        raise BatchStagingError(str(exc)) from exc

    result = batch_embed_and_ingest.delay(
        run_id=str(run.id),
        items_gcs_ref=object_key,
    )
    run.task_id = result.id or ""
    run.save(update_fields=["task_id", "updated_at"])

    return run
