"""Property-based tests for the RAG recommender query retrieval logic.

Covers the universal invariants of ``normalize_score`` and
``recommender_search`` in ``apps/ai_service/recommender.py``. External I/O
(Vertex embed + vector search) is mocked, so no property test issues a network
call. Mirrors the existing ``test_pbt_*`` suite: plain ``hypothesis`` with
``unittest.TestCase``, patching ``apps.ai_service.recommender.connection``
(the ``find_neighbors`` + ``mget`` retrieval primitives).

Property 6 (honest-failure 503 carries no ``results`` key) exercises the
``RecommenderQueryAPIView`` honest-failure branches (embedding unavailable,
store unavailable, backend error) and is appended at the end of this file.
"""

import math
import unittest
from unittest import mock

from hypothesis import given, settings
from hypothesis import strategies as st
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.ai_service.recommender import (
    RecommenderUnavailableError,
    normalize_score,
    recommender_search,
)
from apps.ai_service.views import RecommenderQueryAPIView


class _FakeDocument:
    """Lightweight stand-in for a LangChain ``Document``.

    Carries only the ``page_content`` and ``metadata`` attributes that
    ``recommender_search`` reads.
    """

    def __init__(self, page_content, metadata):
        self.page_content = page_content
        self.metadata = metadata


# Finite floats only (NaN excluded) — normalize_score is undefined for NaN.
_finite_float = st.floats(allow_nan=False, allow_infinity=False)

# A raw store score: arbitrary finite float incl. negatives, > 2, boundaries.
_raw_score = st.one_of(
    _finite_float,
    st.sampled_from([0.0, 1.0, 2.0, -1.0, 3.0, -0.5]),
)

# metadata dict carried on a fake Document.
_metadata = st.dictionaries(keys=st.text(), values=st.text())

# A single (page_content, metadata, raw_score) triple.
_doc_triple = st.tuples(st.text(), _metadata, _raw_score)

# A list of 0..30 doc triples.
_doc_triples = st.lists(_doc_triple, min_size=0, max_size=30)

# A threshold in the inclusive [0, 1] range.
_threshold = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)


def _patched_search(triples, query="q", top_k=10, threshold=0.70):
    """Run ``recommender_search`` with the embedder/store mocked.

    ``triples`` is a list of ``(page_content, metadata, raw_score)``. Each is
    turned into a ``find_neighbors`` entry ``{"doc_id", "dense_score"}`` plus a
    parallel ``_FakeDocument`` returned (in the same order) by the mocked
    ``_document_storage.mget``. ``dense_score`` is the raw similarity used
    directly (dot-product / L2-normalised index), matching production.
    """
    neighbors = [
        {"doc_id": "d%d" % i, "dense_score": raw_score}
        for i, (_pc, _md, raw_score) in enumerate(triples)
    ]
    docs = [
        _FakeDocument(page_content, metadata)
        for page_content, metadata, _raw in triples
    ]
    with mock.patch("apps.ai_service.recommender.connection") as mock_conn:
        mock_conn.embedding_model.embed_query.return_value = [0.1, 0.2, 0.3]
        mock_conn.vector_store.is_dummy = False
        mock_conn.vector_store._searcher.find_neighbors.return_value = [neighbors]
        mock_conn.vector_store._document_storage.mget.return_value = docs
        return recommender_search(query, top_k=top_k, threshold=threshold)


class NormalizeScoreInRangeProperty(unittest.TestCase):
    """Property 1 — normalized score is always in [0.0, 1.0]."""

    # Feature: rag-recommender-query, Property 1: Normalized score is always in range
    # Validates: Requirements 1.6
    @settings(max_examples=200)
    @given(raw_score=_raw_score)
    def test_normalize_score_in_range(self, raw_score):
        """For any finite raw score, normalize_score is within [0, 1]."""
        score = normalize_score(raw_score)
        self.assertFalse(math.isnan(score))
        self.assertGreaterEqual(score, 0.0)
        self.assertLessEqual(score, 1.0)


class ThresholdMembershipProperty(unittest.TestCase):
    """Property 2 — every returned match has match_score >= threshold."""

    # Feature: rag-recommender-query, Property 2: Threshold membership
    # Validates: Requirements 2.1, 2.2
    @settings(max_examples=200)
    @given(triples=_doc_triples, threshold=_threshold)
    def test_threshold_membership(self, triples, threshold):
        """Every returned entry has match_score >= threshold, and every
        qualifying candidate (score >= threshold) that fits within top_k is
        eligible."""
        results = _patched_search(triples, threshold=threshold)
        for item in results:
            self.assertGreaterEqual(item["match_score"], threshold)

        qualifying = sum(
            1
            for _, _, raw_score in triples
            if normalize_score(raw_score) >= threshold
        )
        self.assertEqual(len(results), min(qualifying, 10))


