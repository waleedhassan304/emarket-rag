# Implementation Plan: Deferred Index Push

**Spec ID:** deferred-index-push
**Date:** 2026-09-01
**Status:** Not Started

## Overview

This plan splits the catalog ingestion pipeline into a stage phase (embed +
upload self-contained JSONL to GCS) and a new index-push phase (read staged
artifact, push to Vertex index, write Datastore documents, run delete-sync). All
changes are confined to `apps/ai_service`; `apps/catalog` and `apps/identity`
remain read-only metadata sources. No schema change — `IngestionRun` already
carries every needed field. Each task builds on the prior one and ends wired into
the pipeline, with property tests (Hypothesis) and example/integration tests
covering the 14 correctness properties and endpoint/task interactions.

Implementation language: **Python** (Django / DRF / Celery), per the design.

## Tasks

- [x] 1. Extend the metadata contract and page_content in the extractor
  - [x] 1.1 Emit the full metadata contract in `CatalogExtractor._build_record`
    - In #[[file:apps/ai_service/extractor.py]] extend `_build_record(product)` to assemble the full `metadata` object: brand fields (`brand_uuid`, `brand_name`, `brand_slug`), outlet fields (`outlet_uuid`, `outlet_name`, `outlet_phone`, `outlet_address`, `outlet_operating_hours`, `outlet_tax_id`, `outlet_registration_id`), category fields (`category_top`, `category_path`, `category_name`, subcategory chain), and product fields (`external_key`, `name`, `description`, `in_stock`, `updated_at` as ISO-8601)
    - Flatten free-form `Product.attributes` into namespaced `attr_*` keys
    - Substitute safe empty values (`""` for strings, `{}`/`[]` for structured) for null/blank optional fields; never omit a required key and never raise
    - Ensure no consumer PII is included — only brand/outlet/category/product catalog data
    - Keep `select_related("category", "outlet", "brand_account")` so no extra per-product query is added; expose the `text` value as the `page_content` in the returned `(vector_id, text, metadata)` tuple
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6_

  - [ ]* 1.2 Write property test for metadata contract completeness
    - **Property 7: Metadata contract completeness**
    - For any product, staged metadata contains every required brand/outlet/category/product key plus one `attr_{k}` per attribute key
    - Tag: `# Feature: deferred-index-push, Property 7: Metadata contract completeness`
    - _Requirements: 4.1, 4.2, 4.3, 4.4_

  - [ ]* 1.3 Write property test for consumer-PII exclusion
    - **Property 8: Metadata excludes consumer PII**
    - For any product, every metadata key belongs to the allowed catalog contract set (brand/outlet/category/product + `attr_*`)
    - Tag: `# Feature: deferred-index-push, Property 8: Metadata excludes consumer PII`
    - _Requirements: 4.5_

  - [ ]* 1.4 Write property test for safe empty values on null/blank fields
    - **Property 9: Safe empty values for null or blank optional fields**
    - For any product with any subset of optional fields null/blank, building metadata never raises and every required key is present with a safe empty value
    - Tag: `# Feature: deferred-index-push, Property 9: Safe empty values for null or blank optional fields`
    - _Requirements: 4.6_

- [x] 2. Widen the staged JSONL line to be self-contained
  - [x] 2.1 Extend `BatchFormatter` to carry `page_content` and `metadata`
    - In #[[file:apps/ai_service/batch_formatter.py]] extend `build_datapoint` / `format_line` so each JSONL line carries the existing `id`, `embedding`, `restricts`, `crowding_tag` plus `page_content` and the full `metadata` object
    - Update `shard()` input tuple contract from `(vector_id, embedding, metadata)` to `(vector_id, embedding, page_content, metadata)`
    - Verify the emitted line is valid JSON and that `page_content`/`metadata` equal the inputs
    - _Requirements: 3.1, 3.2, 3.3_

  - [ ]* 2.2 Write property test for the self-contained line shape
    - **Property 5: Self-contained JSONL line shape across paths**
    - For any datapoint (Path A products or Path B generic items), the formatted line is valid JSON with `id`, `embedding`, `restricts`, `page_content`, and a `metadata` object matching inputs
    - Tag: `# Feature: deferred-index-push, Property 5: Self-contained JSONL line shape across paths`
    - _Requirements: 3.1, 3.2, 3.3_

