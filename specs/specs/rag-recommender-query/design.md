# Design: RAG Recommender Query Endpoint

**Spec ID:** rag-recommender-query
**Date:** 2025-05-27
**Status:** Draft

## Overview

This feature adds a synchronous, read-path DRF endpoint — `POST /api/v1/ai/recommendations/query/` — that embeds a free-text query and runs a similarity search against the existing global Vertex AI Vector Search index, returning up to the top-10 threshold-filtered matches. It implements the query-by-keyword core of WBS Task 4.1.3 (#[[file:docs/wbs/rag-recommendation-pipeline-wbs.md]]).

The design reuses the shared `apps/ai_service/connection.py` embedding model and vector store — **no new Vertex client is constructed** — and mirrors the honest-failure contract already established by `_unavailable_response()` in `apps/ai_service/views.py`: when the embedding model or vector store is a dummy (degraded/unconfigured), the endpoint returns a truthful `503` with the component's `unavailable_reason` rather than a misleading empty `200`.

The retrieval logic (embed → search → normalize → filter → rank → truncate) is factored into a thin, testable service module (`apps/ai_service/recommender.py`) so the view stays a thin HTTP shell and the pure logic is property-testable without network I/O.

**Explicitly not in this design:** no new DB models, no migrations, no Celery tasks (this is a synchronous request/response read path), no re-ranking (WBS 4.1.2), no brand/mode/area restrict filtering, no Redis caching.

## Architecture

### Request flow

```mermaid
sequenceDiagram
    participant C as Client
    participant V as RecommenderQueryAPIView.post
    participant S as RecommenderQueryRequestSerializer
    participant Conn as connection (embedding_model / vector_store)
    participant R as recommender_search()

    C->>V: POST /api/v1/ai/recommendations/query/ {query, threshold?}
    Note over V: IsAuthenticated -> 401 if unauthenticated (Req 4.1, 4.2)
    V->>S: validate(request.data)
    S-->>V: 400 on bad query/threshold (Req 1.8, 2.6, 2.7, 4.3, 4.4)
    Note over V: Validation runs BEFORE any embed/search
    V->>Conn: embedding_available()?  (Req 3.1 — checked first)
    Conn-->>V: False -> 503 embedding reason (Req 3.2)
    V->>Conn: vector_store_available()? (Req 3.1 — checked second)
    Conn-->>V: False -> 503 store reason (Req 3.3)
    Note over V: Resolve Effective_Threshold (request else RAG_MATCH_THRESHOLD) (Req 2.3-2.5)
    V->>R: recommender_search(query, threshold=effective)
    R->>Conn: embedding_model.embed_query(query)  (Req 1.2)
    R->>Conn: vector_store.similarity_search_by_vector_with_score(vec, k=candidate_k)
    Conn-->>R: [(Document, raw_score), ...]  (or raises -> 503, Req 1.10)
    R-->>V: [{id, page_content, metadata, match_score}, ...]  filtered+ranked+<=10
    V-->>C: 200 {results, no_results} (Req 1.3, 1.9, 2.8)
```

### Ordering guarantees (from requirements)

1. **Auth first** — `IsAuthenticated` rejects unauthenticated callers with `401` before the handler body runs, so no embed/search occurs (Req 1.7, 4.1, 4.2).
2. **Input validation second** — the serializer rejects a bad `query`/`threshold` with `400` before any embedding or search (Req 1.8, 2.6, 2.7, 4.3, 4.4).
3. **Availability gate third** — `embedding_available()` is evaluated **before** `vector_store_available()` (Req 3.1), each returning a `503` with the respective `unavailable_reason` (Req 3.2, 3.3).
4. **Retrieval last** — only a valid, authenticated, backend-available request reaches `recommender_search`.

## Components and Interfaces

### 1. View — `apps/ai_service/views.py`

```python
class RecommenderQueryAPIView(APIView):
    permission_classes = [IsAuthenticated]  # Req 4.2 -> 401 unauth (Req 4.1)

    def post(self, request):
        # 1. Validate input BEFORE any embed/search (Req 1.8, 2.6, 2.7, 4.3, 4.4)
        serializer = RecommenderQueryRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)  # -> 400
        query = serializer.validated_data["query"]
        threshold = serializer.validated_data.get("threshold")  # may be absent

        # 2. Availability gate — embedding checked first (Req 3.1)
        if not connection.embedding_available():
            return _unavailable_response(connection.embedding_model)  # Req 3.2
        if not connection.vector_store_available():
            return _unavailable_response(connection.vector_store)      # Req 3.3

        # 3. Effective_Threshold (Req 2.3-2.5)
        effective = threshold if threshold is not None \
            else settings.RAG_MATCH_THRESHOLD

        # 4. Retrieve (raises -> 503, Req 1.10)
        try:
            results = recommender_search(query, threshold=effective)
        except RecommenderUnavailableError as exc:
            return Response({"detail": str(exc)},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)  # Req 1.10, 3.5

        return Response(
            {"results": results, "no_results": len(results) == 0},  # Req 1.3, 1.9, 2.8
            status=status.HTTP_200_OK,
        )
```

`POST`-only `APIView` yields DRF's automatic `405` for other methods (Req 4.5, 4.6).

### 2. Honest-failure helper — extend `_unavailable_response`

The existing `_unavailable_response()` reads only `connection.vector_store`. Extend it to accept an optional component so the new view can surface the **embedding** reason too, without breaking existing callers (all call it with no argument):

```python
def _unavailable_response(component=None):
    """503 carrying the component's honest unavailable_reason.

    Defaults to the vector store so existing ingestion callers are unchanged
    (Req 3.4 fallback via getattr default).
    """
    target = component if component is not None else connection.vector_store
    reason = getattr(target, "unavailable_reason", "service unavailable")  # Req 3.4
    return Response({"detail": reason},  # Req 3.5 — only `detail`, no `results`
                    status=status.HTTP_503_SERVICE_UNAVAILABLE)
```

This keeps a single honest-failure helper (surgical, no duplicate style). The `getattr` default satisfies Req 3.4 (non-empty fallback when `unavailable_reason` is absent).

### 3. Serializers — `apps/ai_service/serializers.py`

```python
class RecommenderQueryRequestSerializer(serializers.Serializer):
    """POST body for the recommender query endpoint.

    trim_whitespace + min_length=1 rejects empty / whitespace-only queries
    (Req 1.8, 4.3); max_length=1000 rejects oversized queries (Req 4.4).
    threshold is an optional FloatField bounded to [0,1]; DRF rejects
    non-numeric (Req 2.6) and out-of-range (Req 2.7) values with a 400.
    """
    query = serializers.CharField(
        trim_whitespace=True, min_length=1, max_length=1000
    )
    threshold = serializers.FloatField(
        required=False, min_value=0.0, max_value=1.0
    )
```

DRF's `CharField(trim_whitespace=True, min_length=1)` treats a whitespace-only string as empty and raises the "blank"/"too short" `400` naming the `query` field (Req 1.8, 4.3). `max_length` is applied to the trimmed value (Req 4.4). `FloatField` bounds cover Req 2.6/2.7. A missing `threshold` is simply absent from `validated_data`, letting the view fall back to the setting (Req 2.3).

**Response shape** is a plain dict (mirroring the existing views, which return plain dicts rather than output serializers). Each result item: `{"id": str, "page_content": str, "metadata": dict, "match_score": float}` (Req 1.3). Documented in Data / Response shape below.

### 4. Recommender service — new `apps/ai_service/recommender.py`

```python
class RecommenderUnavailableError(Exception):
    """Raised when the embedder or store errors mid-request (-> view 503, Req 1.10)."""


# Fetch a small multiple of top_k so post-threshold truncation to 10 is stable.
CANDIDATE_MULTIPLIER = 5


def normalize_score(raw_score: float) -> float:
    """Convert the store's raw score into a cosine similarity in [0.0, 1.0].

    DESIGN ASSUMPTION / RISK (verify against the live index — index metric is
    COSINE per the WBS):
      * If the store returns a cosine DISTANCE d in [0, 2],
        similarity = 1 - d / 2.
      * If the store already returns a [0, 1] relevance score, it passes
        through (values already in range are unaffected by the clamp).
    The result is always clamped to [0.0, 1.0] (Req 1.6). This is the single
    documented seam to adjust once live score semantics are confirmed.
    """
    similarity = 1.0 - (raw_score / 2.0)
    return max(0.0, min(1.0, similarity))


def recommender_search(query_text, top_k=10, threshold=0.70):
    """Embed the query, search, normalize, filter, rank, truncate.

    Returns a list of {id, page_content, metadata, match_score} dicts,
    ordered by match_score descending (Req 1.4), at most `top_k` (Req 1.5).
    Every returned match_score >= threshold (Req 2.1/2.2) and in [0,1] (Req 1.6).

    Raises RecommenderUnavailableError if the embedder or store errors
    (Req 1.10). Reuses connection — no new client.
    """
    try:
        embedding = connection.embedding_model.embed_query(query_text)  # Req 1.2
        candidate_k = max(top_k, top_k * CANDIDATE_MULTIPLIER)
        raw = connection.vector_store.similarity_search_by_vector_with_score(
            embedding, k=candidate_k
        )
    except Exception as exc:  # store/embedder failure -> honest 503
        raise RecommenderUnavailableError(str(exc)) from exc

    scored = []
    for document, raw_score in raw:
        score = normalize_score(raw_score)
        if score >= threshold:                    # Req 2.1, 2.2
            scored.append({
                "id": _document_id(document),
                "page_content": document.page_content,
                "metadata": document.metadata,
                "match_score": score,
            })
    scored.sort(key=lambda r: r["match_score"], reverse=True)  # Req 1.4
    return scored[:top_k]                                        # Req 1.5
```

`embed_query` is the query-side path on `VertexAIEmbeddings`, which Vertex issues with the `RETRIEVAL_QUERY` task type — distinct from `embed_documents`/`RETRIEVAL_DOCUMENT` used by the indexing path in `apps/ai_service/embedder.py` (Req 1.2).

**`candidate_k` decision:** the store is asked for `top_k * 5` candidates so that threshold filtering does not starve the top-10 (a strictly larger candidate set makes the returned top-10 stable when many candidates fall below threshold). Documented here; can be tuned without changing the contract.

**`_document_id(document)`** — the datapoint id is carried on the LangChain `Document`. Resolve it from `metadata` first, falling back to a document key/`id` attribute:

```python
def _document_id(document):
    return (document.metadata or {}).get("id") \
        or getattr(document, "id", None) \
        or (document.metadata or {}).get("datapoint_id", "")
```

The exact id carrier is a **risk to confirm against the live store** (metadata key vs. doc key); it is isolated in this one helper.

### 5. Settings — `pulse/settings/base.py`

Add near the existing Vertex/GCS block (after `VECTOR_SEARCH_STAGING_BUCKET`):

```python
RAG_MATCH_THRESHOLD = float(get_env("RAG_MATCH_THRESHOLD", "0.70", required=False))
```

Default `0.70` satisfies Req 2.4; `float(...)` matches the existing numeric-setting style (`EMAIL_PORT`, `CELERY_WORKER_CONCURRENCY`).

### 6. URL — `apps/ai_service/urls.py`

Add to `urlpatterns` (under the existing `/api/v1/ai/` mount):

```python
path(
    "recommendations/query/",
    RecommenderQueryAPIView.as_view(),
    name="recommender-query",
),
```

## Data / Response Shape

**Request body**
```json
{ "query": "waterproof hiking boots", "threshold": 0.75 }
```
`threshold` is optional.

**200 — with results** (Req 1.3, 1.4, 1.5)
```json
{
  "results": [
    { "id": "b1o1:SKU-001", "page_content": "Trail Boot ...",
      "metadata": { "brand_uuid": "3fa8...", "in_stock": true },
      "match_score": 0.91 },
    { "id": "b1o1:SKU-044", "page_content": "Hiking Shoe ...",
      "metadata": { "brand_uuid": "3fa8..." },
      "match_score": 0.78 }
  ],
  "no_results": false
}
```

**200 — no qualifying results** (Req 1.9, 2.8)
```json
{ "results": [], "no_results": true }
```

**400 — invalid query / threshold** (Req 1.8, 2.6, 2.7, 4.3, 4.4)
```json
{ "query": ["This field may not be blank."] }
```
```json
{ "threshold": ["Ensure this value is less than or equal to 1.0."] }
```

**401 — unauthenticated** (Req 4.1)
```json
{ "detail": "Authentication credentials were not provided." }
```

**405 — non-POST method** (Req 4.6)
```json
{ "detail": "Method \"GET\" not allowed." }
```

**503 — embedding or vector store unavailable, or backend error** (Req 1.10, 3.2–3.5)
```json
{ "detail": "embedding model config incomplete — missing or empty settings: VERTEX_EMBEDDING_MODEL" }
```
The `503` body contains **only** `detail` — never a `results` key (Req 3.5).

## Data Models

This feature introduces **no new database models and no migrations** — it is a synchronous read-path endpoint over the existing Vertex vector store. The only data structures are request/response DTOs and the in-memory result item.

- **Request DTO** (validated by `RecommenderQueryRequestSerializer`): `query: str` (trimmed, 1–1000 chars), optional `threshold: float` in `[0.0, 1.0]`.
- **Result item** (plain dict, one per match in the `results` list): `id: str`, `page_content: str`, `metadata: dict`, `match_score: float` (cosine similarity in `[0.0, 1.0]`).
- **Response envelope**: `{ "results": [ <result item>, ... ], "no_results": bool }` on HTTP 200; `{ "detail": str }` on 4xx/503.
- **Persisted state:** none. No Django model, no table, no migration, no cache entry is created or modified by this endpoint.

## Error Handling

| Condition | Requirement | Status | Body | Embed/Search performed? |
|---|---|---|---|---|
| Unauthenticated | 1.7, 4.1, 4.2 | 401 | `{detail}` credential error | No |
| Missing / non-string / empty / whitespace `query` | 1.8, 4.3 | 400 | `{query: [...]}` | No |
| `query` > 1000 chars (trimmed) | 4.4 | 400 | `{query: [...]}` | No |
| Non-numeric `threshold` | 2.6 | 400 | `{threshold: [...]}` | No |
| `threshold` out of `[0,1]` | 2.7 | 400 | `{threshold: [...]}` | No |
| `embedding_available()` False (checked first) | 3.1, 3.2 | 503 | `{detail}` = embedding reason | No |
| `vector_store_available()` False | 3.3 | 503 | `{detail}` = store reason | No |
| Unavailable component missing `unavailable_reason` | 3.4 | 503 | `{detail}` = fallback string | No |
| Embedder/store raises during retrieval | 1.10 | 503 | `{detail}` = error reason | Attempted, caught |
| Non-POST method | 4.5, 4.6 | 405 | `{detail}` method not allowed | No |
| Valid, zero matches | 1.9 | 200 | `{results: [], no_results: true}` | Yes |
| Valid, no scores ≥ threshold | 2.8 | 200 | `{results: [], no_results: true}` | Yes |
| Valid, matches found | 1.3 | 200 | `{results: [...], no_results: false}` | Yes |

On every `503` path the response omits `results` (Req 3.5, 3.6), so a degraded backend is never misrepresented as a healthy empty `200`.

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Normalized score is always in range

*For any* raw store score, `normalize_score(raw)` returns a value in the inclusive range `[0.0, 1.0]`.

**Validates: Requirements 1.6**

### Property 2: Threshold membership

*For any* list of `(Document, raw_score)` pairs and *any* threshold `t` in `[0, 1]`, a match appears in the pre-truncation result set **if and only if** its normalized `match_score` is greater than or equal to `t`; consequently every returned entry has `match_score >= t`.

**Validates: Requirements 2.1, 2.2**

### Property 3: Results are sorted by descending score

*For any* list of scored documents, the returned `results` are ordered so that each entry's `match_score` is greater than or equal to the next entry's.

**Validates: Requirements 1.4**

### Property 4: At most ten results

*For any* number of qualifying matches, the returned `results` list contains at most 10 entries.

**Validates: Requirements 1.5**

### Property 5: Result item shape

*For any* non-empty search output, every entry in `results` contains exactly the keys `id`, `page_content`, `metadata`, and `match_score`, with `match_score` in `[0.0, 1.0]`.

**Validates: Requirements 1.3, 1.6**

### Property 6: Honest failure carries no results key

*For any* availability-gate failure (embedding unavailable, or store unavailable, or a backend error during retrieval), the response is `503` and its body contains only a `detail` field and never a `results` key.

**Validates: Requirements 3.5, 3.6, 1.10**

### Property 7: Determinism under fixed inputs

*For any* fixed query and threshold, given a mocked embedder and store returning the same `(Document, raw_score)` pairs, repeated calls to `recommender_search` produce identical `results` (same ids, order, and scores).

**Validates: Requirements 1.3, 1.4, 1.5**

## Testing Strategy

Property-based testing **is appropriate** here: `normalize_score` is a pure function and `recommender_search`'s filter/rank/truncate logic has clear universal invariants over a large input space. External I/O (Vertex embed + vector search) is mocked so no property test issues a network call. This mirrors the existing `test_pbt_*` suite in `apps/ai_service/tests` (plain `hypothesis` + `unittest.TestCase`).

### Unit / example tests (`apps/ai_service/tests/test_recommender.py`, `test_views.py`, `test_serializers.py`)

Mock `connection.embedding_model.embed_query` and `connection.vector_store.similarity_search_by_vector_with_score` — no real network.

- **Embedding path (Req 1.1, 1.2):** `recommender_search` calls `embed_query` (not `embed_documents`); search receives the returned embedding.
- **Zero matches (Req 1.9):** store returns `[]` → `200`, `results == []`, `no_results is True`.
- **No qualifying scores (Req 2.8):** all below threshold → `200`, empty `results`, `no_results is True`.
- **Backend raises (Req 1.10):** `embed_query` / search raises → view returns `503`, body has no `results`.
- **Availability gate order (Req 3.1–3.4):** embedding `False` → `503` with embedding reason and search not called; embedding `True` + store `False` → `503` with store reason; component without `unavailable_reason` → `503` with non-empty fallback.
- **Threshold resolution (Req 2.3–2.5):** omitted → `settings.RAG_MATCH_THRESHOLD`; valid in-range override applied over the setting.
- **Settings default (Req 2.4):** `settings.RAG_MATCH_THRESHOLD == 0.70` when unset (smoke).
- **Auth (Req 1.7, 4.1, 4.2):** `APIClient` without auth → `401`; embed/search mocks not called. `force_authenticate` for the happy paths.
- **Validation edges (Req 1.8, 2.6, 2.7, 4.3, 4.4):** missing / non-string / `""` / `"   "` query → `400`; `query` of 1001 chars → `400` (1000 accepted, boundary); `threshold` `"abc"` → `400`; `threshold` `-0.1` / `1.1` → `400`; assert no embed/search on every `400`.
- **Method routing (Req 4.5, 4.6):** reverse `"recommender-query"` resolves; `GET`/`PUT`/`DELETE` → `405`.

### Property-based tests (`apps/ai_service/tests/test_pbt_recommender.py`)

Use `hypothesis` with `unittest.TestCase`, minimum **100 iterations** per property (`@settings(max_examples=...)`), mocking the store/embedder. Tag each test:

`# Feature: rag-recommender-query, Property {n}: {property text}`

| Test | Property | Generators |
|---|---|---|
| `test_normalize_score_in_range` | P1 | arbitrary floats incl. negatives, `> 2`, boundaries (NaN excluded) |
| `test_threshold_membership` | P2 | list of `(page_content, metadata, raw_score)` + threshold in `[0,1]` |
| `test_results_sorted_descending` | P3 | list of scored docs |
| `test_at_most_ten_results` | P4 | ≥ 11 qualifying docs |
| `test_result_item_shape` | P5 | non-empty scored-doc lists |
| `test_no_results_key_on_503` | P6 | parametrized over the three failure branches |
| `test_determinism` | P7 | fixed query/threshold, same mocked store output |

Each PBT constructs lightweight fake `Document` objects (`.page_content`, `.metadata`) and drives `recommender_search` / `normalize_score` directly, keeping the logic layer verifiable independently of the HTTP and Vertex layers.

## Design Decisions & Risks

- **Distance→similarity semantics (verify against live index):** `normalize_score` assumes the store returns cosine distance in `[0, 2]` (`sim = 1 - d/2`), with pass-through+clamp if it already returns a `[0,1]` relevance score. This is isolated in one documented, unit-testable function to adjust once live semantics are confirmed. **Risk:** an incorrect assumption skews `match_score` and threshold filtering — but only this one function changes.
- **Datapoint id carrier (verify against live store):** `_document_id` resolves the id from `metadata` then a doc key/attr fallback. **Risk:** the live store may carry the id differently; isolated in one helper.
- **`candidate_k = top_k * 5`:** fetch a multiple so post-threshold truncation to 10 stays stable; tunable without contract change.
- **Single honest-failure helper:** `_unavailable_response` is extended (optional component arg, default = vector store) rather than duplicated, keeping existing ingestion callers unchanged.
- **No DB / migration / Celery footprint:** synchronous read path only, by design.
