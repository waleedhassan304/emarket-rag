# Implementation Plan: GCS Full-Mirror Sync

## Overview

This plan implements a full-mirror GCS→Vertex+Datastore reconciliation as a sibling
to the existing incremental `push_staged_run`. All code lives in `apps/ai_service`
and reuses the established `connection`, `IndexUpdater`, and honest-failure patterns.

The work proceeds bottom-up: first the additive model constant + migration, then the
prefix-scoped shard reader and safety-guarded truth-set builder, then the
`full_mirror_sync` Celery task that reconciles both stores, then the privileged API
view and its URL wiring, then the admin status-polling scope adjustment. Tests are
written close to each unit they cover and mock every Vertex/GCS/Datastore boundary
so no real network call occurs.

## Tasks

- [x] 1. Add the full-mirror trigger source to the IngestionRun model
  - In `apps/ai_service/models.py`, add `TRIGGER_FULL_MIRROR = "full_mirror"` and
    append `(TRIGGER_FULL_MIRROR, "Full Mirror")` to `TRIGGER_SOURCE_CHOICES`
  - Keep the value within the existing `trigger_source` `max_length` (additive,
    backward-compatible; no field/table change)
  - Generate the additive migration via `python manage.py makemigrations ai_service`
    (auto-generated `AlterField`; never hand-edit)
  - _Requirements: 1.1, 9.1, 9.2_

  - [x]* 1.1 Write unit test for the new trigger-source constant
    - Assert `IngestionRun.TRIGGER_FULL_MIRROR == "full_mirror"` and that the choice
      is present in `TRIGGER_SOURCE_CHOICES`
    - Assert an `IngestionRun` can be created with `trigger_source=TRIGGER_FULL_MIRROR`,
      `brand_account=None`, `run_type=RUN_TYPE_FULL`, `status=STATUS_PENDING`
    - _Requirements: 1.1_

- [x] 2. Implement the embeddings-root shard reader and truth-set builder
  - [x] 2.1 Add prefix constants and `_read_embeddings_root()` in `apps/ai_service/tasks.py`
    - Define `EMBEDDINGS_PREFIX = "catalog-ingestion/embeddings/"` and
      `EMBEDDINGS_ROOT_URI = f"gs://{connection.GCS_BUCKET}/{EMBEDDINGS_PREFIX}"`
      (resolved lazily inside the function to avoid import-time client load)
    - List blobs via `connection.get_bucket().list_blobs(prefix=EMBEDDINGS_PREFIX)`
      (same bucket handle — construct no new client)
    - Include only `.jsonl` shards; exclude every non-`.jsonl` object and everything
      outside the prefix (including `catalog-ingestion/batch-input/`)
    - Parse each non-blank line via `parse_staged_line` and yield
      `(id, embedding, restricts, page_content, metadata)`, unioning across all brand
      segments and run directories
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5_

  - [x]* 2.2 Write unit tests for `_read_embeddings_root()`
    - Mock `connection.get_bucket()` to return blobs across multiple brand/run
      directories; assert ids are unioned across all of them
    - Assert non-`.jsonl` objects and `catalog-ingestion/batch-input/` objects are
      excluded from yielded datapoints
    - Assert no new storage/Vertex/Datastore client is constructed
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5_

  - [x] 2.3 Add `build_gcs_truth_set()` with the no-mass-prune safety guard in `apps/ai_service/tasks.py`
    - Iterate `_read_embeddings_root()`, collecting `truth_ids: set[str]` and
      `truth_docs: list[(id, page_content, metadata)]`
    - Let any listing/reading/parsing exception (including an unparsable line) propagate
      out of the builder so the caller aborts before any prune; never swallow a parse
      error and never drop affected ids
    - Complete the full build before returning; never return a partially assembled set
    - _Requirements: 6.1, 6.3_

  - [x]* 2.4 Write unit tests for `build_gcs_truth_set()`
    - Assert a clean read returns the exact union of ids and docs
    - Assert a read error mid-listing propagates (does not return a partial set)
    - Assert an unparsable shard line raises rather than silently dropping ids
    - _Requirements: 6.1, 6.3_

