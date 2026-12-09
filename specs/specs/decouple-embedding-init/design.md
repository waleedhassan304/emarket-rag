# Design Document: Decouple Embedding-Model Init from Vector Search Datastore Init

**Spec ID:** decouple-embedding-init
**Date:** 2025-05-27
**Status:** Draft

## Overview

`apps/ai_service/connection.py` currently initializes the Vertex embedding model and the
Vertex Vector Search datastore inside **one shared `try/except`**. If the datastore
construction fails for a reason unrelated to embeddings (Vector Search endpoint spend cap,
staging-bucket permissions, index/endpoint config), the single `except` block assigns
dummies to **both** `embedding_model` and `vector_store`. A perfectly working embedding
model is thrown away because of an unrelated index failure.

That coupling breaks the catalog batch ingestion + brand portal path, which only needs
(a) the embedding model and (b) a writable GCS bucket. That path deliberately **stops at
GCS** and never pushes to the Vertex index (`tasks.batch_embed_and_ingest` never calls the
index updater). Yet both `brand_portal_ui/views.py::ProductsView` and
`ai_service/embedder.py::embed_records` gate on `vector_store_available()`, which conflates
*"can we embed?"* with *"is the index reachable?"*.

This feature makes three surgical changes:

1. **Split init** — embedding model and vector store initialize in **independent**
   `try/except` blocks. One failing never disables the other. The existing honest-failure
   contract (dummy with `is_dummy=True` + `unavailable_reason`, logged at ERROR) is
   preserved per branch.
2. **New availability signal** — add `embedding_available()`, the embedding twin of the
   unchanged `vector_store_available()`. The embed-to-GCS path regates onto it.
3. **Split staging bucket config** — `GCS_BUCKET` stays the embeddings-output bucket; a new
   `VECTOR_SEARCH_STAGING_BUCKET` becomes the datastore's `index_staging_bucket_name`.

Everything for retrieval/index callers (`fini`, `fund_finder`, `baserag`,
`run_catalog_ingestion`, the ingestion runs API) is untouched — `vector_store_available()`
semantics and the `_DummyStore` contract are unchanged.

---

## Architecture

### Before (coupled)

```mermaid
graph TD
    subgraph connection.py "single try/except"
        INIT[init embedding + store together]
        INIT -->|any failure| DUMMY[dummy embedding AND dummy store]
        INIT -->|success| REAL[real embedding AND real store]
    end
    EMB[embedder.embed_records] --> VSA1[vector_store_available]
    PORT[brand_portal_ui ProductsView] --> VSA2[vector_store_available]
    RUN[run_catalog_ingestion] --> VSA3[vector_store_available]
    VSA1 --> DUMMY
    VSA2 --> DUMMY
    VSA3 --> DUMMY
```

A store failure flips `vector_store_available()` to `False`, and because embeddings share
the same dummy, the embed-to-GCS path dies even though embeddings would have worked.

### After (decoupled)

```mermaid
graph TD
    subgraph connection.py
        E[init embedding model<br/>own try/except]
        E -->|fail| DE[_DummyEmbedding<br/>is_dummy=True]
        E -->|ok| RE[real VertexAIEmbeddings]

        S[init vector store<br/>own try/except]
        S -->|fail| DS[_DummyStore<br/>is_dummy=True]
        S -->|ok| RS[real VectorSearchVectorStoreDatastore<br/>index_staging_bucket_name=VECTOR_SEARCH_STAGING_BUCKET]
    end

    EA[embedding_available] --> E
    VSA[vector_store_available] --> S

    subgraph "embed-to-GCS path (regated -> embedding_available)"
        EMB[embedder.embed_records]
        PORT[brand_portal_ui ProductsView]
    end
    EMB --> EA
    PORT --> EA

    subgraph "index/retrieval path (UNCHANGED -> vector_store_available)"
        RUN[run_catalog_ingestion FULL index push]
        API[IngestionRunViewSet list/retrieve/create]
        RAG[fini / fund_finder / baserag retrieval]
    end
    RUN --> VSA
    API --> VSA
    RAG --> VSA
```

Two independent branches, two independent availability signals. The embeddings output
bucket (`GCS_BUCKET`) and the Vector Search staging bucket
(`VECTOR_SEARCH_STAGING_BUCKET`) are now distinct.

### Config bucket split

