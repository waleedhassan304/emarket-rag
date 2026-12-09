# Implementation Plan: Catalog Batch Ingestion Pipeline

**Spec ID:** catalog-batch-ingestion
**Date:** 2026-08-30
**Status:** Not Started

## Overview

Implementation plan for the catalog batch ingestion pipeline. Tasks are ordered so dependencies come first: models -> migrations -> catalog CRUD/import -> ingestion pipeline components -> Celery tasks -> ingestion API -> scheduling -> tests. Domain models and import live in `apps/catalog`; the AI indexing pipeline, `IngestionRun`, tasks, and trigger/status API live in `apps/ai_service`. All new models extend `apps.core.models.BaseModel`; all Celery tasks route to the `ai_processing` queue and extend `apps.core.tasks_base.RetryableTask`. Reuse `apps/ai_service/connection.py` helpers — never construct new Vertex/GCS clients. Tasks marked with `*` are optional test sub-tasks.

## Pre-Implementation

- [x] Requirements reviewed and approved
- [x] Design reviewed and approved
- [x] Dependencies available (connection layer from `sandbox-dev`: `embedding_model`, `vector_store_available()`, `search_ids_by_prefix`, `get_storage_client()`, `get_bucket()`; `google-cloud-aiplatform`, `langchain-google-vertexai`, `google-cloud-storage`, `google-cloud-datastore` already in `requirements.txt`; `django-celery-beat` `DatabaseScheduler`; Redis broker)

## Tasks

## Model / Migration Tasks

- [x] 1. Define catalog and ingestion data models and generate migrations
  - [x] 1.1 Create `Category` model in `apps/catalog/models.py`
    - Extend `apps.core.models.BaseModel`
    - `brand_account` FK -> `identity.BrandAccount`, `on_delete=CASCADE`, `related_name="categories"`
    - `parent` self-FK, `null=True`, `blank=True`, `on_delete=PROTECT`, `related_name="children"`
    - `name` `CharField(max_length=255)`; optional `slug` `SlugField`; `order` `PositiveIntegerField(default=0)`
    - `Meta.db_table = "catalog_category"`; `UniqueConstraint(fields=["brand_account", "parent", "name"])`
    - `category_path()` walks `parent` ancestors root-first, joins names with ` > `; `top_category()` returns the top-level ancestor name
    - _Requirements: 1.1, 1.5, 3.2_
    - _Design: Data Models -> `apps/catalog/models.py` -> `Category`_
  - [x] 1.2 Create `Product` model in `apps/catalog/models.py`
    - Extend `BaseModel`; `brand_account` FK -> `identity.BrandAccount` `on_delete=CASCADE`; `outlet` FK -> `identity.Outlet` `on_delete=CASCADE`; `category` FK -> `Category` `on_delete=PROTECT`, `null=True`, `blank=True`
    - `name` `CharField(max_length=255)`; `description` `TextField(blank=True)`; `external_key` `CharField(max_length=255)`; `in_stock` `BooleanField(default=True)`; `attributes` `JSONField(default=dict, blank=True)`
    - `Meta.db_table = "catalog_product"`; `UniqueConstraint(fields=["brand_account", "outlet", "external_key"])`; `Index(fields=["brand_account", "outlet"])`; `Index(fields=["updated_at"])`
    - _Requirements: 1.2, 1.3, 1.4_
    - _Design: Data Models -> `apps/catalog/models.py` -> `Product`_
  - [x] 1.3 Create `IngestionRun` model in `apps/ai_service/models.py`
    - Extend `BaseModel`; `brand_account` FK -> `identity.BrandAccount` `on_delete=CASCADE`, `null=True`, `blank=True` (null = all-brand run)
    - `status` choices `pending/running/succeeded/failed` (default `pending`); `run_type` choices `full/delta` (default `full`); `trigger_source` choices `manual/scheduled`
    - Count fields `extracted_count`, `embedded_count`, `upserted_count`, `removed_count`, `error_count` (`PositiveIntegerField(default=0)`); `error_detail` `TextField(blank=True)`; `started_at`, `finished_at` `DateTimeField(null=True, blank=True)`
    - `Meta.db_table = "ai_service_ingestion_run"`
    - _Requirements: 8.2, 8.5; Design: Data Models -> `apps/ai_service/models.py` -> `IngestionRun`_
  - [x] 1.4 Generate and apply migrations
    - Run `makemigrations catalog ai_service` (migrations auto-generated, never hand-edited); run `migrate`
    - _Requirements: 1.1, 1.2; Design: Data Models_

