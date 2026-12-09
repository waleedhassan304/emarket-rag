import pytest

"""API tests for ``RecommenderQueryAPIView``.

Covers POST /api/v1/ai/recommendations/query/ (route name
``recommender-query``) end to end through DRF, with the shared ``connection``
embedder and vector store mocked — no real Vertex/network call:

- 200 with results: authenticated + available backend + qualifying matches ->
  200, ``results`` sorted descending and capped at 10, ``no_results is False``
  (Req 1.3, 1.4, 1.5).
- 200 empty: zero store matches / no qualifying scores -> 200, ``results == []``,
  ``no_results is True`` (Req 1.9, 2.8).
- 401 unauthenticated: no auth -> 401; embed/search never called
  (Req 1.7, 4.1, 4.2).
- 400 validation: missing / non-string / ``""`` / ``"   "`` / 1001-char query,
  non-numeric / out-of-range threshold -> 400; no embed/search
  (Req 1.8, 2.6, 2.7, 4.3, 4.4).
- 405 method routing: reverse ``recommender-query`` resolves; GET/PUT/DELETE ->
  405; no embed/search (Req 4.5, 4.6).
- 503 availability gate: embedding unavailable -> 503 with embedding reason and
  search not called; embedding available + store unavailable -> 503 with store
  reason; component missing ``unavailable_reason`` -> 503 non-empty fallback;
  503 body has no ``results`` (Req 3.1-3.6).
- 503 backend error: ``recommender_search`` raises ``RecommenderUnavailableError``
  -> 503, body has no ``results`` (Req 1.10).
- Threshold resolution: omitted -> ``settings.RAG_MATCH_THRESHOLD`` passed to
  search; valid in-range override passed instead (Req 2.3, 2.5).
- Settings default smoke: ``settings.RAG_MATCH_THRESHOLD == 0.50`` (Req 2.4).

The view references its dependencies through the module namespace, so patches
target the names imported into ``apps.ai_service.views``:
- ``apps.ai_service.views.connection.embedding_available`` / ``vector_store_available``
- ``apps.ai_service.views.connection.embedding_model`` / ``vector_store`` (503 reason)
- ``apps.ai_service.views.recommender_search`` (backend-error branch + threshold spy)

Happy/empty paths let the real ``recommender_search`` run and instead mock the
underlying ``connection.embedding_model.embed_query`` and
``connection.vector_store._searcher.find_neighbors`` + ``_document_storage.mget``
on the recommender module, so embed/search "not called" assertions are meaningful.

Validates Requirements 1.3, 1.4, 1.5, 1.7, 1.8, 1.9, 1.10, 2.3, 2.4, 2.5, 2.6,
2.7, 2.8, 3.1-3.6, 4.1-4.6.
"""
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from apps.ai_service.recommender import RecommenderUnavailableError

User = get_user_model()

QUERY_URL = "/api/v1/ai/recommendations/query/"


def _doc(doc_id, content="content", metadata=None):
    """Minimal LangChain-like Document stand-in with page_content + metadata."""
    meta = {"id": doc_id}
    if metadata:
        meta.update(metadata)
    return SimpleNamespace(page_content=content, metadata=meta, id=doc_id)


class RecommenderQueryAPITestBase(APITestCase):
    """Shared fixtures: an authenticated user and an APIClient."""

    def setUp(self):
        super().setUp()
        self.user = User.objects.create_user(
            email="recommender_user@test.com",
            password="pass12345",
            role=User.ROLE_ADMIN,
        )
        self.client = APIClient()

    def _auth(self):
        self.client.force_authenticate(user=self.user)

    def _mock_backend(self, embedding=None, hits=None):
        """Return (mock_embedding, mock_store) with the query paths wired.

        ``hits`` is a list of ``(document, dense_score)`` pairs. The index uses
        dot-product distance over L2-normalised vectors, so ``dense_score`` is a
        similarity in ``[0, 1]`` (higher = better) used directly. It is split
        into a ``find_neighbors`` batch and a parallel ``mget`` doc list.
        """
        hits = hits or []
        mock_embedding = MagicMock()
        mock_embedding.embed_query.return_value = embedding or [0.1, 0.2, 0.3]
        neighbors = [
            {"doc_id": "d%d" % i, "dense_score": score}
            for i, (_doc_obj, score) in enumerate(hits)
        ]
        docs = [doc_obj for doc_obj, _score in hits]
        mock_store = MagicMock()
        mock_store.is_dummy = False
        mock_store._searcher.find_neighbors.return_value = [neighbors]
        mock_store._document_storage.mget.return_value = docs
        return mock_embedding, mock_store