```mermaid
graph LR
    GCSB["GCS_BUCKET<br/>demand-first-commerce-rag"] --> UP[gcs_uploader.upload_shards<br/>embeddings JSONL output]
    GCSB --> STAGE[services.stage_and_enqueue_batch<br/>batch-input JSON blob]
    GCSB --> GB[connection.get_bucket default]
    VSSB["VECTOR_SEARCH_STAGING_BUCKET<br/>vector-search-staging-bucket-demand-first-commerce"] --> FROM[from_components index_staging_bucket_name]
```

---

## Config Model

Settings live in `pulse/settings/base.py` (Google Cloud / Vertex AI block, ~lines 449-464),
read via `get_env(...)`.

| Setting | Role | Default | `required` |
| --- | --- | --- | --- |
| `GCS_BUCKET` | **Embeddings output** — what `gcs_uploader.upload_shards`, `services.stage_and_enqueue_batch`, and `connection.get_bucket()` write to. **Role unchanged.** | `demand-first-commerce-rag` | `False` |
| `VECTOR_SEARCH_STAGING_BUCKET` *(new)* | **Vector Search staging only** — passed as `from_components(..., index_staging_bucket_name=...)`. Nothing else uses it. | `vector-search-staging-bucket-demand-first-commerce` | `False` |

`.env` wiring (mirrors the existing `GCS_BUCKET` line):

```dotenv
GCS_BUCKET=demand-first-commerce-rag
VECTOR_SEARCH_STAGING_BUCKET=vector-search-staging-bucket-demand-first-commerce
```

`.env.example` (mirrors the placeholder style already there):

```dotenv
GCS_BUCKET=your-gcs-bucket
VECTOR_SEARCH_STAGING_BUCKET=your-vector-search-staging-bucket
```

**Availability gate note:** the vector store's required-config gate in `connection.py` (the
`_required` dict of missing/empty settings) currently includes `GCS_BUCKET`. After the
split, the store's staging bucket is `VECTOR_SEARCH_STAGING_BUCKET`, so the store branch's
required set uses `VECTOR_SEARCH_STAGING_BUCKET`; the embedding branch requires only
`GCP_PROJECT_ID`, `GCP_REGION`, `VERTEX_EMBEDDING_MODEL`. `GCS_BUCKET` is still needed by the
GCS upload path but is validated by that path's own honest-failure handling, not by the
store branch. (See Low-Level Design for the exact per-branch required sets.)

---

## Components and Interfaces

### `connection.py` (modified)

**Purpose:** initialize embedding model and vector store as two independent branches;
expose two independent availability signals.

**Interface (public surface):**

```python
# Module-level, assigned at import (unchanged names, new independence)
embedding_model    # real VertexAIEmbeddings OR _DummyEmbedding
vector_store       # real VectorSearchVectorStoreDatastore OR _DummyStore

def vector_store_available() -> bool: ...   # UNCHANGED semantics
def embedding_available() -> bool: ...      # NEW

def get_storage_client(): ...               # unchanged
def get_bucket(name=None): ...              # unchanged (defaults to GCS_BUCKET)
```

**Responsibilities:**
- Assign `embedding_model` in its own `try/except`; on failure assign `_DummyEmbedding()`.
- Assign `vector_store` in its own `try/except`; on failure assign `_DummyStore(reason)`.
- `from_components(..., index_staging_bucket_name=VECTOR_SEARCH_STAGING_BUCKET, ...)`.
- Preserve the lightweight management-command dummy path (both dummies, quiet).

### `embedder.py::embed_records` (modified)

**Change:** gate on `connection.embedding_available()` instead of
`connection.vector_store_available()`. Raise `VectorStoreUnavailableError` carrying the
embedding model's `unavailable_reason` when embeddings are unavailable. (Exception class name
retained to avoid a wider rename; see Open Questions.)

### `brand_portal_ui/views.py::ProductsView` (modified)

**Change:** both the GET `_base_context` `unavailable_reason` branch and the POST guard swap
`vector_store_available()` -> `embedding_available()`. Message wording updated to reference
the embedding service rather than the vector store.

### `pulse/settings/base.py` (modified)

**Change:** add one `get_env("VECTOR_SEARCH_STAGING_BUCKET", "vector-search-staging-bucket-demand-first-commerce", required=False)` line in the Vertex AI block.

---

## Data Models

No database models change. The only "data model" affected is settings/config, described in
the Config Model section above. The `IngestionRun` model, serializers, and Celery task
signatures are unchanged.

---

## Low-Level Design

