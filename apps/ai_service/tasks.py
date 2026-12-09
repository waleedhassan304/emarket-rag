"""AI Service Celery tasks: retryable task templates."""
import json
import logging

from celery import shared_task

from apps.core.tasks_base import PeriodicTask, RetryableTask

logger = logging.getLogger("celery.tasks")


@shared_task(base=RetryableTask, bind=True, name="ai_service.tasks.process_ai_request")
def process_ai_request(self, payload: dict):
    """Process an AI parsing request with retry and DLQ fallback.

    This is a template task demonstrating RetryableTask usage.
    Replace with actual AI service integration logic.
    """
    logger.info("process_ai_request: stub execution", extra={"payload_keys": list(payload.keys())})
    return {"status": "stub", "processed": True}


@shared_task(base=RetryableTask, bind=True, name="ai_service.tasks.import_catalog_file")
def import_catalog_file(self, brand_account_id, outlet_id, file_ref, fmt):
    """Async CSV/JSON catalog import via ``CatalogImportService``.

    Loads the brand account and outlet (soft-deleted excluded via ``objects``),
    reads the uploaded ``file_ref`` content, and delegates to the service for
    per-row upsert on the ``(brand_account, outlet, external_key)`` dedup tuple
    with per-row error capture. Returns a JSON-serializable summary
    (created/updated/error counts + errors).
    """
    # Imported here to avoid loading Django models at worker import time.
    from apps.catalog.services import CatalogImportService
    from apps.identity.models import BrandAccount, Outlet

    brand_account = BrandAccount.objects.get(id=brand_account_id)
    outlet = Outlet.objects.get(id=outlet_id, brand_account=brand_account)

    service = CatalogImportService(brand_account, outlet)
    result = service.import_content(file_ref, fmt)

    summary = result.as_dict()
    logger.info(
        "import_catalog_file: completed",
        extra={
            "brand_account_id": str(brand_account_id),
            "outlet_id": str(outlet_id),
            "fmt": fmt,
            "created_count": summary["created"],
            "updated_count": summary["updated"],
            "error_count": summary["error_count"],
        },
    )
    return summary


