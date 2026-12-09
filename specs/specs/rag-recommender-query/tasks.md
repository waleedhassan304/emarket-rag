# Implementation Plan: RAG Recommender Query Endpoint

**Spec ID:** rag-recommender-query
**Date:** 2025-05-27
**Status:** Complete

## Overview

Implement the synchronous `POST /api/v1/ai/recommendations/query/` read-path endpoint bottom-up in `apps/ai_service`: add the `RAG_MATCH_THRESHOLD` setting and the pure retrieval logic module first (with its property-based tests), then the request serializer, then extend the honest-failure helper and add the thin view, then wire the URL, and finally add API/integration tests. No new DB models, migrations, or Celery tasks. All external I/O (Vertex embed + vector search) is mocked in tests — no real network. Tests run under `pulse.settings.testing`.

## Tasks

- [x] 1. Add `RAG_MATCH_THRESHOLD` setting and implement the recommender service module
  - [x] 1.1 Add the `RAG_MATCH_THRESHOLD` setting
    - In `pulse/settings/base.py`, near the existing Vertex/GCS block (after `VECTOR_SEARCH_STAGING_BUCKET`, alongside `VERTEX_*` and `GCS_BUCKET`), add:
      `RAG_MATCH_THRESHOLD = float(get_env("RAG_MATCH_THRESHOLD", "0.70", required=False))`
    - Match the existing numeric-setting style (e.g. `EMAIL_PORT`, `CELERY_WORKER_CONCURRENCY`)
    - _Requirements: 2.3, 2.4_

  - [x] 1.2 Create `apps/ai_service/recommender.py` with the exception, constant, and pure helpers
    - Define `RecommenderUnavailableError(Exception)` raised when the embedder/store errors mid-request
    - Define module constant `CANDIDATE_MULTIPLIER = 5`
    - Implement `normalize_score(raw_score: float) -> float`: cosine distance→similarity via `1.0 - (raw_score / 2.0)`, clamped to `[0.0, 1.0]` with `max(0.0, min(1.0, ...))`
    - Implement `_document_id(document)`: resolve id from `metadata["id"]`, then `getattr(document, "id", None)`, then `metadata["datapoint_id"]`, defaulting to `""`
    - _Requirements: 1.6, 1.10_

  - [x] 1.3 Implement `recommender_search(query_text, top_k=10, threshold=0.70)` in `apps/ai_service/recommender.py`
    - Reuse the shared `connection` (import from `apps/ai_service/connection.py`) — construct no new Vertex client
    - Embed via `connection.embedding_model.embed_query(query_text)` (query-side path, distinct from indexing's `embed_documents`)
    - Compute `candidate_k = max(top_k, top_k * CANDIDATE_MULTIPLIER)` and call `connection.vector_store.similarity_search_by_vector_with_score(embedding, k=candidate_k)`
    - Wrap embedder/store calls in try/except; on any exception raise `RecommenderUnavailableError(str(exc)) from exc`
    - For each `(document, raw_score)`: compute `normalize_score`, keep only scores `>= threshold`, map to `{id, page_content, metadata, match_score}` using `_document_id`
    - Sort descending by `match_score`, truncate to `top_k`
    - _Requirements: 1.2, 1.4, 1.5, 1.6, 1.10, 2.1, 2.2_

  - [x] 1.4 Write property-based tests for `normalize_score` and `recommender_search` in `apps/ai_service/tests/test_pbt_recommender.py`
    - Use `hypothesis` + `unittest.TestCase`, `@settings(max_examples>=100)`, mocking store/embedder; build lightweight fake `Document` objects with `.page_content` / `.metadata`
    - Tag each test `# Feature: rag-recommender-query, Property N: ...`
    - **Property 1: Normalized score is always in range** — `test_normalize_score_in_range` (arbitrary floats incl. negatives, `> 2`, boundaries; NaN excluded). **Validates: Requirements 1.6**
    - **Property 2: Threshold membership** — `test_threshold_membership` (list of `(page_content, metadata, raw_score)` + threshold in `[0,1]`; every returned `match_score >= t`). **Validates: Requirements 2.1, 2.2**
    - **Property 3: Results sorted descending** — `test_results_sorted_descending`. **Validates: Requirements 1.4**
    - **Property 4: At most ten results** — `test_at_most_ten_results` (>=11 qualifying docs). **Validates: Requirements 1.5**
    - **Property 5: Result item shape** — `test_result_item_shape` (keys exactly `id`, `page_content`, `metadata`, `match_score`; score in `[0,1]`). **Validates: Requirements 1.3, 1.6**
    - **Property 7: Determinism under fixed inputs** — `test_determinism` (fixed query/threshold, same mocked store output → identical results). **Validates: Requirements 1.3, 1.4, 1.5**

  - [x] 1.5 Write example/unit tests for the recommender module in `apps/ai_service/tests/test_recommender.py`
    - Mock `connection.embedding_model.embed_query` and `connection.vector_store.similarity_search_by_vector_with_score` — no real network
    - Assert `recommender_search` calls `embed_query` (not `embed_documents`) and passes the returned embedding to search (Req 1.1, 1.2)
    - Zero matches: store returns `[]` → empty result list (Req 1.9)
    - No qualifying scores: all below threshold → empty result list (Req 2.8)
    - Backend raises: `embed_query`/search raises → `RecommenderUnavailableError` (Req 1.10)
    - Ranking/truncation: mixed scores return sorted-descending, `<=10` entries (Req 1.4, 1.5)
    - _Requirements: 1.1, 1.2, 1.4, 1.5, 1.9, 1.10, 2.8_

- [x] 2. Add the request serializer
  - [x] 2.1 Add `RecommenderQueryRequestSerializer` to `apps/ai_service/serializers.py`
    - `query = serializers.CharField(trim_whitespace=True, min_length=1, max_length=1000)`
    - `threshold = serializers.FloatField(required=False, min_value=0.0, max_value=1.0)`
    - _Requirements: 1.8, 2.6, 2.7, 4.3, 4.4_

  - [x] 2.2 Write unit tests for the serializer in `apps/ai_service/tests/test_serializers.py`
    - Missing / non-string / `""` / `"   "` query → invalid, error names `query` (Req 1.8, 4.3)
    - 1000-char query accepted (boundary); 1001-char query → invalid, error names `query` (Req 4.4)
    - `threshold` `"abc"` → invalid, error names `threshold` (Req 2.6); `threshold` `-0.1` / `1.1` → invalid (Req 2.7)
    - Omitted `threshold` → valid, absent from `validated_data` (Req 2.3)
    - _Requirements: 1.8, 2.3, 2.6, 2.7, 4.3, 4.4_

- [x] 3. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 4. Extend the honest-failure helper and add the view
  - [x] 4.1 Extend `_unavailable_response` in `apps/ai_service/views.py` to accept an optional component
    - Change signature to `_unavailable_response(component=None)`; `target = component if component is not None else connection.vector_store` (default keeps existing ingestion callers unchanged)
    - `reason = getattr(target, "unavailable_reason", "service unavailable")` (non-empty fallback)
    - Return `Response({"detail": reason}, status=status.HTTP_503_SERVICE_UNAVAILABLE)` — only `detail`, never `results`
    - Do not modify existing callers (they invoke it with no argument)
    - _Requirements: 3.2, 3.3, 3.4_

  - [x] 4.2 Add `RecommenderQueryAPIView` to `apps/ai_service/views.py`
    - `class RecommenderQueryAPIView(APIView)` with `permission_classes = [IsAuthenticated]`
    - `post(self, request)`: validate `RecommenderQueryRequestSerializer(data=request.data)` with `is_valid(raise_exception=True)` BEFORE any embed/search (400)
    - Availability gate: `if not connection.embedding_available(): return _unavailable_response(connection.embedding_model)` checked BEFORE `if not connection.vector_store_available(): return _unavailable_response(connection.vector_store)`
    - Resolve `effective = threshold if threshold is not None else settings.RAG_MATCH_THRESHOLD`
    - Call `recommender_search(query, threshold=effective)`; on `RecommenderUnavailableError` return `503` with `{"detail": str(exc)}` (no `results`)
    - On success return `Response({"results": results, "no_results": len(results) == 0}, status=200)`
    - Import `RecommenderQueryRequestSerializer`, `recommender_search`, `RecommenderUnavailableError`, and `settings` as needed
    - _Requirements: 1.1, 1.3, 1.7, 1.9, 2.5, 2.8, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 4.1, 4.2_

- [x] 5. Wire the URL route
  - [x] 5.1 Register the route in `apps/ai_service/urls.py`
    - Add to `urlpatterns` under the existing `/api/v1/ai/` mount:
      `path("recommendations/query/", RecommenderQueryAPIView.as_view(), name="recommender-query")`
    - Import `RecommenderQueryAPIView` from `apps/ai_service/views.py`
    - _Requirements: 4.5, 4.6_

- [x] 6. API / integration tests for the view
  - [x] 6.1 Write API tests in `apps/ai_service/tests/test_views.py`
    - Use `APIClient` + `force_authenticate`; mock `connection.embedding_model.embed_query` and `connection.vector_store.similarity_search_by_vector_with_score` — no real network
    - 200 with results: authenticated + available + matches → `200`, `results` sorted desc `<=10`, `no_results is False` (Req 1.3, 1.4, 1.5)
    - 200 empty: zero matches / no qualifying scores → `200`, `results == []`, `no_results is True` (Req 1.9, 2.8)
    - 401 unauthenticated: no auth → `401`; assert embed/search mocks not called (Req 1.7, 4.1, 4.2)
    - 400 validation: missing/non-string/`""`/`"   "` query, 1001-char query, non-numeric/out-of-range `threshold` → `400`; assert no embed/search (Req 1.8, 2.6, 2.7, 4.3, 4.4)
    - 405 method routing: reverse `"recommender-query"` resolves; `GET`/`PUT`/`DELETE` → `405`; assert no embed/search (Req 4.5, 4.6)
    - 503 availability gate: `embedding_available()` False → `503` with embedding reason, search not called; embedding True + store False → `503` with store reason; component missing `unavailable_reason` → `503` non-empty fallback; assert `503` body has no `results` (Req 3.1, 3.2, 3.3, 3.4, 3.5, 3.6)
    - 503 backend error: `recommender_search` raises `RecommenderUnavailableError` → `503`, no `results` (Req 1.10)
    - Threshold resolution: omitted → `settings.RAG_MATCH_THRESHOLD` passed to search; valid in-range override passed instead (Req 2.3, 2.5)
    - Settings default smoke: `settings.RAG_MATCH_THRESHOLD == 0.70` (Req 2.4)
    - _Requirements: 1.3, 1.4, 1.5, 1.7, 1.8, 1.9, 1.10, 2.3, 2.4, 2.5, 2.6, 2.7, 2.8, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 4.1, 4.2, 4.3, 4.4, 4.5, 4.6_

  - [x] 6.2 Write property-based test for the honest-failure response in `apps/ai_service/tests/test_pbt_recommender.py`
    - Tag `# Feature: rag-recommender-query, Property 6: ...`, `@settings(max_examples>=100)`
    - **Property 6: Honest failure carries no results key** — parametrized/hypothesis-driven over the three failure branches (embedding unavailable, store unavailable, backend error during retrieval): response is `503` and body contains only `detail`, never `results`. **Validates: Requirements 3.5, 3.6, 1.10**

- [x] 7. Final checkpoint - Ensure all new tests pass
  - Run the new test files only (not the full suite):
    `docker compose exec -T -e DJANGO_SETTINGS_MODULE=pulse.settings.testing web pytest apps/ai_service/tests/test_recommender.py apps/ai_service/tests/test_pbt_recommender.py apps/ai_service/tests/test_serializers.py apps/ai_service/tests/test_views.py -q`
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional test sub-tasks and can be skipped for a faster MVP; core implementation tasks are never optional.
- Each task references specific requirement clauses for traceability.
- Property-based tests (P1–P7) validate the universal correctness invariants from the design; example/unit and API tests cover specific cases, edges, and HTTP status codes.
- All external I/O (Vertex embed + vector search) is mocked — no property or unit test issues a network call.
- Tests must run with `DJANGO_SETTINGS_MODULE=pulse.settings.testing` per the project runner; do not run the full suite.
- No new DB models, migrations, or Celery tasks — synchronous read path only, by design.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "1.2", "2.1"] },
    { "id": 1, "tasks": ["1.3", "2.2"] },
    { "id": 2, "tasks": ["1.4", "1.5", "4.1"] },
    { "id": 3, "tasks": ["4.2"] },
    { "id": 4, "tasks": ["5.1"] },
    { "id": 5, "tasks": ["6.1", "6.2"] }
  ]
}
```