### 1. Refactored `connection.py` init (pseudocode)

The management-command short-circuit and the dummy class definitions
(`_DummyEmbedding`, `_DummyStore`, `_assign_dummies`) are unchanged. The change is in the
non-management branch: replace the single combined block with two independent branches.

```pascal
PROCEDURE initialize_connection()
  IF management_command IN SIMPLE_COMMANDS THEN
    // unchanged: quiet dummies, retrieval not needed
    embedding_model, vector_store <- _assign_dummies("management command ...", loud=False)
    RETURN
  END IF

  // ---- Branch A: embedding model (independent) ----
  embedding_required <- {GCP_PROJECT_ID, GCP_REGION, VERTEX_EMBEDDING_MODEL}
  missing_e <- keys in embedding_required that are empty
  IF missing_e is non-empty THEN
    embedding_model <- _DummyEmbedding()
    LOG.error("EMBEDDING MODEL UNAVAILABLE (missing {missing_e}). Embedding disabled.")
  ELSE
    TRY
      apply_adc_guard(GOOGLE_APPLICATION_CREDENTIALS, log)
      init_region <- GCP_REGION if valid else "us-central1"
      vertexai_init(project=GCP_PROJECT_ID, location=init_region)
      embedding_model <- VertexAIEmbeddings(model=VERTEX_EMBEDDING_MODEL)
      embedding_model.model_rebuild()
    EXCEPT err
      embedding_model <- _DummyEmbedding()
      LOG.error("EMBEDDING MODEL INIT FAILED ({err}). Embedding disabled.")
    END TRY
  END IF

  // ---- Branch B: vector store (independent) ----
  store_required <- {GCP_PROJECT_ID, GCP_REGION, VERTEX_INDEX_ID,
                     VERTEX_INDEX_ENDPOINT_ID, VECTOR_SEARCH_STAGING_BUCKET}
  missing_s <- keys in store_required that are empty
  IF missing_s is non-empty THEN
    vector_store <- _DummyStore(reason="store config incomplete — missing {missing_s}")
    LOG.error("VECTOR STORE UNAVAILABLE (...). RAG retrieval DISABLED.")
  ELSE IF embedding_model is _DummyEmbedding THEN
    // store needs a real embedding to build; if embedding failed, store is a dummy too,
    // but embedding_available() stays honest per its own branch (it is already dummy).
    vector_store <- _DummyStore(reason="vector store requires a working embedding model")
    LOG.error("VECTOR STORE UNAVAILABLE (embedding model unavailable). RAG DISABLED.")
  ELSE
    TRY
      init_region <- GCP_REGION if valid else "us-central1"
      // vertexai_init already called in Branch A on success; safe to rely on it.
      vector_store <- VectorSearchVectorStoreDatastore.from_components(
          project_id=GCP_PROJECT_ID,
          region=init_region,
          index_id=VERTEX_INDEX_ID,
          index_staging_bucket_name=VECTOR_SEARCH_STAGING_BUCKET,   // <-- CHANGED from GCS_BUCKET
          endpoint_id=VERTEX_INDEX_ENDPOINT_ID,
          embedding=embedding_model,
          stream_update=True,
      )
      // unchanged datastore kind/field fix + search_ids_by_prefix attach
      fix_datastore_kind_and_fields(vector_store)
      attach_search_ids_by_prefix(vector_store)
    EXCEPT err
      vector_store <- _DummyStore(reason="Vertex vector store init failed: {err}")
      LOG.error("VECTOR STORE UNAVAILABLE ({err}). RAG retrieval DISABLED.")
    END TRY
  END IF
END PROCEDURE
```

**Key invariant expressed above:** Branch B failing does **not** touch `embedding_model`.
Branch A failing produces a real-embedding-less state where Branch B honestly becomes a
dummy too (the store genuinely cannot build without an embedding), but that is the *store*
being unavailable — `embedding_available()` correctly reports `False` only because the
embedding itself failed, never because of a store-side error.

### 2. New `embedding_available()` and helper

```python
def _embedding_unavailable_reason() -> str:
    """Return the embedding model's honest unavailable reason, if any."""
    return getattr(
        embedding_model, "unavailable_reason", "embedding model unavailable"
    )


def embedding_available() -> bool:
    """Return True only when a real (non-dummy) embedding model is wired.

    The embedding twin of ``vector_store_available()``. Callers that only need
    to produce embeddings and stage JSONL to GCS (the batch / brand-portal
    path) gate on this instead of ``vector_store_available()`` so a Vector
    Search index/endpoint failure never blocks embedding.
    """
    return not getattr(embedding_model, "is_dummy", False)
```

