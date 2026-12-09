"""Vertex AI Vector Search batch index updater for catalog ingestion.

``IndexUpdater`` drives the index-mutation half of the batch ingestion
pipeline once ``gcs_uploader`` has staged the JSONL shards:

- **Batch upsert** — triggers a Vertex ``MatchingEngineIndex`` batch update
  reading from the staged ``gs://`` prefix (``contents_delta_uri``), then polls
  the returned long-running operation (LRO) to completion. An LRO error is
  surfaced as :class:`IndexUpdateError` so the run is marked failed with the
  real operation error (never reported as an empty success).
- **Removal** — removes soft-deleted products' vectors by their deterministic
  id via the index remove-datapoints API. When the full id set is not held in
  memory it locates ids by brand/outlet prefix using
  ``connection.search_ids_by_prefix``.
- **Delta selection** — selects only products whose ``updated_at`` is newer than
  the finish time of the most recent succeeded ``IngestionRun`` for the scope.

Connection reuse: ``connection.py`` does not expose the batch index update API,
so the ``MatchingEngineIndex`` handle is built here from the existing
``VERTEX_INDEX_ID`` / ``GCP_PROJECT_ID`` / ``GCP_REGION`` settings, reusing the
same ADC guard (``apply_adc_guard``) as ``connection.py``. This does NOT create
a new Vertex/ADC initialisation path — it reuses the credentials already
normalised for the process.
"""

import json
import logging

from apps.ai_service import connection
from apps.ai_service.adc import apply_adc_guard
from apps.ai_service.extractor import CatalogExtractor
from apps.ai_service.models import IngestionRun

logger = logging.getLogger(__name__)


class IndexUpdateError(Exception):
    """Raised when the Vertex batch update LRO completes with an error."""


class StagedLineError(Exception):
    """Raised when a staged JSONL line cannot be parsed into a datapoint."""


def parse_staged_line(line):
    """Parse one staged JSONL line into its datapoint fields.

    The staged line shape (produced by ``BatchFormatter.build_datapoint``) is::

        {"id": ..., "embedding": [...], "restricts": [...],
         "crowding_tag": ..., "page_content": ..., "metadata": {...}}

    This is the inverse read used by the deferred index-push phase: it recovers
    everything the push needs from the artifact alone, never touching the
    catalog database (Req 3.4).

    Args:
        line: one JSONL line, either a ``str``/``bytes`` line or an
            already-decoded ``dict``.

    Returns:
        A ``(id, embedding, restricts, page_content, metadata)`` tuple.
        ``embedding`` is a ``list`` of floats, ``restricts`` a ``list`` of
        Vertex namespace/allow dicts, ``page_content`` a ``str``, and
        ``metadata`` a ``dict``.

    Raises:
        StagedLineError: if the line is not valid JSON, is not a JSON object,
            or is missing the ``id`` datapoint key.
    """
    if isinstance(line, dict):
        datapoint = line
    else:
        if isinstance(line, bytes):
            line = line.decode("utf-8")
        try:
            datapoint = json.loads(line)
        except (ValueError, TypeError) as exc:
            raise StagedLineError(f"staged line is not valid JSON: {exc}") from exc

    if not isinstance(datapoint, dict):
        raise StagedLineError(
            f"staged line is not a JSON object: got {type(datapoint).__name__}"
        )

    vector_id = datapoint.get("id")
    if not vector_id:
        raise StagedLineError("staged line missing required 'id' key")

    embedding = list(datapoint.get("embedding") or [])
    restricts = list(datapoint.get("restricts") or [])
    page_content = datapoint.get("page_content") or ""
    metadata = datapoint.get("metadata") or {}

    return vector_id, embedding, restricts, page_content, metadata


def staged_line_to_document(line):
    """Reconstruct the ``(page_content, metadata)`` Datastore document from a line.

    Convenience wrapper over :func:`parse_staged_line` that returns only the two
    fields the deferred index-push phase writes into Datastore keyed by the
    datapoint id, without querying the catalog database (Req 3.4).

    Returns:
        A ``(page_content, metadata)`` tuple.
    """
    _vector_id, _embedding, _restricts, page_content, metadata = parse_staged_line(
        line
    )
    return page_content, metadata


