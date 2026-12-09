"""Tests for ai_service serializers.

Covers ``RecommenderQueryRequestSerializer`` validation for the
POST /api/v1/ai/recommendations/query/ request body:
- ``query`` required, must be a non-empty (post-trim) string <= 1000 chars.
- ``threshold`` optional float in the inclusive range [0.0, 1.0]; when omitted
  it is absent from ``validated_data`` so the view falls back to the
  ``RAG_MATCH_THRESHOLD`` setting.

Pure serializer validation, no DB or network access.
"""
from django.test import SimpleTestCase

from apps.ai_service.serializers import RecommenderQueryRequestSerializer


class RecommenderQueryRequestSerializerQueryTests(SimpleTestCase):
    """Validation of the ``query`` field (Req 1.8, 4.3, 4.4)."""

    def test_missing_query_is_invalid_and_names_query(self):
        serializer = RecommenderQueryRequestSerializer(data={})
        self.assertFalse(serializer.is_valid())
        self.assertIn("query", serializer.errors)

    def test_non_string_query_is_invalid_and_names_query(self):
        # Req 1.8 / 4.3: a non-string ``query`` must be rejected. Numeric scalars
        # exercise the requirement most directly (a bare int/float is "not a
        # string"); container/bool types are covered below.
        serializer = RecommenderQueryRequestSerializer(data={"query": 123})
        self.assertFalse(serializer.is_valid())
        self.assertIn("query", serializer.errors)

    def test_container_query_is_invalid_and_names_query(self):
        for value in ({"a": 1}, ["x"]):
            with self.subTest(value=value):
                serializer = RecommenderQueryRequestSerializer(data={"query": value})
                self.assertFalse(serializer.is_valid())
                self.assertIn("query", serializer.errors)

    def test_empty_string_query_is_invalid_and_names_query(self):
        serializer = RecommenderQueryRequestSerializer(data={"query": ""})
        self.assertFalse(serializer.is_valid())
        self.assertIn("query", serializer.errors)

    def test_whitespace_only_query_is_invalid_and_names_query(self):
        serializer = RecommenderQueryRequestSerializer(data={"query": "   "})
        self.assertFalse(serializer.is_valid())
        self.assertIn("query", serializer.errors)

    def test_query_at_1000_char_boundary_is_valid(self):
        serializer = RecommenderQueryRequestSerializer(data={"query": "a" * 1000})
        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.validated_data["query"], "a" * 1000)

    def test_query_over_1000_chars_is_invalid_and_names_query(self):
        serializer = RecommenderQueryRequestSerializer(data={"query": "a" * 1001})
        self.assertFalse(serializer.is_valid())
        self.assertIn("query", serializer.errors)


class RecommenderQueryRequestSerializerThresholdTests(SimpleTestCase):
    """Validation of the optional ``threshold`` field (Req 2.3, 2.6, 2.7)."""

    def test_non_numeric_threshold_is_invalid_and_names_threshold(self):
        serializer = RecommenderQueryRequestSerializer(
            data={"query": "chair", "threshold": "abc"}
        )
        self.assertFalse(serializer.is_valid())
        self.assertIn("threshold", serializer.errors)

    def test_threshold_below_range_is_invalid_and_names_threshold(self):
        serializer = RecommenderQueryRequestSerializer(
            data={"query": "chair", "threshold": -0.1}
        )
        self.assertFalse(serializer.is_valid())
        self.assertIn("threshold", serializer.errors)

    def test_threshold_above_range_is_invalid_and_names_threshold(self):
        serializer = RecommenderQueryRequestSerializer(
            data={"query": "chair", "threshold": 1.1}
        )
        self.assertFalse(serializer.is_valid())
        self.assertIn("threshold", serializer.errors)

    def test_omitted_threshold_is_valid_and_absent_from_validated_data(self):
        serializer = RecommenderQueryRequestSerializer(data={"query": "chair"})
        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertNotIn("threshold", serializer.validated_data)
