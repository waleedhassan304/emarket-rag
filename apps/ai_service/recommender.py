"""Retrieval logic for the RAG recommender query endpoint.

Factors the read-path retrieval (embed -> neighbor search -> document fetch ->
threshold filter -> rank -> truncate) out of the DRF view so the view stays a
thin HTTP shell and the pure logic is testable without network I/O.

Retrieval uses the two low-level Vertex primitives directly — the endpoint
searcher's ``find_neighbors`` followed by a batched Datastore ``mget`` — rather
than the LangChain ``similarity_search_by_vector_with_score`` convenience
wrapper. The wrapper couples neighbor search with a per-doc fetch path that can
stall; splitting the two calls keeps retrieval fast and predictable and mirrors
the proven read path used elsewhere against this same index.

Scoring: the backing index uses DOT-PRODUCT distance over UNIT-L2-NORMALISED
embeddings, so the raw neighbor score is already a cosine similarity where
higher means more similar (typically in ``[0, 1]``). We therefore use the raw
similarity directly and only clamp it to ``[0, 1]`` — no distance-to-similarity
inversion.
"""

from apps.ai_service import connection


class RecommenderUnavailableError(Exception):
    """Raised when the embedder or store errors mid-request (-> view 503, Req 1.10)."""


# Fetch a small multiple of top_k so post-threshold truncation to 10 is stable.
CANDIDATE_MULTIPLIER = 5


def normalize_score(raw_score: float) -> float:
    """Clamp the index's raw similarity into ``[0.0, 1.0]`` (Req 1.6).

    The index is configured with DOT-PRODUCT distance over UNIT-L2-NORMALISED
    vectors, so a neighbor's raw score is already a cosine similarity where
    higher = more similar. No distance-to-similarity inversion is applied; the
    value is only clamped to guard against tiny floating-point excursions
    outside ``[0, 1]``.
    """
    return max(0.0, min(1.0, raw_score))


def _neighbor_score(neighbor):
    """Extract the similarity score from a ``find_neighbors`` result entry.

    Prefers ``dense_score`` (the dot-product similarity), falling back to
    ``distance`` then ``0.0``.
    """
    if neighbor.get("dense_score") is not None:
        return neighbor["dense_score"]
    return neighbor.get("distance", 0.0)


def _document_id(document):
    """Resolve the datapoint id carried on the LangChain ``Document``.

    Prefers ``metadata["id"]``, falls back to a document ``id`` attribute, then
    ``metadata["datapoint_id"]``, defaulting to ``""``.
    """
    return (document.metadata or {}).get("id") \
        or getattr(document, "id", None) \
        or (document.metadata or {}).get("datapoint_id", "")


def recommender_search(query_text, top_k=10, threshold=0.70):
    """Embed the query, search neighbors, fetch docs, filter, rank, truncate.

    Returns a list of ``{id, page_content, metadata, match_score}`` dicts,
    ordered by ``match_score`` descending (Req 1.4), at most ``top_k``
    (Req 1.5). Every returned ``match_score`` is ``>= threshold`` (Req 2.1,
    2.2) and in ``[0, 1]`` (Req 1.6).

    Retrieval path (reuses the shared ``connection`` — no new Vertex client):
      1. Embed the query.
      2. ``vector_store._searcher.find_neighbors`` for the nearest datapoint
         ids + scores (fast ANN on the index endpoint).
      3. Batched ``vector_store._document_storage.mget`` to fetch the docs by
         id; orphan ids (vector present, doc missing) are skipped.
      4. Clamp scores, keep only ``>= threshold``, sort desc, truncate.

    Raises ``RecommenderUnavailableError`` if the embedder or store errors
    mid-request (Req 1.10).
    """
    try:
        store = connection.vector_store
        # 1. Embed the query (over-fetch candidates so the post-threshold
        #    truncation to top_k is stable).
        embedding = connection.embedding_model.embed_query(query_text)  # Req 1.2
        candidate_k = max(top_k, top_k * CANDIDATE_MULTIPLIER)

        # 2. Nearest-neighbour search on the index endpoint only.
        neighbors_list = store._searcher.find_neighbors(
            embeddings=[embedding],
            k=candidate_k,
        )
    except Exception as exc:  # embedder / searcher failure -> honest 503
        raise RecommenderUnavailableError(str(exc)) from exc

    if not neighbors_list or not neighbors_list[0]:
        return []  # zero matches (Req 1.9)

    neighbors = neighbors_list[0]
    ids = [n["doc_id"] for n in neighbors]
    scores = [_neighbor_score(n) for n in neighbors]

    # 3. Batched document fetch by id; orphan ids are skipped.
    try:
        documents = store._document_storage.mget(ids)
    except Exception as exc:  # store fetch failure -> honest 503
        raise RecommenderUnavailableError(str(exc)) from exc

    # 4. Pair docs with scores, clamp, threshold-filter, shape results.
    scored = []
    for document, raw_score in zip(documents, scores):
        if document is None:
            continue  # orphan vector (missing in Datastore)
        score = normalize_score(raw_score)
        if score >= threshold:  # Req 2.1, 2.2
            scored.append(
                {
                    "id": _document_id(document),
                    "page_content": document.page_content,
                    "metadata": document.metadata,
                    "match_score": score,
                }
            )
    scored.sort(key=lambda r: r["match_score"], reverse=True)  # Req 1.4
    return scored[:top_k]  # Req 1.5