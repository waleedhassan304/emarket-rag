# Requirements Document

## Introduction

This feature adds a RAG recommender **query endpoint** to the existing `apps/ai_service`. An authenticated user submits a free-text search keyword; the service embeds the query with the shared Vertex embedding model, runs a similarity search against the existing global Vertex AI Vector Search index, filters matches to those at or above a configurable cosine-similarity threshold (default 0.70), and returns up to the top-10 similarity-ranked matches. Each match includes `id`, `page_content`, `metadata`, and a normalized `match_score`.

The endpoint reuses the established `/api/v1/ai/` DRF patterns and the honest-failure contract in `apps/ai_service/connection.py` and `apps/ai_service/views.py`: when the embedding model or vector store is unavailable it returns a truthful 503 rather than a misleading empty 200. This spec implements the core of WBS Task 4.1.3 (Recommendation API Endpoint), query-by-keyword variant, referenced in #[[file:docs/wbs/rag-recommendation-pipeline-wbs.md]]. Post-retrieval re-ranking (WBS Task 4.1.2), brand/mode/area restrict filtering, Redis caching, and personalization are explicitly out of scope.

## Glossary

- **Query_Endpoint**: The DRF view serving `POST /api/v1/ai/recommendations/query/`, mounted under the existing `/api/v1/ai/` router in `apps/ai_service/urls.py`.
- **Query_Embedder**: The component that converts the free-text query into a 768-dimension embedding vector using the shared `connection.embedding_model`, using a query-appropriate embedding path (distinct from the `RETRIEVAL_DOCUMENT` task type used for indexing).
- **Vector_Store**: The existing global Vertex AI Vector Search (Matching Engine) index exposed via `connection.vector_store` (a `VectorSearchVectorStoreDatastore`).
- **Match_Score**: A cosine-similarity value normalized to the range 0.0–1.0, where higher indicates greater similarity, derived from the vector store's returned distance.
- **Effective_Threshold**: The cosine-similarity cutoff applied to a request: the per-request `threshold` value when supplied and valid, otherwise the `RAG_MATCH_THRESHOLD` setting (default 0.70).
- **Availability_Check**: The existing `connection.embedding_available()` and `connection.vector_store_available()` functions that return `False` when a dummy (unconfigured/degraded) embedding model or vector store is wired.
- **Unavailable_Reason**: The honest `unavailable_reason` string carried by the dummy embedding model / vector store, surfaced in the 503 response body (mirroring `_unavailable_response()`).

## Requirements

### Requirement 1: Query by keyword and retrieve relevant results

**User Story:** As an authenticated user, I want to submit a free-text keyword and receive semantically relevant catalog matches ranked by similarity, so that I can discover the most relevant items for my search.

#### Acceptance Criteria

1. WHEN an authenticated request is received at `POST /api/v1/ai/recommendations/query/` with a JSON body containing a `query` string whose length after trimming leading and trailing whitespace is between 1 and 1000 characters inclusive, THE Query_Endpoint SHALL embed the query using the Query_Embedder and perform a similarity search against the Vector_Store.
2. THE Query_Embedder SHALL produce the query embedding using a query-appropriate embedding path (a query task type), distinct from the `RETRIEVAL_DOCUMENT` task type used during document indexing.
3. WHEN the similarity search returns matches, THE Query_Endpoint SHALL respond with HTTP 200 and a body containing a `results` list, where each entry includes the fields `id`, `page_content`, `metadata`, and `match_score`.
4. THE Query_Endpoint SHALL order the `results` list by `match_score` in descending order.
5. THE Query_Endpoint SHALL return at most 10 entries in the `results` list.
6. THE Query_Endpoint SHALL derive `match_score` by converting the Vector_Store distance into a cosine-similarity value normalized to the inclusive range 0.0 to 1.0.
7. IF an unauthenticated request is received at `POST /api/v1/ai/recommendations/query/`, THEN THE Query_Endpoint SHALL NOT embed the query and SHALL NOT perform similarity search against the Vector_Store.
8. IF the request body omits the `query` field, contains a `query` that is not a string, or contains a `query` that is empty or contains only whitespace after trimming leading and trailing whitespace, THEN THE Query_Endpoint SHALL respond with HTTP 400 and a validation error identifying the `query` field.
9. WHEN the similarity search returns zero matches, THE Query_Endpoint SHALL respond with HTTP 200 and an empty `results` list.
10. IF the Query_Embedder or the Vector_Store raises an error while processing the request, THEN THE Query_Endpoint SHALL respond with HTTP 503 and SHALL NOT return a `results` list.