## Catalog CRUD + Import Tasks (`apps/catalog`)

- [x] 2. Implement catalog serializers, CRUD views, and routing
  - [x] 2.1 Create `CategorySerializer` and `ProductSerializer` in `apps/catalog/serializers.py`
    - Field validation; enforce `brand_account`/`outlet` scoping on write
    - _Requirements: 1.1, 1.2, 1.4_
    - _Design: Components and Interfaces -> `apps/catalog` -> `serializers.py`_
  - [x] 2.2 Create `CategoryViewSet` and `ProductViewSet` in `apps/catalog/views.py`
    - DRF `ViewSet`s; `permission_classes=[IsAuthenticated]`
    - `get_queryset()` scoped by `request.brand_account`; products also scoped by `outlet`; product list filterable by `outlet`, `category`, `in_stock`
    - `destroy()` calls `BaseModel.soft_delete()` and returns **204**; deleting a category with children/products surfaces the `PROTECT` violation as **409**
    - _Requirements: 1.3, 1.4, 9.2; Design: API Changes -> Catalog import/CRUD_
  - [x] 2.3 Register router in `apps/catalog/urls.py`
    - `DefaultRouter` for `categories` and `products` (already mounted at `/api/v1/catalog/` in `pulse/urls_v1.py`)
    - _Requirements: 1.4; Design: API Changes -> Catalog import/CRUD_
  - [x] 2.4 Create `CatalogImportService` in `apps/catalog/services.py`
    - Parse CSV/JSON; validate per-row; upsert on `(brand_account, outlet, external_key)`; collect per-row errors (row id + reason) without aborting the batch
    - _Requirements: 2.1, 2.2, 2.4; Design: Components and Interfaces -> `apps/catalog` -> `services.py`_
  - [x] 2.5 Create import endpoint `POST /api/v1/catalog/import/` in `apps/catalog/views.py` + `urls.py`
    - Multipart CSV/JSON upload; validate file/format; enqueue `import_catalog_file`; return **202** with job/run id
    - _Requirements: 2.1, 2.3; Design: API Changes -> Catalog import/CRUD_

## Ingestion Pipeline Tasks (`apps/ai_service`)

