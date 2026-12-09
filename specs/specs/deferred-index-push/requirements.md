# Requirements Document

**Spec ID:** deferred-index-push
**Date:** 2026-09-01
**Status:** Draft

## Introduction

This feature splits the catalog ingestion pipeline into two independently
triggerable phases.

The **stage phase** (`run_catalog_ingestion` for Path A, `batch_embed_and_ingest`
for Path B) embeds records and writes a self-contained JSONL artifact to GCS
only. It no longer pushes to the Vertex Vector Search index or writes to
Datastore, and it no longer depends on the vector store being available.

A new **index-push phase** — a new Celery task plus a new API endpoint — is
triggered on demand for a specific staged run. It reads the staged GCS artifact,
pushes embeddings into the Vector Search index, writes full metadata documents
into Datastore for retrieval (the Infiniti `add_texts`-style document write), and
runs delete-sync so both the index and Datastore reflect newly added and
soft-deleted products in the same push. This gives operators explicit control
over when index writes happen, fully decoupled from staging.

Affected apps: `ai_service` (tasks, views, urls, serializers, gcs_uploader,
batch_formatter, index_updater); `catalog` and `identity` are read-only sources
for metadata.

## Glossary

- **Stage phase**: embed records and upload self-contained JSONL to GCS; no
  index or Datastore write.
- **Index-push phase**: the deferred, on-demand step that writes the staged data
  into the Vector Search index and Datastore and runs delete-sync.
- **Path A**: `run_catalog_ingestion` — the full/delta catalog pipeline.
- **Path B**: `batch_embed_and_ingest` — the brand-portal / batch API path.
- **Datastore document**: a `page_content` + `metadata` record written via the
  langchain store, keyed by the deterministic vector id, used for retrieval.
- **Delete-sync**: reconciling soft-deleted products by removing their vectors
  and Datastore documents while adding new ones during an index push.
- **Self-contained artifact**: staged JSONL where each datapoint carries `id`,
  `embedding`, `page_content` text, Vertex `restricts`, and full `metadata`.

## Requirements

### Requirement 1: Stage phase stops at GCS (Path A)

**User Story:** As an operator, I want Path A to stop at GCS so embedding never
blocks on an unreachable Vector Search index.

#### Acceptance Criteria

1. WHEN `run_catalog_ingestion` runs THEN it SHALL NOT call
   `IndexUpdater.batch_update()`.
2. WHEN `run_catalog_ingestion` runs THEN it SHALL NOT call
   `remove_soft_deleted()` (removal moves to the index-push phase).
3. WHEN embedding and formatting complete THEN the task SHALL upload shards to
   GCS and record `staging_uri` on the `IngestionRun`.
4. WHEN GCS upload completes THEN the run SHALL be marked `succeeded` with
   `extracted_count`, `embedded_count`, and `staging_uri` set, and no index or
   Datastore write SHALL have occurred.

### Requirement 2: Stage phase gates on embedding only

**User Story:** As an operator, I want staging to depend only on the embedding
model so index outages do not block staging.

#### Acceptance Criteria

1. WHEN the stage phase checks availability THEN it SHALL call
   `embedding_available()` and SHALL NOT call `vector_store_available()`.
2. IF `embedding_available()` is `False` THEN the stage phase SHALL fail
   honestly with the embedding model's `unavailable_reason` and SHALL NOT write
   to GCS.
3. WHEN `embedding_available()` is `True` and the vector store is a dummy THEN
   staging SHALL still succeed and upload to GCS.

### Requirement 3: Self-contained staged GCS artifact

**User Story:** As the index-push phase, I want the staged artifact to contain
everything I need so the push is independent of the source database.

#### Acceptance Criteria

1. WHEN the stage phase formats a datapoint THEN each JSONL line SHALL include
   `id`, `embedding`, and the Vertex `restricts`.
2. WHEN the stage phase formats a datapoint THEN each JSONL line SHALL also
   include the `page_content` text and a full `metadata` object.
3. WHEN Path B stages generic items THEN the same self-contained line shape
   SHALL be produced from the item's `id`, `text`, and `metadata`.
4. WHEN the index-push phase later reads the artifact THEN it SHALL be able to
   reconstruct the Datastore document (page_content + metadata) without querying
   the catalog database.

### Requirement 4: Metadata contract (all necessary metadata)

**User Story:** As a retrieval consumer, I want full product metadata in
Datastore so search results resolve to rich records.

#### Acceptance Criteria

