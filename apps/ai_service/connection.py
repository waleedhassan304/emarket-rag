"""Connection helpers for embedding, vector store, and GCS bucket access.

This module initialises the Vertex AI embedding model and vector store lazily
on first access to ``embedding_model`` / ``vector_store`` (via PEP 562
``__getattr__``), NOT at import time. Import therefore performs no blocking
Vertex network I/O, so gunicorn workers boot without hanging on the Vertex
handshake. During lightweight management commands the real vector store is
skipped in favour of inexpensive dummy objects.

Honest-failure contract: when the real Vertex AI Vector Search index cannot
be reached (missing config or an SDK init failure) the module assigns
``_DummyStore`` / ``_DummyEmbedding``. Those dummies have no ``_searcher`` and
return empty results, so any RAG retrieval built on top of them silently
yields nothing while callers still see HTTP 200. To stop that failure looking
"healthy":

- the fallback is logged at ERROR (not warning) with an explicit note that
  RAG retrieval is disabled until the Vertex config is provided;
- each dummy carries ``is_dummy = True`` and ``unavailable_reason`` so callers
  can detect the degraded state via ``vector_store_available()`` and return an
  honest 503 instead of a misleading empty 200.

Config is read from ``django.conf.settings`` (Pulse's settings-centric
convention), not from a separate env file.
"""

import logging
import sys
import threading

from django.conf import settings
from google.cloud import storage

from apps.ai_service.adc import apply_adc_guard

logger = logging.getLogger(__name__)


# --- single canonical dummy definitions ------------------------------------
# Defined once so the ``is_dummy`` marker and the honest-failure contract live
# in exactly one place. Any object that is NOT a dummy is treated as available.

class _DummyEmbedding:
    """Embedding stand-in used when the real Vertex model is unavailable.

    Returns empty vectors. ``is_dummy`` lets callers detect the degraded state
    rather than treating empty embeddings as a valid result.
    """

    is_dummy = True

    def __init__(self, unavailable_reason: str = "embedding model not configured"):
        self.unavailable_reason = unavailable_reason

    def embed_documents(self, docs):
        return [[] for _ in docs]


class _DummyStore:
    """Vector-store stand-in used when Vertex Vector Search is unavailable.

    Every search returns an empty result set and there is deliberately no
    ``_searcher`` attribute, mirroring the real degraded runtime. ``is_dummy``
    and ``unavailable_reason`` let API edges surface an honest 503.
    """

    is_dummy = True

    def __init__(self, unavailable_reason: str = "vector store not configured"):
        self.unavailable_reason = unavailable_reason

    def upsert(self, *args, **kwargs):
        pass

    def similarity_search_by_vector_with_score(self, *args, **kwargs):
        return []

    def similarity_search(self, *args, **kwargs):
        return []

    def search_ids_by_prefix(self, prefix: str):
        return []


def _assign_dummies(reason: str, *, loud: bool = True):
    """Return (embedding_model, vector_store) dummies and log the reason.

    ``loud=True`` logs at ERROR because the running service will silently
    return no RAG results until the vector store is configured. Management
    commands that never need retrieval pass ``loud=False``.
    """
    if loud:
        logger.error(
            "VECTOR STORE UNAVAILABLE (%s). RAG retrieval is DISABLED and will "
            "return empty results until a real Vertex AI Vector Search "
            "INDEX_ID/ENDPOINT_ID and embedding config are provided.",
            reason,
        )
    return (
        _DummyEmbedding(unavailable_reason=reason),
        _DummyStore(unavailable_reason=reason),
    )


def vector_store_available() -> bool:
    """Return True only when a real (non-dummy) vector store is wired.

    API edges call this to return an honest 503 instead of a misleading
    HTTP 200 with an empty result list when retrieval is not configured.
    Triggers the lazy build so the answer reflects the real store state.
    """
    store = getattr(sys.modules[__name__], "vector_store")
    return not getattr(store, "is_dummy", False)


def _embedding_unavailable_reason() -> str:
    """Return the embedding model's honest unavailable reason, if any."""
    model = getattr(sys.modules[__name__], "embedding_model")
    return getattr(model, "unavailable_reason", "embedding model unavailable")