- [x] 3. Implement the extract -> embed -> format -> upload -> upsert pipeline components
  - [x] 3.1 Create `CatalogExtractor` in `apps/ai_service/extractor.py`
    - Scoped `Product.objects.filter(brand_account=..., in_stock=True)` (soft-deleted excluded by `objects`); optional `outlet` scope
    - Resolve `category_path()`; flatten `attributes` into both embedding text and metadata; build embedding text `name\n description\n category_path\n <flattened attributes>`
    - Derive deterministic id `f"{brand_uuid}:{outlet_uuid}:{external_key}"`; yield `(id, text, metadata)`
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 5.4, 9.2; Design: Data Flow, Components -> `extractor.py`_
  - [x] 3.2 Create embedding helper in `apps/ai_service/embedder.py`
    - Embed batches via `connection.embedding_model.embed_documents(texts)` (RETRIEVAL_DOCUMENT); process in batches
    - Gate on `connection.vector_store_available()`; when `False`, abort and signal honest failure (do not report empty success)
    - _Requirements: 4.1, 4.2, 4.3; Design: Vector Store / Vertex AI Changes, Components -> `embedder.py`_
  - [x] 3.3 Create `BatchFormatter` in `apps/ai_service/batch_formatter.py`
    - Build JSONL datapoints `{id, embedding, restricts, crowding_tag}`
    - `restricts` (namespace/allow, values cast to strings): `brand_uuid`, `outlet_uuid`, `category_top`, `category_path`, `in_stock`; `crowding_tag = brand_uuid`
    - Shard lines into files of ≤500 MB each
    - _Requirements: 5.1, 5.2, 5.3, 9.1; Design: GCS Staging Layout, Vector ID & Restricts scheme, Components -> `batch_formatter.py`_
  - [x] 3.4 Create GCS uploader in `apps/ai_service/gcs_uploader.py`
    - Use `connection.get_bucket()` (never a new storage client); upload each shard blob to `gs://{GCS_BUCKET}/catalog-ingestion/{brand_uuid or 'all'}/{run_id}/data-{shard}.jsonl`; return the `gs://` staging prefix
    - Abort the run before index update if any shard upload fails (no update against an incomplete prefix)
    - _Requirements: 6.1; Design: GCS Staging Layout, Error Handling, Components -> `gcs_uploader.py`_
  - [x] 3.5 Create `IndexUpdater` in `apps/ai_service/index_updater.py`
    - Build the `aiplatform.MatchingEngineIndex` handle from `VERTEX_INDEX_ID`/`GCP_PROJECT_ID`/`GCP_REGION`, reusing connection ADC — NOTE: `connection.py` does not yet expose the batch index update API, so construct the index handle here from existing settings; do NOT create a new Vertex/ADC init (reuse `apply_adc_guard`/settings)
    - Trigger batch update with `contents_delta_uri` = the staged `gs://` prefix; poll the returned LRO to completion; on LRO error mark failure with the operation error
    - Remove-datapoints by deterministic id for soft-deleted products (use `search_ids_by_prefix` when the full id set is not in memory)
    - Delta selection: `Product.objects.filter(..., updated_at__gt=last_success.finished_at)` from the most recent succeeded `IngestionRun` for the scope
    - _Requirements: 6.2, 6.3, 6.4, 6.5; Design: Vector Store / Vertex AI Changes, Data Flow, Components -> `index_updater.py`_

## Celery Task Tasks (`apps/ai_service/tasks.py`)

- [x] 4. Implement ingestion and import Celery tasks (route to `ai_processing` queue)
  - [x] 4.1 Implement `run_catalog_ingestion(run_id, run_type, brand_account_id=None)` as a `RetryableTask`
    - Orchestrate: mark running (`started_at=now`) -> extract -> embed -> format JSONL -> upload to GCS -> trigger Vertex batch update -> poll LRO -> remove soft-deleted ids -> set `succeeded`/`failed` with counts and `finished_at`
    - Honest failure: on any stage failure or unavailable store set `status=failed` + `error_detail` (from `vector_store.unavailable_reason` or the operation error) and re-raise
    - _Requirements: 4.3, 6.1, 6.2, 6.3, 6.4, 6.5, 8.5, 9.1; Design: Celery Tasks, Error Handling_
  - [x] 4.2 Implement `import_catalog_file(brand_account_id, outlet_id, file_ref, fmt)` as a `RetryableTask`
    - Invoke `CatalogImportService`; per-row create/update on the dedup tuple + per-row error capture
    - _Requirements: 2.2, 2.3, 2.4; Design: Celery Tasks_
  - [x] 4.3 Implement `scheduled_catalog_ingestion()` as a `PeriodicTask`
    - Acquire the cache lock; create a **delta** `IngestionRun`; dispatch `run_catalog_ingestion`
    - _Requirements: 7.1, 7.2; Design: Celery Tasks -> Scheduling_

## API Tasks (`apps/ai_service`)

- [x] 5. Implement ingestion trigger/status API and routing
  - [x] 5.1 Create `IngestionRun` serializer + trigger/status views in `apps/ai_service/views.py`
    - `permission_classes=[IsAuthenticated]`; scope all querysets by `request.brand_account`
    - `POST /api/v1/ai/ingestion/runs/` -> create run scoped to `request.brand_account`, enqueue `run_catalog_ingestion`, return **202**; **503** if `vector_store_available()` is `False`
    - `GET /api/v1/ai/ingestion/runs/{id}/` -> status + counts; **404** cross-brand; **503** if unavailable
    - `GET /api/v1/ai/ingestion/runs/` -> list scoped to `request.brand_account`
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5, 9.2; Design: API Changes -> Ingestion trigger/status, Permissions & Auth_
  - [x] 5.2 Wire `apps/ai_service/urls.py` routes (`ai/ingestion/runs/...`)
    - Already mounted at `/api/v1/ai/`
    - _Requirements: 8.1, 8.2; Design: API Changes -> Ingestion trigger/status_