1. WHEN Path A builds a record THEN metadata SHALL include brand fields
   `brand_uuid`, `brand_name`, `brand_slug`.
2. WHEN Path A builds a record THEN metadata SHALL include outlet fields
   `outlet_uuid`, `outlet_name`, `outlet_phone`, `outlet_address`,
   `outlet_operating_hours`, `outlet_tax_id`, `outlet_registration_id`.
3. WHEN Path A builds a record THEN metadata SHALL include category fields
   `category_top`, `category_path`, `category_name`, and the subcategory chain.
4. WHEN Path A builds a record THEN metadata SHALL include product fields
   `external_key`, `name`, `description`, `in_stock`, `updated_at`, and flattened
   free-form `attributes` namespaced as `attr_*`.
5. WHEN metadata is assembled THEN it SHALL NOT include consumer PII; only
   brand/outlet/product catalog data.
6. WHEN an optional source field is null/blank THEN metadata SHALL include a safe
   empty value rather than omitting or failing.

### Requirement 5: Index-push Celery task writes index + Datastore

**User Story:** As an operator, I want a deferred task that pushes a staged run
into the index and Datastore on demand.

#### Acceptance Criteria

1. WHEN the index-push task runs for a `run_id` THEN it SHALL read that run's
   staged GCS artifact.
2. WHEN the artifact is read THEN the task SHALL push the embeddings into the
   Vertex Vector Search index.
3. WHEN the artifact is read THEN the task SHALL write metadata documents
   (page_content + metadata) into Datastore keyed by the same deterministic
   vector id.
4. WHEN the push completes THEN the task SHALL record upserted/removed counts and
   status on the `IngestionRun`.
5. IF `vector_store_available()` is `False` THEN the index-push task SHALL fail
   honestly with the store's `unavailable_reason` and SHALL NOT partially write.
6. WHEN the push fails at any stage THEN the run SHALL be marked `failed` with an
   honest `error_detail` and the exception SHALL be re-raised for retry/DLQ.

### Requirement 6: Delete-sync during index push

**User Story:** As an operator, I want deletions reconciled during the push so
both stores stay consistent.

#### Acceptance Criteria

1. WHEN the index-push task runs THEN it SHALL remove soft-deleted products'
   vectors from the Vector Search index for the run's scope.
2. WHEN the index-push task runs THEN it SHALL remove the corresponding
   soft-deleted products' documents from Datastore for the run's scope.
3. WHEN the index-push task runs THEN newly added products SHALL be added to both
   the index and Datastore.
4. WHEN delete-sync completes THEN the removed count SHALL be recorded on the
   `IngestionRun`.

### Requirement 7: Index-push API endpoint

**User Story:** As an operator, I want an endpoint to trigger the index push for
a staged run.

#### Acceptance Criteria

1. WHEN a client POSTs to the new index-push endpoint with a `run_id` THEN the
   endpoint SHALL enqueue the index-push task and return HTTP 202 with a task id
   and run status.
2. WHEN the endpoint is called THEN it SHALL be `IsAuthenticated` and brand-scoped
   so a caller cannot push another brand's run (cross-brand SHALL 404).
3. IF the target run is not in a pushable state (e.g. not `succeeded` staging or
   missing `staging_uri`) THEN the endpoint SHALL return a 4xx with a clear reason.
4. IF `vector_store_available()` is `False` THEN the endpoint SHALL return HTTP
   503 with the store's honest reason.
5. WHEN the push is enqueued THEN the existing run status endpoints SHALL be able
   to report its progress and outcome.

### Requirement 8: Testing and verification

**User Story:** As a maintainer, I want tests proving staging and pushing behave
correctly and honestly.

#### Acceptance Criteria

1. WHEN Path A staging is tested THEN tests SHALL assert no index/Datastore write
   occurs and `staging_uri` is set, with all Vertex/GCS mocked.
2. WHEN the metadata contract is tested THEN tests SHALL assert every required
   brand/outlet/category/product field is present in the staged metadata.
3. WHEN the index-push task is tested THEN tests SHALL assert index push,
   Datastore document write, and delete-sync each occur, and that an unavailable
   store fails honestly without partial writes.
4. WHEN the index-push endpoint is tested THEN tests SHALL assert 202 on success,
   brand scoping/404, 4xx on non-pushable runs, and 503 when the store is down.
5. WHEN the suite runs THEN zero real network calls SHALL occur (all Vertex/GCS/
   Datastore mocked).