class IndexUpdater:
    """Trigger Vertex batch upserts, poll the LRO, and remove deleted vectors."""

    def __init__(self, brand_account=None, outlet=None):
        """Scope index operations to a brand account and, optionally, an outlet.

        ``brand_account``/``outlet`` may be model instances or their UUID keys.
        A falsy ``brand_account`` denotes an all-brand run.
        """
        self.brand_account = brand_account
        self.outlet = outlet
        self._index = None

    # --- Vertex index handle ------------------------------------------------

    def _get_index(self):
        """Build (and cache) the ``MatchingEngineIndex`` handle from settings.

        Reuses the same ADC guard as ``connection.py`` rather than creating a
        new Vertex/ADC init path. Raises if the index config is incomplete or
        the SDK is unavailable so the run fails honestly.
        """
        if self._index is not None:
            return self._index

        if not connection.VERTEX_INDEX_ID or not connection.GCP_PROJECT_ID:
            raise IndexUpdateError(
                "Vertex index not configured: VERTEX_INDEX_ID/GCP_PROJECT_ID "
                "missing — cannot run batch index update."
            )

        apply_adc_guard(connection.GOOGLE_APPLICATION_CREDENTIALS, log=logger)

        try:
            from google.cloud import aiplatform
        except Exception as exc:  # pragma: no cover - import guard
            raise IndexUpdateError(
                f"google-cloud-aiplatform unavailable: {exc}"
            ) from exc

        self._index = aiplatform.MatchingEngineIndex(
            index_name=connection.VERTEX_INDEX_ID,
            project=connection.GCP_PROJECT_ID,
            location=connection.GCP_REGION,
        )
        return self._index

    # --- batch upsert -------------------------------------------------------

    def batch_update(
        self, contents_delta_uri: str, is_complete_overwrite: bool = False
    ):
        """Trigger the batch update from the staged prefix and poll to completion.

        Args:
            contents_delta_uri: the ``gs://`` staging prefix returned by
                ``gcs_uploader.upload_shards``.
            is_complete_overwrite: when ``True``, Vertex replaces the ENTIRE
                index contents with exactly the delta files (full-mirror
                dedupe + native prune). Defaults to ``False`` to preserve the
                additive incremental merge used by ``push_staged_run``.

        Raises:
            IndexUpdateError: if the LRO completes with an error.
        """
        index = self._get_index()
        logger.info(
            "Triggering Vertex batch index update: index=%s contents_delta_uri=%s",
            connection.VERTEX_INDEX_ID,
            contents_delta_uri,
        )
        try:
            result = index.update_embeddings(
                contents_delta_uri=contents_delta_uri,
                is_complete_overwrite=is_complete_overwrite,
            )
            # The SDK call blocks on the LRO and returns the updated index;
            # some SDK versions expose the operation as ``.result()``.
            lro = getattr(result, "result", None)
            if callable(lro):
                lro()
        except Exception as exc:
            logger.error(
                "Vertex batch index update failed (contents_delta_uri=%s): %s",
                contents_delta_uri,
                exc,
            )
            raise IndexUpdateError(
                f"batch index update failed: {exc}"
            ) from exc

        logger.info("Vertex batch index update completed for %s", contents_delta_uri)

    # --- Datastore document write -------------------------------------------

    def write_documents(self, documents):
        """Write ``page_content`` + ``metadata`` docs into Datastore by vector id.

        The Infiniti ``add_texts``-style document write for the deferred
        index-push phase: each staged datapoint's ``(page_content, metadata)``
        pair is persisted as a langchain ``Document`` keyed by the deterministic
        vector id, so retrieval can resolve a matched vector id back to its rich
        record (Req 5.3). Reuses the langchain document store already wired on
        ``connection.vector_store.document_storage`` — no new client.

        Args:
            documents: iterable of ``(vector_id, page_content, metadata)``
                tuples (as produced by :func:`parse_staged_line`).

        Returns:
            The number of documents written. A no-op for an empty input.

        Raises:
            IndexUpdateError: if the document store write fails.
        """
        from langchain_core.documents import Document

        pairs = [
            (
                str(vector_id),
                Document(page_content=page_content or "", metadata=metadata or {}),
            )
            for vector_id, page_content, metadata in documents
            if vector_id
        ]
        if not pairs:
            return 0

        logger.info("Writing %d document(s) to Datastore", len(pairs))
        try:
            connection.vector_store.document_storage.mset(pairs)
        except Exception as exc:
            logger.error("Datastore document write failed: %s", exc)
            raise IndexUpdateError(f"document write failed: {exc}") from exc
        return len(pairs)

    # --- removal ------------------------------------------------------------

    def remove_datapoints(self, datapoint_ids):
        """Remove the given deterministic ids from the index.

        Returns the number of ids submitted for removal. A no-op for an empty
        id set.
        """
        ids = [str(i) for i in datapoint_ids if i]
        if not ids:
            return 0

        index = self._get_index()
        logger.info(
            "Removing %d datapoint(s) from index %s",
            len(ids),
            connection.VERTEX_INDEX_ID,
        )
        try:
            index.remove_datapoints(datapoint_ids=ids)
        except Exception as exc:
            logger.error("Vertex remove-datapoints failed: %s", exc)
            raise IndexUpdateError(f"remove-datapoints failed: {exc}") from exc
        return len(ids)

    def _soft_deleted_ids(self):
        """Return deterministic ids of soft-deleted products in this scope.

        Uses ``all_objects`` filtered on ``deleted_at__isnull=False`` to find
        the removed rows and rebuilds their deterministic ids.
        """
        from apps.catalog.models import Product

        qs = Product.all_objects.filter(
            brand_account=self.brand_account,
            deleted_at__isnull=False,
        )
        if self.outlet is not None:
            qs = qs.filter(outlet=self.outlet)

        return [
            CatalogExtractor.build_id(
                str(product.brand_account_id),
                str(product.outlet_id),
                product.external_key,
            )
            for product in qs.iterator()
        ]

    def remove_soft_deleted(self):
        """Remove vectors for soft-deleted products in this scope.

        Falls back to ``connection.search_ids_by_prefix`` to locate ids by the
        brand/outlet prefix when the full id set is not otherwise in memory.
        """
        ids = self._soft_deleted_ids()

        if not ids and self.brand_account:
            prefix = f"{self.brand_account_uuid()}:"
            if self.outlet is not None:
                prefix = f"{self.brand_account_uuid()}:{self.outlet_uuid()}:"
            ids = list(connection.search_ids_by_prefix(prefix))

        return self.remove_datapoints(ids)

    def remove_documents(self, ids):
        """Remove Datastore docs for the given deterministic ids.

        The Datastore half of delete-sync: pair with
        :meth:`remove_soft_deleted` (which removes the same ids' vectors from
        the index) so both stores reconcile soft-deleted products in one push
        (Req 6.2). Reuses ``connection.vector_store.document_storage`` — no new
        client.

        Args:
            ids: iterable of deterministic vector ids to remove.

        Returns:
            The number of ids submitted for removal. A no-op for an empty set.

        Raises:
            IndexUpdateError: if the document store removal fails.
        """
        keys = [str(i) for i in ids if i]
        if not keys:
            return 0

        logger.info("Removing %d document(s) from Datastore", len(keys))
        try:
            connection.vector_store.document_storage.mdelete(keys)
        except Exception as exc:
            logger.error("Datastore document removal failed: %s", exc)
            raise IndexUpdateError(f"document removal failed: {exc}") from exc
        return len(keys)

    def brand_account_uuid(self):
        """Return the brand account UUID string for prefix building."""
        return str(getattr(self.brand_account, "id", self.brand_account) or "")

    def outlet_uuid(self):
        """Return the outlet UUID string for prefix building."""
        return str(getattr(self.outlet, "id", self.outlet) or "")

    # --- delta selection ----------------------------------------------------

    def last_success_watermark(self):
        """Return the finish time of the most recent succeeded run for the scope.

        Returns ``None`` when no prior succeeded run exists (so a delta run has
        no watermark and should fall back to a full extraction).
        """
        qs = IngestionRun.objects.filter(
            brand_account=self.brand_account,
            status=IngestionRun.STATUS_SUCCEEDED,
            finished_at__isnull=False,
        )
        last = qs.order_by("-finished_at").first()
        return last.finished_at if last else None

    def delta_queryset(self):
        """Return the scoped ``Product`` queryset newer than the watermark.

        Selects products whose ``updated_at`` is greater than the last
        successful run's finish time. When no watermark exists, returns the full
        scoped in-stock queryset (first delta run behaves like a full run).
        """
        extractor = CatalogExtractor(self.brand_account, self.outlet)
        qs = extractor.get_queryset()

        watermark = self.last_success_watermark()
        if watermark is not None:
            qs = qs.filter(updated_at__gt=watermark)
        return qs
