from django.conf import settings
from django.db.models import Q
from rest_framework import status, viewsets
from rest_framework.permissions import IsAdminUser, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.ai_service import connection
from apps.ai_service.models import IngestionRun
from apps.ai_service.recommender import (
    RecommenderUnavailableError,
    recommender_search,
)
from apps.ai_service.serializers import (
    BatchEmbedRequestSerializer,
    IndexPushRequestSerializer,
    IngestionRunSerializer,
    RecommenderQueryRequestSerializer,
)
from apps.ai_service.services import BatchStagingError, stage_and_enqueue_batch
from apps.ai_service.tasks import (
    full_mirror_sync,
    push_staged_run,
    run_catalog_ingestion,
)


def _unavailable_response(component=None):
    """Build an honest 503 response with a component's real reason.

    Called on every ingestion trigger/status path when
    ``vector_store_available()`` is ``False`` so the API surfaces a truthful
    unavailable reason instead of a misleading empty success.

    ``component`` lets callers surface a specific degraded component's reason
    (e.g. the embedding model); it defaults to ``connection.vector_store`` so
    existing ingestion callers stay unchanged.
    """
    target = component if component is not None else connection.vector_store
    reason = getattr(target, "unavailable_reason", "service unavailable")
    return Response(
        {"detail": reason},
        status=status.HTTP_503_SERVICE_UNAVAILABLE,
    )