`_DummyEmbedding` gains an `unavailable_reason` attribute (currently only `_DummyStore` has
one) so `embedding_available()` callers can surface an honest reason:

```python
class _DummyEmbedding:
    is_dummy = True

    def __init__(self, unavailable_reason: str = "embedding model not configured"):
        self.unavailable_reason = unavailable_reason

    def embed_documents(self, docs):
        return [[] for _ in docs]
```

`_assign_dummies` continues to build both; it passes the reason to both dummies.

### 3. `embedder.py::embed_records` gate swap (exact edit)

```python
# BEFORE
if not connection.vector_store_available():
    reason = _unavailable_reason()   # reads vector_store.unavailable_reason
    logger.error("Aborting catalog embedding — vector store unavailable (%s). ...", reason)
    raise VectorStoreUnavailableError(reason)

# AFTER
if not connection.embedding_available():
    reason = _unavailable_reason()   # now reads embedding_model.unavailable_reason
    logger.error("Aborting embedding — embedding model unavailable (%s). ...", reason)
    raise VectorStoreUnavailableError(reason)
```

`_unavailable_reason()` in `embedder.py` changes its source from
`connection.vector_store.unavailable_reason` to
`connection.embedding_model.unavailable_reason`.

### 4. `brand_portal_ui/views.py::ProductsView` gate swap (exact edits)

Two sites, both `vector_store_available()` -> `embedding_available()`:

```python
from apps.ai_service.connection import embedding_available   # replaces vector_store_available import

# ProductsView.post guard
if not embedding_available():
    context = self._base_context(brand_account)
    context["formset"] = ProductEntryFormSet(request.POST)
    context["unavailable_reason"] = (
        "The embedding service is not available. Product ingestion is "
        "disabled until it is reachable again."
    )
    return render(request, "brand_portal_ui/products.html", context)

# ProductsView._base_context
if not embedding_available():
    context["unavailable_reason"] = (
        "The embedding service is not available. Product ingestion is "
        "disabled until it is reachable again."
    )
```

### 5. `pulse/settings/base.py` addition (exact edit)

```python
GCS_BUCKET = get_env("GCS_BUCKET", "", required=False)
VECTOR_SEARCH_STAGING_BUCKET = get_env(
    "VECTOR_SEARCH_STAGING_BUCKET",
    "vector-search-staging-bucket-demand-first-commerce",
    required=False,
)
```

And `connection.py` reads it alongside the others:

```python
VECTOR_SEARCH_STAGING_BUCKET = getattr(settings, "VECTOR_SEARCH_STAGING_BUCKET", "")
```

### 6. `views.py::BatchEmbedIngestAPIView.post` gate swap (exact edit)

Swap the `vector_store_available()` guard to `embedding_available()`, **keep the existing
HTTP 503 response**, and update the unavailable message to reference the embedding service.
This is the REST twin of `ProductsView` on the same embed-to-GCS pipeline.

```python
# BEFORE
if not connection.vector_store_available():
    return Response(
        {"detail": "Vector store unavailable. ..."},
        status=status.HTTP_503_SERVICE_UNAVAILABLE,
    )

# AFTER
if not connection.embedding_available():
    return Response(
        {"detail": connection.embedding_model.unavailable_reason},
        status=status.HTTP_503_SERVICE_UNAVAILABLE,   # 503 preserved
    )
```

---

## Danger-Zone / Blast-Radius Analysis

`connection.py` feeds every RAG feature, so every caller of `vector_store_available()` was
enumerated. Result: **only the two named embed-to-GCS callers move** to
`embedding_available()`; everything else stays on `vector_store_available()`.