@shared_task(base=RetryableTask, bind=True, name="ai_service.tasks.run_catalog_ingestion")
def run_catalog_ingestion(self, run_id, run_type, brand_account_id=None):
    """Drive one catalog ingestion run end-to-end.

    Orchestrates the stage phase for a single ``IngestionRun``: mark running ->
    extract -> embed -> format self-contained JSONL -> upload shards to GCS ->
    record ``staging_uri`` -> mark succeeded with counts. This STOPS at GCS: it
    performs no Vertex index push and no Datastore write (those move to the
    deferred index-push phase). Staging gates on ``embedding_available()`` only,
    so an unreachable vector store never blocks staging. On any stage failure
    (including an unavailable embedding model) the run is marked ``failed`` with
    an honest ``error_detail`` and the exception is re-raised so
    ``RetryableTask`` handles retry / DLQ.

    Args:
        run_id: the ``IngestionRun`` id to drive.
        run_type: ``"full"`` or ``"delta"`` (``IngestionRun.RUN_TYPE_*``).
        brand_account_id: optional brand scope; ``None`` = all-brand run.
    """
    # Imported here to avoid loading Django models/connection at worker import.
    from django.utils import timezone

    from apps.ai_service import connection
    from apps.ai_service.batch_formatter import BatchFormatter
    from apps.ai_service.embedder import embed_records
    from apps.ai_service.extractor import CatalogExtractor
    from apps.ai_service.gcs_uploader import upload_shards
    from apps.ai_service.index_updater import IndexUpdater
    from apps.ai_service.models import IngestionRun

    run = IngestionRun.objects.get(id=run_id)

    # Mark running.
    run.status = IngestionRun.STATUS_RUNNING
    run.started_at = timezone.now()
    run.save(update_fields=["status", "started_at", "updated_at"])

    try:
        # Honest availability gate: staging depends only on the embedding
        # model, never on the vector store, so an index outage never blocks
        # staging. Fail honestly before any GCS upload if embedding is down.
        if not connection.embedding_available():
            reason = getattr(
                connection.embedding_model,
                "unavailable_reason",
                "embedding model unavailable",
            )
            raise RuntimeError(reason)

        extractor = CatalogExtractor(brand_account_id)
        updater = IndexUpdater(brand_account_id)

        # Select records: delta runs use the watermark queryset, full runs use
        # the extractor's full scoped queryset. Both are turned into
        # (id, text, metadata) records via the extractor's record builder.
        if run_type == IngestionRun.RUN_TYPE_DELTA:
            product_qs = updater.delta_queryset()
        else:
            product_qs = extractor.get_queryset()

        # Build records while counting extracted products (a generator so the
        # embedder can batch through them lazily).
        counters = {"extracted": 0}

        def _records():
            for product in product_qs.iterator():
                counters["extracted"] += 1
                yield extractor._build_record(product)

        # Extract -> embed -> format into sharded JSONL lines.
        formatter = BatchFormatter()
        embedded = embed_records(_records())
        shards = list(formatter.shard(embedded))

        extracted_count = counters["extracted"]
        embedded_count = sum(len(lines) for lines in shards)

        staging_uri = ""

        if embedded_count:
            # Join each shard's JSONL lines into one file body for upload.
            # This STOPS at GCS: no index push and no Datastore write happen
            # during staging (those move to the deferred index-push phase).
            shard_bodies = ["".join(lines) for lines in shards]
            staging_uri = upload_shards(shard_bodies, brand_account_id, run_id)

        # Mark succeeded with counts and the staging prefix. No index or
        # Datastore mutation occurs during staging.
        run.status = IngestionRun.STATUS_SUCCEEDED
        run.extracted_count = extracted_count
        run.embedded_count = embedded_count
        run.staging_uri = staging_uri
        run.finished_at = timezone.now()
        run.save(
            update_fields=[
                "status",
                "extracted_count",
                "embedded_count",
                "staging_uri",
                "finished_at",
                "updated_at",
            ]
        )

        logger.info(
            "run_catalog_ingestion: succeeded",
            extra={
                "run_id": str(run_id),
                "run_type": run_type,
                "extracted": extracted_count,
                "embedded": embedded_count,
                "staging_uri": staging_uri,
            },
        )
        return {
            "run_id": str(run_id),
            "status": run.status,
            "extracted_count": extracted_count,
            "embedded_count": embedded_count,
            "staging_uri": staging_uri,
        }
    except Exception as exc:
        # Honest failure: record the real reason, then re-raise so
        # RetryableTask handles retry / DLQ.
        run.status = IngestionRun.STATUS_FAILED
        run.error_detail = str(exc)
        run.finished_at = timezone.now()
        run.save(
            update_fields=["status", "error_detail", "finished_at", "updated_at"]
        )
        logger.error(
            "run_catalog_ingestion: failed",
            extra={"run_id": str(run_id), "run_type": run_type, "error": str(exc)},
        )
        raise


@shared_task(
    base=PeriodicTask,
    bind=True,
    name="ai_service.tasks.scheduled_catalog_ingestion",
)
def scheduled_catalog_ingestion(self):
    """Beat entry: start a periodic all-brand delta ingestion run.

    ``PeriodicTask`` acquires the concurrency cache lock in ``before_start`` and
    skips overlapping runs, so this body only creates the delta ``IngestionRun``
    and dispatches ``run_catalog_ingestion``. Creates an all-brand
    (``brand_account=None``) delta run with ``trigger_source=scheduled`` and
    ``status=pending``, then enqueues the driver task. Returns a
    JSON-serializable dict with the created run id.
    """
    # Imported here to avoid loading Django models at worker import time.
    from django.utils import timezone

    from apps.ai_service.models import IngestionRun

    run = IngestionRun.objects.create(
        brand_account=None,
        run_type=IngestionRun.RUN_TYPE_DELTA,
        trigger_source=IngestionRun.TRIGGER_SCHEDULED,
        status=IngestionRun.STATUS_PENDING,
    )

    run_catalog_ingestion.delay(
        run_id=str(run.id),
        run_type=IngestionRun.RUN_TYPE_DELTA,
    )

    logger.info(
        "scheduled_catalog_ingestion: dispatched delta run",
        extra={"run_id": str(run.id), "dispatched_at": timezone.now().isoformat()},
    )
    return {"run_id": str(run.id)}


