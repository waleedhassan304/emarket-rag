# Implementation Plan: Decouple Embedding-Model Init from Vector Search Datastore Init

**Spec ID:** decouple-embedding-init
**Date:** 2025-05-27
**Status:** Not Started | In Progress | Complete

## Overview

Split `apps/ai_service/connection.py` initialization into two independent `try/except`
branches so a datastore-side failure never discards a working embedding model. Add an
`embedding_available()` signal (the twin of the unchanged `vector_store_available()`),
regate the embed-to-GCS callers (`embed_records`, `ProductsView`, `BatchEmbedIngestAPIView`)
onto it, and split the datastore staging bucket (`VECTOR_SEARCH_STAGING_BUCKET`) from the
embeddings-output bucket (`GCS_BUCKET`). Index/retrieval callers stay on
`vector_store_available()` and are only verified, not edited.

**Danger-zone note:** `apps/ai_service/connection.py` and `pulse/settings/base.py` are
danger-zone files (connection feeds every RAG feature; settings cascade to all services).
All edits here MUST be surgical — touch only the lines the task requires, match existing
style, and never reformat or refactor adjacent code.

## Tasks

- [x] 1. Add `VECTOR_SEARCH_STAGING_BUCKET` config (settings + env)
  - Add `VECTOR_SEARCH_STAGING_BUCKET = get_env("VECTOR_SEARCH_STAGING_BUCKET", "vector-search-staging-bucket-demand-first-commerce", required=False)` in the Google Cloud / Vertex AI block of `pulse/settings/base.py`, immediately after the `GCS_BUCKET` line (surgical, single added line — danger-zone file)
  - Add one `VECTOR_SEARCH_STAGING_BUCKET=vector-search-staging-bucket-demand-first-commerce` entry to `.env`, mirroring the `GCS_BUCKET` line style
  - Add one `VECTOR_SEARCH_STAGING_BUCKET=your-vector-search-staging-bucket` placeholder entry to `.env.example`, mirroring the `GCS_BUCKET` placeholder style (no real secret value)
  - _Requirements: 6.1, 6.2, 6.9_

