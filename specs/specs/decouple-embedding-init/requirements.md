# Requirements Document

## Introduction

`apps/ai_service/connection.py` currently initializes the Vertex embedding model and the
Vertex Vector Search datastore inside one shared `try/except`. A datastore-side failure
(spend cap, staging-bucket permissions, index/endpoint misconfiguration) currently discards
a perfectly working embedding model because both objects fall back to dummies together.
This conflates *"can we embed?"* with *"is the index reachable?"* and breaks the
catalog batch-ingestion + brand-portal path, which only needs a working embedding model and
a writable GCS output bucket (it deliberately stops at GCS and never pushes to the Vertex
index).

This feature splits initialization into two independent branches, introduces a dedicated
`embedding_available()` availability signal, regates the embed-to-GCS callers onto it, and
splits the staging-bucket configuration from the embeddings-output bucket. Index/retrieval
callers remain untouched. The design was approved first; these requirements are derived from
it (design-first workflow).

Design source: #[[file:.kiro/specs/decouple-embedding-init/design.md]]

## Glossary

- **Connection_Module**: `apps/ai_service/connection.py` — initializes the embedding model and vector store and exposes availability signals. #[[file:apps/ai_service/connection.py]]
- **Embedding_Model**: The module-level `embedding_model` object — either a real `VertexAIEmbeddings` or a `_DummyEmbedding`.
- **Vector_Store**: The module-level `vector_store` object — either a real `VectorSearchVectorStoreDatastore` or a `_DummyStore`.
- **Embedding_Branch**: The independent `try/except` block that initializes `Embedding_Model`.
- **Store_Branch**: The independent `try/except` block that initializes `Vector_Store`.
- **`_DummyEmbedding`**: Fallback embedding object with `is_dummy=True` and `unavailable_reason`.
- **`_DummyStore`**: Fallback store object with `is_dummy=True` and `unavailable_reason`.
- **`embedding_available()`**: New function returning `True` only when a real (non-dummy) `Embedding_Model` is wired.
- **`vector_store_available()`**: Existing function returning `not vector_store.is_dummy` — semantics unchanged.
- **Embed_To_GCS_Path**: Callers that only produce embeddings and stage JSONL/input to GCS, never pushing to the Vertex index — `embed_records`, `ProductsView`, `BatchEmbedIngestAPIView.post`.
- **Index_Path**: Callers that push to or read from the Vertex index — `run_catalog_ingestion`, `IngestionRunViewSet`, and `fini`/`fund_finder`/`baserag` retrieval.
- **`GCS_BUCKET`**: The embeddings-output bucket (`demand-first-commerce-rag`) used by `upload_shards`, `stage_and_enqueue_batch`, and `get_bucket()` default. Role unchanged.
- **`VECTOR_SEARCH_STAGING_BUCKET`**: New setting (`vector-search-staging-bucket-demand-first-commerce`) used only as the datastore `index_staging_bucket_name`.
- **Settings_Module**: `pulse/settings/base.py` — Google Cloud / Vertex AI configuration block. #[[file:pulse/settings/base.py]]
- **Management_Command_Path**: The lightweight short-circuit that assigns quiet dummies for simple management commands.

## Requirements

### Requirement 1: Independent initialization of embedding model and vector store

**User Story:** As a platform engineer, I want the embedding model and the Vector Search datastore to initialize in separate try/except branches, so that a datastore-side failure never discards a working embedding model.

#### Acceptance Criteria

1. THE Connection_Module SHALL execute Embedding_Branch and Store_Branch as two separate try/except blocks, such that an exception raised in one block does not prevent the other block from executing.
2. WHEN Embedding_Branch executes successfully, THE Connection_Module SHALL assign a real Embedding_Model instance to Embedding_Model.
3. WHILE a real Embedding_Model is assigned, THE Connection_Module SHALL execute Store_Branch using that Embedding_Model as the input to Vector_Store construction.
4. WHEN both Embedding_Branch and Store_Branch execute successfully, THE Connection_Module SHALL assign a real Embedding_Model to Embedding_Model and a real Vector_Store to Vector_Store.
5. IF Store_Branch fails while a real Embedding_Model is assigned, THEN THE Connection_Module SHALL retain the real Embedding_Model and assign a `_DummyStore` instance to Vector_Store, and SHALL emit one log entry at ERROR level indicating the datastore initialization failure.
6. IF Embedding_Branch fails, THEN THE Connection_Module SHALL assign a `_DummyEmbedding` instance to Embedding_Model and a `_DummyStore` instance to Vector_Store, and SHALL emit one log entry at ERROR level indicating the embedding initialization failure.
7. IF Embedding_Branch fails, THEN THE Connection_Module SHALL NOT execute Store_Branch construction against a real embedding, because Vector_Store construction requires a real Embedding_Model as input.
8. WHERE the current process is a Management_Command_Path command, THE Connection_Module SHALL assign a `_DummyEmbedding` instance to Embedding_Model and a `_DummyStore` instance to Vector_Store, and SHALL NOT emit any log entry at ERROR level for these assignments.

