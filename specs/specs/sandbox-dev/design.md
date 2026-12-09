# Design: GCP Bucket & Vertex AI Connection

**Spec ID:** sandbox-dev
**Date:** 2026-08-30
**Status:** Draft

## Overview

Port the SANDBOX-INFINITI GCP connection pattern into Pulse's `apps/ai_service`, adapted to Pulse conventions (single `.env`, `os.environ`-based `get_env`, no `django-environ`). Three concerns:

1. **ADC guard** (`apps/ai_service/adc.py`) — normalizes `GOOGLE_APPLICATION_CREDENTIALS` so it is only exported when the key file is readable; otherwise removes it so ADC/Workload Identity resolves via the metadata server. Idempotent, Django-free, safe to call at settings import.
2. **Vertex AI connection** (`apps/ai_service/connection.py`) — initializes Vertex AI and builds an embedding model + `VectorSearchVectorStoreDatastore`, with honest-failure dummies when config is missing or init fails, plus a `vector_store_available()` check. Also exposes a GCS `storage.Client` / bucket accessor.
3. **Settings wiring** (`pulse/settings/base.py`) — reads the new GCP config keys via `get_env(..., required=False)`, exposes them as settings constants, and calls `apply_adc_guard()` at import.

The connection module reads config from Django settings (not directly from env) to stay consistent with Pulse's settings-centric pattern, avoiding a second env-parsing layer.

## Database Changes

None. No models, no migrations. (Vertex Vector Search uses Datastore/Firestore in GCP for document storage, external to the Django DB.)

## API Changes

None. No endpoints introduced in this spec.

## Celery Tasks

None introduced. The connection module is import-safe so future Celery tasks (RAG ingestion, embedding) can `from apps.ai_service.connection import vector_store, embedding_model, get_bucket`. Long-running Vertex/GCS operations will run in Celery tasks per project rules, but those tasks are out of scope here.

## RAG / AI Changes

New connection layer only — no ingestion, retrieval, or prompt logic yet.

### `apps/ai_service/adc.py`

Ported near-verbatim from `core/adc.py` (Django-free):

- `CREDENTIALS_ENV_VAR = "GOOGLE_APPLICATION_CREDENTIALS"`
- `_is_usable_key_file(path)` -> exists + readable
- `apply_adc_guard(candidate=None, log=None)` -> exports path when usable, else pops env var and warns; returns resolved path or `None`.

### `apps/ai_service/connection.py`

Adapted from `baserag/connection.py`, but sourcing config from `django.conf.settings` instead of `.env.vectorstore`:

- Reads: `GCP_PROJECT_ID`, `GCP_REGION`, `VERTEX_INDEX_ID`, `VERTEX_INDEX_ENDPOINT_ID`, `VERTEX_EMBEDDING_MODEL`, `GCS_BUCKET`, `GOOGLE_APPLICATION_CREDENTIALS`.
- `_DummyEmbedding` (`is_dummy=True`, `embed_documents` -> empty vectors) and `_DummyStore` (`is_dummy=True`, `unavailable_reason`, no `_searcher`, empty search results) — single canonical definitions.
- `_assign_dummies(reason, loud=True)` -> logs ERROR (loud) explaining retrieval is disabled; returns `(_DummyEmbedding(), _DummyStore(reason))`.
- `vector_store_available()` -> `not getattr(vector_store, "is_dummy", False)`.
- Management-command skip: if `sys.argv[1]` in `{collectstatic, migrate, makemigrations, check, shell, runserver, test}` -> assign dummies quietly (`loud=False`).
- Real init path (else branch):
  - Validate required config present; if any missing -> dummies.
  - `apply_adc_guard(GOOGLE_APPLICATION_CREDENTIALS)`.
  - Validate region against a known set; fall back to `us-central1`.
  - `vertexai_init(project=GCP_PROJECT_ID, location=region)`.
  - `embedding_model = VertexAIEmbeddings(model=VERTEX_EMBEDDING_MODEL)`; `model_rebuild()`.
  - `vector_store = VectorSearchVectorStoreDatastore.from_components(project_id, region, index_id=VERTEX_INDEX_ID, index_staging_bucket_name=GCS_BUCKET, endpoint_id=VERTEX_INDEX_ENDPOINT_ID, embedding=embedding_model, stream_update=True)`.
  - Datastore kind/field fix: `_ds._kind="document"`, `_text_property_name="page_content"`, `_metadata_property_name="metadata"`.
  - Attach `search_ids_by_prefix(prefix)` helper.
  - Wrap in try/except -> dummies on failure.