### Requirement 2: Filter results by the similarity threshold

**User Story:** As an authenticated user, I want only matches at or above a confidence threshold, so that irrelevant low-similarity results are excluded.

#### Acceptance Criteria

1. THE Query_Endpoint SHALL exclude from the `results` list every match whose `match_score` is strictly less than the Effective_Threshold.
2. THE Query_Endpoint SHALL retain in the `results` list every match whose `match_score` is greater than or equal to the Effective_Threshold.
3. WHERE the request body omits a `threshold` field, THE Query_Endpoint SHALL use the `RAG_MATCH_THRESHOLD` setting as the Effective_Threshold.
4. THE System SHALL default the `RAG_MATCH_THRESHOLD` setting to 0.70 when the setting is not otherwise configured.
5. WHERE the request body includes a `threshold` field with a numeric value in the inclusive range 0.0 to 1.0, THE Query_Endpoint SHALL use that value as the Effective_Threshold in place of the `RAG_MATCH_THRESHOLD` setting.
6. IF the request body includes a `threshold` field that is non-numeric, THEN THE Query_Endpoint SHALL respond with HTTP 400 and a validation error identifying the `threshold` field, and SHALL NOT perform embedding or similarity search.
7. IF the request body includes a `threshold` field with a numeric value outside the inclusive range 0.0 to 1.0, THEN THE Query_Endpoint SHALL respond with HTTP 400 and a validation error identifying the `threshold` field, and SHALL NOT perform embedding or similarity search.
8. WHEN no match scores at or above the Effective_Threshold, THE Query_Endpoint SHALL respond with HTTP 200, an empty `results` list, and a boolean indicator field denoting that no results qualified.

### Requirement 3: Honest failure when embedding or vector store is unavailable

**User Story:** As an authenticated user, I want a truthful error when the recommendation backend is down, so that I am never shown an empty result set that misrepresents a degraded system as healthy.

#### Acceptance Criteria

1. WHEN the Query_Endpoint processes a request, THE Query_Endpoint SHALL evaluate `connection.embedding_available()` before `connection.vector_store_available()`.
2. IF `connection.embedding_available()` returns `False` when the request is processed, THEN THE Query_Endpoint SHALL respond with HTTP 503 and a body whose `detail` field is the embedding model's Unavailable_Reason, and SHALL NOT perform similarity search.
3. IF `connection.embedding_available()` returns `True` AND `connection.vector_store_available()` returns `False` when the request is processed, THEN THE Query_Endpoint SHALL respond with HTTP 503 and a body whose `detail` field is the Vector_Store's Unavailable_Reason.
4. WHERE an Unavailable_Reason attribute is absent on the unavailable component, THE Query_Endpoint SHALL respond with HTTP 503 and a non-empty fallback reason string in the `detail` field.
5. WHEN the Query_Endpoint returns HTTP 503 due to a failed Availability_Check, THE response body SHALL contain only the `detail` reason field and SHALL NOT contain a `results` key.
6. WHILE either Availability_Check returns `False`, THE Query_Endpoint SHALL respond with HTTP 503 in place of an HTTP 200 empty-result response.

### Requirement 4: Authentication and input validation

**User Story:** As a platform operator, I want the query endpoint to enforce authentication and reject malformed input, so that only authorized callers reach the recommendation backend and invalid requests fail fast.

