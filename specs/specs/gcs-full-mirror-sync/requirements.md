# Requirements Document

## Introduction

This feature adds a new DRF endpoint that triggers a **full-mirror** synchronization of the catalog embeddings currently staged in Google Cloud Storage (GCS) into both the Vertex AI Vector Search index and Google Datastore. Unlike the existing deferred index-push (`push_staged_run`), which incrementally pushes a **single** staged run, this operation treats the **entire** set of embeddings under the GCS `catalog-ingestion/embeddings/` prefix — across all brands and all runs — as the authoritative source of truth. After a successful sync, the id-set held in the Vertex index and the id-set held in Datastore each equal the GCS embeddings id-set exactly: new ids are added, existing ids are upserted in place, and any id present in either store but absent from GCS is pruned from **both** stores.

Because this is a global, cross-brand, destructive (prune-capable) operation, it runs asynchronously in a Celery task (never in the request cycle), gates honestly on vector-store availability, refuses to prune when the GCS truth set cannot be authoritatively read, and is idempotent (an unchanged GCS produces a no-op). This feature extends the existing `apps/ai_service` ingestion pipeline and reuses its established connection, index-updater, and honest-failure patterns.

## Glossary

- **Full_Mirror_Sync**: The overall operation that reconciles the Vertex index and Datastore to exactly match the current GCS embeddings id-set (add + upsert + prune).
- **Sync_API**: The new DRF APIView that authenticates the caller, gates on availability, creates a tracking record, and enqueues the async sync task, returning HTTP 202.
- **Sync_Task**: The Celery `RetryableTask` that performs the full-mirror reconciliation over the whole GCS embeddings prefix.
- **GCS_Truth_Set**: The set of all datapoint ids read from every `data-{n}.jsonl` shard under the `catalog-ingestion/embeddings/` object prefix in the configured bucket, unioned across all brand segments and all run directories.
- **Vertex_Index**: The Vertex AI Vector Search index that stores embedding datapoints keyed by deterministic vector id.
- **Datastore**: The Google Datastore document store (`connection.vector_store.document_storage`) that holds `page_content` + `metadata` documents keyed by the same deterministic vector id.
- **Deterministic_Id**: The stable vector id assigned to each embedding datapoint (`id` field in each staged JSONL line); the same id upserts in place rather than duplicating.
- **Sync_Run_Record**: The `IngestionRun` row (or equivalent tracking record) used to expose status, counts, and `error_detail` for a Full_Mirror_Sync.
- **Availability_Gate**: `connection.vector_store_available()`, which returns `False` (with an honest `unavailable_reason`) when the real Vertex vector store is not wired.
- **Embeddings_Prefix**: The GCS object prefix `catalog-ingestion/embeddings/` under the configured `GCS_BUCKET`, whose shards constitute the embedding truth set. The `catalog-ingestion/batch-input/` prefix is explicitly NOT part of the truth set.

## Requirements

### Requirement 1: Trigger a full-mirror sync asynchronously

**User Story:** As a privileged operator, I want to trigger a full-mirror GCS→Vertex+Datastore sync via an API call, so that both stores can be reconciled to the current GCS embeddings without blocking on a long-running request.

#### Acceptance Criteria

1. WHEN an authenticated, authorized caller sends a valid trigger request, THE Sync_API SHALL create a Sync_Run_Record and enqueue the Sync_Task, then respond with HTTP 202 and a body containing the run id, the task id, and the run status.
2. THE Sync_API SHALL perform no index, Datastore, or GCS mutation within the request/response cycle.
3. THE Sync_Task SHALL execute as a Celery task using the `RetryableTask` base so retry and dead-letter handling apply on failure.
4. WHEN a caller polls the run status endpoint with the returned run id, THE Sync_Run_Record SHALL report the current status as one of `pending`, `running`, `succeeded`, or `failed`.
5. IF creating the Sync_Run_Record fails but the Sync_Task is successfully enqueued, THEN THE Sync_API SHALL respond with HTTP 202, treating the enqueued task as the authoritative trigger.

### Requirement 2: Full-mirror reconciliation semantics

**User Story:** As a data steward, I want GCS to be the single source of truth after a sync, so that the Vertex index and Datastore contain exactly the embeddings currently present in GCS.

#### Acceptance Criteria

1. WHEN the Sync_Task completes successfully, THE Vertex_Index SHALL contain a datapoint for every Deterministic_Id in the GCS_Truth_Set.
2. WHEN the Sync_Task completes successfully, THE Datastore SHALL contain a document for every Deterministic_Id in the GCS_Truth_Set.
3. IF a Deterministic_Id already exists in the Vertex_Index, THEN THE Sync_Task SHALL upsert the datapoint in place rather than create a duplicate.
4. IF a Deterministic_Id already exists in the Datastore, THEN THE Sync_Task SHALL overwrite the document in place rather than create a duplicate.
5. IF a Deterministic_Id is present in the Vertex_Index but absent from the GCS_Truth_Set, THEN THE Sync_Task SHALL remove that datapoint from the Vertex_Index.
6. IF a Deterministic_Id is present in the Datastore but absent from the GCS_Truth_Set, THEN THE Sync_Task SHALL remove that document from the Datastore.
7. IF the Sync_Task encounters an error partway through reconciliation, THEN THE Sync_Task SHALL allow partial completion by leaving already-succeeded additions and upserts in place, SHALL NOT roll back prior writes, and MAY skip the pruning stage.