@shared_task(base=RetryableTask, bind=True, name="ai_service.tasks.batch_embed_and_ingest")
def batch_embed_and_ingest(self, run_id, items_gcs_ref):
    """Embed a client-supplied batch of generic items and stage JSONL to GCS.

    Reads a JSON blob (staged by the API view) at ``items_gcs_ref`` — an object
    key within the configured bucket, not a ``gs://`` URI — whose content is a
    JSON list of ``{"id", "text", "metadata"}`` items. Embeds them via the
    shared Vertex model, formats sharded JSONL, and uploads the shards to the
    run's GCS staging prefix. This STOPS at GCS: it does NOT trigger a Vertex
    index update. Results are reported by updating the ``IngestionRun`` row.

    On any stage failure (including an unavailable vector store) the run is
    marked ``failed`` with an honest ``error_detail`` and the exception is
    re-raised so ``RetryableTask`` handles retry / DLQ.

    Args:
        run_id: the ``IngestionRun`` id to report against.
        items_gcs_ref: object key (path within the bucket) of the staged JSON
            payload blob.
    """
    # Imported here to avoid loading Django models/connection at worker import.
    from django.utils import timezone

    from apps.ai_service import connection
    from apps.ai_service.batch_formatter import BatchFormatter
    from apps.ai_service.embedder import embed_records
    from apps.ai_service.gcs_uploader import upload_shards
    from apps.ai_service.models import IngestionRun

    run = IngestionRun.objects.get(id=run_id)

    # Mark running.
    run.status = IngestionRun.STATUS_RUNNING
    run.started_at = timezone.now()
    run.task_id = self.request.id or ""
    run.save(update_fields=["status", "started_at", "task_id", "updated_at"])

    try:
        # Read the staged payload blob (object key, not a gs:// URI).
        bucket = connection.get_bucket()
        blob = bucket.blob(items_gcs_ref)
        raw = blob.download_as_text()
        items = json.loads(raw)

        # Build records while counting extracted items (a generator so the
        # embedder can batch through them lazily).
        counters = {"extracted": 0}

        def _records():
            for item in items:
                counters["extracted"] += 1
                yield item["id"], item["text"], item.get("metadata") or {}

        # Embed -> format into sharded JSONL lines. embed_records gates on
        # vector_store_available and raises VectorStoreUnavailableError.
        embedded = embed_records(_records())
        shards = list(BatchFormatter().shard(embedded))

        extracted_count = counters["extracted"]
        embedded_count = sum(len(lines) for lines in shards)

        staging_uri = ""
        upserted_count = 0

        if embedded_count:
            # Join each shard's JSONL lines into one file body for upload.
            shard_bodies = ["".join(lines) for lines in shards]
            brand_arg = str(run.brand_account_id) if run.brand_account_id else None
            staging_uri = upload_shards(shard_bodies, brand_arg, run_id)
            upserted_count = embedded_count

        # Mark succeeded with counts and the staging prefix.
        run.status = IngestionRun.STATUS_SUCCEEDED
        run.extracted_count = extracted_count
        run.embedded_count = embedded_count
        run.upserted_count = upserted_count
        run.staging_uri = staging_uri
        run.finished_at = timezone.now()
        run.save(
            update_fields=[
                "status",
                "extracted_count",
                "embedded_count",
                "upserted_count",
                "staging_uri",
                "task_id",
                "finished_at",
                "updated_at",
            ]
        )

        logger.info(
            "batch_embed_and_ingest: succeeded",
            extra={
                "run_id": str(run_id),
                "extracted": extracted_count,
                "embedded": embedded_count,
                "upserted": upserted_count,
                "staging_uri": staging_uri,
            },
        )
        return {
            "run_id": str(run_id),
            "status": run.status,
            "extracted_count": extracted_count,
            "embedded_count": embedded_count,
            "upserted_count": upserted_count,
            "staging_uri": staging_uri,
        }
    except Exception as exc:
        # Honest failure: record the real reason, then re-raise so
        # RetryableTask handles retry / DLQ.
        run.status = IngestionRun.STATUS_FAILED
        run.error_detail = str(exc)
        run.finished_at = timezone.now()
        run.save(
            update_fields=["status", "error_detail", "finished_at", "updated_at"]
        )
        logger.error(
            "batch_embed_and_ingest: failed",
            extra={"run_id": str(run_id), "error": str(exc)},
        )
        raise