## Scheduling Tasks

- [x] 6. Register the periodic ingestion schedule
  - [x] 6.1 Register a `django_celery_beat` `DatabaseScheduler` `PeriodicTask` row for `ai_service.tasks.scheduled_catalog_ingestion`
    - Create via a data migration or a management command (preferred over static `CELERY_BEAT_SCHEDULE`)
    - _Requirements: 7.1; Design: Celery Tasks -> Scheduling_

- [x] 7. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

## Verification / Testing Tasks

- [x] 8. Catalog unit tests (`apps/catalog/tests`)
  - [x] 8.1 Test `Category.category_path()` on nested trees and `top_category()` correctness
    - _Requirements: 1.5, 3.2; Design: Testing Strategy_
  - [x] 8.2 Test `Product` model constraints (unique `(brand_account, outlet, external_key)`, defaults)
    - _Requirements: 1.2, 1.3; Design: Testing Strategy_
  - [x] 8.3 Test Category/Product CRUD (create/retrieve/update/delete) with org scoping; **409** on category delete with dependents; soft-delete sets `deleted_at` and is excluded from `objects`
    - Mock Celery (`.delay`/`.apply_async` or eager mode)
    - _Requirements: 1.3, 1.4, 9.2; Design: Testing Strategy_
  - [x] 8.4 Test import create/update dedup on the tuple, per-row error capture, and async dispatch
    - _Requirements: 2.1, 2.2, 2.3, 2.4; Design: Testing Strategy_

- [x] 9. AI service unit / integration tests (`apps/ai_service/tests`)
  - [x] 9.1 Test extractor scoping, embedding text, metadata, and deterministic id (pure logic, no external mocks needed)
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 5.4; Design: Testing Strategy_
  - [x] 9.2 Test embedder gated on `vector_store_available()` (mock `connection.embedding_model.embed_documents`)
    - _Requirements: 4.1, 4.2, 4.3; Design: Testing Strategy_
  - [x] 9.3 Test batch formatter JSONL schema (`id`, `embedding`, `restricts`, `crowding_tag`) and shard-size boundary (rollover at ≤500 MB)
    - _Requirements: 5.1, 5.2, 5.3; Design: Testing Strategy_
  - [x] 9.4 Test GCS URI construction and shard upload (mock `connection.get_bucket`)
    - _Requirements: 6.1; Design: Testing Strategy_
  - [x] 9.5 Test index updater batch update called with correct `contents_delta_uri`, LRO success/failure handling, and remove-datapoints on soft-delete (mock `aiplatform`)
    - _Requirements: 6.2, 6.3, 6.4, 6.5; Design: Testing Strategy_
  - [x] 9.6 Test `run_catalog_ingestion` status transitions and honest failure; mock all Vertex/GCS/Celery
    - _Requirements: 4.3, 6.5, 8.5; Design: Testing Strategy, Error Handling_
  - [x] 9.7 Test ingestion API 202/404/401/503 and org scoping
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5, 9.2; Design: Testing Strategy_

