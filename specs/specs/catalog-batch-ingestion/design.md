# Design: Catalog Batch Ingestion Pipeline

**Spec ID:** catalog-batch-ingestion
**Date:** 2026-08-30
**Status:** Draft

## Overview

This design indexes the Pulse product catalog into the existing shared Google Vertex AI Vector Search store wired in #[[file:apps/ai_service/connection.py]]. It splits responsibility across two existing (skeleton) apps:

- **`apps/catalog`** owns the catalog domain: the `Category` tree and `Product` model, full Category/Product CRUD plus CSV/JSON bulk import. It is already mounted at `/api/v1/catalog/` via #[[file:pulse/urls_v1.py]].
- **`apps/ai_service`** owns the AI/RAG indexing pipeline: it *reads from* `apps.catalog` models, builds embedding text + metadata, upserts vectors, and tracks runs via an `IngestionRun` model. It is already mounted at `/api/v1/ai/`.

A single shared Vertex index serves all brands; tenant isolation is enforced at query time by scoping catalog querysets to `brand_account`/`outlet`, and at retrieval time by attaching `brand_uuid` and `outlet_uuid` as Vertex restricts on every vector. There is no per-brand index — this matches the connection layer, which exposes a single module-level `vector_store`.

Indexing computes embeddings via `connection.embedding_model` (Vertex `text-embedding-005`), serializes them to JSONL, uploads the JSONL to a GCS staging bucket (`connection.get_bucket()`), and ingests them into the shared Vertex index via a Vertex AI Matching Engine **batch index update** that reads from the GCS URI. Deterministic `ids` make re-index idempotent.

### Key design decisions

- **Per-brand `Category` taxonomy** — each `BrandAccount` owns its own category tree (`Category.brand_account` FK). Brands do not share categories.
- **Single shared Vertex index** — tenant isolation via `brand_uuid` + `outlet_uuid` restricts, not per-brand indexes.
- **`apps.catalog` vs `apps.ai_service` split** — domain data lives in catalog; AI indexing lives in ai_service. See Assumptions & Tradeoffs.
- **GCS-staged batch ingestion** — embeddings written as JSONL to GCS, then Vertex index batch-update ingests from the GCS URI. This is the primary and only indexing path for this spec.

## Architecture

```mermaid
flowchart TD
    subgraph catalog["apps/catalog"]
        CImport[POST /catalog/import/]
        ImportSvc[CatalogImportService]
        Cat[(Category)]
        Prod[(Product)]
    end
    subgraph ai["apps/ai_service"]
        API[POST/GET /ai/ingestion/runs/]
        Beat[django-celery-beat schedule]
        RunTask[run_catalog_ingestion RetryableTask]
        SchedTask[scheduled_catalog_ingestion PeriodicTask]
        Extractor[CatalogExtractor]
        Embedder[Embedder - Vertex embedding_model]
        Formatter[BatchFormatter - JSONL]
        Uploader[GCSUploader - get_bucket]
        Updater[IndexBatchUpdater - Vertex batch update from gs:// URI]
        Run[(IngestionRun)]
    end
    Conn[connection.embedding_model + get_bucket + Vertex Index.update batch]
    GCS[(GCS JSONL staging)]
    Vertex[(Vertex AI Vector Search - shared index)]

    CImport --> ImportSvc --> Prod
    API --> Run
    API --> RunTask
    Beat --> SchedTask --> RunTask
    RunTask --> Extractor
    Extractor --> Prod
    Extractor --> Cat
    Extractor --> Embedder
    Embedder --> Formatter
    Formatter --> Uploader
    Uploader --> Conn --> GCS
    Uploader --> Updater
    Updater --> Conn
    Updater --> Vertex
    RunTask --> Run
```

## Data Models

All new models extend `apps.core.models.BaseModel` (UUID PK `id`, `created_at`/`updated_at`, soft-delete `deleted_at`, managers `objects` excluding soft-deleted and `all_objects`). Migrations are auto-generated with `makemigrations` and never hand-edited.

### `apps/catalog/models.py`

**`Category(BaseModel)`** — per-brand self-referencing tree.

