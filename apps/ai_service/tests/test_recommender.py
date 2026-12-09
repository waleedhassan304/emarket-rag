"""Unit tests for ``apps.ai_service.recommender.recommender_search``.

Covers the read-path retrieval orchestration (embed -> find_neighbors ->
mget -> filter -> rank -> truncate) with the shared ``connection`` embedder
and store mocked — never a real Vertex/network call:

- ``recommender_search`` embeds via the query path ``embed_query`` (NOT
  ``embed_documents``) and passes that embedding to the searcher
  (Req 1.1, 1.2).
- Zero neighbours -> empty result list (Req 1.9).
- No scores at/above threshold -> empty result list (Req 2.8).
- Embedder or searcher / store errors -> ``RecommenderUnavailableError``
  (Req 1.10).
- Mixed scores -> sorted descending, capped at 10 entries (Req 1.4, 1.5).

Scoring note: the index uses dot-product distance over L2-normalised vectors,
so a neighbour's ``dense_score`` is already a similarity in ``[0, 1]`` (higher
= better) and is used directly (only clamped), with no distance inversion.

Retrieval uses the two low-level primitives, so the mocks wire:
- ``store._searcher.find_neighbors(embeddings=[emb], k=...)`` ->
  ``[[{"doc_id": id, "dense_score": score}, ...]]``
- ``store._document_storage.mget([ids])`` -> ``[doc_or_None, ...]``

Validates Requirements 1.1, 1.2, 1.4, 1.5, 1.9, 1.10, 2.8.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.test import TestCase

from apps.ai_service import recommender
from apps.ai_service.recommender import RecommenderUnavailableError, recommender_search


def _doc(doc_id, content="content", metadata=None):
    """Build a minimal LangChain-like Document stand-in.

    Carries ``page_content`` and ``metadata`` (with an ``id`` key) — the only
    attributes ``recommender_search`` reads off a document.
    """
    meta = {"id": doc_id}
    if metadata:
        meta.update(metadata)
    return SimpleNamespace(page_content=content, metadata=meta, id=doc_id)


def _mock_store(neighbors, docs):
    """Build a mock vector store wiring find_neighbors + mget.

    ``neighbors`` is a list of ``{"doc_id", "dense_score"}`` dicts (a single
    query batch); ``docs`` is the list mget returns (same order, ``None`` for
    orphans).
    """
    store = MagicMock()
    store.is_dummy = False
    store._searcher.find_neighbors.return_value = [neighbors]
    store._document_storage.mget.return_value = docs
    return store


class RecommenderSearchTests(TestCase):
    """Exercise recommender_search embedding path, filtering, ranking, failures."""

    # ------------------------------------------------------------------
    # Query embedding path — embed_query, not embed_documents (Req 1.1, 1.2)
    # ------------------------------------------------------------------

    def test_uses_embed_query_and_passes_embedding_to_searcher(self):
        """embed_query is used (not embed_documents) and its output feeds search."""
        embedding = [0.1, 0.2, 0.3]
        mock_embedding = MagicMock()
        mock_embedding.embed_query.return_value = embedding
        mock_store = _mock_store([], [])

        with patch.object(recommender.connection, "embedding_model", mock_embedding), \
                patch.object(recommender.connection, "vector_store", mock_store):
            recommender_search("running shoes")

        mock_embedding.embed_query.assert_called_once_with("running shoes")
        mock_embedding.embed_documents.assert_not_called()

        # The exact embedding returned by embed_query is passed to the searcher.
        _, kwargs = mock_store._searcher.find_neighbors.call_args
        self.assertEqual(kwargs["embeddings"], [embedding])

    # ------------------------------------------------------------------
    # Zero neighbours -> empty results (Req 1.9)
    # ------------------------------------------------------------------

    def test_zero_neighbors_returns_empty_list(self):
        """When the searcher returns no neighbours, the result list is empty."""
        mock_embedding = MagicMock()
        mock_embedding.embed_query.return_value = [0.0]
        mock_store = _mock_store([], [])

        with patch.object(recommender.connection, "embedding_model", mock_embedding), \
                patch.object(recommender.connection, "vector_store", mock_store):
            results = recommender_search("anything")

        self.assertEqual(results, [])
        # No neighbours -> no doc fetch needed.
        mock_store._document_storage.mget.assert_not_called()

    # ------------------------------------------------------------------
    # No qualifying scores -> empty results (Req 2.8)
    # ------------------------------------------------------------------

    def test_all_scores_below_threshold_returns_empty_list(self):
        """Candidates all below threshold are filtered out entirely."""
        mock_embedding = MagicMock()
        mock_embedding.embed_query.return_value = [0.0]
        # dense_score 0.5 and 0.4 are both < 0.70 (similarity used directly).
        neighbors = [
            {"doc_id": "a", "dense_score": 0.5},
            {"doc_id": "b", "dense_score": 0.4},
        ]
        mock_store = _mock_store(neighbors, [_doc("a"), _doc("b")])

        with patch.object(recommender.connection, "embedding_model", mock_embedding), \
                patch.object(recommender.connection, "vector_store", mock_store):
            results = recommender_search("anything", threshold=0.70)

        self.assertEqual(results, [])

    # ------------------------------------------------------------------
    # Orphan vectors (missing doc) are skipped
    # ------------------------------------------------------------------

    def test_orphan_vectors_are_skipped(self):
        """A neighbour whose doc is missing (None from mget) is dropped."""
        mock_embedding = MagicMock()
        mock_embedding.embed_query.return_value = [0.0]
        neighbors = [
            {"doc_id": "present", "dense_score": 0.9},
            {"doc_id": "orphan", "dense_score": 0.95},
        ]
        # mget returns None for the orphan (same order as ids).
        mock_store = _mock_store(neighbors, [_doc("present"), None])

        with patch.object(recommender.connection, "embedding_model", mock_embedding), \
                patch.object(recommender.connection, "vector_store", mock_store):
            results = recommender_search("anything", threshold=0.70)

        self.assertEqual([r["id"] for r in results], ["present"])

    # ------------------------------------------------------------------
    # Backend failure -> RecommenderUnavailableError (Req 1.10)
    # ------------------------------------------------------------------

    def test_embedder_error_raises_recommender_unavailable(self):
        """An error from embed_query surfaces as RecommenderUnavailableError."""
        mock_embedding = MagicMock()
        mock_embedding.embed_query.side_effect = RuntimeError("embed boom")
        mock_store = _mock_store([], [])

        with patch.object(recommender.connection, "embedding_model", mock_embedding), \
                patch.object(recommender.connection, "vector_store", mock_store):
            with self.assertRaises(RecommenderUnavailableError):
                recommender_search("anything")

        mock_store._searcher.find_neighbors.assert_not_called()

    def test_searcher_error_raises_recommender_unavailable(self):
        """An error from find_neighbors surfaces as RecommenderUnavailableError."""
        mock_embedding = MagicMock()
        mock_embedding.embed_query.return_value = [0.0]
        mock_store = MagicMock()
        mock_store.is_dummy = False
        mock_store._searcher.find_neighbors.side_effect = RuntimeError("search boom")

        with patch.object(recommender.connection, "embedding_model", mock_embedding), \
                patch.object(recommender.connection, "vector_store", mock_store):
            with self.assertRaises(RecommenderUnavailableError):
                recommender_search("anything")

    def test_store_fetch_error_raises_recommender_unavailable(self):
        """An error from the Datastore mget surfaces as RecommenderUnavailableError."""
        mock_embedding = MagicMock()
        mock_embedding.embed_query.return_value = [0.0]
        mock_store = MagicMock()
        mock_store.is_dummy = False
        mock_store._searcher.find_neighbors.return_value = [
            [{"doc_id": "a", "dense_score": 0.9}]
        ]
        mock_store._document_storage.mget.side_effect = RuntimeError("mget boom")

        with patch.object(recommender.connection, "embedding_model", mock_embedding), \
                patch.object(recommender.connection, "vector_store", mock_store):
            with self.assertRaises(RecommenderUnavailableError):
                recommender_search("anything")

    # ------------------------------------------------------------------
    # Ranking + truncation (Req 1.4, 1.5)
    # ------------------------------------------------------------------

    def test_qualifying_results_sorted_descending_by_score(self):
        """Qualifying matches come back ordered by match_score descending."""
        mock_embedding = MagicMock()
        mock_embedding.embed_query.return_value = [0.0]
        # dense_score used directly; all >= 0.70; returned deliberately
        # unsorted to prove the function sorts.
        neighbors = [
            {"doc_id": "low", "dense_score": 0.70},
            {"doc_id": "high", "dense_score": 0.90},
            {"doc_id": "mid", "dense_score": 0.80},
        ]
        docs = [_doc("low"), _doc("high"), _doc("mid")]
        mock_store = _mock_store(neighbors, docs)

        with patch.object(recommender.connection, "embedding_model", mock_embedding), \
                patch.object(recommender.connection, "vector_store", mock_store):
            results = recommender_search("anything", threshold=0.70)

        self.assertEqual([r["id"] for r in results], ["high", "mid", "low"])
        scores = [r["match_score"] for r in results]
        self.assertEqual(scores, sorted(scores, reverse=True))
        self.assertEqual(
            set(results[0].keys()), {"id", "page_content", "metadata", "match_score"}
        )

    def test_results_truncated_to_top_k(self):
        """No more than top_k (default 10) entries are returned even if more qualify."""
        mock_embedding = MagicMock()
        mock_embedding.embed_query.return_value = [0.0]
        # 15 candidates all at dense_score 0.9 (>= 0.70).
        neighbors = [{"doc_id": f"d{i}", "dense_score": 0.9} for i in range(15)]
        docs = [_doc(f"d{i}") for i in range(15)]
        mock_store = _mock_store(neighbors, docs)

        with patch.object(recommender.connection, "embedding_model", mock_embedding), \
                patch.object(recommender.connection, "vector_store", mock_store):
            results = recommender_search("anything", top_k=10, threshold=0.70)

        self.assertLessEqual(len(results), 10)
        self.assertEqual(len(results), 10)