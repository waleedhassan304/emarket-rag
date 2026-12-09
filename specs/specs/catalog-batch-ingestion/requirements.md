# Requirements Document

**Spec ID:** catalog-batch-ingestion
**Date:** 2026-08-30
**Status:** Draft

## Introduction

This feature introduces a batch ingestion pipeline that indexes the Pulse product catalog into the shared Google Vertex AI Vector Search store via GCS-staged JSONL batch updates. It maintains per-brand category trees and attaches `brand_uuid` and `outlet_uuid` restricts to every indexed vector so retrieval stays tenant- and outlet-isolated. The pipeline extracts catalog data, embeds it, formats and stages it in GCS, and upserts it into the Vertex index, with runs schedulable and triggerable through a status API.

## Summary

This feature adds a batch ingestion pipeline that indexes the Pulse product catalog into the existing Google Vertex AI Vector Search store wired in `apps/ai_service/connection.py`. It introduces new Django catalog models (a `Product` model and a self-referencing `Category` tree), supports both extraction from those DB models and CSV/JSON bulk import, and runs a full end-to-end pipeline: extract -> embed (Vertex `text-embedding-005`) -> JSONL batch format -> GCS staging upload -> Vertex index upsert. Runs are scheduled via `django-celery-beat` and can be triggered/polled through a status API. Every indexed vector carries `brand_uuid` and `outlet_uuid` as Vertex restricts so retrieval stays tenant/outlet-scoped. This mirrors the reference project's batch document-ingestion pipeline but ingests product catalog data instead of PDFs.

## Affected Services

- **apps/ai_service** — hosts the ingestion pipeline: extractor, embedder, batch formatter, GCS uploader, index updater, `IngestionRun` model, Celery tasks, and trigger/status API. Reads catalog data from `apps/catalog`. Celery tasks route to the `ai_processing` queue via existing `CELERY_TASK_ROUTES` (`ai_service.tasks.*`).
- **apps/catalog** — hosts the new domain models (`Category`, `Product`), full CRUD, and CSV/JSON bulk import, mounted at `/api/v1/catalog/`.
- **apps/identity** — read-only FK source for `BrandAccount` and `Outlet`. No changes to identity models.

## Glossary

- **Ingestion_Pipeline**: The end-to-end system that extracts catalog data, embeds it, formats it, stages it in GCS, and upserts it into the Vertex index.
- **Extractor**: The component that reads active, non-soft-deleted `Product` records and resolves category paths and attributes into embeddable text and metadata.
- **Embedder**: The component that produces embeddings via the Vertex `text-embedding-005` model using `RETRIEVAL_DOCUMENT` task type.
- **Batch_Formatter**: The component that produces JSONL records with `id`, `embedding`, `restricts`, and `crowding_tag`.
- **Index_Updater**: The component that uploads staged JSONL to GCS and upserts vectors into the Vertex index.
- **Ingestion_Run**: A single tracked execution of the pipeline with a status lifecycle.
- **Status_API**: The authenticated endpoint set that triggers an Ingestion_Run and polls its status.
- **brand_uuid**: `BrandAccount.id` (UUID); used as a Vertex restrict for tenant scoping.
- **outlet_uuid**: `Outlet.id` (UUID); used as a Vertex restrict for outlet scoping.
- **Category_Path**: The readable ancestor-to-leaf category string, e.g. `Shoes > Sneakers`.
- **Restricts**: Vertex Vector Search metadata filters attached to each indexed vector.

## Data Model

- **Category** (extends `apps.core.models.BaseModel`): self-referencing tree with a nullable `parent` FK to itself (`on_delete=PROTECT` for non-leaf integrity), enabling arbitrary depth (e.g. Coffee -> Americano/Latte; Shoes -> Oxford/Sneakers). Scoped by `brand_account` FK. Carries `name` and a derived/resolvable `Category_Path`.
- **Product** (extends `apps.core.models.BaseModel`): FK `brand_account` -> `identity.BrandAccount`, FK `outlet` -> `identity.Outlet`, FK `category` -> `Category`. Fields include `name`, `description`, `external_key` (import/dedup key), `in_stock` (boolean), and `attributes` (`JSONField`) for free-form type-like traits (e.g. `{"material": "genuine leather"}`).
- **IngestionRun** (extends `apps.core.models.BaseModel`): tracks a pipeline execution with `brand_account` scope, `status` (choices: `pending`, `running`, `succeeded`, `failed`), counts (extracted/embedded/upserted/removed/errors), `error_detail`, and timestamps from `BaseModel`.
- Dedup key for imports and vector IDs: the tuple `(brand_account, outlet, external_key)`.
- All new models use `BaseModel` managers: `objects` (excludes soft-deleted), `all_objects` (includes soft-deleted).

## Configuration