| Field | Type | Notes |
| --- | --- | --- |
| `brand_account` | FK `identity.BrandAccount`, `on_delete=CASCADE`, `related_name="categories"` | per-brand taxonomy |
| `parent` | self-FK, `null=True`, `blank=True`, `on_delete=PROTECT`, `related_name="children"` | arbitrary depth; PROTECT preserves non-leaf integrity |
| `name` | `CharField(max_length=255)` | |
| `slug` | `SlugField`, optional | |
| `order` | `PositiveIntegerField`, optional (default 0) | display ordering |

- `Meta.db_table = "catalog_category"`; `UniqueConstraint(fields=["brand_account", "parent", "name"])` (siblings unique within a brand).
- Method `category_path()` walks `parent` ancestors to the leaf and joins with ` > ` (e.g. `"Shoes > Sneakers"`). Also exposes `top_category()` returning the top-level ancestor name for the restrict.

**`Product(BaseModel)`**

| Field | Type | Notes |
| --- | --- | --- |
| `brand_account` | FK `identity.BrandAccount`, `on_delete=CASCADE` | tenant scope |
| `outlet` | FK `identity.Outlet`, `on_delete=CASCADE` | outlet scope |
| `category` | FK `Category`, `on_delete=PROTECT`, `null=True`, `blank=True` | |
| `name` | `CharField(max_length=255)` | |
| `description` | `TextField(blank=True)` | |
| `external_key` | `CharField(max_length=255)` | import/dedup key |
| `in_stock` | `BooleanField(default=True)` | |
| `attributes` | `JSONField(default=dict, blank=True)` | free-form traits |

- `Meta.db_table = "catalog_product"`; `UniqueConstraint(fields=["brand_account", "outlet", "external_key"])`.
- Indexes: `Index(fields=["brand_account", "outlet"])` and `Index(fields=["updated_at"])` (delta selection).

### `apps/ai_service/models.py`

**`IngestionRun(BaseModel)`**

| Field | Type | Notes |
| --- | --- | --- |
| `brand_account` | FK `identity.BrandAccount`, `on_delete=CASCADE`, `null=True`, `blank=True` | null = all-brand run |
| `status` | `CharField(choices=pending/running/succeeded/failed, default=pending)` | lifecycle |
| `run_type` | `CharField(choices=full/delta, default=full)` | |
| `trigger_source` | `CharField(choices=manual/scheduled)` | |
| `extracted_count` | `PositiveIntegerField(default=0)` | |
| `embedded_count` | `PositiveIntegerField(default=0)` | |
| `upserted_count` | `PositiveIntegerField(default=0)` | |
| `removed_count` | `PositiveIntegerField(default=0)` | |
| `error_count` | `PositiveIntegerField(default=0)` | |
| `error_detail` | `TextField(blank=True)` | honest failure reason |
| `started_at` | `DateTimeField(null=True, blank=True)` | |
| `finished_at` | `DateTimeField(null=True, blank=True)` | delta watermark source |

- `Meta.db_table = "ai_service_ingestion_run"`.

## Data Flow

```mermaid
sequenceDiagram
    participant Trigger as API / Beat
    participant Run as IngestionRun
    participant Ext as CatalogExtractor
    participant Emb as connection.embedding_model
    participant Fmt as BatchFormatter
    participant GCS as connection.get_bucket
    participant Idx as Vertex Index (batch update)
    Trigger->>Run: create (pending), enqueue run_catalog_ingestion
    Run->>Run: status=running, started_at=now
    Run->>Ext: extract (scoped Product queryset)
    Ext->>Ext: build text = name + description + category_path + flattened attributes
    Ext->>Ext: build restricts + deterministic id
    Ext->>Emb: embed_documents(texts) (RETRIEVAL_DOCUMENT)
    Emb-->>Fmt: 768-dim vectors
    Fmt->>Fmt: build JSONL lines {id, embedding, restricts, crowding_tag}, shard <=500MB
    Fmt->>GCS: upload data-{shard}.jsonl to staging prefix
    GCS-->>Idx: contentsDeltaUri = gs://bucket/prefix/
    Run->>Idx: trigger batch update (Index.update_embeddings / UpdateIndex)
    Idx-->>Run: long-running operation (LRO)
    Run->>Run: poll LRO to completion
    Run->>Ext: collect soft-deleted product ids
    Ext->>Idx: remove-datapoints(ids) for removed vectors
    Run->>Run: status=succeeded, counts, finished_at=now
```

