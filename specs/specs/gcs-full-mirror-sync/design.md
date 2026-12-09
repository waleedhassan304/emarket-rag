# Design: GCS Full-Mirror Sync

**Spec ID:** gcs-full-mirror-sync
**Date:** 2026-09-02
**Status:** Draft

## Overview

This feature adds a full-mirror reconciliation sibling to the existing deferred
index-push (`push_staged_run`). Where the incremental push takes **one** staged
`IngestionRun` and pushes its artifact, the full-mirror sync treats the **entire**
set of embeddings under the GCS `catalog-ingestion/embeddings/` prefix — across
all brands and all runs — as the single source of truth, and reconciles both the
Vertex AI Vector Search index and Google Datastore to exactly match it: add new
ids, upsert existing ids in place, and prune any id present in either store but
absent from GCS.

The design deliberately mirrors the established `apps/ai_service` patterns rather
than inventing new machinery:

- **Sync_API** — a new privileged DRF `APIView` that authenticates, gates on
  `vector_store_available()`, creates a tracking `IngestionRun`, enqueues the
  task, and returns 202 — the exact shape of `IndexPushAPIView`
  (#[[file:apps/ai_service/views.py]]).
- **Sync_Task** — a new `RetryableTask` (`full_mirror_sync`) that reads the whole
  embeddings prefix, builds the GCS truth set, and reconciles both stores. It
  reuses the try/except + honest-failure + re-raise pattern of `push_staged_run`
  and reuses `IndexUpdater` / `connection` for every Vertex/GCS/Datastore boundary
  (#[[file:apps/ai_service/tasks.py]], #[[file:apps/ai_service/index_updater.py]]).
- **A new prefix-scoped shard reader** (`_read_embeddings_root`) analogous to
  `_read_staged_lines(staging_uri)` but scoped to the embeddings **root** prefix
  rather than one run directory.

The change is confined to `apps/ai_service` (`tasks`, `views`, `urls`,
`serializers`, `permissions`, `models`). `apps/catalog` and `apps/identity` are
not touched. This is a **destructive, prune-capable, cross-brand** operation, so
its safety guards (empty/unreadable-truth abort, no-partial-write gate,
idempotency, admin-only authZ) are first-class parts of the design, called out in
their own sections.

### Key design decisions

- **Reuse `IngestionRun`, add one `trigger_source` constant — no new model.** The
  sync is tracked by an all-brand `IngestionRun` (`brand_account=None`,
  `run_type=full`) with a NEW `trigger_source = TRIGGER_FULL_MIRROR`
  (`"full_mirror"`). Every field the sync needs already exists (`status`,
  `upserted_count`, `removed_count`, `error_detail`, `task_id`, `started_at`,
  `finished_at`). Adding a choice constant to a `CharField(choices=...)` requires
  a Django migration (choices are validated at the migration/state level), so a
  single additive migration is included. See Database Changes.
- **`batch_update` is pointed at the embeddings ROOT prefix.** Vertex's batch
  update reads `data-*.jsonl` recursively under the given `gs://` prefix, so
  pointing `IndexUpdater.batch_update("gs://{bucket}/catalog-ingestion/embeddings/")`
  ingests every shard of every brand/run in one operation — no per-run loop and
  no re-embedding. Upsert-in-place is inherent: Vertex keys datapoints by the
  deterministic `id`, so re-ingesting an existing id overwrites rather than
  duplicates (Req 2.3).
- **Datastore upsert via `write_documents` over all truth docs.**
  `IndexUpdater.write_documents([(id, page_content, metadata), ...])` calls
  `document_storage.mset(...)`, which is keyed by id and therefore overwrites in
  place (Req 2.4).
- **The prune set is derived from Datastore's current key enumeration (approach a).**
  Vertex exposes no cheap full-id listing; `MatchingEngineIndex` has no enumerate
  API. The practical, enumerable "what is currently there" set is
  `connection.vector_store.document_storage.yield_keys()` — the same enumeration
  that backs `connection.search_ids_by_prefix`. Because this task keeps the two
  stores in lockstep, Datastore's key set is a faithful stand-in for the index's
  id set. We compute `stale = current_datastore_ids − gcs_truth_ids` and prune
  that difference from **both** stores (`remove_datapoints(stale)` on the index,
  `remove_documents(stale)` on Datastore). See Backend Changes → Prune-set
  computation for the justification and the limitation this accepts.
- **No request body.** The operation is global and cross-brand; there is no brand
  to accept and no per-run selection. The endpoint takes an empty POST body
  (Req 8.4). A tracking-only serializer (`IngestionRunSerializer`, already exists)
  renders the 202 payload.
- **No new connections.** Every GCS/Vertex/Datastore access flows through
  `connection.get_bucket()`, `connection.vector_store.document_storage`, and
  `IndexUpdater` — no new client is constructed (Req 3.3).

## Architecture

```mermaid
sequenceDiagram
    participant Caller as Privileged caller
    participant API as Sync_API (APIView)
    participant Conn as connection
    participant Run as IngestionRun
    participant Q as Celery / RetryableTask
    participant Task as Sync_Task (full_mirror_sync)
    participant GCS as GCS embeddings/ prefix
    participant IU as IndexUpdater
    participant Vertex as Vertex index
    participant DS as Datastore

    Caller->>API: POST /api/v1/ai/ingestion/full-mirror-sync/ (empty body)
    API->>API: IsAuthenticated + IsAdminUser (401/403)
    API->>Conn: vector_store_available()?
    alt store unavailable
        Conn-->>API: False (+ unavailable_reason)
        API-->>Caller: 503 {detail: reason} (no run, no enqueue)
    else store available
        API->>Run: create(brand=None, run_type=full, trigger=full_mirror, pending)
        API->>Q: full_mirror_sync.delay(run_id)
        API-->>Caller: 202 {run_id, task_id, status}
    end

    Q->>Task: run(run_id)
    Task->>Run: status=running, started_at
    Task->>Conn: vector_store_available()?  (fail-closed, Req 5.2)
    Task->>GCS: list+read all data-*.jsonl under embeddings/ (Req 3.1-3.5)
    Note over Task: any read/parse error OR empty set => ABORT, no prune (Req 6)
    Task->>Task: build GCS_Truth_Set: ids + (id,page_content,metadata) docs
    Task->>IU: batch_update("gs://{bucket}/catalog-ingestion/embeddings/")
    IU->>Vertex: recursive batch upsert of every shard (Req 2.1, 2.3)
    Task->>IU: write_documents(all truth docs)
    IU->>DS: mset by id (Req 2.2, 2.4)
    Task->>DS: current_ids = document_storage.yield_keys()
    Task->>Task: stale = current_ids - gcs_truth_ids
    Task->>IU: remove_datapoints(stale)
    IU->>Vertex: prune stale (Req 2.5, 4.2)
    Task->>IU: remove_documents(stale)
    IU->>DS: mdelete stale (Req 2.6, 4.2)
    Task->>Run: upserted_count, removed_count, finished_at, status=succeeded (Req 9)
```

## Database Changes

**One additive migration; no field or table change.** The sync is tracked with the
existing `IngestionRun` model (#[[file:apps/ai_service/models.py]]).

- Add a new trigger-source constant and choice:

  ```python
  TRIGGER_FULL_MIRROR = "full_mirror"
  TRIGGER_SOURCE_CHOICES = [
      (TRIGGER_MANUAL, "Manual"),
      (TRIGGER_SCHEDULED, "Scheduled"),
      (TRIGGER_BATCH_API, "Batch API"),
      (TRIGGER_FULL_MIRROR, "Full Mirror"),
  ]
  ```

  Because `trigger_source` is a `CharField(choices=...)`, adding a choice changes
  the model state and Django will generate an `AlterField` migration
  (`makemigrations ai_service`). This is the only schema-level change and it is
  additive and backward-compatible (the `"full_mirror"` value is a plain string
  that already fits `max_length=20`). The migration is auto-generated and never
  hand-edited.

- A full-mirror run row is created with `brand_account=None` (all-brand),
  `run_type=IngestionRun.RUN_TYPE_FULL`, `trigger_source=TRIGGER_FULL_MIRROR`,
  `status=STATUS_PENDING`.

**Field mapping for observability (Req 9), reusing existing columns:**

| Field | Meaning for a full-mirror run |
| --- | --- |
| `status` | `pending → running → succeeded/failed` |
| `upserted_count` | count of truth docs written across add+update (Datastore `mset` size == index truth size) |
| `removed_count` | count of stale ids pruned (same id-set removed from both stores, Req 4.2) |
| `error_detail` | honest failure reason, incl. the empty-truth-set condition (Req 6.2) |
| `task_id` | Celery task id for correlation |
| `started_at`, `finished_at` | timing (Req 9.3) |
| `staging_uri` | unused by the sync (left blank); the sync reads the embeddings root, not a per-run prefix |

> Per-store counts are also returned in the task/return payload and logs (see API
> Changes and Observability) since `upserted_count`/`removed_count` collapse the
> two stores into one number each; the design keeps the two stores in lockstep so
> the collapsed counts are accurate.

## API Changes

**New endpoint** (registered in #[[file:apps/ai_service/urls.py]], mounted under
`/api/v1/ai/`):

```python
path(
    "ingestion/full-mirror-sync/",
    FullMirrorSyncAPIView.as_view(),
    name="ingestion-full-mirror-sync",
),
```

- **Method + path:** `POST /api/v1/ai/ingestion/full-mirror-sync/`
- **Request body:** none. Any brand identifier in the body is ignored — the
  operation is global and never narrowed by client input (Req 8.4). No serializer
  is needed for the request; `IngestionRunSerializer` (#[[file:apps/ai_service/serializers.py]])
  is reused only if the full run object is rendered.
- **View:** `FullMirrorSyncAPIView(APIView)` — mirrors `IndexPushAPIView`'s
  structure (availability gate → create run → `.delay(...)` → 202).
- **Availability gate:** reuse `_unavailable_response()` from `views.py` for the
  503 body (`{"detail": <unavailable_reason>}`).

**Response contract:**

| Status | Condition | Body |
| --- | --- | --- |
| `202 Accepted` | authorized, store available, run created + task enqueued | `{"run_id": "...", "task_id": "...", "status": "pending"}` |
| `401 Unauthorized` | unauthenticated caller (Req 8.2) | DRF default `{"detail": "Authentication credentials were not provided."}` |
| `403 Forbidden` | authenticated but not admin/global (Req 8.3) | DRF default `{"detail": "..."}` |
| `503 Service Unavailable` | `vector_store_available()` is `False` at trigger (Req 5.1) | `{"detail": "<unavailable_reason>"}` — no run created, no enqueue |

**Req 1.5 (run-create vs enqueue ordering):** the intended order is create the run
row → then `full_mirror_sync.delay(run_id)`, since the run id is the task argument
and the row must exist before enqueue. Req 1.5 requires that a successfully
enqueued task is treated as the authoritative trigger: once `.delay()` returns a
task id, the API responds 202 even if a subsequent non-critical write to the run
row (e.g. persisting `task_id`) fails. The common path always has both ids because
create precedes enqueue.

**Status polling:** reuse the existing retrieve endpoint. Since a full-mirror run
has `brand_account=None`, polling uses the same `IngestionRunViewSet.retrieve`
route (`GET /api/v1/ai/ingestion/runs/{id}/`), reporting `status`, `upserted_count`,
`removed_count`, timestamps, and `error_detail` (Req 1.4, 9). Note the current
viewset scopes its queryset to `request.brand_account`; see Backend Changes →
Status polling for the scoping adjustment required so an admin can read an
all-brand run.

## Celery Tasks

**New task:** `ai_service.tasks.full_mirror_sync` — `RetryableTask`, `bind=True`
(Req 1.3), the full-mirror sibling of `push_staged_run`.

```
full_mirror_sync(self, run_id):
    run = IngestionRun.objects.get(id=run_id)
    run.status = RUNNING; run.started_at = now(); run.task_id = self.request.id; save
    try:
        # Gate (Req 5.2) — fail-closed before any read/write
        if not connection.vector_store_available(): raise RuntimeError(unavailable_reason)

        # Build GCS truth set (Req 3) with the safety guard (Req 6)
        truth_ids, truth_docs = build_gcs_truth_set()   # aborts on read/parse error
        if not truth_ids: raise EmptyTruthSetError(...)  # Req 6.2 — no prune

        updater = IndexUpdater()                          # all-brand (brand_account=None)

        # Push (add + upsert in place) — Req 2.1-2.4
        updater.batch_update(EMBEDDINGS_ROOT_URI)         # Vertex recursive ingest
        upserted = updater.write_documents(truth_docs)    # Datastore mset by id

        # Prune (Req 2.5/2.6, 4) — only after a clean truth build
        current_ids = set(connection.vector_store.document_storage.yield_keys())
        stale = current_ids - truth_ids
        updater.remove_datapoints(stale)                  # index prune
        removed = updater.remove_documents(stale)         # Datastore prune

        run.status = SUCCEEDED; run.upserted_count = upserted; run.removed_count = len(stale)
        run.finished_at = now(); save
        return {run_id, status, added/updated, pruned per store}
    except Exception as exc:
        run.status = FAILED; run.error_detail = str(exc); run.finished_at = now(); save
        raise                                             # RetryableTask → retry/DLQ (Req 5.3)
```

- **Base class:** `RetryableTask` (`apps/core/tasks_base`) — same as
  `push_staged_run`, so retry/backoff and DLQ routing apply on re-raise (Req 1.3,
  5.3).
- **No new client:** all access via `connection` + `IndexUpdater` (Req 3.3).
- **Partial-completion path (Req 2.7):** adds/upserts already written are not
  rolled back; if a later stage raises, the run fails and re-raises. Because
  writes are upsert-by-id and pruning is guarded, a retry re-applies the same
  deterministic writes and converges.

## RAG / AI Changes

No embedding, extraction, retrieval, or prompt logic changes. The sync consumes
already-staged shards only; it never re-embeds or re-extracts (out of scope per
requirements). The only AI-boundary interactions are:

- `IndexUpdater.batch_update(EMBEDDINGS_ROOT_URI)` — Vertex batch upsert reading
  every `data-*.jsonl` recursively under the embeddings root.
- `connection.vector_store.document_storage` `mset` / `mdelete` / `yield_keys` —
  Datastore document write, prune, and current-id enumeration.

## Frontend / Template Changes

None. This is a backend API + async task only.

## Permissions & Auth

- **`permission_classes = [IsAuthenticated, IsAdminUser]`** on
  `FullMirrorSyncAPIView`, using DRF's built-in
  `rest_framework.permissions.IsAdminUser` (checks `request.user.is_staff`).

  Rationale (Req 8): this is a global, cross-brand, prune-capable operation, so the
  gate must be a privileged/global permission, **not** a brand-scoped one. The
  existing RBAC permission classes in #[[file:apps/rbac/permissions.py]]
  (`HasOrgPermission`, `IsBrandMember`, `HasMinimumRole`, ...) are all
  brand-account scoped and therefore inappropriate — using any of them would let a
  single-brand admin trigger a cross-brand mirror, violating Req 8.4. The seed
  superuser has `is_staff=True` (see the `apps/identity` seed migration), so
  `IsAdminUser` correctly admits platform admins and rejects ordinary brand users.
  `apps/ai_service/permissions.py` currently defines no classes, so no custom class
  is invented — the standard DRF primitive is the right choice.
- `IsAuthenticated` first → unauthenticated requests get 401 before authorization
  is evaluated (Req 8.2); authenticated non-admins get 403 (Req 8.3).
- The view accepts no brand identifier and does not read `request.brand_account`
  for scoping the operation (Req 8.4).

## Backend Changes

All new code lives in `apps/ai_service`. Reuse `connection.py`, `index_updater.py`,
and the `_read_staged_lines` shard-reading pattern; construct no new client.

### New shard reader — `_read_embeddings_root()` (in `tasks.py`)

A sibling of `_read_staged_lines(staging_uri)` (#[[file:apps/ai_service/tasks.py]])
scoped to the embeddings **root** prefix instead of one run directory:

- Prefix constant: `EMBEDDINGS_PREFIX = "catalog-ingestion/embeddings/"`;
  `EMBEDDINGS_ROOT_URI = f"gs://{connection.GCS_BUCKET}/{EMBEDDINGS_PREFIX}"`.
- Lists blobs via `connection.get_bucket().list_blobs(prefix=EMBEDDINGS_PREFIX)`
  (same bucket handle, no new client — Req 3.3).
- Includes only `.jsonl` shards (`blob.name.endswith(".jsonl")`), excluding any
  non-shard object (Req 3.5) and everything outside the prefix, including
  `catalog-ingestion/batch-input/` (Req 3.4).
- Parses each non-blank line with `parse_staged_line` and yields
  `(id, embedding, restricts, page_content, metadata)` — identical to
  `_read_staged_lines`, so the same parse/round-trip logic is reused.
- Unions across all brand segments and run directories automatically because it
  lists the whole prefix recursively (Req 3.1, 3.2).

### GCS truth-set builder — `build_gcs_truth_set()` (in `tasks.py`)

Wraps the reader with the **no-accidental-mass-prune safety guard** (Req 6):

- Iterates `_read_embeddings_root()`, collecting `truth_ids: set[str]` and
  `truth_docs: list[(id, page_content, metadata)]`.
- **Any exception during listing/reading/parsing** (including `StagedLineError`
  from an unparsable line — Req 6.3) propagates out of the builder, so the task's
  `except` marks the run failed with an honest `error_detail` **before any prune
  runs** (Req 6.1, 6.3). The builder never swallows a parse error and never drops
  affected ids.
- The builder completes fully before the task computes the prune set; a partially
  assembled truth set is never used to prune.

### Prune-set computation (approach (a), justified)

The prune set is `stale = current_store_ids − gcs_truth_ids`, where
`current_store_ids = set(connection.vector_store.document_storage.yield_keys())`.

- **Why Datastore's key enumeration is the current-id source.** Vertex
  `MatchingEngineIndex` exposes no cheap full-datapoint listing — there is no
  enumerate API, and `search_ids_by_prefix` itself is implemented on top of
  `document_storage.yield_keys()` (#[[file:apps/ai_service/connection.py]]). The
  only practical, enumerable "what is currently there" set is the Datastore key
  set. Because this very task keeps the index and Datastore in lockstep (it writes
  and prunes the same id-set to both, Req 4.2), the Datastore key set is a faithful
  proxy for the index's id set.
- **Applied to both stores.** The same `stale` set is passed to
  `updater.remove_datapoints(stale)` (index) and `updater.remove_documents(stale)`
  (Datastore), guaranteeing the two stores end with the same id-set (Req 2.5, 2.6,
  4.2).
- **Accepted limitation.** If the index ever drifted to hold an id **not** in
  Datastore (e.g. from an out-of-band write outside this pipeline), that orphan
  index id would not appear in `current_store_ids` and so would not be pruned in a
  single run. This is acceptable because (1) all writes in this pipeline go through
  both stores together, and (2) a subsequent lockstep write of that id to Datastore
  makes it enumerable and the next full-mirror converges. Approach (b) (using
  `search_ids_by_prefix` / `yield_keys` as the authoritative enumeration) resolves
  to the same underlying Datastore enumeration, so it offers no additional coverage
  over approach (a) for index-only orphans; approach (a) is chosen for directness.
  This limitation is restated in Danger-Zone / Safety Callouts.

### Reconciliation algorithm in detail

1. **Gate (Req 5.2):** `vector_store_available()` — fail-closed with the store's
   `unavailable_reason`; no read or write occurs when down.
2. **Build `GCS_Truth_Set` (Req 3):** list every `data-*.jsonl` under
   `EMBEDDINGS_PREFIX`, parse each line, collect `truth_ids` and `truth_docs`
   `(id, page_content, metadata)`. Union spans all brands + runs. Exclude
   non-`.jsonl` objects and `batch-input/`.
3. **Safety guard (Req 6):** if step 2 raised (read/parse error) → abort, mark
   failed, **no prune**. If `truth_ids` is empty → abort with an explicit
   empty-truth-set `error_detail`, **no prune** (Req 6.2).
4. **Index push (Req 2.1, 2.3):** `updater.batch_update(EMBEDDINGS_ROOT_URI)` —
   Vertex ingests every shard recursively; existing ids upsert in place by
   deterministic id (no duplicates).
5. **Datastore upsert (Req 2.2, 2.4):** `updater.write_documents(truth_docs)` —
   `mset` overwrites in place by id.
6. **Compute prune set:** `stale = set(yield_keys()) − truth_ids`.
7. **Prune both stores (Req 2.5, 2.6, 4.2):** `remove_datapoints(stale)` on the
   index and `remove_documents(stale)` on Datastore — same id-set.
8. **Record outcome (Req 9):** `upserted_count`, `removed_count`, timestamps,
   `status=succeeded`; return per-store counts in the payload.

**Idempotency (Req 7):** with unchanged GCS, `truth_ids == set(yield_keys())`, so
`stale` is empty (no removals), `batch_update` re-ingests the same ids (upsert →
no net add), and `write_documents` overwrites identical docs → no id-set change in
either store. A re-run immediately after a successful sync is a no-op on the
id-sets (Req 7.1, 7.2).

### Status polling scope

The existing `IngestionRunViewSet` scopes `get_queryset()` to
`request.brand_account`, which would hide an all-brand (`brand_account=None`) run
from an admin poller. To let a privileged caller poll a full-mirror run via the
existing retrieve route, the retrieve path must admit all-brand runs for admin
users. Minimal, surgical options (choose one in tasks phase):

- Broaden the viewset queryset so an admin (`is_staff`) also sees
  `brand_account__isnull=True` runs; non-admins keep the brand-scoped queryset
  (preserves multi-tenant isolation).
- Or expose the run object in the 202 body (full `IngestionRunSerializer`) plus a
  dedicated admin retrieve, avoiding any change to the brand-scoped viewset.

The recommended approach is the first (admin sees all-brand runs on retrieve) since
it reuses the existing poll route without a new endpoint, and the isolation
guarantee for brand callers is unchanged.
