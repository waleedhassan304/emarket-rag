"""GCS staging uploader for catalog batch ingestion.

Uploads the JSONL shards produced by ``batch_formatter`` to a per-run staging
prefix in the configured GCS bucket, then returns the ``gs://`` prefix that
Vertex uses as ``contents_delta_uri`` for the batch index update.

Reuses ``connection.get_bucket()`` Ã¢â‚¬â€ never constructs a new storage client.

Honest-failure contract: if any single shard upload fails, the whole upload
aborts by raising ``GCSUploadError``. The caller (``run_catalog_ingestion``)
must NOT trigger the Vertex batch index update against an incomplete staging
prefix; an aborted upload marks the run failed.
"""

import logging

from apps.ai_service import connection

logger = logging.getLogger(__name__)


class GCSUploadError(Exception):
    """Raised when any shard upload fails, aborting the whole staging step."""


def _staging_prefix(brand_uuid, run_id) -> str:
    """Return the object-key prefix (no bucket) for a run's staged shards.

    Convention: ``catalog-ingestion/embeddings/{brand_uuid or 'all'}/{run_id}/``.
    """
    brand_segment = str(brand_uuid) if brand_uuid else "all"
    return f"catalog-ingestion/embeddings/{brand_segment}/{run_id}/"


def upload_shards(shards, brand_uuid, run_id):
    """Upload JSONL shards to the run's staging prefix and return the gs:// URI.

    Args:
        shards: iterable of shard contents. Each item is the full JSONL text
            (``str``) or bytes for one ``data-{shard}.jsonl`` file.
        brand_uuid: ``BrandAccount.id`` for a brand-scoped run, or falsy for an
            all-brand run (staged under ``all/``).
        run_id: the ``IngestionRun`` id Ã¢â‚¬â€ one directory per run.

    Returns:
        The ``gs://{bucket}/{prefix}`` staging prefix pointing at the run
        directory (used as Vertex ``contents_delta_uri``).

    Raises:
        GCSUploadError: if any shard fails to upload. The run must abort before
            the index update Ã¢â‚¬â€ no update against an incomplete prefix.
    """
    bucket = connection.get_bucket()
    prefix = _staging_prefix(brand_uuid, run_id)

    uploaded = 0
    for shard_index, content in enumerate(shards):
        blob_name = f"{prefix}data-{shard_index}.jsonl"
        blob = bucket.blob(blob_name)
        try:
            blob.upload_from_string(content, content_type="application/jsonl")
        except Exception as exc:
            logger.error(
                "GCS shard upload failed for gs://%s/%s (run %s): %s. "
                "Aborting staging Ã¢â‚¬â€ no index update will run against an "
                "incomplete prefix.",
                connection.GCS_BUCKET,
                blob_name,
                run_id,
                exc,
            )
            raise GCSUploadError(
                f"failed to upload shard {shard_index} for run {run_id}: {exc}"
            ) from exc
        uploaded += 1

    logger.info(
        "Staged %d shard(s) for run %s at gs://%s/%s",
        uploaded,
        run_id,
        connection.GCS_BUCKET,
        prefix,
    )
    return f"gs://{connection.GCS_BUCKET}/{prefix}"