> **Note:** Because pushes are upsert-by-Deterministic_Id and pruning is guarded (see Requirement 5.3 and Requirement 6), the partial-completion path is safe and eventually consistent: a subsequent retry re-applies the same deterministic writes and converges to the full mirror. Criteria 1–2 (and Requirement 4.1) describe the SUCCESSFUL-completion end state; criterion 7 describes the ERROR path.

### Requirement 3: Source-of-truth scope is the whole embeddings prefix

**User Story:** As a data steward, I want the sync to consider every embedding in the bucket, so that the reconciliation reflects all brands and all runs rather than a single run or brand.

#### Acceptance Criteria

1. THE Sync_Task SHALL build the GCS_Truth_Set from every `data-{n}.jsonl` shard located under the Embeddings_Prefix in the configured bucket.
2. THE Sync_Task SHALL union datapoints across all brand segments and all run directories under the Embeddings_Prefix.
3. THE Sync_Task SHALL read the shards through the existing bucket handle (`connection.get_bucket()`) and SHALL NOT construct a new storage, Vertex, or Datastore client.
4. THE Sync_Task SHALL exclude objects outside the Embeddings_Prefix, including any object under `catalog-ingestion/batch-input/`, from the GCS_Truth_Set.
5. WHERE a listed object under the Embeddings_Prefix is not a `.jsonl` shard, THE Sync_Task SHALL exclude that object from the GCS_Truth_Set.

### Requirement 4: Two-store consistency

**User Story:** As a data steward, I want the index and Datastore to end in the same id-set, so that every matched vector resolves to a corresponding document and no orphan exists in either store.

#### Acceptance Criteria

1. WHEN the Sync_Task completes successfully, THE Vertex_Index id-set and THE Datastore id-set SHALL each equal the GCS_Truth_Set id-set.
2. WHEN the Sync_Task prunes stale ids, THE Sync_Task SHALL prune the same id-set from both the Vertex_Index and the Datastore.

### Requirement 5: Honest availability gating and no partial writes

**User Story:** As an operator, I want the sync to fail honestly when the vector store is unavailable, so that a degraded backend never produces a misleading success or a partial write.

#### Acceptance Criteria

1. IF the Availability_Gate reports the vector store unavailable at trigger time, THEN THE Sync_API SHALL respond with HTTP 503 and a body containing the store's `unavailable_reason`, and SHALL NOT enqueue the Sync_Task.
2. IF the Availability_Gate reports the vector store unavailable when the Sync_Task begins, THEN THE Sync_Task SHALL mark the Sync_Run_Record `failed` with the store's `unavailable_reason` and SHALL perform no index, Datastore, or prune operation.
3. IF any reconciliation stage raises an error, THEN THE Sync_Task SHALL mark the Sync_Run_Record `failed`, record the honest reason in `error_detail`, and re-raise the exception so the `RetryableTask` base handles retry and dead-letter routing.

### Requirement 6: No accidental mass-prune safety guard

**User Story:** As a data steward, I want the sync to refuse to prune when it cannot authoritatively read GCS, so that a transient read failure or an unexpectedly empty listing never wipes both stores.

#### Acceptance Criteria

1. IF reading the GCS_Truth_Set raises an error before the full set is assembled, THEN THE Sync_Task SHALL abort without pruning any datapoint or document from either store and SHALL mark the Sync_Run_Record `failed` with an honest `error_detail`.
2. IF the assembled GCS_Truth_Set is empty, THEN THE Sync_Task SHALL perform no prune operation against either store and SHALL mark the Sync_Run_Record with a status and `error_detail` that identify the empty-truth-set condition.
3. IF an unparsable shard line is detected while assembling the GCS_Truth_Set, THEN THE Sync_Task SHALL treat it as a read failure for the safety guard (abort without pruning) rather than silently dropping the affected ids.

### Requirement 7: Idempotency

**User Story:** As an operator, I want re-running the sync with unchanged GCS to be a no-op, so that repeated syncs are safe and predictable.

#### Acceptance Criteria

1. WHEN the Sync_Task runs against a GCS_Truth_Set identical to the current id-sets in both stores, THE Sync_Task SHALL add no new datapoint, remove no datapoint, and remove no document.
2. WHEN the Sync_Task re-runs immediately after a successful sync with no GCS change, THE Vertex_Index id-set and THE Datastore id-set SHALL remain equal to the GCS_Truth_Set.

### Requirement 8: Authorization for a global cross-brand operation

**User Story:** As a platform administrator, I want only privileged callers to trigger a full cross-brand mirror, so that a single-brand caller cannot reconcile or prune data across all brands.