def _read_staged_lines(staging_uri):
    """Yield parsed datapoints from every staged shard under ``staging_uri``.

    ``staging_uri`` is the ``gs://{bucket}/{prefix}`` staging prefix recorded on
    the run by ``gcs_uploader.upload_shards`` (see #[[file:apps/ai_service/gcs_uploader.py]]);
    the run directory holds one or more ``data-{shard}.jsonl`` blobs. This reads
    every blob under that prefix back through the SAME bucket handle used by
    ``batch_embed_and_ingest`` (``connection.get_bucket()`` — no new client) and
    parses each JSONL line via ``parse_staged_line``, so the push reconstructs
    everything it needs from the artifact alone without touching the catalog DB.

    Yields:
        ``(id, embedding, restricts, page_content, metadata)`` tuples, one per
        non-empty JSONL line across all shards.
    """
    from apps.ai_service import connection
    from apps.ai_service.index_updater import parse_staged_line

    # Split "gs://{bucket}/{object-prefix}" into bucket name + object prefix so
    # the shard blobs under the run directory can be listed and downloaded.
    without_scheme = staging_uri[len("gs://"):] if staging_uri.startswith("gs://") else staging_uri
    bucket_name, _, object_prefix = without_scheme.partition("/")

    # Reuse the configured bucket handle; only pass an explicit name when the
    # staged bucket differs from the default configured one.
    bucket = connection.get_bucket(bucket_name or None)

    for blob in bucket.list_blobs(prefix=object_prefix):
        # Only the JSONL shards carry datapoints; skip any other objects.
        if not blob.name.endswith(".jsonl"):
            continue
        body = blob.download_as_text()
        for line in body.splitlines():
            if not line.strip():
                continue
            yield parse_staged_line(line)


# Root prefix under which every brand/run stages its embedding shards. The
# full-mirror sync treats this whole prefix as the single source of truth.
EMBEDDINGS_PREFIX = "catalog-ingestion/embeddings/"

# Flat staging directory for the full-mirror Vertex import. Vertex's batch index
# update rejects nested subdirectories under contents_delta_uri, so shard bodies
# are re-staged as flat files here before batch_update points at this prefix.
FULL_MIRROR_IMPORT_PREFIX = "catalog-ingestion/full-mirror-import/"


def _embeddings_root_uri():
    """Return the ``gs://`` URI for the embeddings root prefix.

    Resolved lazily (``connection.GCS_BUCKET`` is read at call time, not import
    time) so importing this module never forces a storage client / settings load.
    """
    from apps.ai_service import connection

    return f"gs://{connection.GCS_BUCKET}/{EMBEDDINGS_PREFIX}"


def _read_embeddings_root():
    """Yield parsed datapoints from every staged shard under the embeddings root.

    Where ``_read_staged_lines`` reads one run directory, this reads the ENTIRE
    ``catalog-ingestion/embeddings/`` prefix — across all brands and all runs —
    back through the SAME bucket handle used elsewhere (``connection.get_bucket()``
    — no new client) and parses each JSONL line via ``parse_staged_line``. Only
    ``.jsonl`` shards are considered; every non-shard object and everything
    outside the embeddings prefix (including ``catalog-ingestion/batch-input/``)
    is excluded because ``list_blobs`` is scoped to ``EMBEDDINGS_PREFIX``. Ids are
    unioned across all brand segments and run directories automatically since the
    prefix is listed recursively.

    Yields:
        ``(id, embedding, restricts, page_content, metadata)`` tuples, one per
        non-empty JSONL line across every shard under the embeddings root.
    """
    from apps.ai_service import connection
    from apps.ai_service.index_updater import parse_staged_line

    # Reuse the configured bucket handle scoped to the embeddings root prefix.
    bucket = connection.get_bucket()

    for blob in bucket.list_blobs(prefix=EMBEDDINGS_PREFIX):
        # Only the JSONL shards carry datapoints; skip any other objects.
        if not blob.name.endswith(".jsonl"):
            continue
        body = blob.download_as_text()
        for line in body.splitlines():
            if not line.strip():
                continue
            yield parse_staged_line(line)