def embedding_available() -> bool:
    """Return True only when a real (non-dummy) embedding model is wired.

    The embedding twin of ``vector_store_available()``. Callers that only need
    to produce embeddings and stage JSONL to GCS (the batch / brand-portal
    path) gate on this instead of ``vector_store_available()`` so a Vertex
    Search index/endpoint failure never blocks embedding. Triggers the lazy
    build so the answer reflects the real embedding state.
    """
    model = getattr(sys.modules[__name__], "embedding_model")
    return not getattr(model, "is_dummy", False)


# --- config read from Django settings --------------------------------------
GOOGLE_APPLICATION_CREDENTIALS = getattr(settings, "GOOGLE_APPLICATION_CREDENTIALS", "")
GCP_PROJECT_ID = getattr(settings, "GCP_PROJECT_ID", "")
GCP_REGION = getattr(settings, "GCP_REGION", "")
VERTEX_INDEX_ID = getattr(settings, "VERTEX_INDEX_ID", "")
VERTEX_INDEX_ENDPOINT_ID = getattr(settings, "VERTEX_INDEX_ENDPOINT_ID", "")
VERTEX_EMBEDDING_MODEL = getattr(settings, "VERTEX_EMBEDDING_MODEL", "")
GCS_BUCKET = getattr(settings, "GCS_BUCKET", "")
VECTOR_SEARCH_STAGING_BUCKET = getattr(settings, "VECTOR_SEARCH_STAGING_BUCKET", "")


# Determine if we're running a Django management command that doesn't need the
# vector store.
_MANAGEMENT_CMD = sys.argv[1] if len(sys.argv) > 1 else None
_SIMPLE_COMMANDS = {
    "collectstatic",
    "migrate",
    "makemigrations",
    "check",
    "shell",
    "runserver",
    "test",
}

# Module-level cache for the lazily-built real connections. ``embedding_model``
# and ``vector_store`` are exposed via ``__getattr__`` (PEP 562) so importing
# this module performs NO blocking Vertex AI network I/O. The real handshake is
# deferred to first attribute access (i.e. the first RAG request/task), keeping
# gunicorn worker boot fast — previously the import-time init hung each worker
# until gunicorn's timeout SIGKILLed it, a permanent boot loop.
_connections_built = False
_embedding_model = None
_vector_store = None
# Serialise the (slow) first Vertex build so concurrent callers block until
# the models are fully assigned instead of racing on a half-built None.
#
# A Semaphore (not a Lock/RLock) is used deliberately: under a gunicorn gevent
# worker the build performs network I/O that yields to other greenlets, and a
# Lock/RLock is owner-bound (release must happen in the acquiring greenlet),
# which raised "cannot release un-acquired lock". A semaphore has no owner, so
# acquire/release is safe across cooperative greenlet switches. Prefer gevent's
# own semaphore when running under gevent; fall back to the stdlib one. Created
# lazily so the correct (monkey-patched) primitive is used post-fork.
_build_lock = None


def _get_build_lock():
    global _build_lock
    if _build_lock is None:
        try:
            from gevent.lock import BoundedSemaphore as _Sem  # gevent-native
        except Exception:  # not running under gevent
            from threading import Semaphore as _Sem
        _build_lock = _Sem()
    return _build_lock


def _build_connections():
    """Construct the real (or honest-dummy) embedding model and vector store.

    Runs the two independent Branch A / Branch B init blocks. Called at most
    once per process, lazily on first access to ``embedding_model`` /
    ``vector_store`` (or eagerly for lightweight management commands, which get
    quiet dummies and never touch Vertex).
    """
    global _connections_built, _embedding_model, _vector_store
    if _connections_built:
        return
    with _get_build_lock():
        # Re-check inside the lock: another thread may have built while we
        # waited. The flag is only set at the very end, after assignment,
        # so a concurrent caller never observes a half-built None model.
        if _connections_built:
            return
        _do_build_connections()
        _connections_built = True