| Caller | File | Path type | Decision |
| --- | --- | --- | --- |
| `embed_records` | `apps/ai_service/embedder.py` | embed-to-GCS | **MOVE -> `embedding_available()`** |
| `ProductsView` (GET reason + POST guard) | `apps/brand_portal_ui/views.py` | embed-to-GCS (portal) | **MOVE -> `embedding_available()`** |
| `run_catalog_ingestion` (`tasks.py`, `if not connection.vector_store_available()`) | `apps/ai_service/tasks.py` | FULL index push | **UNCHANGED** — this path pushes to the Vertex index via `IndexUpdater.batch_update`, so the index must be reachable. Explicitly confirmed to stay on `vector_store_available()`. |
| `IngestionRunViewSet.list / retrieve / create` | `apps/ai_service/views.py` | ingestion runs API | **UNCHANGED** — `create` triggers `run_catalog_ingestion` (index push). Stays on `vector_store_available()`. |
| `BatchEmbedIngestAPIView.post` | `apps/ai_service/views.py` | embed-to-GCS **API** | **MOVE -> `embedding_available()` (503 preserved)** — the API twin of `ProductsView` (delegates to the same `stage_and_enqueue_batch` -> `batch_embed_and_ingest`, which stops at GCS). Resolved to regate onto `embedding_available()` while keeping the HTTP 503 response. See Resolved Decisions. |
| `fini`, `fund_finder`, `baserag` retrieval | those apps | retrieval | **UNCHANGED** — retrieval genuinely needs the index; keep `vector_store_available()`. (Confirm in tasks: grep shows no direct calls in those apps beyond retrieval helpers; `vector_store_available` matches were all in `ai_service`.) |
| Tests referencing `vector_store_available` | `apps/ai_service/tests/*` | tests | Update only the tests covering the two moved callers (`test_embedder.py`, `test_pbt_honest_failure.py`, and any brand-portal test). Index/API tests stay as-is. |

**`_DummyStore` contract:** unchanged. `vector_store_available()` still returns
`not vector_store.is_dummy`. Retrieval callers behave identically.

**Note on the store's dependency on embedding:** because
`VectorSearchVectorStoreDatastore.from_components(..., embedding=embedding_model, ...)`
takes the embedding, a *failed embedding* still yields a dummy store. That is correct and
does not violate the decoupling goal — the goal is that a *store-side* failure must not kill
a *working* embedding, which the two independent branches guarantee.

---

## Correctness Properties

### Property 1: Store failure never disables a working embedding

**Validates: Requirements 1.1, 1.5, 7.1**