def build_gcs_truth_set():
    """Assemble the GCS source-of-truth id-set and docs with a mass-prune guard.

    Fully drains ``_read_embeddings_root()`` — the ENTIRE embeddings prefix across
    all brands and runs — into an id-set and the matching Datastore documents. Any
    listing/reading/parsing error (including an unparsable line raising out of
    ``parse_staged_line``) propagates unchanged so the caller aborts BEFORE any
    prune runs (Req 6.1, 6.3); parse errors are never swallowed and no affected id
    is silently dropped. The full build completes before returning, so a partially
    assembled truth set is never handed back for reconciliation.

    Returns:
        ``(truth_ids, truth_docs)`` where ``truth_ids`` is a ``set[str]`` of every
        vector id under the embeddings root and ``truth_docs`` is a list of
        ``(id, page_content, metadata)`` tuples for the Datastore upsert.
    """
    truth_ids = set()
    truth_docs = []

    for id_, _embedding, _restricts, page_content, metadata in _read_embeddings_root():
        truth_ids.add(id_)
        truth_docs.append((id_, page_content, metadata))

    return truth_ids, truth_docs


def _stage_flat_import():
    """Re-stage every embeddings shard as FLAT files for the Vertex batch import.

    Vertex's batch index update requires all ``.jsonl`` datapoint files to sit
    directly under ``contents_delta_uri`` and rejects nested subdirectories. The
    embeddings root holds nested ``<brand>/<run>/data-N.jsonl`` shards, so this
    copies each shard's exact JSONL body into a flat file directly under
    ``FULL_MIRROR_IMPORT_PREFIX`` (``data-0.jsonl``, ``data-1.jsonl``, ...) — one
    flat file per source shard, preserving the valid datapoint lines while
    flattening the layout.

    Reuses the configured bucket handle (``connection.get_bucket()`` — no new
    client). First clears any objects already under ``FULL_MIRROR_IMPORT_PREFIX``
    so a re-run does not accumulate stale flat shards; this only clears the import
    staging dir, never the embeddings source. Listing/read/write errors propagate
    so the caller's error handling marks the run failed BEFORE any prune runs.

    Returns:
        The ``gs://`` URI of the flat import prefix to hand to ``batch_update``.
    """
    from apps.ai_service import connection

    bucket = connection.get_bucket()

    # Clear the staging dir first so re-runs don't accumulate stale flat shards.
    for blob in bucket.list_blobs(prefix=FULL_MIRROR_IMPORT_PREFIX):
        blob.delete()

    # One flat file per source shard, preserving its exact JSONL body.
    i = 0
    for blob in bucket.list_blobs(prefix=EMBEDDINGS_PREFIX):
        if not blob.name.endswith(".jsonl"):
            continue
        body = blob.download_as_text()
        name = FULL_MIRROR_IMPORT_PREFIX + f"data-{i}.json"
        bucket.blob(name).upload_from_string(body, content_type="application/json")
        i += 1

    return f"gs://{connection.GCS_BUCKET}/{FULL_MIRROR_IMPORT_PREFIX}"