def _do_build_connections():
    """Actual build body; always runs under ``_build_lock`` exactly once."""
    global _embedding_model, _vector_store

    if _MANAGEMENT_CMD in _SIMPLE_COMMANDS:
        # Lightweight management commands do not need retrieval; assign dummies
        # quietly so migrate/collectstatic logs are not spammed with the ERROR.
        _embedding_model, _vector_store = _assign_dummies(
            f"management command '{_MANAGEMENT_CMD}'", loud=False
        )
        return

    embedding_model = None
    vector_store = None

    _VALID_REGIONS = {
        "us-central1", "us-east1", "us-east4", "us-east5", "us-south1",
        "us-west1", "us-west2", "us-west3", "us-west4", "europe-west1",
        "europe-west2", "europe-west3", "europe-west4", "europe-west6",
        "europe-west8", "europe-west9", "europe-west12", "europe-north1",
        "europe-central2", "europe-southwest1", "asia-east1", "asia-east2",
        "asia-northeast1", "asia-northeast2", "asia-northeast3", "asia-south1",
        "asia-southeast1", "asia-southeast2", "australia-southeast1",
        "australia-southeast2", "northamerica-northeast1", "northamerica-northeast2",
        "southamerica-east1", "southamerica-west1", "me-central1", "me-central2",
        "me-west1", "africa-south1", "global",
    }
    _init_region = GCP_REGION if GCP_REGION in _VALID_REGIONS else "us-central1"

    # ---- Branch A: embedding model (independent) --------------------------
    _embedding_required = {
        "GCP_PROJECT_ID": GCP_PROJECT_ID,
        "GCP_REGION": GCP_REGION,
        "VERTEX_EMBEDDING_MODEL": VERTEX_EMBEDDING_MODEL,
    }
    _embedding_missing = [k for k, v in _embedding_required.items() if not str(v).strip()]

    if _embedding_missing:
        embedding_model = _DummyEmbedding(
            unavailable_reason=(
                "embedding model config incomplete — missing or empty "
                f"settings: {', '.join(_embedding_missing)}"
            )
        )
        logger.error(
            "EMBEDDING MODEL UNAVAILABLE (config incomplete — missing or empty "
            "settings: %s). Embedding is DISABLED until the missing config is "
            "provided.",
            ", ".join(_embedding_missing),
        )
    else:
        # Point the Google SDK at the service-account key only when the file
        # exists; otherwise leave ADC to the metadata server (Workload
        # Identity). Reference the path only — never log its contents.
        apply_adc_guard(GOOGLE_APPLICATION_CREDENTIALS, log=logger)

        try:
            from vertexai import init as vertexai_init
            from langchain_google_vertexai import VertexAIEmbeddings

            vertexai_init(project=GCP_PROJECT_ID, location=_init_region)

            embedding_model = VertexAIEmbeddings(model=VERTEX_EMBEDDING_MODEL)
            embedding_model.model_rebuild()

        except Exception as _emb_err:
            embedding_model = _DummyEmbedding(
                unavailable_reason=f"embedding model init failed: {_emb_err}"
            )
            logger.error(
                "EMBEDDING MODEL INIT FAILED (%s). Embedding is DISABLED.",
                _emb_err,
            )

    # ---- Branch B: vector store (independent) -----------------------------
    _store_required = {
        "GCP_PROJECT_ID": GCP_PROJECT_ID,
        "GCP_REGION": GCP_REGION,
        "VERTEX_INDEX_ID": VERTEX_INDEX_ID,
        "VERTEX_INDEX_ENDPOINT_ID": VERTEX_INDEX_ENDPOINT_ID,
        "VECTOR_SEARCH_STAGING_BUCKET": VECTOR_SEARCH_STAGING_BUCKET,
    }
    _store_missing = [k for k, v in _store_required.items() if not str(v).strip()]

    if _store_missing:
        _store_reason = (
            f"vector store config incomplete — missing or empty settings: "
            f"{', '.join(_store_missing)}"
        )
        vector_store = _DummyStore(unavailable_reason=_store_reason)
        logger.error(
            "VECTOR STORE UNAVAILABLE (%s). RAG retrieval is DISABLED.",
            _store_reason,
        )
    elif getattr(embedding_model, "is_dummy", False):
        _store_reason = "vector store requires a working embedding model"
        vector_store = _DummyStore(unavailable_reason=_store_reason)
        logger.error(
            "VECTOR STORE UNAVAILABLE (%s). RAG retrieval is DISABLED.",
            _store_reason,
        )
    else:
        try:
            from langchain_google_vertexai import VectorSearchVectorStoreDatastore

            vector_store = VectorSearchVectorStoreDatastore.from_components(
                project_id=GCP_PROJECT_ID,
                region=_init_region,
                index_id=VERTEX_INDEX_ID,
                index_staging_bucket_name=VECTOR_SEARCH_STAGING_BUCKET,
                endpoint_id=VERTEX_INDEX_ENDPOINT_ID,
                embedding=embedding_model,
                stream_update=True,
            )

            # Fix Datastore kind/field mismatch.
            _ds = vector_store._document_storage
            _ds._kind = "document"
            _ds._text_property_name = "page_content"
            _ds._metadata_property_name = "metadata"

            # Expose a stable public alias; the langchain object only provides
            # the underscore-prefixed `_document_storage`, but our code (index
            # updater, full-mirror sync, search_ids_by_prefix) references the
            # public `document_storage`.
            vector_store.document_storage = _ds

            def search_ids_by_prefix(prefix: str):
                """Return all document IDs that start with the given prefix."""
                try:
                    return [
                        key
                        for key in vector_store.document_storage.yield_keys()
                        if str(key).startswith(prefix)
                    ]
                except Exception as exc:
                    logger.warning("search_ids_by_prefix failed: %s", exc)
                    return []

            setattr(vector_store, "search_ids_by_prefix", search_ids_by_prefix)

        except Exception as _conn_err:
            vector_store = _DummyStore(
                unavailable_reason=f"Vertex vector store init failed: {_conn_err}"
            )
            logger.error(
                "VECTOR STORE UNAVAILABLE (%s). RAG retrieval is DISABLED.",
                f"Vertex vector store init failed: {_conn_err}",
            )

    _embedding_model = embedding_model
    _vector_store = vector_store