#### Acceptance Criteria

1. IF an unauthenticated request is received at `POST /api/v1/ai/recommendations/query/`, THEN THE Query_Endpoint SHALL respond with HTTP 401, SHALL NOT perform embedding or similarity search, and SHALL return an error response identifying that authentication credentials were missing or invalid.
2. THE Query_Endpoint SHALL enforce the `IsAuthenticated` permission class.
3. IF the request body omits the `query` field, contains a `query` that is not a string, or contains a `query` that is empty or contains only whitespace after trimming leading and trailing whitespace, THEN THE Query_Endpoint SHALL respond with HTTP 400 and a validation error identifying the `query` field, and SHALL NOT perform embedding or similarity search.
4. IF the request body contains a `query` string whose length after trimming exceeds 1000 characters, THEN THE Query_Endpoint SHALL respond with HTTP 400 and a validation error identifying the `query` field, and SHALL NOT perform embedding or similarity search.
5. THE Query_Endpoint SHALL be reachable only via the HTTP POST method under the existing `/api/v1/ai/` mount.
6. IF a request is received at the Query_Endpoint path using any HTTP method other than POST, THEN THE Query_Endpoint SHALL respond with HTTP 405 and SHALL NOT perform embedding or similarity search.

## Scope

### In Scope

- The `POST /api/v1/ai/recommendations/query/` endpoint mounted under the existing `/api/v1/ai/` router.
- Query embedding via the shared `connection.embedding_model` using a query-appropriate task type.
- Similarity search against the existing global Vertex AI Vector Search index.
- Distance-to-cosine-similarity normalization producing `match_score` in 0.0–1.0.
- Configurable threshold filtering via `RAG_MATCH_THRESHOLD` (default 0.70) with optional per-request `threshold` override.
- Similarity-ranked top-10 results, each with `id`, `page_content`, `metadata`, and `match_score`.
- Empty `results` list with a no-results indicator when nothing qualifies.
- `IsAuthenticated` enforcement (401 when unauthenticated).
- Honest 503 on embedding/vector-store unavailability (mirroring `_unavailable_response()`).
- 400 on invalid or empty query body and out-of-range/non-numeric `threshold`.

### Out of Scope

- Best-match re-ranking (reliability / fit / price / speed) — future WBS Task 4.1.2.
- Brand / mode / area restrict filtering (this slice is global, all-brand search).
- Redis caching of query results.
- Consumer preference / personalized recommendations.
- Ingestion / indexing changes (covered by the existing ingestion specs).
- Provisioning of any new vector index.

## Dependencies

- `apps/ai_service/connection.py` — `embedding_model`, `vector_store`, `vector_store_available()`, `embedding_available()`, and the honest-failure dummy contract (`is_dummy`, `unavailable_reason`).
- `apps/ai_service/views.py` — `_unavailable_response()` (503) and the `/api/v1/ai/` view + availability-gating patterns to mirror.
- `apps/ai_service/urls.py` — the `/api/v1/ai/` router mount for the new route.
- `apps/ai_service/embedder.py` — existing embedding usage via `connection.embedding_model` (indexing uses `RETRIEVAL_DOCUMENT`; the query path requires a query-appropriate embedding).
- Vertex AI Vector Search (Matching Engine), 768-dim `text-embedding-005` vectors; similarity-search retrieval returns matched documents whose distance must be normalized to cosine similarity for threshold application.
- Django settings for `RAG_MATCH_THRESHOLD` (new, default 0.70).

## References

- WBS: #[[file:docs/wbs/rag-recommendation-pipeline-wbs.md]] — implements the core of Task 4.1.3 (Recommendation API Endpoint), query-by-keyword variant. Re-ranking noted as future Task 4.1.2.
- Existing views to mirror: #[[file:apps/ai_service/views.py]]
- Connection / honest-failure contract: #[[file:apps/ai_service/connection.py]]
- URL mount: #[[file:apps/ai_service/urls.py]]