### Requirement 2: Honest-failure contract preserved per branch

**User Story:** As an operator, I want each failing branch to report its own honest failure, so that I can diagnose exactly which subsystem is unavailable and why.

#### Acceptance Criteria

1. IF Embedding_Branch initialization fails, THEN THE Connection_Module SHALL assign a `_DummyEmbedding` instance with `is_dummy=True` and a non-empty `unavailable_reason` string (maximum 500 characters) describing the failure cause.
2. IF Embedding_Branch initialization fails, THEN THE Connection_Module SHALL log the failure at ERROR level, including the failure cause and excluding all secret values (logging configuration key names only, never their values).
3. IF Store_Branch initialization fails, THEN THE Connection_Module SHALL assign a `_DummyStore` instance with `is_dummy=True` and a non-empty `unavailable_reason` string (maximum 500 characters) describing the failure cause.
4. IF Store_Branch initialization fails, THEN THE Connection_Module SHALL log the failure at ERROR level, including the failure cause and excluding all secret values (logging configuration key names only, never their values).
5. WHERE Embedding_Branch config is incomplete (any of `GCP_PROJECT_ID`, `GCP_REGION`, `VERTEX_EMBEDDING_MODEL` is empty or unset), THE Connection_Module SHALL assign a `_DummyEmbedding` instance with `is_dummy=True` and an `unavailable_reason` identifying each missing key by name, and SHALL log each missing key name at ERROR level without logging any secret values.
6. WHERE Store_Branch config is incomplete (any of `GCP_PROJECT_ID`, `GCP_REGION`, `VERTEX_INDEX_ID`, `VERTEX_INDEX_ENDPOINT_ID`, `VECTOR_SEARCH_STAGING_BUCKET` is empty or unset), THE Connection_Module SHALL assign a `_DummyStore` instance with `is_dummy=True` and an `unavailable_reason` identifying each missing key by name, and SHALL log each missing key name at ERROR level without logging any secret values.

### Requirement 3: New embedding availability signal

**User Story:** As a developer of the embed-to-GCS path, I want a dedicated embedding availability signal, so that I can gate on embedding readiness without conflating it with index reachability.

#### Acceptance Criteria

1. THE Connection_Module SHALL expose a callable `embedding_available()` that returns a boolean value.
2. WHEN `embedding_available()` is invoked AND Embedding_Model is a real (non-dummy) object, THE Connection_Module SHALL return `True`.
3. WHEN `embedding_available()` is invoked AND Embedding_Model is a `_DummyEmbedding` instance, THE Connection_Module SHALL return `False`.
4. IF Embedding_Model has not been initialized or is unset when `embedding_available()` is invoked, THEN THE Connection_Module SHALL return `False`.
5. THE `_DummyEmbedding` SHALL expose a non-empty string `unavailable_reason` attribute describing why the embedding model is unavailable.
6. WHEN a caller reads `unavailable_reason` on a real (non-dummy) Embedding_Model, THE Connection_Module SHALL ensure the attribute is either absent or set to a value indicating availability, so callers do not surface a false unavailability reason.

### Requirement 4: Regate the embed-to-GCS path onto embedding availability

**User Story:** As a brand user, I want product ingestion to work whenever embeddings are available, so that a Vector Search index/endpoint outage does not block embedding to GCS.

#### Acceptance Criteria