def __getattr__(name):
    """Lazily materialise ``embedding_model`` / ``vector_store`` on first access.

    PEP 562 module-level ``__getattr__`` fires only when the attribute is not
    already defined on the module, so a ``mock.patch``-set or directly-assigned
    ``embedding_model`` / ``vector_store`` always takes precedence over this
    lazy path. Any other unknown attribute raises ``AttributeError`` as usual.
    """
    if name in ("embedding_model", "vector_store"):
        _build_connections()
        return _embedding_model if name == "embedding_model" else _vector_store
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def warmup():
    """Eagerly build the real connections (called once at worker boot).

    Pre-warming here means the first real RAG request does not pay the slow
    Vertex handshake, so it returns within the normal latency budget instead
    of timing out at the proxy. Safe to call multiple times — the underlying
    build is guarded and runs at most once per process. Never raises: a build
    failure just leaves the honest-dummy fallbacks in place.
    """
    try:
        _build_connections()
        # Force the endpoint searcher to materialise now (the slow handshake),
        # so the first real query does not pay it inline. LangChain creates
        # ``_searcher`` lazily on first use, so touch it explicitly. Guarded:
        # dummies have no ``_searcher`` and this is best-effort anyway.
        store = _vector_store
        if store is not None and not getattr(store, "is_dummy", False):
            _ = getattr(store, "_searcher", None)
    except Exception as exc:  # never block worker boot on a warmup failure
        logger.error("Vertex connection warmup failed: %s", exc)


# --- GCS helpers -----------------------------------------------------------
_storage_client = None


def get_storage_client():
    """Return a lazily-created, module-cached ``storage.Client``."""
    global _storage_client
    if _storage_client is None:
        _storage_client = storage.Client(project=GCP_PROJECT_ID)
    return _storage_client


def get_bucket(name=None):
    """Return the configured (or named) GCS bucket handle."""
    return get_storage_client().bucket(name or GCS_BUCKET)