- [x] 3. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 4. Implement the `full_mirror_sync` Celery task
  - [x] 4.1 Add the `full_mirror_sync` RetryableTask in `apps/ai_service/tasks.py`
    - Decorate with `@shared_task(base=RetryableTask, bind=True, name="ai_service.tasks.full_mirror_sync")`
    - Load the run, set `status=RUNNING`, `started_at=now()`, `task_id=self.request.id`, save
    - Fail-closed gate: if `connection.vector_store_available()` is `False`, raise with the
      store's `unavailable_reason` before any read/write
    - Call `build_gcs_truth_set()`; if it raises, the `except` marks the run `failed`
      with an honest `error_detail` and performs no prune
    - If `truth_ids` is empty, mark the run with an explicit empty-truth-set
      `error_detail` and perform no prune against either store
    - Push: `IndexUpdater(...).batch_update(EMBEDDINGS_ROOT_URI)` (Vertex recursive upsert
      in place by deterministic id) and `write_documents(truth_docs)` (Datastore mset upsert)
    - Compute `stale = set(connection.vector_store.document_storage.yield_keys()) - truth_ids`
    - Prune both stores with the same set: `remove_datapoints(stale)` and `remove_documents(stale)`
    - On success set `status=SUCCEEDED`, `upserted_count`, `removed_count=len(stale)`,
      `finished_at=now()`; return per-store added/pruned counts in the payload
    - On any exception set `status=FAILED`, `error_detail`, `finished_at`, then re-raise so
      `RetryableTask` handles retry / DLQ; do not roll back prior writes (partial completion)
    - Use `connection` + `IndexUpdater` for every boundary — construct no new client
    - _Requirements: 1.3, 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 3.3, 4.1, 4.2, 5.2, 5.3, 6.1, 6.2, 6.3, 9.1, 9.2, 9.3, 9.4_

  - [ ]* 4.2 Write unit tests for reconciliation semantics (add + upsert)
    - Mock `IndexUpdater` and `connection`; assert `batch_update` is called with
      `EMBEDDINGS_ROOT_URI` and `write_documents` receives every truth doc
    - Assert existing ids are upserted in place (no duplicate calls per id)
    - _Requirements: 2.1, 2.2, 2.3, 2.4_

  - [ ]* 4.3 Write unit tests for prune and two-store consistency
    - Mock `yield_keys()` to return a superset of `truth_ids`; assert
      `stale == current_ids - truth_ids` is passed identically to both
      `remove_datapoints` and `remove_documents`
    - Assert the Vertex and Datastore id-sets both equal the truth set after a successful run
    - _Requirements: 2.5, 2.6, 4.1, 4.2_

  - [ ]* 4.4 Write unit tests for the safety guard (abort without prune)
    - Assert a truth-build read/parse error marks the run `failed` and calls no prune method
    - Assert an empty truth set marks the run with the empty-truth-set `error_detail` and
      calls no prune method on either store
    - _Requirements: 6.1, 6.2, 6.3_

  - [ ]* 4.5 Write unit tests for availability gating and honest failure
    - Assert an unavailable store at task start marks the run `failed` with
      `unavailable_reason` and performs no index/Datastore/prune operation
    - Assert a reconciliation-stage error marks the run `failed`, records `error_detail`,
      and re-raises the exception
    - _Requirements: 5.2, 5.3_

  - [ ]* 4.6 Write unit tests for idempotency and observability counts
    - With `yield_keys()` equal to `truth_ids`, assert `remove_datapoints`/`remove_documents`
      receive an empty set (no removals) and re-run remains a no-op on id-sets
    - Assert `upserted_count`, `removed_count`, `started_at`, `finished_at`, and final
      `status` are recorded; assert `error_detail` carries no secret/credential values
    - _Requirements: 7.1, 7.2, 9.1, 9.2, 9.3, 9.4_