# ---------------------------------------------------------------------------
# 200 — with results (Req 1.3, 1.4, 1.5)
# ---------------------------------------------------------------------------
class RecommenderQuery200WithResultsTests(RecommenderQueryAPITestBase):
    @patch(
        "apps.ai_service.views.connection.vector_store_available",
        return_value=True,
    )
    @patch(
        "apps.ai_service.views.connection.embedding_available",
        return_value=True,
    )
    def test_authenticated_available_matches_returns_200_sorted_capped(
        self, _emb_avail, _store_avail
    ):
        # 12 qualifying candidates at similarity 0.9 (>= threshold); expect
        # <= 10, all no_results False.
        hits = [(_doc(f"d{i}"), 0.9) for i in range(12)]
        mock_embedding, mock_store = self._mock_backend(hits=hits)

        self._auth()
        with patch(
            "apps.ai_service.recommender.connection.embedding_model",
            mock_embedding,
        ), patch(
            "apps.ai_service.recommender.connection.vector_store",
            mock_store,
        ):
            resp = self.client.post(
                QUERY_URL, {"query": "hiking boots"}, format="json"
            )

        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        body = resp.json()
        self.assertIn("results", body)
        self.assertIs(body["no_results"], False)

        # At most 10 entries (Req 1.5).
        self.assertLessEqual(len(body["results"]), 10)
        self.assertEqual(len(body["results"]), 10)

        # Sorted by match_score descending (Req 1.4).
        scores = [r["match_score"] for r in body["results"]]
        self.assertEqual(scores, sorted(scores, reverse=True))

        # Each entry carries the documented shape (Req 1.3).
        self.assertEqual(
            set(body["results"][0].keys()),
            {"id", "page_content", "metadata", "match_score"},
        )


# ---------------------------------------------------------------------------
# 200 — empty (Req 1.9, 2.8)
# ---------------------------------------------------------------------------
class RecommenderQuery200EmptyTests(RecommenderQueryAPITestBase):
    @patch(
        "apps.ai_service.views.connection.vector_store_available",
        return_value=True,
    )
    @patch(
        "apps.ai_service.views.connection.embedding_available",
        return_value=True,
    )
    def test_zero_matches_returns_200_empty_no_results_true(
        self, _emb_avail, _store_avail
    ):
        mock_embedding, mock_store = self._mock_backend(hits=[])

        self._auth()
        with patch(
            "apps.ai_service.recommender.connection.embedding_model",
            mock_embedding,
        ), patch(
            "apps.ai_service.recommender.connection.vector_store",
            mock_store,
        ):
            resp = self.client.post(
                QUERY_URL, {"query": "nothing matches"}, format="json"
            )

        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        body = resp.json()
        self.assertEqual(body["results"], [])
        self.assertIs(body["no_results"], True)

    @patch(
        "apps.ai_service.views.connection.vector_store_available",
        return_value=True,
    )
    @patch(
        "apps.ai_service.views.connection.embedding_available",
        return_value=True,
    )
    def test_no_qualifying_scores_returns_200_empty_no_results_true(
        self, _emb_avail, _store_avail
    ):
        # similarities 0.30 and 0.20, both below the 0.50 default threshold.
        hits = [(_doc("a"), 0.30), (_doc("b"), 0.20)]
        mock_embedding, mock_store = self._mock_backend(hits=hits)

        self._auth()
        with patch(
            "apps.ai_service.recommender.connection.embedding_model",
            mock_embedding,
        ), patch(
            "apps.ai_service.recommender.connection.vector_store",
            mock_store,
        ):
            resp = self.client.post(
                QUERY_URL, {"query": "low similarity"}, format="json"
            )

        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        body = resp.json()
        self.assertEqual(body["results"], [])
        self.assertIs(body["no_results"], True)


# ---------------------------------------------------------------------------
# 401 — unauthenticated (Req 1.7, 4.1, 4.2)
# ---------------------------------------------------------------------------
class RecommenderQueryAuthTests(RecommenderQueryAPITestBase):
    @patch("apps.ai_service.views.recommender_search")
    @patch("apps.ai_service.views.connection.vector_store_available")
    @patch("apps.ai_service.views.connection.embedding_available")
    def test_unauthenticated_returns_401_no_embed_or_search(
        self, mock_emb_avail, mock_store_avail, mock_search
    ):
        # No force_authenticate — anonymous request.
        resp = self.client.post(
            QUERY_URL, {"query": "hiking boots"}, format="json"
        )

        self.assertEqual(resp.status_code, status.HTTP_401_UNAUTHORIZED)
        # Neither the availability gate nor retrieval runs before auth rejects.
        mock_emb_avail.assert_not_called()
        mock_store_avail.assert_not_called()
        mock_search.assert_not_called()