class ResultsSortedDescendingProperty(unittest.TestCase):
    """Property 3 — results are ordered by descending match_score."""

    # Feature: rag-recommender-query, Property 3: Results sorted descending
    # Validates: Requirements 1.4
    @settings(max_examples=200)
    @given(triples=_doc_triples, threshold=_threshold)
    def test_results_sorted_descending(self, triples, threshold):
        """Each match_score is >= the next entry's match_score."""
        results = _patched_search(triples, threshold=threshold)
        scores = [item["match_score"] for item in results]
        self.assertEqual(scores, sorted(scores, reverse=True))


class AtMostTenResultsProperty(unittest.TestCase):
    """Property 4 — at most ten results, even with many qualifying docs."""

    # Feature: rag-recommender-query, Property 4: At most ten results
    # Validates: Requirements 1.5
    @settings(max_examples=200)
    @given(n=st.integers(min_value=11, max_value=40))
    def test_at_most_ten_results(self, n):
        """With >= 11 qualifying docs (similarity 1.0 >= threshold 0.70), the
        result list is truncated to at most 10 entries."""
        # dense_score 1.0 is a similarity used directly, always >= 0.70.
        triples = [(f"doc-{i}", {"id": str(i)}, 1.0) for i in range(n)]
        results = _patched_search(triples, threshold=0.70)
        self.assertLessEqual(len(results), 10)
        self.assertEqual(len(results), 10)


class ResultItemShapeProperty(unittest.TestCase):
    """Property 5 — each result item has exactly the four expected keys."""

    # Feature: rag-recommender-query, Property 5: Result item shape
    # Validates: Requirements 1.3, 1.6
    @settings(max_examples=200)
    @given(triples=_doc_triples, threshold=_threshold)
    def test_result_item_shape(self, triples, threshold):
        """Every entry has keys exactly {id, page_content, metadata,
        match_score} with match_score in [0, 1]."""
        results = _patched_search(triples, threshold=threshold)
        for item in results:
            self.assertEqual(
                set(item.keys()),
                {"id", "page_content", "metadata", "match_score"},
            )
            self.assertGreaterEqual(item["match_score"], 0.0)
            self.assertLessEqual(item["match_score"], 1.0)


class DeterminismProperty(unittest.TestCase):
    """Property 7 — fixed inputs produce identical results across calls."""

    # Feature: rag-recommender-query, Property 7: Determinism under fixed inputs
    # Validates: Requirements 1.3, 1.4, 1.5
    @settings(max_examples=200)
    @given(triples=_doc_triples, threshold=_threshold)
    def test_determinism(self, triples, threshold):
        """Same query/threshold and same mocked store output -> identical
        results (ids, order, and scores)."""
        first = _patched_search(triples, query="fixed", threshold=threshold)
        second = _patched_search(triples, query="fixed", threshold=threshold)
        self.assertEqual(first, second)


class HonestFailureNoResultsKeyProperty(unittest.TestCase):
    """Property 6 — an honest 503 carries only ``detail``, never ``results``."""

    def _post(self, reason):
        """Post a valid query through ``RecommenderQueryAPIView`` (no DB).

        Uses ``APIRequestFactory`` + ``force_authenticate`` with a lightweight
        Mock user (``is_authenticated=True``) so ``IsAuthenticated`` passes
        without touching the database — no per-example rollback needed.
        """
        factory = APIRequestFactory()
        request = factory.post(
            "/api/v1/ai/recommendations/query/",
            {"query": "waterproof hiking boots"},
            format="json",
        )
        force_authenticate(request, user=mock.Mock(is_authenticated=True))
        view = RecommenderQueryAPIView.as_view()
        return view(request)

    # Feature: rag-recommender-query, Property 6: Honest failure carries no results key
    # Validates: Requirements 3.5, 3.6, 1.10
    @settings(max_examples=100)
    @given(
        branch=st.sampled_from(["embedding", "store", "backend"]),
        reason=st.text(min_size=1, max_size=80),
    )
    def test_honest_failure_no_results_key(self, branch, reason):
        """For each of the three failure branches, the response is 503 and its
        body contains only ``detail`` — never a ``results`` key."""
        with mock.patch("apps.ai_service.views.connection") as mock_conn, mock.patch(
            "apps.ai_service.views.recommender_search"
        ) as mock_search:
            if branch == "embedding":
                # Embedding unavailable — checked first, store never reached.
                mock_conn.embedding_available.return_value = False
                mock_conn.embedding_model.unavailable_reason = reason
            elif branch == "store":
                # Embedding available, store unavailable.
                mock_conn.embedding_available.return_value = True
                mock_conn.vector_store_available.return_value = False
                mock_conn.vector_store.unavailable_reason = reason
            else:  # "backend"
                # Both available; retrieval raises during the search.
                mock_conn.embedding_available.return_value = True
                mock_conn.vector_store_available.return_value = True
                mock_search.side_effect = RecommenderUnavailableError(reason)

            response = self._post(reason)

        self.assertEqual(response.status_code, 503)
        self.assertNotIn("results", response.data)
        self.assertIn("detail", response.data)


if __name__ == "__main__":
    unittest.main()