- [x] 2. Refactor `connection.py` init into independent Embedding_Branch and Store_Branch
  - Read `VECTOR_SEARCH_STAGING_BUCKET` from settings alongside the other module-level config reads: `VECTOR_SEARCH_STAGING_BUCKET = getattr(settings, "VECTOR_SEARCH_STAGING_BUCKET", "")`
  - Preserve the management-command short-circuit that assigns both quiet dummies with no ERROR log (Management_Command_Path)
  - Replace the single combined `try/except` with two independent branches so an exception in one does not prevent the other from executing (surgical — danger-zone file, do not touch the dummy classes' unrelated logic or the datastore kind/field fix beyond moving it into the store branch)
  - Embedding_Branch required-config set = exactly `GCP_PROJECT_ID`, `GCP_REGION`, `VERTEX_EMBEDDING_MODEL`; on missing/empty keys assign `_DummyEmbedding` and log ERROR listing missing key names; on init exception assign `_DummyEmbedding` and log ERROR with the cause
  - Store_Branch required-config set = `GCP_PROJECT_ID`, `GCP_REGION`, `VERTEX_INDEX_ID`, `VERTEX_INDEX_ENDPOINT_ID`, `VECTOR_SEARCH_STAGING_BUCKET` (NOT `GCS_BUCKET`); on missing/empty keys assign `_DummyStore` and log ERROR listing missing key names
  - Store_Branch only builds a real store when a real Embedding_Model is present; if embedding is a `_DummyEmbedding`, assign `_DummyStore` with reason "vector store requires a working embedding model"
  - Pass `index_staging_bucket_name=VECTOR_SEARCH_STAGING_BUCKET` to `VectorSearchVectorStoreDatastore.from_components` (replacing `GCS_BUCKET`); on exception assign `_DummyStore(reason=...)` and log ERROR
  - All ERROR logs include the failure cause and log config key NAMES only, never secret values
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8, 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 6.3, 6.4, 6.6, 6.7, 6.8_

- [x] 3. Add `embedding_available()` signal and `_DummyEmbedding.unavailable_reason`
  - Give `_DummyEmbedding.__init__` an `unavailable_reason` attribute (default `"embedding model not configured"`); ensure `_assign_dummies` passes the reason to it
  - Add `embedding_available() -> bool` returning `not getattr(embedding_model, "is_dummy", False)` (returns `False` when unset/uninitialized or dummy)
  - Add `_embedding_unavailable_reason()` helper returning `getattr(embedding_model, "unavailable_reason", "embedding model unavailable")`
  - Ensure a real (non-dummy) Embedding_Model does not surface a false unavailability reason
  - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6_

- [x] 4. Regate `embed_records` onto `embedding_available()`
  - In `apps/ai_service/embedder.py`, swap the `connection.vector_store_available()` guard to `connection.embedding_available()`
  - Change `_unavailable_reason()` source from `connection.vector_store.unavailable_reason` to `connection.embedding_model.unavailable_reason`
  - Continue raising `VectorStoreUnavailableError` carrying the reason; log the abort at ERROR level including the reason; write no records to GCS when unavailable
  - Proceed with embedding whenever `embedding_available()` is `True`, regardless of `vector_store_available()`
  - _Requirements: 4.1, 4.2, 4.3_

- [x] 5. Regate `ProductsView` onto `embedding_available()`
  - In `apps/brand_portal_ui/views.py`, replace the `vector_store_available` import with `embedding_available`
  - Swap both sites — the POST guard and `_base_context` `unavailable_reason` branch — to `embedding_available()`
  - Update the message to reference the embedding service ("The embedding service is not available. Product ingestion is disabled until it is reachable again.")
  - POST enqueues the embed-to-GCS run whenever `embedding_available()` is `True` regardless of `vector_store_available()`; when `False`, re-render with `unavailable_reason` and do not enqueue
  - _Requirements: 4.4, 4.5, 4.7_

- [x] 6. Regate `BatchEmbedIngestAPIView.post` onto `embedding_available()`
  - In `apps/ai_service/views.py`, swap the `connection.vector_store_available()` guard in `BatchEmbedIngestAPIView.post` to `connection.embedding_available()`
  - KEEP the existing HTTP 503 response; set the body detail to `connection.embedding_model.unavailable_reason`
  - When unavailable, do not enqueue an embed-to-GCS run; when available, enqueue regardless of `vector_store_available()`
  - _Requirements: 4.6, 4.7_

- [x] 7. Verify index/retrieval callers remain on `vector_store_available()`
  - Confirm `run_catalog_ingestion` in `apps/ai_service/tasks.py` still gates on `connection.vector_store_available()` and aborts the full index push before any index write when it returns `False` (no edit expected)
  - Confirm `IngestionRunViewSet` create still gates on `vector_store_available()`, and list/retrieve are unchanged (no edit expected)
  - Confirm `vector_store_available()` signature and semantics (`not vector_store.is_dummy`) are unchanged
  - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5_

- [x] 8. Add decoupling unit + property tests
  - [x] 8.1 Create `apps/ai_service/tests/test_connection_decoupling.py` with unit tests: (a) store construction patched to raise while embedding config/init succeed → `embedding_model` is not `_DummyEmbedding`, `embedding_available()` True, `vector_store_available()` False; (b) embedding init patched to raise → `embedding_available()` False and `vector_store` is `_DummyStore`; (c) `from_components` mocked and asserted called with `index_staging_bucket_name=VECTOR_SEARCH_STAGING_BUCKET` and never with `GCS_BUCKET`; (d) `embedding_available()` truth table (dummy→False, real→True). Mock all Vertex/GCS so zero real network calls occur.
    - _Requirements: 7.1, 7.3, 7.7_
  - [x]* 8.2 Add Hypothesis property test in the same file
    - **Property 1: Store failure never disables a working embedding**
    - **Validates: Requirements 1.1, 1.5, 7.1**
    - Generate arbitrary store-init exceptions/reasons; assert `embedding_available()` stays `True` whenever embedding config is valid
  - [x]* 8.3 Add unit assertions for honest-failure contract per branch
    - **Property 6: Honest-failure contract preserved per branch**
    - **Validates: Requirements 2.1, 2.2, 2.3, 2.4**
    - Assert each failing branch yields a dummy with `is_dummy=True` + non-empty `unavailable_reason` and logs at ERROR

- [x] 9. Update existing regate tests
  - [x] 9.1 Update `apps/ai_service/tests/test_embedder.py` and `test_pbt_honest_failure.py` to patch `mock_connection.embedding_available` (instead of `vector_store_available`) and set `mock_connection.embedding_model.unavailable_reason`; assert `embed_records` raises when embedding unavailable and embeds when available
    - _Requirements: 7.4, 7.5_
  - [x] 9.2 Update `apps/ai_service/tests/test_batch_embed_api.py` to reflect `BatchEmbedIngestAPIView` regate onto `embedding_available()` while still asserting HTTP 503 and the embedding-service reason when unavailable
    - _Requirements: 7.4, 7.5_
  - [x] 9.3 Add/patch a `brand_portal_ui` `ProductsView` test asserting store-unavailable-but-embedding-available POST succeeds (enqueues a run) and embedding-unavailable renders `unavailable_reason`
    - _Requirements: 7.4_

- [x] 10. Final checkpoint — full verification
  - Run `python manage.py check`
  - Run `docker compose exec -T -e DJANGO_SETTINGS_MODULE=pulse.settings.testing web pytest apps/ai_service apps/brand_portal_ui`, reusing the existing dockerized DB (no new test DB)
  - Confirm all tests pass, including previously-passing index/retrieval tests (`test_run_catalog_ingestion.py`, `test_ingestion_api.py`) unmodified
  - Verify Properties 1-6 hold; ensure all tests pass, ask the user if questions arise
  - _Requirements: 7.5, 7.6, 7.7_

## Notes

- Tasks marked with `*` are optional and can be skipped for faster MVP.
- Each task references specific requirements for traceability.
- `connection.py` (tasks 2, 3) and `pulse/settings/base.py` (task 1) are danger-zone files — keep edits surgical and match existing style.
- Task 2 reads `VECTOR_SEARCH_STAGING_BUCKET` from settings, so it depends on task 1.
- Tasks 2 and 3 modify the same file (`connection.py`) and MUST run sequentially.
- Tasks 4, 5, 6 touch different files and can run in parallel after tasks 2+3 complete.
- Task 7 is verification-only (no code edits expected).
- Property tests (8.2, 8.3) validate the universal correctness properties from the design.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"] },
    { "id": 1, "tasks": ["2"] },
    { "id": 2, "tasks": ["3"] },
    { "id": 3, "tasks": ["4", "5", "6", "7"] },
    { "id": 4, "tasks": ["8.1", "9.1", "9.2", "9.3"] },
    { "id": 5, "tasks": ["8.2", "8.3"] }
  ]
}
```