@shared_task(base=RetryableTask, bind=True, name="ai_service.tasks.push_staged_run")
def push_staged_run(self, run_id):
    """Push a staged ``IngestionRun`` into the Vertex index and Datastore.

    The deferred index-push phase for one already-staged run. It reads the
    self-contained JSONL artifact from ``run.staging_uri``, pushes the
    embeddings into the Vertex Vector Search index, writes the full metadata
    documents (``page_content`` + ``metadata``) into Datastore keyed by the same
    deterministic vector id, and runs delete-sync so both stores reconcile
    newly-added and soft-deleted products in the same push.

    Gates on ``vector_store_available()``: when the store is unavailable the run
    is marked ``failed`` with the store's honest ``unavailable_reason`` and NO
    partial write occurs (no index push, no Datastore write). On any stage
    failure the run is marked ``failed`` with an honest ``error_detail`` and the
    exception is re-raised so ``RetryableTask`` handles retry / DLQ. All index
    and Datastore access flows through ``IndexUpdater`` / ``connection`` — no new
    Vertex/GCS/Datastore client is constructed.

    Args:
        run_id: the staged ``IngestionRun`` id to push.
    """
    # Imported here to avoid loading Django models/connection at worker import.
    from django.utils import timezone

    from apps.ai_service import connection
    from apps.ai_service.index_updater import IndexUpdater
    from apps.ai_service.models import IngestionRun

    run = IngestionRun.objects.get(id=run_id)

    # Mark running for the push phase.
    run.status = IngestionRun.STATUS_RUNNING
    run.started_at = timezone.now()
    run.task_id = self.request.id or ""
    run.save(update_fields=["status", "started_at", "task_id", "updated_at"])

    try:
        # Honest availability gate: the push depends on the vector store. Fail
        # before any index or Datastore write when it is unavailable — no
        # partial write (Req 5.5).
        if not connection.vector_store_available():
            reason = getattr(
                connection.vector_store,
                "unavailable_reason",
                "vector store unavailable",
            )
            raise RuntimeError(reason)

        staging_uri = run.staging_uri
        if not staging_uri:
            raise RuntimeError("run has no staging_uri — nothing to push")

        # Brand scope for the index/Datastore operations (all-brand when None).
        updater = IndexUpdater(run.brand_account_id)

        # Read the self-contained artifact back from GCS and reconstruct the
        # Datastore documents without touching the catalog DB (Req 3.4, 5.1).
        documents = [
            (vector_id, page_content, metadata)
            for vector_id, _embedding, _restricts, page_content, metadata in _read_staged_lines(
                staging_uri
            )
        ]

        # Push embeddings into the Vertex index from the staged prefix (Req 5.2).
        updater.batch_update(staging_uri)

        # Write the metadata documents into Datastore keyed by the deterministic
        # vector id (Req 5.3, 6.3).
        upserted_count = updater.write_documents(documents)

        # Delete-sync: remove soft-deleted products' vectors from the index and
        # their documents from Datastore for this run's scope, in the same push
        # (Req 6.1, 6.2).
        removed_count = updater.remove_soft_deleted()
        soft_deleted_ids = updater._soft_deleted_ids()
        updater.remove_documents(soft_deleted_ids)

        # Record counts and mark succeeded (Req 5.4, 6.4).
        run.status = IngestionRun.STATUS_SUCCEEDED
        run.upserted_count = upserted_count
        run.removed_count = removed_count
        run.finished_at = timezone.now()
        run.save(
            update_fields=[
                "status",
                "upserted_count",
                "removed_count",
                "finished_at",
                "updated_at",
            ]
        )

        logger.info(
            "push_staged_run: succeeded",
            extra={
                "run_id": str(run_id),
                "staging_uri": staging_uri,
                "upserted": upserted_count,
                "removed": removed_count,
            },
        )
        return {
            "run_id": str(run_id),
            "status": run.status,
            "upserted_count": upserted_count,
            "removed_count": removed_count,
        }
    except Exception as exc:
        # Honest failure: record the real reason, then re-raise so
        # RetryableTask handles retry / DLQ (Req 5.6).
        run.status = IngestionRun.STATUS_FAILED
        run.error_detail = str(exc)
        run.finished_at = timezone.now()
        run.save(
            update_fields=["status", "error_detail", "finished_at", "updated_at"]
        )
        logger.error(
            "push_staged_run: failed",
            extra={"run_id": str(run_id), "error": str(exc)},
        )
        raise