1. WHEN `embed_records` runs and `embedding_available()` returns `False`, THE `embed_records` function SHALL raise `VectorStoreUnavailableError` carrying the Embedding_Model `unavailable_reason` string and SHALL NOT write any records to GCS. #[[file:apps/ai_service/embedder.py]]
2. WHEN `embed_records` runs and `embedding_available()` returns `False`, THE `embed_records` function SHALL log the abort at ERROR level with a message that includes the `unavailable_reason`.
3. WHILE `embedding_available()` returns `True`, THE `embed_records` function SHALL proceed with embedding regardless of whether `vector_store_available()` returns `True` or `False`.
4. WHEN a `ProductsView` GET request is served and `embedding_available()` returns `False`, THE `ProductsView` SHALL render the page with `unavailable_reason` populated in the context, where the value references the embedding service. #[[file:apps/brand_portal_ui/views.py]]
5. IF a `ProductsView` POST request is submitted while `embedding_available()` returns `False`, THEN THE `ProductsView` SHALL NOT enqueue an embed-to-GCS run and SHALL re-render the page with the embedding-service `unavailable_reason` populated in the context.
6. IF a `BatchEmbedIngestAPIView` POST request is submitted while `embedding_available()` returns `False`, THEN THE `BatchEmbedIngestAPIView` SHALL NOT enqueue an embed-to-GCS run and SHALL respond with HTTP status 503 and a body containing the embedding-service `unavailable_reason`. #[[file:apps/ai_service/views.py]]
7. WHILE `embedding_available()` returns `True`, THE `ProductsView` and THE `BatchEmbedIngestAPIView` SHALL each enqueue the embed-to-GCS run regardless of whether `vector_store_available()` returns `True` or `False`.

### Requirement 5: Preserve vector_store_available() semantics for index/retrieval callers

**User Story:** As a maintainer of retrieval and indexing features, I want index-dependent callers to keep gating on vector store availability, so that operations requiring a reachable index are not attempted when the index is down.

#### Acceptance Criteria

1. THE `vector_store_available()` function SHALL return the boolean value of `not vector_store.is_dummy`, with no change to its signature, parameters, or return semantics from current behavior.
2. WHEN `run_catalog_ingestion` (in `apps/ai_service/tasks.py`) begins execution AND `vector_store_available()` returns `False`, THE `run_catalog_ingestion` task SHALL abort the full index push before any index write is attempted and SHALL make no vector store index writes. #[[file:apps/ai_service/tasks.py]]
3. IF `run_catalog_ingestion` aborts because `vector_store_available()` returned `False`, THEN THE `run_catalog_ingestion` task SHALL record a run outcome indicating the abort was caused by vector store unavailability, and SHALL leave any existing index contents unchanged.
4. THE `IngestionRunViewSet` create action SHALL continue to gate on `vector_store_available()` as it does today, and THE list and retrieve actions SHALL remain unchanged by this feature.
5. WHEN any `fini`, `fund_finder`, or `baserag` retrieval caller is invoked AND `vector_store_available()` returns `False`, THE affected retrieval caller SHALL gate on `vector_store_available()` and SHALL not attempt retrieval against the index.

### Requirement 6: Split staging bucket configuration from embeddings-output bucket

**User Story:** As a platform engineer, I want a dedicated Vector Search staging bucket setting, so that the embeddings-output bucket and the datastore staging bucket are configured independently.

#### Acceptance Criteria

1. THE Settings_Module SHALL define `VECTOR_SEARCH_STAGING_BUCKET` read via `get_env("VECTOR_SEARCH_STAGING_BUCKET", "vector-search-staging-bucket-demand-first-commerce", required=False)`. #[[file:pulse/settings/base.py]]
2. IF the `VECTOR_SEARCH_STAGING_BUCKET` environment variable is unset or an empty string, THEN THE Settings_Module SHALL resolve `VECTOR_SEARCH_STAGING_BUCKET` to the default value `"vector-search-staging-bucket-demand-first-commerce"`.
3. THE Connection_Module SHALL pass the resolved value of `VECTOR_SEARCH_STAGING_BUCKET` as the `index_staging_bucket_name` argument to `VectorSearchVectorStoreDatastore.from_components`.
4. THE Connection_Module SHALL NOT pass `GCS_BUCKET` as the `index_staging_bucket_name` argument.
5. THE `GCS_BUCKET` setting SHALL remain the embeddings-output bucket used by `upload_shards`, `stage_and_enqueue_batch`, and the `get_bucket()` default, with its resolved value unchanged by this requirement.
6. THE Store_Branch required-config set SHALL include `VECTOR_SEARCH_STAGING_BUCKET` and SHALL NOT include `GCS_BUCKET`.
7. IF any config key in the Store_Branch required-config set is unset or resolves to an empty string, THEN THE Store_Branch SHALL fail initialization and assign a `_DummyStore` indicating which required config key is missing.
8. THE Embedding_Branch required-config set SHALL include exactly `GCP_PROJECT_ID`, `GCP_REGION`, and `VERTEX_EMBEDDING_MODEL`, and SHALL NOT include any other config keys.
9. THE `.env` and `.env.example` files SHALL each define exactly one `VECTOR_SEARCH_STAGING_BUCKET` entry mirroring the existing `GCS_BUCKET` entry style, where `.env.example` uses a non-secret placeholder value and no real secret value. #[[file:.env]]