- **Extraction filter:** `Product.objects.filter(brand_account=..., in_stock=True)` (soft-deleted already excluded by `objects`). Optional `outlet` scope when a run is outlet-narrowed.
- **Embedding text:** `f"{name}\n{description}\n{category_path}\n" + flattened attributes` (e.g. `"material: genuine leather"` per key/value).
- **Embedding:** `connection.embedding_model.embed_documents(texts)` (RETRIEVAL_DOCUMENT task type) returns one 768-dim vector per product.
- **JSONL batch build:** each product becomes one JSONL line `{id, embedding, restricts, crowding_tag}`; lines are sharded into one or more files of ≤500 MB each.
- **GCS staging + batch update:** shards are uploaded under the run's staging prefix, then a Vertex index batch update is triggered against `contentsDeltaUri = gs://bucket/prefix/`; the task polls the returned long-running operation to completion.
- **Delta selection:** `Product.objects.filter(..., updated_at__gt=last_success.finished_at)` where `last_success` is the most recent `IngestionRun` with `status=succeeded` for the same scope.
- **Removal:** soft-deleted products' deterministic ids are collected (via `all_objects` filtered on `deleted_at__isnull=False`, or ids computed from the delta window) and removed from the index via the delete-datapoints API by id (a separate remove operation from the batch upsert).

### GCS Staging Layout

- **Bucket:** `settings.GCS_BUCKET`, accessed via `connection.get_bucket()` (never a new storage client).
- **Path convention:** `gs://{GCS_BUCKET}/catalog-ingestion/{brand_uuid or 'all'}/{run_id}/data-{shard}.jsonl` — one directory per run so `contentsDeltaUri` can point at the run prefix.
- **Lifecycle:** old batch files can be cleaned up by a bucket lifecycle rule (e.g. 7-day expiry). Provisioning that lifecycle rule is out of scope for this spec — mentioned only.
- **JSONL line schema** (one datapoint per line):

  ```json
  {"id": "brand:outlet:external_key", "embedding": [768 floats], "restricts": [{"namespace": "brand_uuid", "allow": ["..."]}, {"namespace": "outlet_uuid", "allow": ["..."]}, {"namespace": "category_top", "allow": ["..."]}, {"namespace": "category_path", "allow": ["..."]}, {"namespace": "in_stock", "allow": ["true"]}], "crowding_tag": "{brand_uuid}"}
  ```

- This matches the Vertex batch datapoint JSON format: `id`, `embedding` (the datapoint `featureVector`), and `restricts` expressed as `namespace`/`allow` entries.

## Vector Store / Vertex AI Changes

Elasticsearch: **N/A** — this feature uses Vertex AI Vector Search, not Elasticsearch. Vector operations below replace what would otherwise be an Elasticsearch indexing section.

- Reuse the module-level `embedding_model`, `vector_store_available()`, `search_ids_by_prefix()`, `get_storage_client()`, and `get_bucket()` from #[[file:apps/ai_service/connection.py]]. **Do not construct new Vertex connections.**
- **Embed:** `connection.embedding_model.embed_documents(list_of_texts)` (RETRIEVAL_DOCUMENT) returns the 768-dim vectors for the batch.
- **Stage:** write the JSONL datapoints to GCS via `connection.get_bucket()` (upload each shard blob), producing the `gs://` staging prefix.
- **Batch update:** call the Vertex AI Index batch update API (`aiplatform.MatchingEngineIndex.update_embeddings(contents_delta_uri=...)`, i.e. an `UpdateIndex` LRO) to ingest datapoints from the GCS URI into the shared index. Deterministic `ids` make the batch upsert idempotent (Req 6.3). The batch update is **asynchronous** — it returns a long-running operation that the task polls to completion.
- **Delete:** remove soft-deleted vectors by id via the index remove-datapoints API; `search_ids_by_prefix(prefix)` locates ids by the brand/outlet id prefix when a full id set is not held in memory.
- **Availability gate:** every task and API path checks `vector_store_available()` before indexing. When it returns `False` (config missing, or `embedding_model.is_dummy`), the run fails honestly with `error_detail` set from `vector_store.unavailable_reason` rather than reporting empty success (Req 4.3, 8.5).

### Vector ID & Restricts scheme