#### Acceptance Criteria

1. THE Sync_API SHALL require both an authenticated caller (`IsAuthenticated`) and the privileged (admin/global) permission before the operation proceeds.
2. IF an unauthenticated caller sends a trigger request, THEN THE Sync_API SHALL respond with HTTP 401 and SHALL NOT enqueue the Sync_Task.
3. IF an authenticated caller lacks the privileged (admin/global) permission required for a cross-brand mirror, THEN THE Sync_API SHALL respond with HTTP 403 and SHALL NOT enqueue the Sync_Task.
4. THE Sync_API SHALL NOT scope the operation to a single brand and SHALL NOT accept a brand identifier from the client body as a means of narrowing the truth set.

### Requirement 9: Observability of sync outcomes

**User Story:** As an operator, I want to see how many ids were added, updated, and pruned per store, so that I can verify what the sync changed and diagnose failures.

#### Acceptance Criteria

1. WHEN the Sync_Task completes, THE Sync_Run_Record SHALL record the count of datapoints added to and pruned from the Vertex_Index.
2. WHEN the Sync_Task completes, THE Sync_Run_Record SHALL record the count of documents written to and pruned from the Datastore.
3. WHEN the Sync_Task transitions state, THE Sync_Run_Record SHALL record `started_at` and `finished_at` timestamps and the final `status`.
4. IF the Sync_Task fails, THEN THE Sync_Run_Record SHALL expose the failure reason in `error_detail` without leaking credential or secret values.

## Scope

### In Scope

- A new DRF endpoint under `apps/ai_service` that triggers the Full_Mirror_Sync (async, 202 + pollable status).
- A new Celery `RetryableTask` that reads the whole Embeddings_Prefix, builds the GCS_Truth_Set, and reconciles both the Vertex_Index and Datastore (add + upsert + prune).
- Honest availability gating, no-partial-write behavior, the no-accidental-mass-prune safety guard, and idempotency.
- Authorization appropriate for a global, cross-brand operation.
- Observability: per-store added/updated/pruned counts, status, timestamps, and `error_detail`.
- Reuse of existing `connection`, `IndexUpdater`, and GCS shard-reading patterns; all Vertex/GCS/Datastore boundaries mockable with no real network calls in tests.

### Out of Scope

- Changing the staging phase (`run_catalog_ingestion`, `batch_embed_and_ingest`) or the existing incremental `push_staged_run` behavior.
- Re-embedding, re-extracting, or otherwise regenerating embeddings — the sync consumes already-staged shards only.
- Reconciling objects under `catalog-ingestion/batch-input/` or any prefix other than the Embeddings_Prefix.
- Schema/data-model design decisions (e.g., whether the sync needs its own `IngestionRun` record, a new `trigger_source`, or an alternative tracking approach) — deferred to the design phase.
- UI or client-side changes.

## Dependencies

- **Google Cloud Storage** — source of the staged embedding shards under the Embeddings_Prefix (`connection.get_bucket()`, `connection.GCS_BUCKET`).
- **Vertex AI Vector Search** — target index for datapoint add/upsert/prune (`IndexUpdater.batch_update`, `remove_datapoints`).
- **Google Datastore** — target document store for write/prune keyed by Deterministic_Id (`connection.vector_store.document_storage`, `search_ids_by_prefix`, `yield_keys`).
- **Celery + Redis** — async execution via the `RetryableTask` base (`apps/core/tasks_base`).
- **Existing `apps/ai_service` pipeline** — connection, index-updater, shard-parsing (`parse_staged_line`, `staged_line_to_document`), and honest-failure patterns.

## References

- #[[file:apps/ai_service/tasks.py]] — existing `push_staged_run` (incremental push) and `_read_staged_lines(staging_uri)`; the Sync_Task is a full-mirror sibling operating over the whole Embeddings_Prefix.
- #[[file:apps/ai_service/index_updater.py]] — `IndexUpdater.batch_update`, `write_documents`, `remove_documents`, `remove_datapoints`, `remove_soft_deleted`, `_soft_deleted_ids`, and `parse_staged_line` / `staged_line_to_document`.
- #[[file:apps/ai_service/connection.py]] — `get_bucket()`, `vector_store`, `vector_store_available()`, `search_ids_by_prefix`, `document_storage.yield_keys()`, `GCS_BUCKET`.
- #[[file:apps/ai_service/gcs_uploader.py]] — staging prefix convention `catalog-ingestion/embeddings/{brand or 'all'}/{run_id}/data-N.jsonl`.
- #[[file:apps/ai_service/views.py]] — `IndexPushAPIView` and `_unavailable_response()` (auth, 503, 202 patterns).
- #[[file:apps/ai_service/urls.py]] — routing conventions.
- #[[file:apps/ai_service/models.py]] — `IngestionRun` (status, `upserted_count`, `removed_count`, `error_detail`, `staging_uri`, `task_id`, `trigger_source`).
- #[[file:apps/ai_service/serializers.py]] — serializer conventions.