- GCS helpers:
  - `get_storage_client()` -> `storage.Client(project=GCP_PROJECT_ID)` (lazy, cached at module level).
  - `get_bucket(name=None)` -> `client.bucket(name or GCS_BUCKET)`.

Note on deployed index: `VERTEX_DEPLOYED_INDEX_ID` is stored in settings/env for completeness and future retrieval calls (`find_neighbors` needs the deployed index id), but `VectorSearchVectorStoreDatastore.from_components` uses `endpoint_id` + `index_id`, so it is not passed at construction.

## Frontend / Template Changes

- Templates: none.
- Static assets: none.

## Permissions & Auth

No endpoint auth changes. GCP auth resolves via the service-account key at `keys/demand-first-commerce-944d56268778.json` (path from env), falling back to ADC/Workload Identity when the file is absent. The key file is never committed (`keys/` is untracked/ignored) and never logged.

## Backend Changes

### `pulse/settings/base.py`

Add a GCP config block (using existing `get_env`, all `required=False` so local/dev boots without them):

```python
# =============================================================================
# Google Cloud / Vertex AI
# =============================================================================
GOOGLE_APPLICATION_CREDENTIALS = get_env(
    "GOOGLE_APPLICATION_CREDENTIALS",
    str(BASE_DIR / "keys" / "demand-first-commerce-944d56268778.json"),
    required=False,
)
GCP_PROJECT_ID = get_env("GCP_PROJECT_ID", "demand-first-commerce", required=False)
GCP_REGION = get_env("GCP_REGION", "us-central1", required=False)
VERTEX_INDEX_ID = get_env("VERTEX_INDEX_ID", "", required=False)
VERTEX_INDEX_ENDPOINT_ID = get_env("VERTEX_INDEX_ENDPOINT_ID", "", required=False)
VERTEX_DEPLOYED_INDEX_ID = get_env("VERTEX_DEPLOYED_INDEX_ID", "", required=False)
VERTEX_EMBEDDING_MODEL = get_env("VERTEX_EMBEDDING_MODEL", "text-embedding-005", required=False)
GCS_BUCKET = get_env("GCS_BUCKET", "", required=False)

from apps.ai_service.adc import apply_adc_guard  # noqa: E402
apply_adc_guard(GOOGLE_APPLICATION_CREDENTIALS)
```

### `.env` and `.env.example`

Append (real values in `.env`, placeholders in `.env.example`):

```
# Google Cloud / Vertex AI
GOOGLE_APPLICATION_CREDENTIALS=/app/keys/demand-first-commerce-944d56268778.json
GCP_PROJECT_ID=demand-first-commerce
GCP_REGION=us-central1
VERTEX_INDEX_ID=6880838324622196736
VERTEX_INDEX_ENDPOINT_ID=331584119634919424
VERTEX_DEPLOYED_INDEX_ID=demand_first_commerce_depl_1788077466968
VERTEX_EMBEDDING_MODEL=text-embedding-005
GCS_BUCKET=demand-first-commerce-rag
```

### `requirements.txt`

Add (matching reference stack; pinned at implementation time):

```
google-cloud-aiplatform
langchain-google-vertexai
google-cloud-storage
google-cloud-datastore
```

## Verification

- `python manage.py check` passes (module imports, dummies assigned under management commands).
- Import smoke test: `from apps.ai_service.connection import vector_store_available, get_bucket` succeeds.
- ADC guard unit behavior: with a non-existent path, env var is popped; with the real key path, it is exported.
- No new endpoints, so no auth/org-scoping surface introduced.

## Assumptions & Tradeoffs

- **Datastore-backed store** (`VectorSearchVectorStoreDatastore`) chosen to match infiniti exactly; requires Datastore/Firestore in the GCP project. If the project uses plain Vector Search without Datastore document storage, switch to `VectorSearchVectorStore` — flag before implementation if unsure.
- Config sourced from Django **settings** (not a separate env file) to fit Pulse's single-`.env` + `get_env` convention rather than introducing `django-environ`.
- Dependencies are added unpinned in the doc but will be pinned in `requirements.txt` at implementation.