### Requirement 7: Testing and verification

**User Story:** As a reviewer, I want targeted tests proving the decoupling and bucket split, so that the regression that motivated this feature cannot silently return.

#### Acceptance Criteria

1. WHEN Store_Branch construction is patched to raise an exception while Embedding_Branch config and init are patched to succeed, THE test suite SHALL assert that Embedding_Model is not an instance of `_DummyEmbedding`, that `embedding_available()` returns `True`, and that `vector_store_available()` returns `False`.
2. WHEN Embedding_Branch init is patched to raise an exception, THE test suite SHALL assert that `embedding_available()` returns `False` and that Vector_Store is an instance of `_DummyStore`.
3. WHEN `VectorSearchVectorStoreDatastore.from_components` is patched with a mock, THE test suite SHALL assert that it is called with keyword argument `index_staging_bucket_name` equal to `VECTOR_SEARCH_STAGING_BUCKET` and that no invocation passes `index_staging_bucket_name` equal to `GCS_BUCKET`.
4. THE test suite SHALL assert that `embed_records`, `ProductsView`, and `BatchEmbedIngestAPIView.post` each check `embedding_available()` before performing embedding work, and SHALL assert that when `embedding_available()` returns `False` each of the three surfaces an error indication that embedding is unavailable without enqueuing or performing embedding work.
5. THE test suite SHALL execute all existing `ai_service` index and retrieval tests that gate on `vector_store_available()` without modification to those tests, with the single exception of `test_batch_embed_api.py`, which is updated to reflect the regate of `BatchEmbedIngestAPIView` onto `embedding_available()`, and all such tests SHALL pass.
6. WHEN the test suite is executed, THE test suite SHALL run under the dockerized Pulse DB using the `pulse.settings.testing` settings module and SHALL reuse the existing test database without creating a new test database.
7. WHILE any unit test in the suite executes, THE test suite SHALL replace all external GCP and Vertex AI calls with mocks such that zero real Vertex AI network calls are made during the run.

## Scope

### In Scope

- Splitting `connection.py` init into independent Embedding_Branch and Store_Branch.
- Adding `embedding_available()` and an `unavailable_reason` on `_DummyEmbedding`.
- Regating `embed_records`, `ProductsView` (GET reason + POST guard), and `BatchEmbedIngestAPIView.post` onto `embedding_available()`.
- Adding `VECTOR_SEARCH_STAGING_BUCKET` (settings, `.env`, `.env.example`) and wiring it as `index_staging_bucket_name`.
- Per-branch required-config sets and honest-failure logging.
- Unit, regate, and property-based tests plus verification that index/retrieval tests still pass.

### Out of Scope

- The future GCS-to-Vertex indexing function that would push staged embeddings into the index.
- Any change to `vector_store_available()` semantics or the `_DummyStore` contract.
- Renaming `VectorStoreUnavailableError` to an embedding-specific name (the existing name is retained to stay surgical).
- Changes to retrieval logic in `fini`, `fund_finder`, or `baserag`.
- Changes to `run_catalog_ingestion` and `IngestionRunViewSet` behavior beyond verifying they remain on `vector_store_available()`.

## Affected Services

- **ai_service** — `connection.py` (independent branches, `embedding_available()`, staging-bucket wiring), `embedder.py` (regate), `views.py` (`BatchEmbedIngestAPIView` regate), `tasks.py` (unchanged, verified to stay on `vector_store_available()`).
- **brand_portal_ui** — `views.py::ProductsView` (GET reason + POST guard regate).
- **pulse settings** — `pulse/settings/base.py` new `VECTOR_SEARCH_STAGING_BUCKET`; `.env` and `.env.example` wiring.

## Dependencies

- `google-cloud-aiplatform==1.133.0`, `langchain-google-vertexai==3.2.4` (already installed; no new pip dependencies).
- GCP service account must read/write both `demand-first-commerce-rag` and `vector-search-staging-bucket-demand-first-commerce` (already provisioned).
- Dockerized Pulse DB with `pulse.settings.testing` for verification.

## References

- #[[file:.kiro/specs/decouple-embedding-init/design.md]]
- #[[file:apps/ai_service/connection.py]]
- #[[file:apps/ai_service/embedder.py]]
- #[[file:apps/ai_service/tasks.py]]
- #[[file:apps/ai_service/views.py]]
- #[[file:apps/ai_service/services.py]]
- #[[file:apps/brand_portal_ui/views.py]]
- #[[file:pulse/settings/base.py]]
- #[[file:.env]]