- Reads existing Django settings via `apps/ai_service/connection.py`: `GCP_PROJECT_ID`, `GCP_REGION`, `VERTEX_INDEX_ID`, `VERTEX_INDEX_ENDPOINT_ID`, `VERTEX_DEPLOYED_INDEX_ID`, `VERTEX_EMBEDDING_MODEL` (`text-embedding-005`), `GCS_BUCKET`.
- GCS staging path for JSONL batches lives under the configured `GCS_BUCKET`.
- Celery beat schedule entry (via `django_celery_beat` `DatabaseScheduler`) drives periodic ingestion; tasks route to the `ai_processing` queue and extend `apps.core.tasks_base.RetryableTask`.
- Availability is gated on `connection.vector_store_available()`; when `False`, the pipeline fails honestly rather than reporting empty success.

## User Stories

- As a brand owner, I want my product catalog indexed into the vector store, so that my products become discoverable through search/recommendation.
- As an operator, I want to schedule and monitor batch ingestion runs and trigger a manual re-index, so that I can keep the index fresh and diagnose failures.
- As a developer, I want a reusable extract -> embed -> upsert pipeline, so that I can index catalog data consistently without rebuilding integration logic.

## Requirements

### Requirement 1: Catalog Models

**User Story:** As a brand owner, I want structured catalog models for products and categories, so that my inventory can be organized and indexed.

#### Acceptance Criteria

1. THE Ingestion_Pipeline SHALL define a `Category` model that extends `BaseModel` and has a nullable self-referencing `parent` foreign key supporting arbitrary depth.
2. THE Ingestion_Pipeline SHALL define a `Product` model that extends `BaseModel` with a foreign key to `BrandAccount`, a foreign key to `Outlet`, a foreign key to `Category`, and an `attributes` JSONField for free-form traits.
3. WHEN a `Category` or `Product` is queried through the `objects` manager, THE Ingestion_Pipeline SHALL exclude soft-deleted records.
4. WHERE a query filters by brand or outlet, THE Ingestion_Pipeline SHALL scope `Product` and `Category` records to the requested `brand_account` and `outlet` so that no cross-brand or cross-outlet records are returned.
5. THE Ingestion_Pipeline SHALL resolve a `Category` to a readable Category_Path string joining ancestors to the leaf with ` > `.

### Requirement 2: CSV/JSON Bulk Import

**User Story:** As an operator, I want to bulk import catalog records from CSV or JSON, so that I can populate and update the catalog without manual entry.

#### Acceptance Criteria

1. WHEN a valid CSV or JSON import row is processed, THE Ingestion_Pipeline SHALL create a new catalog record or update the existing record matching the `(brand_account, outlet, external_key)` tuple.
2. IF an import row is invalid, THEN THE Ingestion_Pipeline SHALL reject that row, record a per-row error with the row identifier and reason, and continue processing remaining rows.
3. WHEN an import is requested, THE Ingestion_Pipeline SHALL run the import asynchronously as a Celery task on the `ai_processing` queue.
4. WHEN an import row matches an existing `(brand_account, outlet, external_key)` record, THE Ingestion_Pipeline SHALL update that record rather than create a duplicate.

### Requirement 3: Catalog Extraction

**User Story:** As a developer, I want an extractor that turns catalog records into embeddable text and metadata, so that products can be embedded consistently.

#### Acceptance Criteria

1. WHEN extraction runs, THE Extractor SHALL select only `Product` records that are in stock and not soft-deleted.
2. WHEN extracting a `Product`, THE Extractor SHALL resolve its category to a readable Category_Path string (e.g. `Shoes > Sneakers`).
3. WHEN extracting a `Product`, THE Extractor SHALL flatten the `attributes` JSONField into both the embedding text and the record metadata.
4. WHERE extraction is scoped to a brand or outlet, THE Extractor SHALL return only records belonging to that `brand_account` and `outlet`.

### Requirement 4: Embedding Generation

**User Story:** As a developer, I want catalog text embedded via Vertex, so that products can be indexed for vector retrieval.

#### Acceptance Criteria

1. WHEN embedding extracted products, THE Embedder SHALL generate embeddings using the Vertex `text-embedding-005` model with the `RETRIEVAL_DOCUMENT` task type.
2. WHEN embedding a set of products, THE Embedder SHALL process the products in batches.
3. IF `vector_store_available()` returns `False`, THEN THE Embedder SHALL abort embedding and mark the Ingestion_Run as failed with an honest reason rather than reporting empty success.

### Requirement 5: JSONL Batch Formatting

**User Story:** As a developer, I want vectors formatted into Vertex batch JSONL, so that they can be staged and upserted.

#### Acceptance Criteria

1. WHEN formatting an embedded product, THE Batch_Formatter SHALL produce a JSONL record containing `id`, `embedding`, `restricts`, and `crowding_tag`.
2. WHEN building `restricts` for a product, THE Batch_Formatter SHALL include `brand_uuid` (`BrandAccount.id`), `outlet_uuid` (`Outlet.id`), the top-level category, and in-stock status.
3. WHEN building a JSONL record, THE Batch_Formatter SHALL set `crowding_tag` to the product's `brand_uuid`.
4. WHEN assigning a vector `id`, THE Batch_Formatter SHALL derive it deterministically from the `(brand_account, outlet, external_key)` tuple.