@shared_task(
    base=RetryableTask,
    bind=True,
    name="ai_service.tasks.full_mirror_sync",
    autoretry_for=(),
    max_retries=0,
    soft_time_limit=1800,
    time_limit=2100,
)
def full_mirror_sync(self, run_id):
    """Reconcile Vertex + Datastore to exactly mirror the GCS embeddings root.

    The full-mirror sibling of :func:`push_staged_run`. Where the incremental
    push handles one staged run, this treats the ENTIRE embeddings prefix across
    all brands and runs as the single source of truth and reconciles both stores
    to match it: add new ids, upsert existing ids in place, and prune any id
    present in a store but absent from GCS.

    Gates on ``vector_store_available()`` before any read/write (fail-closed —
    Req 5.2). Builds the GCS truth set via :func:`build_gcs_truth_set`; any
    listing/reading/parsing error aborts the run BEFORE any prune (Req 6.1, 6.3),
    and an empty truth set aborts with an explicit reason and prunes NOTHING
    (Req 6.2), guarding against an accidental mass-prune. On a clean truth build
    it pushes every shard into the Vertex index (recursive upsert by
    deterministic id — Req 2.1, 2.3), upserts every doc into Datastore (mset by
    id — Req 2.2, 2.4), then prunes the same ``stale`` id-set from BOTH stores so
    they stay in lockstep (Req 2.5, 2.6, 4.1, 4.2). On any failure the run is
    marked ``failed`` with an honest ``error_detail`` and the exception is
    re-raised so ``RetryableTask`` handles retry / DLQ; prior writes are not
    rolled back (partial completion — Req 2.7, 5.3). Every index/GCS/Datastore
    access flows through ``connection`` / ``IndexUpdater`` — no new client is
    constructed (Req 3.3).

    Args:
        run_id: the all-brand tracking ``IngestionRun`` id for this sync.
    """
    # Imported here to avoid loading Django models/connection at worker import.
    from django.utils import timezone

    from apps.ai_service import connection
    from apps.ai_service.index_updater import IndexUpdater
    from apps.ai_service.models import IngestionRun

    run = IngestionRun.objects.get(id=run_id)

    # Mark running for the reconciliation phase.
    run.status = IngestionRun.STATUS_RUNNING
    run.started_at = timezone.now()
    run.task_id = self.request.id or ""
    run.save(update_fields=["status", "started_at", "task_id", "updated_at"])

    try:
        # Honest availability gate: fail-closed before any read/write when the
        # vector store is unavailable — no partial write (Req 5.2).
        if not connection.vector_store_available():
            reason = getattr(
                connection.vector_store,
                "unavailable_reason",
                "vector store unavailable",
            )
            raise RuntimeError(reason)

        # Build the GCS source-of-truth set. Any read/parse error propagates out
        # of the builder and is handled below BEFORE any prune runs (Req 6.1,
        # 6.3).
        truth_ids, truth_docs = build_gcs_truth_set()

        # No-accidental-mass-prune guard: an empty truth set aborts the run and
        # prunes nothing from either store (Req 6.2).
        if not truth_ids:
            raise RuntimeError(
                "GCS embeddings truth set is empty — aborting to avoid a "
                "full mass-prune of both stores"
            )

        # All-brand scope (brand_account=None) — construct no new client.
        updater = IndexUpdater(run.brand_account_id)

        # Stage a FLAT copy of every shard into a single import dir; Vertex's
        # batch update rejects nested subdirectories under contents_delta_uri.
        flat_import_uri = _stage_flat_import()

        # Full-mirror index replace: is_complete_overwrite makes Vertex replace
        # the ENTIRE index with exactly the delta files, so duplicates never
        # accumulate and any id absent from GCS is pruned natively (no separate
        # index remove-datapoints needed).
        updater.batch_update(flat_import_uri, is_complete_overwrite=True)

        # Datastore metadata store: upsert every truth doc in place by id.
        upserted_count = updater.write_documents(truth_docs)

        # Reconcile Datastore keys to the truth set: prune any Datastore doc whose
        # id is absent from GCS (the metadata store must mirror the index).
        current_doc_ids = set(connection.vector_store.document_storage.yield_keys())
        stale_docs = current_doc_ids - truth_ids
        updater.remove_documents(stale_docs)
        removed_count = len(stale_docs)
        run.status = IngestionRun.STATUS_SUCCEEDED
        run.upserted_count = upserted_count
        run.removed_count = removed_count
        run.finished_at = timezone.now()
        run.save(
            update_fields=[
                "status",
                "upserted_count",
                "removed_count",
                "finished_at",
                "updated_at",
            ]
        )

        logger.info(
            "full_mirror_sync: succeeded",
            extra={
                "run_id": str(run_id),
                "upserted": upserted_count,
                "removed": removed_count,
            },
        )
        return {
            "run_id": str(run_id),
            "status": run.status,
            "index_added_updated": upserted_count,
            "index_pruned": removed_count,
            "datastore_added_updated": upserted_count,
            "datastore_pruned": removed_count,
        }
    except Exception as exc:
        # Honest failure: record the real reason, then re-raise so RetryableTask
        # handles retry / DLQ. Prior writes are not rolled back (Req 5.3, 2.7).
        run.status = IngestionRun.STATUS_FAILED
        run.error_detail = str(exc)
        run.finished_at = timezone.now()
        run.save(
            update_fields=["status", "error_detail", "finished_at", "updated_at"]
        )
        logger.error(
            "full_mirror_sync: failed",
            extra={"run_id": str(run_id), "error": str(exc)},
        )
        raise