- [x] 3. Add the artifact reader / round-trip reconstruction
  - [x] 3.1 Implement staged-artifact line parsing that reconstructs the Datastore document
    - Add reader logic (in #[[file:apps/ai_service/index_updater.py]] or a helper used by the push task) that parses a staged JSONL line into `(id, embedding, restricts, page_content, metadata)` and reconstructs the `(page_content, metadata)` Datastore document without querying the catalog DB
    - _Requirements: 3.4_

  - [ ]* 3.2 Write property test for artifact round-trip
    - **Property 6: Artifact round-trip reconstructs the Datastore document**
    - For any datapoint, format it into a line then parse it back to recover an identical `(page_content, metadata)` pair with no catalog DB access
    - Tag: `# Feature: deferred-index-push, Property 6: Artifact round-trip reconstructs the Datastore document`
    - _Requirements: 3.4_

- [x] 4. Extend `IndexUpdater` with Datastore document operations
  - [x] 4.1 Implement `write_documents(documents)` and `remove_documents(ids)`
    - In #[[file:apps/ai_service/index_updater.py]] add `write_documents(documents)` that writes `page_content` + `metadata` docs into Datastore keyed by the deterministic vector id via `connection.vector_store.document_storage` (Infiniti `add_texts`-style write); no new client
    - Add `remove_documents(ids)` that removes Datastore docs for soft-deleted ids in the run's scope
    - Keep `batch_update(contents_delta_uri)` and `remove_soft_deleted()` intact for reuse in the push; pair `remove_soft_deleted()` with `remove_documents()` for two-store delete-sync
    - _Requirements: 5.3, 6.1, 6.2, 6.3_

  - [ ]* 4.2 Write property test for Datastore document write keying
    - **Property 10: Push writes Datastore documents keyed by deterministic id**
    - For any staged artifact, exactly one Datastore document is written per line, keyed by the line's `id`, with `page_content`/`metadata` equal to the line's values
    - Tag: `# Feature: deferred-index-push, Property 10: Push writes Datastore documents keyed by deterministic id`
    - _Requirements: 5.3_

- [x] 5. Convert Path A staging to stop at GCS
  - [x] 5.1 Modify `run_catalog_ingestion` to be index-free and embedding-gated
    - In #[[file:apps/ai_service/tasks.py]] remove the `vector_store_available()` gate, the `updater.batch_update(...)` call, and the `remove_soft_deleted()` call
    - Gate on `embedding_available()` only; if `False`, mark the run `failed` with `error_detail` from the embedding model's `unavailable_reason` and do not upload to GCS
    - Upload shards to GCS, record `staging_uri`, and mark the run `succeeded` with `extracted_count` and `embedded_count` set; ensure no index/Datastore write occurs
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 2.1, 2.2, 2.3_

  - [x] 5.2 Verify Path B (`batch_embed_and_ingest`) stays index-free with the wider line
    - In #[[file:apps/ai_service/tasks.py]] confirm `batch_embed_and_ingest` records `staging_uri`, performs no index/Datastore write, and produces the same self-contained line shape from each item's `id`, `text` (-> `page_content`), and `metadata` through `BatchFormatter`
    - _Requirements: 3.3, 1.1, 1.2_

  - [ ]* 5.3 Write property test for no-mutation staging
    - **Property 1: Staging performs no index or Datastore mutation**
    - For any set of Path A products or Path B items, staging never invokes `batch_update()`, `remove_soft_deleted()`, the Datastore write, or any index remove
    - Tag: `# Feature: deferred-index-push, Property 1: Staging performs no index or Datastore mutation`
    - _Requirements: 1.1, 1.2, 1.4_

  - [ ]* 5.4 Write property test for staging success/counts/staging_uri
    - **Property 2: Staging records success, counts, and staging_uri**
    - For any products producing a non-empty embedded batch, a successful stage ends `succeeded` with `extracted_count`/`embedded_count` matching and `staging_uri` set to the uploader's prefix
    - Tag: `# Feature: deferred-index-push, Property 2: Staging records success, counts, and staging_uri`
    - _Requirements: 1.3, 1.4_

  - [ ]* 5.5 Write property test for the embedding-only gate call
    - **Property 3: Staging consults only the embedding gate**
    - For any stage run, the availability check calls `embedding_available()` and does not call `vector_store_available()`
    - Tag: `# Feature: deferred-index-push, Property 3: Staging consults only the embedding gate`
    - _Requirements: 2.1_

  - [ ]* 5.6 Write property test for gate outcome following embedding availability
    - **Property 4: Staging gate outcome follows embedding availability alone**
    - For any stage run, `embedding_available()==False` fails with the embedding `unavailable_reason` and no upload; `True` succeeds and uploads even with a dummy vector store
    - Tag: `# Feature: deferred-index-push, Property 4: Staging gate outcome follows embedding availability alone`
    - _Requirements: 2.2, 2.3_

- [ ] 6. Checkpoint - stage phase complete
  - Ensure all tests pass, ask the user if questions arise.

- [x] 7. Implement the `push_staged_run` index-push Celery task
  - [x] 7.1 Implement `push_staged_run` as a `RetryableTask`
    - In #[[file:apps/ai_service/tasks.py]] add `push_staged_run(run_id)` extending `RetryableTask` (#[[file:apps/core/tasks_base.py]]): read the staged artifact from `run.staging_uri`, gate on `vector_store_available()` (if `False`, mark `failed` with the store's `unavailable_reason`, no partial write), push embeddings via `IndexUpdater.batch_update(staging_uri)`, write Datastore documents via `write_documents(...)`
    - Run delete-sync: `remove_soft_deleted()` (index) + `remove_documents(...)` (Datastore) for the run's scope, and add newly staged datapoints to both stores
    - Record `upserted_count` and `removed_count`, set `status`; on any stage failure mark `failed` with an honest `error_detail` and re-raise so `RetryableTask` handles retry/DLQ
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 6.1, 6.2, 6.3, 6.4_

  - [ ]* 7.2 Write property test for push counts and status
    - **Property 11: Push records upserted and removed counts and status**
    - For any staged artifact and any soft-deleted ids in scope, a successful push ends with `upserted_count`/`removed_count` matching and `status == succeeded`
    - Tag: `# Feature: deferred-index-push, Property 11: Push records upserted and removed counts and status`
    - _Requirements: 5.4, 6.4_

  - [ ]* 7.3 Write property test for honest failure with no partial write
    - **Property 12: Push fails honestly with no partial write when the store is down**
    - For any push, `vector_store_available()==False` marks `failed` with the store's `unavailable_reason` and performs no index or Datastore write
    - Tag: `# Feature: deferred-index-push, Property 12: Push fails honestly with no partial write when the store is down`
    - _Requirements: 5.5_

  - [ ]* 7.4 Write property test for failure-at-any-stage marks failed and re-raises
    - **Property 13: Push failure at any stage marks failed and re-raises**
    - For any push where artifact read, index push, document write, or delete-sync raises, the run is marked `failed` with the real reason and the exception re-raises
    - Tag: `# Feature: deferred-index-push, Property 13: Push failure at any stage marks failed and re-raises`
    - _Requirements: 5.6_

  - [ ]* 7.5 Write property test for delete-sync reconciling both stores
    - **Property 14: Delete-sync reconciles both stores in one push**
    - For any push over a scope, soft-deleted ids are removed from both the index and Datastore and newly staged datapoints added to both, within one push
    - Tag: `# Feature: deferred-index-push, Property 14: Delete-sync reconciles both stores in one push`
    - _Requirements: 6.1, 6.2, 6.3_

- [x] 8. Add the index-push request serializer
  - [x] 8.1 Implement `IndexPushRequestSerializer`
    - In #[[file:apps/ai_service/serializers.py]] add `IndexPushRequestSerializer` validating `run_id` (UUID); all other push inputs are resolved server-side. Leave `IngestionRunSerializer` unchanged (already surfaces `upserted_count`, `removed_count`, `status`, `error_detail`, `staging_uri`)
    - _Requirements: 7.1, 7.5_

  - [ ]* 8.2 Write unit tests for the serializer
    - Test valid UUID passes and malformed/missing `run_id` is rejected
    - _Requirements: 7.1_

- [x] 9. Add the index-push API endpoint and route
  - [x] 9.1 Implement `IndexPushAPIView` and wire the URL
    - In #[[file:apps/ai_service/views.py]] add `IndexPushAPIView`: `IsAuthenticated`, brand-scoped, `POST /ai/ingestion/runs/{id}/push/`. Resolve the run scoped to the caller's brand (cross-brand returns 404). Validate pushable state (`status == succeeded and staging_uri != ""`), returning a clear 4xx otherwise. Return 503 with the store's honest reason when `vector_store_available()` is `False`. On success enqueue `push_staged_run` and return 202 with the task id and run status
    - Add the route in #[[file:apps/ai_service/urls.py]]
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5_

  - [ ]* 9.2 Write endpoint example/integration tests
    - Assert 202 with `task_id` + run status on a pushable run; 401/403 unauthenticated; 404 cross-brand; 4xx on non-pushable run; 503 when the store is down; run status endpoints report progress after enqueue (mock Vertex/GCS/Datastore, assert on `.delay`)
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5, 8.4_

- [ ] 10. Add example/integration tests for stage and push interactions
  - [ ]* 10.1 Write Path A stage interaction test
    - Assert no index/Datastore write occurs, `staging_uri` is set, and the vector-store gate is never called, with all Vertex/GCS mocked
    - _Requirements: 8.1, 2.1_

  - [ ]* 10.2 Write push task interaction test
    - Assert the artifact at `run.staging_uri` is read, `batch_update` is called with the staged prefix, and the document store write and index removal are each invoked; assert an unavailable store fails honestly with no partial write
    - _Requirements: 8.3, 5.1, 5.2_

  - [ ]* 10.3 Add shared mock fixtures ensuring zero real network calls
    - Patch `connection.embedding_model.embed_documents`, `connection.get_bucket` (mock blob upload/download), `connection.vector_store` (index + `document_storage`), and `IndexUpdater`'s Vertex handle; toggle `embedding_available`/`vector_store_available` dummies; run Celery eager or assert on `.delay`
    - _Requirements: 8.5_

- [x] 11. Final checkpoint and verification
  - [x] 11.1 Run the suite and verify scoping, registration, and green tests
    - Run `make test-ai_service` (or `docker compose exec web python manage.py test apps.ai_service`) and confirm all property and example tests pass
    - Verify brand/organization scoping on the push endpoint (cross-brand 404, no cross-tenant leak)
    - Verify `push_staged_run` is registered and callable, and the new route appears in Swagger docs
    - Confirm no diagnostics errors and zero real network calls in the suite
    - _Requirements: 7.2, 8.1, 8.2, 8.3, 8.4, 8.5_

  - [x] 11.2 Checkpoint - Ensure all tests pass
    - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional test sub-tasks and can be skipped for a faster MVP; core implementation tasks are never optional.
- Each task references specific requirement sub-clauses for traceability.
- All 14 correctness properties from the design are implemented as one Hypothesis test each at `max_examples >= 100`, tagged `# Feature: deferred-index-push, Property {n}: {text}`.
- No schema change: `IngestionRun` already carries `staging_uri`, `upserted_count`, `removed_count`, `status`, `error_detail`, `task_id`.
- Changes are confined to `apps/ai_service`; `apps/catalog` and `apps/identity` are read-only.
- Mocking is mandatory — no test may make a real Vertex/GCS/Datastore call.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "2.1", "8.1"] },
    { "id": 1, "tasks": ["1.2", "1.3", "1.4", "2.2", "3.1", "8.2"] },
    { "id": 2, "tasks": ["3.2", "4.1", "5.1", "5.2"] },
    { "id": 3, "tasks": ["4.2", "5.3", "5.4", "5.5", "5.6", "7.1"] },
    { "id": 4, "tasks": ["7.2", "7.3", "7.4", "7.5", "9.1", "10.1", "10.3"] },
    { "id": 5, "tasks": ["9.2", "10.2", "11.1"] }
  ]
}
```