# ---------------------------------------------------------------------------
# 400 — validation (Req 1.8, 2.6, 2.7, 4.3, 4.4)
# ---------------------------------------------------------------------------
class RecommenderQueryValidationTests(RecommenderQueryAPITestBase):
    def _assert_400_no_backend(self, payload, field):
        """POST an invalid body; assert 400 on ``field`` and no embed/search."""
        self._auth()
        with patch(
            "apps.ai_service.views.recommender_search"
        ) as mock_search, patch(
            "apps.ai_service.views.connection.embedding_available"
        ) as mock_emb_avail, patch(
            "apps.ai_service.views.connection.vector_store_available"
        ) as mock_store_avail:
            resp = self.client.post(QUERY_URL, payload, format="json")

        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        # The project's error envelope carries per-field errors under
        # ``errors: [{"field": ...}]``; assert the offending field is named.
        error_fields = {e.get("field") for e in resp.json().get("errors", [])}
        self.assertIn(field, error_fields)
        # Validation runs before the availability gate and retrieval.
        mock_search.assert_not_called()
        mock_emb_avail.assert_not_called()
        mock_store_avail.assert_not_called()

    def test_missing_query_returns_400(self):
        self._assert_400_no_backend({}, "query")

    def test_non_string_query_returns_400(self):
        self._assert_400_no_backend({"query": 123}, "query")

    def test_empty_query_returns_400(self):
        self._assert_400_no_backend({"query": ""}, "query")

    def test_whitespace_only_query_returns_400(self):
        self._assert_400_no_backend({"query": "   "}, "query")

    def test_query_over_1000_chars_returns_400(self):
        self._assert_400_no_backend({"query": "a" * 1001}, "query")

    def test_non_numeric_threshold_returns_400(self):
        self._assert_400_no_backend(
            {"query": "hiking boots", "threshold": "abc"}, "threshold"
        )

    def test_threshold_below_range_returns_400(self):
        self._assert_400_no_backend(
            {"query": "hiking boots", "threshold": -0.1}, "threshold"
        )

    def test_threshold_above_range_returns_400(self):
        self._assert_400_no_backend(
            {"query": "hiking boots", "threshold": 1.1}, "threshold"
        )


# ---------------------------------------------------------------------------
# 405 — method routing (Req 4.5, 4.6)
# ---------------------------------------------------------------------------
class RecommenderQueryMethodRoutingTests(RecommenderQueryAPITestBase):
    def test_reverse_resolves_to_expected_path(self):
        self.assertEqual(reverse("recommender-query"), QUERY_URL)

    @patch("apps.ai_service.views.recommender_search")
    @patch("apps.ai_service.views.connection.vector_store_available")
    @patch("apps.ai_service.views.connection.embedding_available")
    def test_non_post_methods_return_405_no_embed_or_search(
        self, mock_emb_avail, mock_store_avail, mock_search
    ):
        self._auth()
        for method in ("get", "put", "delete"):
            resp = getattr(self.client, method)(QUERY_URL)
            self.assertEqual(
                resp.status_code,
                status.HTTP_405_METHOD_NOT_ALLOWED,
                msg=f"{method.upper()} should be 405",
            )

        mock_search.assert_not_called()
        mock_emb_avail.assert_not_called()
        mock_store_avail.assert_not_called()