### Requirement 6: GCS Staging and Vertex Upsert

**User Story:** As an operator, I want formatted batches staged and upserted into the Vertex index, so that the catalog becomes searchable.

#### Acceptance Criteria

1. WHEN a batch is formatted, THE Index_Updater SHALL upload the JSONL file to the configured GCS staging path.
2. WHEN a staged batch is available, THE Index_Updater SHALL upsert its vectors into the Vertex index.
3. WHEN the same product is upserted more than once with unchanged content, THE Index_Updater SHALL produce the same vector `id` so the upsert is idempotent.
4. WHEN an ingestion run is delta-scoped, THE Index_Updater SHALL select only products whose `updated_at` is newer than the last successful Ingestion_Run.
5. WHEN a `Product` is soft-deleted, THE Index_Updater SHALL remove its vector from the Vertex index.

### Requirement 7: Scheduling and Manual Trigger

**User Story:** As an operator, I want scheduled and on-demand ingestion, so that the index stays current and can be refreshed when needed.

#### Acceptance Criteria

1. THE Ingestion_Pipeline SHALL register a `django-celery-beat` schedule entry that starts an Ingestion_Run periodically.
2. WHEN an operator requests a manual trigger, THE Ingestion_Pipeline SHALL enqueue an Ingestion_Run as a Celery task on the `ai_processing` queue.

### Requirement 8: Trigger and Status API

**User Story:** As an operator, I want to trigger and poll ingestion runs through an API, so that I can control and observe indexing.

#### Acceptance Criteria

1. WHEN an authenticated operator sends a POST to trigger ingestion, THE Status_API SHALL create an Ingestion_Run and respond with the run identifier and HTTP 202.
2. WHEN an authenticated operator sends a GET for a run, THE Status_API SHALL return that run's status and counts.
3. IF an unauthenticated request is made to the Status_API, THEN THE Status_API SHALL reject the request.
4. WHERE a request queries or triggers runs, THE Status_API SHALL scope Ingestion_Run records to the requester's `brand_account` so that no cross-brand run data is returned.
5. IF `vector_store_available()` returns `False` when a run is triggered or polled, THEN THE Status_API SHALL respond with HTTP 503 and an honest unavailable reason.

### Requirement 9: Tenancy and Data Safety

**User Story:** As a platform owner, I want strict tenant isolation and no consumer PII in vectors, so that catalog indexing is safe and compliant.

#### Acceptance Criteria

1. THE Ingestion_Pipeline SHALL attach `brand_uuid` and `outlet_uuid` as Vertex restricts on every indexed product vector.
2. WHERE any pipeline stage reads or writes catalog data, THE Ingestion_Pipeline SHALL scope records by `brand_account` and `outlet` so that no cross-brand or cross-outlet data is leaked.
3. THE Ingestion_Pipeline SHALL index catalog data only and SHALL exclude consumer personally identifiable information from embeddings and metadata.

## Scope

### In Scope

- New catalog models (`Product`, self-referencing `Category`, `IngestionRun`) and their migrations
- CSV/JSON bulk import (create/update, per-row error reporting, async via Celery)
- Extractor (active non-soft-deleted products, category path resolution, attribute flattening)
- Embedder (Vertex `text-embedding-005`, batched, `RETRIEVAL_DOCUMENT`)
- Batch formatter (JSONL with id, embedding, restricts, crowding_tag)
- GCS staging upload
- Vertex index upsert (idempotent, delta via `updated_at`, removal on soft-delete)
- Celery beat schedule and manual trigger
- Trigger/status API (POST to trigger, GET to poll) with auth and org scoping
- Automated tests

### Out of Scope

- Retrieval/recommendation endpoints (consumer-facing search)
- Re-ranking
- Offer integration
- Terraform/infrastructure provisioning of the Vertex index (assumed already provisioned on `sandbox-dev`)
- Any consumer PII extraction

## Dependencies

- `apps/ai_service` connection layer (`sandbox-dev` spec) — `embedding_model`, `vector_store`, `vector_store_available()`, `search_ids_by_prefix`, `get_storage_client()`, `get_bucket()`
- Provisioned Vertex index/endpoint and GCS bucket
- `google-cloud-aiplatform`, `langchain-google-vertexai`, `google-cloud-storage`, `google-cloud-datastore` (already in `requirements.txt`)
- `django-celery-beat` (`DatabaseScheduler`)
- Redis broker for Celery
- `apps.identity.models.BrandAccount` and `apps.identity.models.Outlet` (read-only FK source)
- `apps.core.models.BaseModel` and `apps.core.tasks_base.RetryableTask`

## References

- Reference batch pipeline (SANDBOX-INFINITI baserag `rag_processing`/batch)
- #[[file:docs/wbs/rag-recommendation-pipeline-wbs.md]]
- #[[file:apps/ai_service/connection.py]]
- #[[file:apps/identity/models.py]]