- [x] 10. Property-based tests (Hypothesis, one test per property, ≥100 examples, tagged `# Feature: catalog-batch-ingestion, Property N: ...`)
  - [x] 10.1 Property 1 — category path resolution (`apps/catalog/tests`)
    - **Property 1: Category path resolution** — ancestor-to-leaf joined by ` > ` root-first, leaf last
    - **Validates: Requirements 1.5, 3.2**
  - [x] 10.2 Property 2 — extraction tenant/outlet scoping (`apps/ai_service/tests`)
    - **Property 2: Extraction tenant/outlet scoping** — only in-scope, non-soft-deleted, in-stock products returned
    - **Validates: Requirements 1.4, 3.1, 3.4, 9.2**
  - [x] 10.3 Property 3 — import upsert by dedup tuple (`apps/catalog/tests`)
    - **Property 3: Import upsert by dedup tuple** — matching tuple updates, never duplicates
    - **Validates: Requirements 2.1, 2.4**
  - [x] 10.4 Property 4 — per-row import error isolation (`apps/catalog/tests`)
    - **Property 4: Per-row import error isolation** — valid rows applied, invalid rows recorded, batch not aborted
    - **Validates: Requirements 2.2**
  - [x] 10.5 Property 5 — deterministic idempotent vector id (`apps/ai_service/tests`)
    - **Property 5: Deterministic idempotent vector id** — id is a deterministic function of `(brand_account, outlet, external_key)`
    - **Validates: Requirements 5.4, 6.3**
  - [x] 10.6 Property 6 — restricts always carry tenant scope (`apps/ai_service/tests`)
    - **Property 6: Restricts always carry tenant scope** — `brand_uuid`, `outlet_uuid`, top category, in-stock present; `crowding_tag == brand_uuid`
    - **Validates: Requirements 5.2, 5.3, 9.1**
  - [x] 10.7 Property 7 — delta selection by watermark (`apps/ai_service/tests`)
    - **Property 7: Delta selection by watermark** — delta run selects exactly products with `updated_at > T`
    - **Validates: Requirements 6.4**
  - [x] 10.8 Property 8 — honest failure when store unavailable (`apps/ai_service/tests`)
    - **Property 8: Honest failure when store unavailable** — run marked failed (never succeeded), API returns 503
    - **Validates: Requirements 4.3, 8.5**
  - [x] 10.9 Property 9 — product soft-delete removes from index (`apps/ai_service/tests`)
    - **Property 9: Product soft-delete removes from index** — soft-delete excludes from `objects`/extraction, id scheduled for removal
    - **Validates: Requirements 6.3, 6.4**

- [x] 11. Final checkpoint - Run migrations, checks, and full test suite
  - Run `docker compose exec -T web python manage.py makemigrations catalog ai_service`; `migrate`; `python manage.py check`; `python manage.py test apps.catalog apps.ai_service` (or `pytest`); confirm no diagnostics.

## Verification

- [x] No diagnostics errors
- [x] Organization scoping verified (no cross-brand/outlet leaks)
- [x] Soft delete behavior verified (`.objects` excludes deleted)
- [x] Auth tested (IsAuthenticated; 401/403; 404 cross-brand; 503 unavailable)
- [x] Celery tasks registered and callable
- [x] django-celery-beat schedule entry present
- [x] All tests passing (`python manage.py test apps.catalog apps.ai_service`)

## Notes

- Tasks marked with `*` are optional test sub-tasks and can be skipped for a faster MVP.
- Each task references specific requirement IDs and/or design sections for traceability.
- Checkpoints ensure incremental validation.
- Property tests validate the universal correctness properties from the design; unit/integration tests cover examples, edge cases, and infrastructure-facing (mocked) behavior.
- Reuse `apps/ai_service/connection.py` helpers; do not construct new Vertex/GCS clients. The `MatchingEngineIndex` batch update handle is built in `index_updater.py` from existing settings because `connection.py` does not yet expose that API.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "1.2"] },
    { "id": 1, "tasks": ["1.3", "1.4"] },
    { "id": 2, "tasks": ["2.1", "3.1", "3.3", "3.4"] },
    { "id": 3, "tasks": ["2.2", "2.4", "3.2", "3.5"] },
    { "id": 4, "tasks": ["2.3", "2.5", "4.2"] },
    { "id": 5, "tasks": ["4.1", "4.3"] },
    { "id": 6, "tasks": ["5.1"] },
    { "id": 7, "tasks": ["5.2", "6.1"] },
    { "id": 8, "tasks": ["8.1", "8.2", "8.3", "8.4", "9.1", "9.2", "9.3", "9.4", "9.5", "9.6", "9.7"] },
    { "id": 9, "tasks": ["10.1", "10.2", "10.3", "10.4", "10.5", "10.6", "10.7", "10.8", "10.9"] }
  ]
}
```