class IngestionRunViewSet(viewsets.ReadOnlyModelViewSet):
    """Trigger and poll catalog ingestion runs.

    Exposes three brand-scoped, ``IsAuthenticated`` routes (mounted under the
    ``/api/v1/ai/`` prefix as ``ingestion/runs``):

    - ``POST   /api/v1/ai/ingestion/runs/``      -> :meth:`create`  : enqueue a
      manual run, returns 202.
    - ``GET    /api/v1/ai/ingestion/runs/``      -> ``list``        : list the
      current brand's runs.
    - ``GET    /api/v1/ai/ingestion/runs/{id}/`` -> ``retrieve``    : poll a
      single run's status.

    All querysets are scoped to ``request.brand_account`` (set by the RBAC
    middleware) so a caller can never observe another brand's runs — a
    cross-brand retrieve returns 404. Every path returns an honest 503 when the
    vector store is unavailable (``vector_store_available()`` is ``False``).
    """

    serializer_class = IngestionRunSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        brand_account = getattr(self.request, "brand_account", None)
        if getattr(self.request.user, "is_staff", False):
            return IngestionRun.objects.filter(
                Q(brand_account=brand_account) | Q(brand_account__isnull=True)
            )
        return IngestionRun.objects.filter(brand_account=brand_account)

    def list(self, request, *args, **kwargs):
        if not connection.vector_store_available():
            return _unavailable_response()
        return super().list(request, *args, **kwargs)

    def retrieve(self, request, *args, **kwargs):
        if not connection.vector_store_available():
            return _unavailable_response()
        return super().retrieve(request, *args, **kwargs)

    def create(self, request, *args, **kwargs):
        """Trigger a manual catalog ingestion run for the current brand.

        Enqueues an asynchronous ingestion pipeline and immediately returns
        202 with the freshly created ``IngestionRun`` record in its initial
        ``pending`` state. The heavy lifting runs in the Celery task
        ``run_catalog_ingestion``, which walks the pipeline: extract catalog
        items -> embed them -> format the embeddings as JSONL -> stage the
        JSONL to GCS -> issue a Vertex batch index update -> remove
        soft-deleted entries. The client observes progress by polling the
        retrieve endpoint (see "Polling" below).

        The run is always brand-scoped: ``brand_account`` is resolved from the
        request context (never accepted from the client body) and
        ``trigger_source`` is always ``"manual"`` for this endpoint.

        Endpoint:
            POST /api/v1/ai/ingestion/runs/

        Headers:
            Authorization: Bearer <access_token>
            X-Brand-Account-ID: <brand-uuid>   (only needed if the JWT has no
                                                 brand_account_id claim)
            Content-Type: application/json

        Request body (JSON):
            {"run_type": "full"}

            ``run_type`` is optional. Allowed values are ``"full"`` and
            ``"delta"``; any missing or invalid value defaults to ``"full"``.
            ``brand_account`` is never accepted from the client — it is
            resolved from the request context by the RBAC middleware.

        Sample 202 response:
            {
                "id": "6f9619ff-8b86-d011-b42d-00cf4fc964ff",
                "brand_account": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
                "status": "pending",
                "run_type": "full",
                "trigger_source": "manual",
                "extracted_count": 0,
                "embedded_count": 0,
                "upserted_count": 0,
                "removed_count": 0,
                "error_count": 0,
                "error_detail": "",
                "started_at": null,
                "finished_at": null,
                "created_at": "2024-05-01T12:00:00Z",
                "updated_at": "2024-05-01T12:00:00Z"
            }

        Polling:
            GET /api/v1/ai/ingestion/runs/{id}/  -> poll one run's status and
                counts as it transitions pending -> running ->
                succeeded/failed.
            GET /api/v1/ai/ingestion/runs/       -> list all runs for the
                current brand.

        Status codes:
            202 Accepted             -> run enqueued; body is the serialized run.
            400 Bad Request          -> no brand context could be resolved.
            401/403                  -> caller is unauthenticated / not permitted.
            503 Service Unavailable  -> the vector store is unavailable; body is
                                        {"detail": "<reason>"}.
        """
        if not connection.vector_store_available():
            return _unavailable_response()

        brand_account = getattr(request, "brand_account", None)
        if brand_account is None:
            return Response(
                {"detail": "A brand account context is required to trigger a run."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        run_type = (request.data.get("run_type") or "").strip().lower()
        if run_type not in (
            IngestionRun.RUN_TYPE_FULL,
            IngestionRun.RUN_TYPE_DELTA,
        ):
            run_type = IngestionRun.RUN_TYPE_FULL

        run = IngestionRun.objects.create(
            brand_account=brand_account,
            run_type=run_type,
            trigger_source=IngestionRun.TRIGGER_MANUAL,
            status=IngestionRun.STATUS_PENDING,
        )

        run_catalog_ingestion.delay(
            run_id=str(run.id),
            run_type=run_type,
            brand_account_id=str(brand_account.id),
        )

        serializer = self.get_serializer(run)
        return Response(serializer.data, status=status.HTTP_202_ACCEPTED)


class BatchEmbedIngestAPIView(APIView):
    """Trigger an asynchronous batch embed-and-ingest run for the current brand.

    Accepts a batch of generic items, stages the validated payload to GCS as a
    single JSON blob, then runs embedding + JSONL-to-GCS ingestion
    asynchronously in a Celery worker (``ai_service.tasks.batch_embed_and_ingest``).
    The pipeline stops at GCS: it embeds each item, shards the embeddings, and
    uploads the JSONL shards to GCS — it does NOT issue a Vertex index update.
    The request returns a run/task id immediately; poll results via the runs
    endpoint.

    The run is always brand-scoped: ``brand_account`` is resolved from the
    request context (never accepted from the client body).

    Endpoint:
        POST /api/v1/ai/ingestion/batch/

    Headers:
        Authorization: Bearer <access_token>
        X-Brand-Account-ID: <brand-uuid>   (only needed if the JWT has no
                                             brand_account_id claim)
        Content-Type: application/json

    Request body (JSON):
        {
            "items": [
                {
                    "id": "b1o1:SKU-001",
                    "text": "Running Shoe\nLightweight trainer\nSneakers\ncolor: red",
                    "metadata": {
                        "brand_uuid": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
                        "outlet_uuid": "9b2c...",
                        "category_top": "Shoes",
                        "category_path": "Shoes > Sneakers",
                        "in_stock": true
                    }
                },
                {
                    "id": "b1o1:SKU-002",
                    "text": "Coffee Mug\nCeramic 12oz\nDrinkware",
                    "metadata": {
                        "brand_uuid": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
                        "outlet_uuid": "9b2c...",
                        "in_stock": true
                    }
                }
            ]
        }

        Each item requires ``id`` and ``text``; ``metadata`` is optional. A
        maximum of 5000 items is accepted per request. ``brand_account`` is
        never accepted from the client — it is resolved from the request
        context by the RBAC middleware.

    Sample 202 response:
        {
            "run_id": "6f9619ff-8b86-d011-b42d-00cf4fc964ff",
            "task_id": "c1a2...celery-uuid",
            "status": "pending"
        }

    Polling:
        GET /api/v1/ai/ingestion/runs/{run_id}/  -> poll the run's status as it
            transitions pending -> running -> succeeded/failed, plus
            ``extracted_count``, ``embedded_count``, ``upserted_count``,
            ``error_detail``, and ``staging_uri`` (the ``gs://`` prefix of the
            written JSONL shards).

    Status codes:
        202 Accepted             -> batch enqueued; body is
                                    {"run_id", "task_id", "status"}.
        400 Bad Request          -> no brand context could be resolved, or the
                                    request body failed validation.
        401/403                  -> caller is unauthenticated / not permitted.
        502 Bad Gateway          -> failed to stage the batch payload to
                                    storage; no task was enqueued.
        503 Service Unavailable  -> the vector store is unavailable; body is
                                    {"detail": "<reason>"}.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        if not connection.embedding_available():
            return Response(
                {"detail": connection.embedding_model.unavailable_reason},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        brand_account = getattr(request, "brand_account", None)
        if brand_account is None:
            return Response(
                {
                    "detail": "A brand account context is required to trigger "
                    "a batch ingestion."
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = BatchEmbedRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        items = serializer.validated_data["items"]

        try:
            run = stage_and_enqueue_batch(brand_account, items)
        except BatchStagingError:
            return Response(
                {"detail": "Failed to stage batch payload to storage."},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        return Response(
            {
                "run_id": str(run.id),
                "task_id": run.task_id,
                "status": run.status,
            },
            status=status.HTTP_202_ACCEPTED,
        )


class IndexPushAPIView(APIView):
    """Trigger the deferred index-push phase for a staged ingestion run.

    Enqueues the ``push_staged_run`` Celery task for a single, already-staged
    :class:`IngestionRun` and returns 202 immediately. The push reads the run's
    staged GCS artifact, pushes embeddings into the Vertex Vector Search index,
    writes the metadata documents into Datastore, and runs delete-sync — all in
    the worker (``ai_service.tasks.push_staged_run``). The client observes
    progress by polling the runs endpoints.

    The run is always brand-scoped: it is resolved from ``request.brand_account``
    (set by the RBAC middleware, never accepted from the client), so a caller can
    never push another brand's run — a cross-brand run id returns 404.

    Endpoint:
        POST /api/v1/ai/ingestion/runs/{id}/push/

    Headers:
        Authorization: Bearer <access_token>
        X-Brand-Account-ID: <brand-uuid>   (only needed if the JWT has no
                                             brand_account_id claim)

    Sample 202 response:
        {
            "run_id": "6f9619ff-8b86-d011-b42d-00cf4fc964ff",
            "task_id": "c1a2...celery-uuid",
            "status": "running"
        }

    Polling:
        GET /api/v1/ai/ingestion/runs/{id}/  -> poll the run's status and
            ``upserted_count`` / ``removed_count`` as the push progresses.

    Status codes:
        202 Accepted             -> push enqueued; body is
                                    {"run_id", "task_id", "status"}.
        400 Bad Request          -> no brand context could be resolved.
        401/403                  -> caller is unauthenticated / not permitted.
        404 Not Found            -> no such run for the current brand.
        409 Conflict             -> the run is not in a pushable state (staging
                                    not ``succeeded`` or missing ``staging_uri``).
        503 Service Unavailable  -> the vector store is unavailable; body is
                                    {"detail": "<reason>"}.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        brand_account = getattr(request, "brand_account", None)
        if brand_account is None:
            return Response(
                {"detail": "A brand account context is required to push a run."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Validate the run id from the URL path via the serializer (also
        # rejects a malformed UUID with a clear 400).
        serializer = IndexPushRequestSerializer(data={"run_id": pk})
        serializer.is_valid(raise_exception=True)
        run_id = serializer.validated_data["run_id"]

        # Resolve the run scoped to the caller's brand; a cross-brand run is
        # invisible and returns 404 (no cross-tenant leak).
        run = IngestionRun.objects.filter(
            id=run_id, brand_account=brand_account
        ).first()
        if run is None:
            return Response(
                {"detail": "No such ingestion run for this brand."},
                status=status.HTTP_404_NOT_FOUND,
            )

        # A run is pushable only once staging has finished and left an artifact.
        if run.status != IngestionRun.STATUS_SUCCEEDED or not run.staging_uri:
            return Response(
                {
                    "detail": "Run is not in a pushable state "
                    "(staging must be succeeded with a staged artifact)."
                },
                status=status.HTTP_409_CONFLICT,
            )

        if not connection.vector_store_available():
            return _unavailable_response()

        task = push_staged_run.delay(run_id=str(run.id))

        return Response(
            {
                "run_id": str(run.id),
                "task_id": task.id,
                "status": run.status,
            },
            status=status.HTTP_202_ACCEPTED,
        )


class FullMirrorSyncAPIView(APIView):
    """Trigger a full-mirror reconciliation of the vector store against GCS.

    Treats the entire set of embeddings under the GCS
    ``catalog-ingestion/embeddings/`` prefix — across all brands and all runs —
    as the single source of truth, and enqueues ``full_mirror_sync`` to reconcile
    both the Vertex Vector Search index and Datastore to exactly match it: add new
    ids, upsert existing ids in place, and prune any id present in either store but
    absent from GCS. The client observes progress by polling the runs endpoints.

    This is a global, cross-brand, prune-capable operation, so it is gated on
    ``IsAdminUser`` (a privileged/global permission, never a brand-scoped one). Any
    brand identifier in the request body is ignored — the truth set is never
    narrowed by client input.

    Endpoint:
        POST /api/v1/ai/ingestion/full-mirror-sync/

    Headers:
        Authorization: Bearer <access_token>

    Sample 202 response:
        {
            "run_id": "6f9619ff-8b86-d011-b42d-00cf4fc964ff",
            "task_id": "c1a2...celery-uuid",
            "status": "pending"
        }

    Status codes:
        202 Accepted             -> sync enqueued; body is
                                    {"run_id", "task_id", "status"}.
        401/403                  -> caller is unauthenticated / not an admin.
        503 Service Unavailable  -> the vector store is unavailable; body is
                                    {"detail": "<reason>"}; no run is created and
                                    no task is enqueued.
    """

    permission_classes = [IsAuthenticated, IsAdminUser]

    def post(self, request):
        # Global, cross-brand operation: the request body (including any brand
        # identifier) is deliberately ignored so client input can never narrow
        # the GCS truth set.
        if not connection.vector_store_available():
            return _unavailable_response()

        run = IngestionRun.objects.create(
            brand_account=None,
            run_type=IngestionRun.RUN_TYPE_FULL,
            trigger_source=IngestionRun.TRIGGER_FULL_MIRROR,
            status=IngestionRun.STATUS_PENDING,
        )

        task = full_mirror_sync.delay(run_id=str(run.id))

        return Response(
            {
                "run_id": str(run.id),
                "task_id": task.id,
                "status": run.status,
            },
            status=status.HTTP_202_ACCEPTED,
        )


class RecommenderQueryAPIView(APIView):
    """Embed a free-text query and return the top threshold-filtered matches.

    Synchronous read-path endpoint over the shared Vertex vector store. An
    authenticated caller posts a ``query`` (and optional ``threshold``); the
    endpoint embeds it, runs a similarity search, and returns up to the top-10
    matches whose normalized ``match_score`` meets the effective threshold.

    Ordering guarantees:
        1. ``IsAuthenticated`` rejects unauthenticated callers with 401 before
           the handler runs, so no embed/search occurs.
        2. Input validation runs before any embed/search (400 on a bad
           ``query`` / ``threshold``).
        3. The availability gate checks the embedding model first, then the
           vector store, each returning an honest 503 with the component's
           ``unavailable_reason`` (never a misleading empty 200).
        4. Only a valid, authenticated, backend-available request reaches
           ``recommender_search``.

    Endpoint:
        POST /api/v1/ai/recommendations/query/

    Request body (JSON):
        {"query": "waterproof hiking boots", "threshold": 0.75}

        ``query`` is required (1-1000 chars, trimmed). ``threshold`` is
        optional; when omitted the endpoint falls back to
        ``settings.RAG_MATCH_THRESHOLD``.

    Sample 200 response:
        {
            "results": [
                {"id": "b1o1:SKU-001", "page_content": "Trail Boot ...",
                 "metadata": {"brand_uuid": "3fa8..."}, "match_score": 0.91}
            ],
            "no_results": false
        }

    Status codes:
        200 OK                   -> body is {"results": [...], "no_results": bool}.
        400 Bad Request          -> invalid query / threshold.
        401                      -> caller is unauthenticated.
        405 Method Not Allowed   -> non-POST method.
        503 Service Unavailable  -> the embedding model or vector store is
                                    unavailable, or the backend errored during
                                    retrieval; body is {"detail": "<reason>"}
                                    and never contains a ``results`` key.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        # 1. Validate input before any embed/search.
        serializer = RecommenderQueryRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        query = serializer.validated_data["query"]
        threshold = serializer.validated_data.get("threshold")

        # 2. Availability gate — embedding checked first, then the store.
        if not connection.embedding_available():
            return _unavailable_response(connection.embedding_model)
        if not connection.vector_store_available():
            return _unavailable_response(connection.vector_store)

        # 3. Resolve the effective threshold (request value else the setting).
        effective = (
            threshold if threshold is not None else settings.RAG_MATCH_THRESHOLD
        )

        # 4. Retrieve; an honest 503 on backend failure.
        try:
            results = recommender_search(query, threshold=effective)
        except RecommenderUnavailableError as exc:
            return Response(
                {"detail": str(exc)},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        return Response(
            {"results": results, "no_results": len(results) == 0},
            status=status.HTTP_200_OK,
        )