- **Deterministic id:** `f"{brand_uuid}:{outlet_uuid}:{external_key}"` (or a stable hash of that string if length/charset limits require it). Same product content ⇒ same id ⇒ idempotent upsert (Req 5.4, 6.3).
- **Restricts** attached to every datapoint, expressed in the Vertex batch JSON `namespace`/`allow` shape:
  - `{"namespace": "brand_uuid", "allow": ["<BrandAccount.id>"]}`
  - `{"namespace": "outlet_uuid", "allow": ["<Outlet.id>"]}`
  - `{"namespace": "category_top", "allow": ["<top-level ancestor category name>"]}`
  - `{"namespace": "category_path", "allow": ["<full readable path, e.g. \"Shoes > Sneakers\">"]}`
  - `{"namespace": "in_stock", "allow": ["<str of the boolean>"]}`
- Vertex restrict namespaces are strings, so numeric/boolean values are cast to strings. `crowding_tag` is set to `brand_uuid` (Req 5.3).

## API Changes

DRF class-based `APIView`s, `serializer_class` defined per view, drf-spectacular annotated. All endpoints use `permission_classes=[IsAuthenticated]` and scope querysets by `request.brand_account` (resolved by RBAC middleware from the `X-Brand-Account-ID` header).

### Ingestion trigger/status — `apps/ai_service/urls.py` (`/api/v1/ai/`)

| Method | Path | Behavior |
| --- | --- | --- |
| POST | `/api/v1/ai/ingestion/runs/` | Create `IngestionRun` scoped to `request.brand_account`, enqueue `run_catalog_ingestion`, return **202** with run id. Returns **503** if `vector_store_available()` is `False` (Req 8.1, 8.5). |
| GET | `/api/v1/ai/ingestion/runs/{id}/` | Return status + counts for the run, scoped to `request.brand_account` (**404** if run belongs to another brand). **503** if unavailable (Req 8.2, 8.4, 8.5). |
| GET | `/api/v1/ai/ingestion/runs/` | List runs for `request.brand_account`. |

Unauthenticated requests are rejected by `IsAuthenticated` (Req 8.3).

### Catalog import/CRUD — `apps/catalog/urls.py` (`/api/v1/catalog/`)

| Method | Path | Behavior |
| --- | --- | --- |
| POST | `/api/v1/catalog/import/` | Multipart CSV or JSON upload; validate the file/format, enqueue `import_catalog_file`, return **202** with job/run id. Per-row errors reported on the resulting record/status (Req 2.1–2.4). |
| GET / POST | `/api/v1/catalog/categories/` | List (scoped by `request.brand_account`) / create. |
| GET / PUT / PATCH / DELETE | `/api/v1/catalog/categories/{id}/` | Retrieve / update / **soft-delete** a category. Deleting a category that still has children or products returns **409** (the `parent`/`category` FKs are `PROTECT`); the caller must reassign or remove dependents first. |
| GET / POST | `/api/v1/catalog/products/` | List (filterable by `outlet`, `category`, `in_stock`; scoped by `request.brand_account` + outlet) / create. |
| GET / PUT / PATCH / DELETE | `/api/v1/catalog/products/{id}/` | Retrieve / update / **soft-delete** a product (DELETE returns **204**). Soft-delete sets `deleted_at`, excludes the product from subsequent extraction, and schedules its vector id for removal on the next run. |

Full CRUD is implemented with DRF `ViewSet`s registered on a `DefaultRouter` (recommended over per-endpoint `APIView`s for uniform CRUD): `CategoryViewSet` and `ProductViewSet`, each overriding `get_queryset()` to scope by `request.brand_account` (and `outlet` for products). `destroy()` performs `BaseModel.soft_delete()` and returns **204**.

## Celery Tasks

All tasks live in `apps/ai_service/tasks.py`, route to the `ai_processing` queue (`CELERY_TASK_ROUTES` `ai_service.tasks.*`), and use `django.utils.timezone.now()` for timestamps.

