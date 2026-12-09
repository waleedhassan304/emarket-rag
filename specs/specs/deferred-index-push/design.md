# Design: Deferred Index Push

**Spec ID:** deferred-index-push
**Date:** 2026-09-01
**Status:** Draft

## Overview

Today the catalog ingestion pipeline does everything in one task: extract → embed
→ format JSONL → stage to GCS → push to the Vertex Vector Search index → remove
soft-deleted vectors. Both entry points behave this way — `run_catalog_ingestion`
(Path A, the full/delta catalog pipeline) and `batch_embed_and_ingest` (Path B,
the brand-portal / batch API path). Path A gates on `vector_store_available()`,
so an unreachable index blocks embedding even though embedding does not need the
index.

This design splits the pipeline into two **independently triggerable** phases:

1. **Stage phase** — `run_catalog_ingestion` and `batch_embed_and_ingest` embed
   records and upload a **self-contained** JSONL artifact to GCS. They no longer
   push to the index, no longer write Datastore, and no longer call
   `remove_soft_deleted()`. Staging gates on `embedding_available()` only, so an
   index outage never blocks staging. Each staged run records its `staging_uri`.

2. **Index-push phase** — a NEW Celery task (`push_staged_run`) plus a NEW
   brand-scoped API endpoint, triggered on demand for one staged run. It reads
   the staged artifact, pushes embeddings into the index, writes full metadata
   documents (`page_content` + `metadata`) into Datastore keyed by the same
   deterministic vector id (the Infiniti `add_texts`-style document write), and
   runs delete-sync so both stores reflect added and soft-deleted products in the
   same push. This gates on `vector_store_available()` and fails honestly with no
   partial writes when the store is down.

The change is confined to `apps/ai_service` (`tasks`, `views`, `urls`,
`serializers`, `gcs_uploader`, `batch_formatter`, `index_updater`). `apps/catalog`
and `apps/identity` remain read-only metadata sources. The `IngestionRun` model
already carries `staging_uri`, `upserted_count`, `removed_count`, `status`,
`error_detail`, and `task_id`, so no schema change is required.

### Key design decisions

- **Self-contained artifact** — the staged JSONL line is widened from
  `{id, embedding, restricts, crowding_tag}` to also carry `page_content` and a
  full `metadata` object. The index-push phase reconstructs the Datastore
  document from the artifact alone, never re-querying the catalog DB (Req 3.4).
  This is the central enabler of full decoupling.
- **Metadata built at stage time** — the full metadata contract (brand, outlet,
  category chain, product fields, flattened `attr_*`) is assembled by the
  extractor while it still holds the ORM rows, then frozen into the artifact. The
  index-push phase only reads it back.
- **Two availability gates, one per phase** — staging gates on
  `embedding_available()`; index-push gates on `vector_store_available()`. Neither
  phase checks the other phase's dependency (Req 2.1, 5.5).
- **Delete-sync moves to index-push** — `IndexUpdater.remove_soft_deleted()` is
  no longer called during staging; it runs in the push, extended to also remove
  Datastore documents for the same ids (Req 1.2, 6.1, 6.2).
- **No new connections** — the push reuses `connection.vector_store` for both the
  index and the Datastore document store, and reuses `IndexUpdater` for the
  index-mutation half. No new Vertex/GCS/Datastore client is constructed.

## Architecture

```mermaid
flowchart TD
    subgraph stage["Stage phase (gates on embedding_available)"]
        RunA[POST /ai/ingestion/runs/ -> run_catalog_ingestion]
        RunB[POST /ai/ingestion/batch/ -> batch_embed_and_ingest]
        Extractor[CatalogExtractor - builds full metadata + page_content]
        Embedder[embed_records - Vertex embedding_model]
        Formatter[BatchFormatter - self-contained JSONL]
        Uploader[gcs_uploader.upload_shards]
    end
    subgraph push["Index-push phase (gates on vector_store_available)"]
        PushAPI[POST /ai/ingestion/runs/id/push/ -> push_staged_run]
        Reader[artifact reader - read staged JSONL from staging_uri]
        Idx[IndexUpdater.batch_update - push embeddings to index]
        Docs[Datastore doc write - page_content + metadata by vector id]
        Del[delete-sync - remove soft-deleted from index + Datastore]
    end
    Conn[connection: embedding_model / vector_store / get_bucket]
    GCS[(GCS self-contained JSONL)]
    Vertex[(Vertex Vector Search index)]
    DS[(Datastore documents)]
    Run[(IngestionRun)]

    RunA --> Extractor --> Embedder --> Formatter --> Uploader --> GCS
    RunB --> Embedder
    Uploader --> Run
    PushAPI --> Run
    PushAPI --> Reader
    Reader --> GCS
    Reader --> Idx --> Vertex
    Reader --> Docs --> DS
    Reader --> Del --> Vertex
    Del --> DS
    Idx --> Conn
    Docs --> Conn
    Embedder --> Conn
    Uploader --> Conn
    Idx --> Run
```