- [ ] 5. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 6. Implement the FullMirrorSyncAPIView
  - [ ] 6.1 Add `FullMirrorSyncAPIView(APIView)` in `apps/ai_service/views.py`
    - Set `permission_classes = [IsAuthenticated, IsAdminUser]` (import
      `IsAdminUser` from `rest_framework.permissions`)
    - Ignore any request body / brand identifier — never narrow the truth set by client input
    - Gate on `connection.vector_store_available()`; on `False` return `_unavailable_response()`
      (503) and do not create a run or enqueue the task
    - Create an all-brand tracking run: `IngestionRun.objects.create(brand_account=None,
      run_type=RUN_TYPE_FULL, trigger_source=TRIGGER_FULL_MIRROR, status=STATUS_PENDING)`
    - Enqueue `full_mirror_sync.delay(run_id=str(run.id))`; treat a successfully enqueued
      task as the authoritative trigger and respond 202 with `{run_id, task_id, status}`
    - _Requirements: 1.1, 1.2, 1.5, 5.1, 8.1, 8.2, 8.3, 8.4_

  - [ ]* 6.2 Write API tests for auth and availability response contract
    - Use DRF `APIClient`; assert unauthenticated → 401 and no task enqueued
    - Assert authenticated non-admin (`is_staff=False`) → 403 and no task enqueued
    - Assert admin + unavailable store → 503 with `unavailable_reason`, no run created,
      no enqueue
    - Assert admin + available store → 202 with `run_id`, `task_id`, `status`; mock
      `full_mirror_sync.delay`
    - _Requirements: 1.1, 1.2, 5.1, 8.1, 8.2, 8.3, 8.4_

- [ ] 7. Wire the endpoint into URL routing
  - In `apps/ai_service/urls.py`, register
    `path("ingestion/full-mirror-sync/", FullMirrorSyncAPIView.as_view(),
    name="ingestion-full-mirror-sync")` under the existing `/api/v1/ai/` mount
  - _Requirements: 1.1_

  - [ ]* 7.1 Write a routing test
    - Assert `reverse("ingestion-full-mirror-sync")` resolves and a POST reaches
      `FullMirrorSyncAPIView` (401 for anonymous confirms wiring)
    - _Requirements: 1.1_

- [ ] 8. Adjust status polling scope for all-brand runs
  - In `apps/ai_service/views.py`, broaden `IngestionRunViewSet.get_queryset()` so an
    admin (`request.user.is_staff`) also sees `brand_account__isnull=True` runs while
    non-admins keep the brand-scoped queryset (multi-tenant isolation preserved)
  - _Requirements: 1.4, 9.3_

  - [ ]* 8.1 Write unit tests for the polling scope adjustment
    - Assert an admin can retrieve an all-brand (`brand_account=None`) full-mirror run
      and read its `status`, counts, timestamps, and `error_detail`
    - Assert a non-admin brand caller still cannot see all-brand or cross-brand runs (404)
    - _Requirements: 1.4, 9.3_

- [ ] 9. Final checkpoint - Ensure all tests pass
  - Run `python manage.py test ai_service` and ensure all tests pass; ask the user if
    questions arise.

## Notes

- Tasks marked with `*` are optional test sub-tasks and can be skipped for a faster MVP.
- Each task references specific requirement clauses for traceability.
- The design has no "Correctness Properties" section (a destructive reconciliation over
  external stores), so tests are unit + API/integration tests only — no property-based tests.
- All tests mock the Vertex/GCS/Datastore boundaries via `connection` and `IndexUpdater`;
  no real network call is made, per the project testing policy.
- The migration in Task 1 is auto-generated by `makemigrations` and must never be hand-edited.
- Checkpoints ensure incremental validation between logical units.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "2.1"] },
    { "id": 1, "tasks": ["2.2", "2.3"] },
    { "id": 2, "tasks": ["2.4", "4.1"] },
    { "id": 3, "tasks": ["4.2", "4.3", "4.4", "4.5", "4.6", "6.1"] },
    { "id": 4, "tasks": ["6.2", "7.1", "8.1"] }
  ]
}
```