| Task name | Base | Signature | Purpose |
| --- | --- | --- | --- |
| `ai_service.tasks.run_catalog_ingestion` | `RetryableTask` | `(run_id, run_type, brand_account_id=None)` | Drive one `IngestionRun`: mark running → extract → embed (`embedding_model`) → format JSONL → upload to GCS → trigger Vertex batch update → poll the LRO → remove deleted ids → mark succeeded/failed with counts. |
| `ai_service.tasks.import_catalog_file` | `RetryableTask` | `(brand_account_id, outlet_id, file_ref, fmt)` | Async CSV/JSON import via `CatalogImportService`; per-row create/update + per-row error capture. |
| `ai_service.tasks.scheduled_catalog_ingestion` | `PeriodicTask` | `()` | Beat entry; acquires the cache lock, creates a **delta** `IngestionRun` and dispatches `run_catalog_ingestion`. |

- `RetryableTask` (see #[[file:apps/core/tasks_base.py]]) gives exponential backoff (`max_retries=3`) and DLQ via `FailedTask` on exhaustion.
- `PeriodicTask` provides the concurrency lock so overlapping scheduled runs are skipped.
- The Vertex batch update is an asynchronous long-running operation, so polling it to completion may exceed a single task window. `run_catalog_ingestion` waits/polls with bounded backoff; if the wait is exhausted, `RetryableTask` retry applies and the run resumes polling. This is acceptable for the MVP (catalog freshness is periodic, not instant).

### Scheduling

`CELERY_BEAT_SCHEDULER = django_celery_beat.schedulers:DatabaseScheduler` (settings base). Because the DatabaseScheduler is used, the recommended approach is to create a `django_celery_beat.PeriodicTask` DB row (via a data migration or a management command) pointing at `ai_service.tasks.scheduled_catalog_ingestion`. A static `CELERY_BEAT_SCHEDULE` dict entry is documented as the alternative, but the DatabaseScheduler row is preferred (Req 7.1). Manual trigger uses the POST endpoint enqueue path (Req 7.2).

## Integration Changes

- **Vertex AI Vector Search** (via `connection` embedding model + index API) — batch index update from a GCS URI (asynchronous LRO) plus remove-datapoints for deletes; no new client. Config settings already present: `GCP_PROJECT_ID`, `GCP_REGION`, `VERTEX_INDEX_ID`, `VERTEX_INDEX_ENDPOINT_ID`, `VERTEX_DEPLOYED_INDEX_ID`, `VERTEX_EMBEDDING_MODEL` (`text-embedding-005`), `GCS_BUCKET`.
- **Google Cloud Storage** (via `get_bucket()`) — **primary dependency**: JSONL datapoints are staged in GCS before every batch index update. This is on the main ingestion path, not an optional scale path.
- No changes to Stripe/Tremendous/QBO or other external integrations.

## Components and Interfaces

### `apps/ai_service` (indexing pipeline)

- **`extractor.py` — `CatalogExtractor`**: builds a scoped `Product` queryset (brand/outlet, `in_stock=True`, soft-deleted excluded), resolves `category_path()`, flattens `attributes`, and yields records of `(id, text, metadata)`.
- **`embedder.py` (or reuse `connection.embedding_model`)**: embeds batches of extractor texts via `embedding_model.embed_documents(texts)` (RETRIEVAL_DOCUMENT), returning aligned 768-dim vectors.
- **`batch_formatter.py` — `BatchFormatter`**: builds the JSONL datapoints (`id`, `embedding`, `restricts`, `crowding_tag`) and shards them by size (≤500 MB per file).
- **`gcs_uploader.py`**: uploads the JSONL shards to GCS via `connection.get_bucket()` and returns the `gs://` staging URI/prefix.
- **`index_updater.py` — `IndexUpdater`**: triggers the Vertex batch index update from the GCS URI and polls the LRO to completion; removes soft-deleted vectors by id via remove-datapoints; delta selection using the last successful run watermark.
- Tasks orchestrate the above and update `IngestionRun` counts/status.

### `apps/catalog` (domain + import)

- **`serializers.py`**: `CategorySerializer` and `ProductSerializer` for full CRUD request/response validation.
- **`views.py`**: `CategoryViewSet` and `ProductViewSet` (registered on a `DefaultRouter`), each scoping `get_queryset()` by `request.brand_account` (products also by `outlet`). `destroy()` calls `BaseModel.soft_delete()` (sets `deleted_at`) and returns **204**; deleting a category with dependents surfaces the `PROTECT` violation as **409**.
- **`services.py` — `CatalogImportService`**: parse CSV/JSON, validate per row, upsert on `(brand_account, outlet, external_key)`, and collect per-row errors (row identifier + reason) without aborting the batch (Req 2.1–2.4).

Reuse `connection.py` helpers; do not create new vector store connections. Use existing `common`/`core` utilities before adding new ones.

## Permissions & Auth

- `permission_classes=[IsAuthenticated]` on all endpoints; unauthenticated requests rejected (Req 8.3).
- Every queryset (extraction, import, run trigger/status) is scoped by `request.brand_account`; cross-brand run access returns 404 and cross-brand/outlet catalog data is never returned (Req 1.4, 3.4, 8.4, 9.2).
- Honest-failure: `vector_store_available()` gates indexing; API returns **503** with the unavailable reason when the store is a dummy (Req 8.5).
- **No consumer PII** — only catalog fields are embedded/attached as metadata (Req 9.3).

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — a formal statement about what the system should do. Properties bridge human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Category path resolution

*For any* `Category` in a tree of arbitrary depth, `category_path()` returns the ancestor-to-leaf names joined by ` > ` in root-first order, with the leaf's own name last.

**Validates: Requirements 1.5, 3.2**

### Property 2: Extraction tenant/outlet scoping

*For any* set of products across multiple brands and outlets, extraction scoped to a given `(brand_account, outlet)` returns only products belonging to that brand and outlet, and never a soft-deleted or out-of-stock product.

**Validates: Requirements 1.4, 3.1, 3.4, 9.2**

### Property 3: Import upsert by dedup tuple

*For any* sequence of valid import rows, processing a row whose `(brand_account, outlet, external_key)` matches an existing record updates that record rather than creating a duplicate, so the count of records for a given tuple never exceeds one.

**Validates: Requirements 2.1, 2.4**

### Property 4: Per-row import error isolation

*For any* import batch containing a mix of valid and invalid rows, every valid row is applied and every invalid row produces a recorded per-row error with its identifier and reason, and no invalid row aborts processing of the remaining rows.

**Validates: Requirements 2.2**

### Property 5: Deterministic idempotent vector id

*For any* product, the derived vector id is a deterministic function of `(brand_account, outlet, external_key)`, so re-indexing the same product with unchanged content produces the identical id (idempotent upsert).

**Validates: Requirements 5.4, 6.3**

### Property 6: Restricts always carry tenant scope

*For any* indexed product vector, the built restricts include `brand_uuid` (`BrandAccount.id`), `outlet_uuid` (`Outlet.id`), the top-level category, and in-stock status, and `crowding_tag` equals `brand_uuid`.

**Validates: Requirements 5.2, 5.3, 9.1**

### Property 7: Delta selection by watermark

*For any* set of products and a last-successful run finish time `T`, a delta-scoped run selects exactly the products whose `updated_at` is greater than `T`.

**Validates: Requirements 6.4**

### Property 8: Honest failure when store unavailable

*For any* ingestion trigger, when `vector_store_available()` is `False`, the pipeline marks the run failed with an honest reason (never succeeded), and the API responds 503 rather than an empty success.

**Validates: Requirements 4.3, 8.5**

### Property 9: Product soft-delete removes from index

*For any* product, deleting it via the API performs a soft-delete (sets `deleted_at`), so the product is excluded from the `objects` manager and from subsequent extraction, and its deterministic vector id is scheduled for removal on the next run.

**Validates: Requirements 6.3, 6.4**

## Error Handling

**Honest failure** — no stage ever reports empty success on a degraded store; every failure surfaces a real reason.

- **Task failures:** `RetryableTask` retries with exponential backoff (`max_retries=3`); on exhaustion the failure is written to the `FailedTask` DLQ. The task also sets `IngestionRun.status=failed` and `error_detail` before re-raising so operators see the reason.
- **Availability gate:** indexing paths abort early when `vector_store_available()` is `False`; the run is marked failed with `vector_store.unavailable_reason`, and the API returns 503. No stage reports empty success on a degraded store (Req 4.3, 8.5).
- **Import errors:** per-row validation errors are captured (row id + reason) and surfaced on the import job/status; they are never silently dropped, and one bad row does not abort the batch (Req 2.2).
- **Batch update failure:** if the Vertex batch update LRO completes with an error, the run is marked `failed` with `error_detail` set from the operation error (never reported as success).
- **Partial GCS upload:** if uploading any JSONL shard to GCS fails, the run aborts before triggering the index update (no batch update is issued against an incomplete staging prefix); the run is marked failed with the upload error.
- **External call safety:** all Vertex/GCS calls run inside tasks wrapped by the task base's failure handling and logged with the correlation id.

## Testing Strategy

Django `TestCase`; run with `make test-ai_service` / `make test-catalog` (or `docker compose exec ... python manage.py test`).

**Mocking (mandatory):**
- Patch `connection.embedding_model.embed_documents`, `connection.get_bucket` (mock the blob upload), and the Vertex Index batch-update / LRO call — **never** hit real GCS or Vertex in unit tests.
- Mock Celery: use eager mode or assert on `.delay`/`.apply_async` rather than running real async work.

**Unit / integration tests:**
- Org scoping — no cross-brand/outlet leakage in extraction, import, and run status (Req 1.4, 3.4, 8.4, 9.2).
- `category_path()` on nested trees; `top_category()` correctness.
- Deterministic id stability across repeated builds.
- Delta selection respects the last-success watermark.
- Import: create vs update on dedup tuple, per-row error capture, async dispatch.
- JSONL formatting correctness — datapoint schema (`id`, `embedding`, `restricts`, `crowding_tag`) and shard-size boundary (rollover at ≤500 MB).
- GCS URI construction — staging prefix follows `gs://{GCS_BUCKET}/catalog-ingestion/{brand or 'all'}/{run_id}/`.
- Batch update invoked with the correct `contents_delta_uri` (the staged prefix).
- LRO handling — success marks the run succeeded with counts; LRO error marks the run failed with the operation error.
- Removal of soft-deleted product vectors calls remove-datapoints by id.
- API: 202 on trigger, 404 on cross-brand run fetch, 401/403 unauthenticated, **503** when `vector_store_available()` is `False`.
- Catalog CRUD — create/retrieve/update/delete for both `Category` and `Product`; org scoping enforced on every action; **409** on deleting a category with children or products; soft-delete sets `deleted_at` and excludes the record from the `objects` manager.

**Property-based testing (Hypothesis):** PBT applies to the pure logic layer. Implement each property in the Correctness Properties section with a single Hypothesis test at ≥100 iterations, tagged `# Feature: catalog-batch-ingestion, Property {n}: {text}`. High-value candidates: Property 1 (category path), Property 5 (deterministic id stability), Property 7 (delta selection), Property 3 (import upsert). Infrastructure-facing checks (actual Vertex/GCS calls) stay as mock-based integration tests, not PBT.

## Assumptions & Tradeoffs

- **`apps.catalog` vs `apps.ai_service` split** — the new domain models (`Category`, `Product`) and CSV/JSON import go in `apps.catalog` because that app already exists as a skeleton (empty `models.py`, mounted at `/api/v1/catalog/`) and its purpose is catalog domain data. The ingestion/indexing components (`CatalogExtractor`, `IndexUpdater`, `IngestionRun`, ingestion Celery tasks, trigger/status API) go in `apps.ai_service` and *read from* catalog models. Rationale: separation of concerns (catalog domain vs AI/RAG indexing) and reuse of the existing skeleton apps rather than duplicating. This differs from the requirements' initial phrasing that placed catalog models under `apps/ai_service`.
- **Per-brand categories + shared index** — each brand owns its own `Category` tree; a single shared Vertex index holds all brands' vectors with `brand_uuid`/`outlet_uuid` restricts for isolation. This matches the single shared index in the connection layer and avoids per-brand index sprawl.
- **GCS-staged batch ingestion is the chosen and only indexing path (user decision):** embeddings are written as JSONL to GCS and ingested into the Vertex index via an asynchronous batch update. Rationale: matches the reference batch pipeline, decouples embedding generation from index availability, and handles large catalogs better than per-record streaming. Tradeoff: batch updates are asynchronous (minutes of propagation), so newly indexed products are not queryable instantly — acceptable for catalog freshness (periodic runs).
- **Attributes echoed into restricts** — free-form `attributes` are cast to strings for Vertex restricts (string namespaces only), which may lose type information at the retrieval-filter layer; acceptable for catalog filtering.