# ---------------------------------------------------------------------------
# 503 — availability gate (Req 3.1-3.6)
# ---------------------------------------------------------------------------
class RecommenderQueryAvailabilityTests(RecommenderQueryAPITestBase):
    @patch("apps.ai_service.views.recommender_search")
    @patch(
        "apps.ai_service.views.connection.vector_store_available",
        return_value=True,
    )
    @patch(
        "apps.ai_service.views.connection.embedding_available",
        return_value=False,
    )
    def test_embedding_unavailable_returns_503_embedding_reason_no_search(
        self, _emb_avail, _store_avail, mock_search
    ):
        self._auth()
        with patch("apps.ai_service.views.connection.embedding_model") as mock_emb:
            mock_emb.unavailable_reason = "embedding model config incomplete"
            resp = self.client.post(
                QUERY_URL, {"query": "hiking boots"}, format="json"
            )

        self.assertEqual(resp.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        body = resp.json()
        self.assertEqual(body["detail"], "embedding model config incomplete")
        # Embedding checked first -> store search never runs (Req 3.2).
        self.assertNotIn("results", body)
        mock_search.assert_not_called()

    @patch("apps.ai_service.views.recommender_search")
    @patch(
        "apps.ai_service.views.connection.vector_store_available",
        return_value=False,
    )
    @patch(
        "apps.ai_service.views.connection.embedding_available",
        return_value=True,
    )
    def test_store_unavailable_returns_503_store_reason(
        self, _emb_avail, _store_avail, mock_search
    ):
        self._auth()
        with patch("apps.ai_service.views.connection.vector_store") as mock_store:
            mock_store.unavailable_reason = "vector store not configured"
            resp = self.client.post(
                QUERY_URL, {"query": "hiking boots"}, format="json"
            )

        self.assertEqual(resp.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        body = resp.json()
        self.assertEqual(body["detail"], "vector store not configured")
        self.assertNotIn("results", body)
        mock_search.assert_not_called()

    @patch("apps.ai_service.views.recommender_search")
    @patch(
        "apps.ai_service.views.connection.vector_store_available",
        return_value=True,
    )
    @patch(
        "apps.ai_service.views.connection.embedding_available",
        return_value=False,
    )
    def test_component_without_reason_returns_503_nonempty_fallback(
        self, _emb_avail, _store_avail, mock_search
    ):
        self._auth()
        # A plain object with no ``unavailable_reason`` attribute -> the view's
        # getattr fallback must supply a non-empty reason (Req 3.4).
        with patch(
            "apps.ai_service.views.connection.embedding_model",
            object(),
        ):
            resp = self.client.post(
                QUERY_URL, {"query": "hiking boots"}, format="json"
            )

        self.assertEqual(resp.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        body = resp.json()
        self.assertNotIn("results", body)
        self.assertTrue(body["detail"])  # non-empty fallback string
        mock_search.assert_not_called()


# ---------------------------------------------------------------------------
# 503 — backend error during retrieval (Req 1.10)
# ---------------------------------------------------------------------------
class RecommenderQueryBackendErrorTests(RecommenderQueryAPITestBase):
    @patch(
        "apps.ai_service.views.recommender_search",
        side_effect=RecommenderUnavailableError("search boom"),
    )
    @patch(
        "apps.ai_service.views.connection.vector_store_available",
        return_value=True,
    )
    @patch(
        "apps.ai_service.views.connection.embedding_available",
        return_value=True,
    )
    def test_backend_error_returns_503_no_results(
        self, _emb_avail, _store_avail, _mock_search
    ):
        self._auth()
        resp = self.client.post(
            QUERY_URL, {"query": "hiking boots"}, format="json"
        )

        self.assertEqual(resp.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        body = resp.json()
        self.assertNotIn("results", body)
        self.assertEqual(body["detail"], "search boom")


# ---------------------------------------------------------------------------
# Threshold resolution (Req 2.3, 2.5)
# ---------------------------------------------------------------------------
class RecommenderQueryThresholdResolutionTests(RecommenderQueryAPITestBase):
    @patch(
        "apps.ai_service.views.recommender_search",
        return_value=[],
    )
    @patch(
        "apps.ai_service.views.connection.vector_store_available",
        return_value=True,
    )
    @patch(
        "apps.ai_service.views.connection.embedding_available",
        return_value=True,
    )
    def test_omitted_threshold_uses_settings_default(
        self, _emb_avail, _store_avail, mock_search
    ):
        self._auth()
        resp = self.client.post(
            QUERY_URL, {"query": "hiking boots"}, format="json"
        )

        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        # The setting value is passed through to recommender_search (Req 2.3).
        _, kwargs = mock_search.call_args
        self.assertEqual(kwargs["threshold"], settings.RAG_MATCH_THRESHOLD)

    @patch(
        "apps.ai_service.views.recommender_search",
        return_value=[],
    )
    @patch(
        "apps.ai_service.views.connection.vector_store_available",
        return_value=True,
    )
    @patch(
        "apps.ai_service.views.connection.embedding_available",
        return_value=True,
    )
    def test_valid_override_threshold_used_instead_of_setting(
        self, _emb_avail, _store_avail, mock_search
    ):
        self._auth()
        resp = self.client.post(
            QUERY_URL,
            {"query": "hiking boots", "threshold": 0.85},
            format="json",
        )

        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        # The in-range override replaces the setting (Req 2.5).
        _, kwargs = mock_search.call_args
        self.assertEqual(kwargs["threshold"], 0.85)
        self.assertNotEqual(kwargs["threshold"], settings.RAG_MATCH_THRESHOLD)


# ---------------------------------------------------------------------------
# Settings default smoke (Req 2.4)
# ---------------------------------------------------------------------------
class RecommenderQuerySettingsDefaultTests(RecommenderQueryAPITestBase):
    def test_rag_match_threshold_default_is_050(self):
        self.assertEqual(settings.RAG_MATCH_THRESHOLD, 0.50)