`∀ store_error: init with valid embedding config ⟹ embedding_available() = True` even
when Branch B raises. (Branch A's result is independent of Branch B.)

### Property 2: Embedding failure honestly disables embedding only

**Validates: Requirements 1.6, 1.7, 3.3, 7.2**

`embedding_available() = False ⟺ embedding_model.is_dummy = True`, and that is caused
only by Branch A (missing embedding config or Branch A exception), never by a store-side
error path.

### Property 3: Embed-to-GCS path is independent of the index

**Validates: Requirements 4.3, 4.7**

`∀ index_state: embedding_available() = True ∧ GCS_BUCKET writable ⟹
embed_records / ProductsView succeed`, regardless of `vector_store_available()`.

### Property 4: `vector_store_available()` semantics unchanged for retrieval/index callers

**Validates: Requirements 5.1, 5.2, 5.4, 5.5**

`vector_store_available() = not vector_store.is_dummy` (identical to today), and
`run_catalog_ingestion` + `IngestionRunViewSet` + `fini`/`fund_finder`/`baserag` still
gate on it.

### Property 5: Bucket routing is split and correct

**Validates: Requirements 6.3, 6.4, 6.5, 7.3**

Embeddings + batch-input JSONL write to `GCS_BUCKET`
(`upload_shards`, `stage_and_enqueue_batch`, `get_bucket()` default). Vertex staging uses
`VECTOR_SEARCH_STAGING_BUCKET` (`from_components(index_staging_bucket_name=...)`) and
nothing else references it.

### Property 6: Honest-failure contract preserved per branch

**Validates: Requirements 2.1, 2.2, 2.3, 2.4**

Each failing branch assigns a dummy with `is_dummy=True` + `unavailable_reason` and logs
at ERROR.

---

## Error Handling

| Scenario | Condition | Response | Recovery |
| --- | --- | --- | --- |
| Embedding config missing | `GCP_PROJECT_ID` / `GCP_REGION` / `VERTEX_EMBEDDING_MODEL` empty | `_DummyEmbedding` assigned, ERROR log, `embedding_available()=False` | Provide config; restart process |
| Embedding init raises | Vertex SDK error building `VertexAIEmbeddings` | `_DummyEmbedding` with reason, ERROR log | Fix IAM/quota; restart |
| Store config missing | `VERTEX_INDEX_ID` / `VERTEX_INDEX_ENDPOINT_ID` / `VECTOR_SEARCH_STAGING_BUCKET` empty | `_DummyStore` assigned, ERROR log, `vector_store_available()=False` | Provide config; restart — **embedding still works** |
| Store init raises | `from_components` failure (spend cap, bucket perms) | `_DummyStore` with reason, ERROR log | Fix index/bucket — **embedding still works** |
| Embed-to-GCS with dummy embedding | `embedding_available()=False` | `embed_records` raises `VectorStoreUnavailableError`; `ProductsView` renders `unavailable_reason`; API path per Open Questions | Fix embedding config |
| GCS upload failure | bucket unwritable | existing `GCSUploadError` / `BatchStagingError` (unchanged) | Fix bucket perms |

---

## Testing Strategy

Run under the dockerized Pulse DB with `pulse.settings.testing`. **Do NOT create a new test
DB** — reuse the existing one (`--keepdb` / existing conftest wiring). Command shape:
`docker compose exec <web> python manage.py test apps.ai_service apps.brand_portal_ui --settings=pulse.settings.testing`.

### Unit tests (new)

- **Decoupling — store fails, embedding survives:** patch the store construction path to
  raise while embedding config/init succeeds; assert `embedding_model` is **not** a
  `_DummyEmbedding`, `embedding_available()` is `True`, and `vector_store_available()` is
  `False`. This is the core regression guard.
- **Decoupling — embedding fails, store honestly dummy:** patch embedding init to raise;
  assert `embedding_available()` is `False` and store is dummy (store can't build without
  embedding).
- **`index_staging_bucket_name` wiring:** patch `VectorSearchVectorStoreDatastore.from_components`
  with a mock and assert it is called with
  `index_staging_bucket_name=VECTOR_SEARCH_STAGING_BUCKET` (the new setting), **not**
  `GCS_BUCKET`.
- **`embedding_available()` truth table:** dummy embedding -> `False`; real -> `True`.

### Regate tests (update existing)

- `test_embedder.py` and `test_pbt_honest_failure.py`: switch the patched signal from
  `mock_connection.vector_store_available` to `mock_connection.embedding_available`, and set
  `mock_connection.embedding_model.unavailable_reason`. Assert `embed_records` gates on
  embedding availability (raises when embedding unavailable, embeds when available).
- Brand portal `ProductsView` test (add if absent): store unavailable + embedding available
  -> POST **succeeds** (enqueues a run); embedding unavailable -> renders
  `unavailable_reason`.

### Unchanged / must-still-pass

- `test_run_catalog_ingestion.py`, `test_ingestion_api.py`, `test_batch_embed_api.py`:
  these gate on `vector_store_available()` and must continue to pass unmodified — except
  `test_batch_embed_api.py` **iff** the Open Question resolves to moving
  `BatchEmbedIngestAPIView` to `embedding_available()`.
- Confirm the full existing `apps.ai_service` suite is green.

### Property-based (Hypothesis)

- Property 1 (store failure never disables embedding): generate arbitrary store-init
  exceptions/reasons and assert `embedding_available()` stays `True` whenever embedding
  config is valid.

---

## Resolved Decisions

1. **`BatchEmbedIngestAPIView.post`** (`apps/ai_service/views.py`) **IS moved** to gate on
   `embedding_available()`. It is the REST twin of `ProductsView` and delegates to the same
   `stage_and_enqueue_batch` -> `batch_embed_and_ingest` embed-to-GCS pipeline, which stops
   at GCS and never pushes to the index. It **must preserve its existing HTTP 503 response**
   for the unavailable case (now driven by embedding unavailability). This affects
   `test_batch_embed_api.py`, which is updated to reflect the regate.

2. **Exception name retained (no rename).** `embedder.py` continues to raise
   `VectorStoreUnavailableError` even after regating onto embedding availability. Keeping the
   existing name avoids rename churn and stays surgical.

---

## Dependencies

- `google-cloud-aiplatform==1.133.0`, `langchain-google-vertexai==3.2.4` (already installed).
- No new pip dependencies.
- GCP SA must read/write both `demand-first-commerce-rag` and
  `vector-search-staging-bucket-demand-first-commerce` (already provisioned per verified
  environment facts).

## References

- #[[file:apps/ai_service/connection.py]]
- #[[file:apps/ai_service/embedder.py]]
- #[[file:apps/ai_service/tasks.py]]
- #[[file:apps/ai_service/views.py]]
- #[[file:apps/ai_service/services.py]]
- #[[file:apps/brand_portal_ui/views.py]]
- #[[file:pulse/settings/base.py]]