## Components and Interfaces

All components live in `apps/ai_service`. Reuse `connection.py` helpers
(`embedding_model`, `vector_store`, `embedding_available()`,
`vector_store_available()`, `get_bucket()`, `search_ids_by_prefix`); never
construct new Vertex/GCS/Datastore clients (see
#[[file:apps/ai_service/connection.py]]).

### `extractor.py` — `CatalogExtractor` (extended)

`_build_record(product)` is extended to emit the **full metadata contract** and
to expose the `page_content` text explicitly. It still yields
`(vector_id, text, metadata)`, but `metadata` now carries every field in
Requirement 4 (brand/outlet/category/product/`attr_*`), and the caller treats
`text` as the `page_content` to be persisted in the artifact. The extractor loads
the brand and outlet via `select_related("category", "outlet", "brand_account")`
so no extra query per product is needed, and never surfaces consumer PII (Req 4.5).
See #[[file:apps/ai_service/extractor.py]].

### `batch_formatter.py` — `BatchFormatter` (extended)

`build_datapoint` / `format_line` are extended so each JSONL line carries the
existing `id`, `embedding`, `restricts`, `crowding_tag` **plus** `page_content`
and the full `metadata` object. `shard()` keeps its `(id, embedding, metadata)`
input tuple contract but now also needs `page_content`; the tuple becomes
`(vector_id, embedding, page_content, metadata)`. The self-contained line is what
Requirement 3 requires. See #[[file:apps/ai_service/batch_formatter.py]].

> Note: the Vertex batch index update reads only `id`, `embedding`, and
> `restricts` from each line and ignores unknown keys, so adding `page_content` /
> `metadata` to the same line does not break the index push. The index-push phase
> reads the same lines to reconstruct Datastore documents.

### `gcs_uploader.py` (unchanged contract)

`upload_shards(shards, brand_uuid, run_id)` still returns the `gs://` staging
prefix and aborts on any partial upload (`GCSUploadError`). No behavior change; it
now uploads wider lines. See #[[file:apps/ai_service/gcs_uploader.py]].

### `index_updater.py` — `IndexUpdater` (extended for Datastore + read-back)

- `batch_update(contents_delta_uri)` — unchanged; pushes embeddings to the index
  from the staged prefix.
- `remove_soft_deleted()` — unchanged index removal, but now paired with a new
  Datastore removal so delete-sync reconciles both stores.
- New `write_documents(documents)` — writes `page_content` + `metadata` docs into
  Datastore keyed by the deterministic vector id, via the langchain document
  store already wired on `connection.vector_store` (the Infiniti `add_texts`-style
  write). Reuses `vector_store.document_storage` — no new client.
- New `remove_documents(ids)` — removes Datastore docs for soft-deleted ids in
  the run's scope.

See #[[file:apps/ai_service/index_updater.py]].

### `tasks.py` — stage tasks (modified) + new push task

- `run_catalog_ingestion` (modified) — remove the `vector_store_available()`
  gate, the `updater.batch_update(...)` call, and the `remove_soft_deleted()`
  call. Add `staging_uri` recording. Keep marking `succeeded` with
  `extracted_count` / `embedded_count`.
- `batch_embed_and_ingest` (already stages to GCS) — verify it stays index-free;
  it already records `staging_uri` and does not push. No functional change beyond
  the wider self-contained line shape flowing through `BatchFormatter`.
- `push_staged_run` (new, `RetryableTask`) — the index-push task (see below).

### `serializers.py` — `IndexPushRequestSerializer` (new)

Validates the push request body: `run_id` (UUID). All other push inputs are
resolved server-side. `IngestionRunSerializer` is unchanged and already surfaces
`upserted_count`, `removed_count`, `status`, `error_detail`, and `staging_uri`
for progress polling (Req 7.5). See #[[file:apps/ai_service/serializers.py]].

### `views.py` — `IndexPushAPIView` (new) + `urls.py` route (new)

New brand-scoped `IsAuthenticated` endpoint that validates the target run,
enqueues `push_staged_run`, and returns 202. Existing run status endpoints on
`IngestionRunViewSet` report progress. See #[[file:apps/ai_service/views.py]] and
#[[file:apps/ai_service/urls.py]].

## Data Models

No schema change. `IngestionRun` (#[[file:apps/ai_service/models.py]]) already has
every field the two phases need:

| Field | Phase | Meaning |
| --- | --- | --- |
| `status` | both | `pending -> running -> succeeded/failed`, reused per phase |
| `staging_uri` | stage writes / push reads | `gs://` prefix of the self-contained artifact |
| `extracted_count`, `embedded_count` | stage | counts recorded at end of staging |
| `upserted_count` | push | number of vectors/documents added by the push |
| `removed_count` | push | number removed by delete-sync |
| `error_detail` | both | honest failure reason |
| `task_id` | both | Celery task id for progress correlation |
| `started_at`, `finished_at` | both | timing |

**Run lifecycle across the two phases:** a run reaches `succeeded` at the end of
staging (artifact written, `staging_uri` set). The index-push then transitions the
same run `running -> succeeded/failed` again for the push. A run is **pushable**
when its `staging_uri` is set and it is not currently `running` a push. Because a
single `status` field is reused, "pushable" is defined as `status == succeeded and
staging_uri != ""` (staging finished, artifact present). This keeps the model
unchanged; the tradeoff is captured in Assumptions & Tradeoffs.

### Self-contained staged JSONL line shape

Each line in the staged artifact is one datapoint:

```json
{
  "id": "brand_uuid:outlet_uuid:external_key",
  "embedding": [768 floats],
  "restricts": [
    {"namespace": "brand_uuid", "allow": ["<BrandAccount.id>"]},
    {"namespace": "outlet_uuid", "allow": ["<Outlet.id>"]},
    {"namespace": "category_top", "allow": ["<top category name>"]},
    {"namespace": "category_path", "allow": ["<Shoes > Sneakers>"]},
    {"namespace": "in_stock", "allow": ["true"]}
  ],
  "crowding_tag": "<brand_uuid>",
  "page_content": "<name>\n<description>\n<category_path>\n<attr lines>",
  "metadata": { "...full metadata contract, see below..." }
}
```

`id`, `embedding`, and `restricts` drive the index push (Req 3.1). `page_content`
and `metadata` drive the Datastore document write (Req 3.2). Path B produces the
same shape from each item's `id`, `text` (-> `page_content`), and `metadata`
(Req 3.3).

### Metadata contract (Requirement 4)

Assembled by the extractor at stage time and frozen into the artifact `metadata`
object. Null/blank optional source fields become safe empty values (`""` for
strings, `{}`/`[]` for structured fields), never omitted (Req 4.6). No consumer
PII is included (Req 4.5).

| Group | Keys | Source |
| --- | --- | --- |
| Brand | `brand_uuid`, `brand_name`, `brand_slug` | `Product.brand_account` (id/name/slug) |
| Outlet | `outlet_uuid`, `outlet_name`, `outlet_phone`, `outlet_address`, `outlet_operating_hours`, `outlet_tax_id`, `outlet_registration_id` | `Product.outlet` |
| Category | `category_top`, `category_path`, `category_name`, subcategory chain | `Product.category` (`top_category()`, `category_path()`, `name`) |
| Product | `external_key`, `name`, `description`, `in_stock`, `updated_at` | `Product` |
| Attributes | flattened free-form `attr_*` | `Product.attributes` (namespaced) |

`updated_at` is serialized as an ISO-8601 string. `outlet_operating_hours` is a
JSON object (or `{}` when null). For Path B (generic items) the metadata is taken
as-supplied from the item's `metadata` dict; the contract above is Path A's
responsibility.

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid
executions of a system — a formal statement about what the system should do.
Properties bridge human-readable specifications and machine-verifiable correctness
guarantees.*

Each property below is implemented as a single Hypothesis test at >=100 iterations,
tagged `# Feature: deferred-index-push, Property {n}: {text}`. All Vertex/GCS/
Datastore boundaries are mocked so no property test makes a real network call.

### Property 1: Staging performs no index or Datastore mutation

*For any* set of catalog products (Path A) or generic items (Path B), running the
stage phase never invokes `IndexUpdater.batch_update()`, `remove_soft_deleted()`,
the Datastore document write, or any index remove — the index and Datastore are
left untouched by staging.

**Validates: Requirements 1.1, 1.2, 1.4**

### Property 2: Staging records success, counts, and staging_uri

*For any* set of products that produces a non-empty embedded batch, a successful
stage run ends with `status == succeeded`, `extracted_count` and `embedded_count`
equal to the number of products extracted and lines embedded, and `staging_uri`
set to the uploader's returned `gs://` prefix.

**Validates: Requirements 1.3, 1.4**

### Property 3: Staging consults only the embedding gate

*For any* stage run, the availability check calls `embedding_available()` and does
not call `vector_store_available()`.

**Validates: Requirements 2.1**

### Property 4: Staging gate outcome follows embedding availability alone

*For any* stage run, when `embedding_available()` is `False` the run fails with
`error_detail` equal to the embedding model's `unavailable_reason` and no GCS
upload occurs; when `embedding_available()` is `True` the run succeeds and uploads
to GCS even if the vector store is a dummy.

**Validates: Requirements 2.2, 2.3**

### Property 5: Self-contained JSONL line shape across paths

*For any* datapoint (from Path A products or Path B generic items), the formatted
JSONL line is valid JSON containing `id`, `embedding`, `restricts`, `page_content`,
and a `metadata` object, with `page_content` and `metadata` equal to the inputs.

**Validates: Requirements 3.1, 3.2, 3.3**

### Property 6: Artifact round-trip reconstructs the Datastore document

*For any* datapoint, formatting it into a JSONL line and then parsing that line in
the index-push reader recovers a `(page_content, metadata)` pair identical to the
originals, with no access to the catalog database.

**Validates: Requirements 3.4**

### Property 7: Metadata contract completeness

*For any* product, the staged metadata contains every required key — brand
(`brand_uuid`, `brand_name`, `brand_slug`), outlet (`outlet_uuid`, `outlet_name`,
`outlet_phone`, `outlet_address`, `outlet_operating_hours`, `outlet_tax_id`,
`outlet_registration_id`), category (`category_top`, `category_path`,
`category_name`), product (`external_key`, `name`, `description`, `in_stock`,
`updated_at`), and one `attr_{k}` key for each key `k` in the product's
`attributes`.

**Validates: Requirements 4.1, 4.2, 4.3, 4.4**

### Property 8: Metadata excludes consumer PII

*For any* product, every key in the staged metadata belongs to the allowed catalog
contract set (brand/outlet/category/product fields plus `attr_*`), so no
consumer/user PII field is ever present.

**Validates: Requirements 4.5**

### Property 9: Safe empty values for null or blank optional fields

*For any* product with any subset of its optional source fields null or blank
(e.g. `description`, `category`, `outlet_operating_hours`, `outlet_tax_id`,
`outlet_registration_id`), building the metadata never raises and every required
key is still present with a safe empty value rather than being omitted.

**Validates: Requirements 4.6**

### Property 10: Push writes Datastore documents keyed by deterministic id

*For any* staged artifact, the index-push writes exactly one Datastore document per
line, keyed by that line's `id`, whose `page_content` and `metadata` equal the
line's values.

**Validates: Requirements 5.3**

### Property 11: Push records upserted and removed counts and status

*For any* staged artifact and any set of soft-deleted ids in scope, a successful
push ends with `upserted_count` equal to the number of added datapoints,
`removed_count` equal to the number of reconciled soft-deleted ids, and
`status == succeeded`.

**Validates: Requirements 5.4, 6.4**

### Property 12: Push fails honestly with no partial write when the store is down

*For any* push, when `vector_store_available()` is `False` the run is marked
`failed` with `error_detail` equal to the store's `unavailable_reason`, and no
index write and no Datastore document write occur.

**Validates: Requirements 5.5**

### Property 13: Push failure at any stage marks failed and re-raises

*For any* push where a stage (artifact read, index push, document write, or
delete-sync) raises, the run is marked `failed` with an honest `error_detail`
carrying the real reason and the exception is re-raised so `RetryableTask` handles
retry/DLQ.

**Validates: Requirements 5.6**

### Property 14: Delete-sync reconciles both stores in one push

*For any* push over a run's scope, the soft-deleted products' deterministic ids are
removed from both the Vertex index and Datastore, and the newly staged datapoints
are added to both the index and Datastore, within the same push.

**Validates: Requirements 6.1, 6.2, 6.3**

## Error Handling

**Honest failure** — no phase reports empty success on a degraded dependency;
every failure surfaces a real reason and never leaves a half-written store.

- **Stage phase gate:** staging aborts before any GCS upload when
  `embedding_available()` is `False`; the run is marked `failed` with
  `error_detail` set from the embedding model's `unavailable_reason`. The vector
  store is never consulted during staging (Req 2.1, 2.2).
- **Stage phase upload:** a partial GCS upload raises `GCSUploadError`
  (#[[file:apps/ai_service/gcs_uploader.py]]); the run is marked `failed` and no
  `staging_uri` is recorded, so the run is not pushable.
- **Index-push gate:** the push aborts before any index or Datastore write when
  `vector_store_available()` is `False`; the run is marked `failed` with the
  store's `unavailable_reason` and there is no partial write (Req 5.5). The API
  edge returns 503 with the same reason (Req 7.4).
- **Index-push stage failures:** a failure in artifact read, index `batch_update`,
  Datastore document write, or delete-sync marks the run `failed` with an honest
  `error_detail` and re-raises so `RetryableTask` (#[[file:apps/core/tasks_base.py]])
  applies exponential backoff (`max_retries=3`) and routes to the `FailedTask` DLQ
  on exhaustion (Req 5.6).
- **Idempotency on retry:** because vector ids are deterministic, re-running a push
  re-upserts the same ids (index) and overwrites the same document keys
  (Datastore), so a retried push converges rather than duplicating.
- **Endpoint validation:** a non-pushable target run (missing `staging_uri`, or a
  status that is not `succeeded`) returns a 4xx with a clear reason before any task
  is enqueued (Req 7.3); a cross-brand run returns 404 (Req 7.2).

## Testing Strategy

Django `TestCase` + Hypothesis; run with `make test-ai_service` (or
`docker compose exec web python manage.py test apps.ai_service`). Property tests use
`hypothesis` at `settings(max_examples>=100)`. Property-based testing applies here
because the core logic (formatter line shape, artifact round-trip, metadata
assembly, count bookkeeping, gate outcomes, delete-sync id reconciliation) is pure
and has universal properties over a large input space; the Vertex/GCS/Datastore
boundaries are I/O and are covered by mock-based example tests instead.

**Mocking (mandatory — zero real network calls, Req 8.5):**
- Patch `connection.embedding_model.embed_documents`, `connection.get_bucket` (mock
  blob upload/download), `connection.vector_store` (index + `document_storage`), and
  `IndexUpdater`'s Vertex handle. Never hit real GCS/Vertex/Datastore.
- Toggle `connection.embedding_available` / `connection.vector_store_available` via
  patched dummies to drive gate branches.
- Celery: eager mode or assert on `.delay` rather than running real async work.

**Property tests (Correctness Properties 1-14):** one Hypothesis test each, tagged
`# Feature: deferred-index-push, Property {n}: {text}`. High-value candidates:
Property 6 (artifact round-trip), Property 7 (metadata completeness), Property 5
(self-contained line), Property 12 (no partial write), Property 14 (delete-sync).

**Example / integration tests (interaction and state-machine coverage):**
- **Stage phase (Path A):** no index/Datastore write occurs and `staging_uri` is set
  with everything mocked (Req 8.1); the vector-store gate is never called (Req 2.1).
- **Index-push task interactions:** the artifact at `run.staging_uri` is read
  (Req 5.1); `batch_update` is called with the staged prefix (Req 5.2); the document
  store and index removal are each invoked (Req 8.3).
- **Index-push endpoint:** 202 with `task_id` + run status on a pushable run (Req 7.1);
  401/403 unauthenticated and 404 cross-brand (Req 7.2); 4xx on non-pushable run
  (Req 7.3); 503 when the store is down (Req 7.4); run status endpoints report
  progress after enqueue (Req 7.5, 8.4).

## Assumptions & Tradeoffs

- **Single `status` field reused across phases** — the design reuses
  `IngestionRun.status` for both the stage and push lifecycles rather than adding a
  separate push-status field, keeping the model unchanged. "Pushable" is therefore
  `status == succeeded and staging_uri != ""`. Tradeoff: a completed staging and a
  completed push both read as `succeeded`; operators distinguish them via
  `upserted_count`/`removed_count` (set only by the push) and `finished_at`. If
  clearer phase separation is later needed, a `push_status` field can be added.
- **Self-contained artifact widens each JSONL line** — carrying `page_content` and
  full `metadata` alongside the embedding increases artifact size. This is the
  deliberate cost of full decoupling (the push never re-queries the catalog DB,
  Req 3.4). Vertex ignores the extra keys during batch update.
- **Path B metadata is trusted as supplied** — for generic items the metadata
  contract of Requirement 4 is Path A's responsibility; Path B carries the caller's
  `metadata` dict as-is into the self-contained line.
- **Delete-sync scope** — soft-deleted id resolution reuses
  `IndexUpdater._soft_deleted_ids()` / `search_ids_by_prefix` for the run's
  brand/outlet scope; a run pushes adds and removes for that scope together, so the
  index and Datastore stay consistent per push.
- **No new Vertex/GCS/Datastore clients** — the push reuses
  `connection.vector_store` (index + `document_storage`) and `IndexUpdater`; this
  keeps the honest-failure contract and ADC handling in one place
  (#[[file:apps/ai_service/connection.py]]).
