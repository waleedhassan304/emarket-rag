"""Unit tests for ``apps.ai_service.embedder.embed_records``.

Pure-logic tests (no DB) covering the embedder's availability gate and
batching behaviour:
- when ``embedding_available()`` is True, texts are embedded via
  ``connection.embedding_model.embed_documents`` and ``(id, embedding,
  page_content, metadata)`` tuples are yielded aligned (``page_content`` is the
  record's text, carried through); batching splits large inputs into multiple
  ``embed_documents`` calls.
- when ``embedding_available()`` is False, ``embed_records`` raises
  ``VectorStoreUnavailableError`` and ``embed_documents`` is never called
  (honest failure, Property 8).

Validates Requirements 4.1, 4.2, 4.3, 7.4, 7.5.
"""

import unittest
from unittest.mock import MagicMock, patch

from apps.ai_service.embedder import VectorStoreUnavailableError, embed_records


class EmbedRecordsAvailableTests(unittest.TestCase):
    """Embedding proceeds and batches when the embedding model is available."""

    @patch("apps.ai_service.embedder.connection")
    def test_embeds_and_yields_aligned_tuples(self, mock_connection):
        mock_connection.embedding_available.return_value = True
        mock_connection.embedding_model.embed_documents.return_value = [
            [0.1, 0.2],
            [0.3, 0.4],
        ]

        records = [
            ("id-1", "text one", {"name": "one"}),
            ("id-2", "text two", {"name": "two"}),
        ]

        results = list(embed_records(records, batch_size=100))

        # embed_documents called once with the batch texts (order preserved).
        mock_connection.embedding_model.embed_documents.assert_called_once_with(
            ["text one", "text two"]
        )
        # (id, embedding, page_content, metadata) tuples yielded aligned with
        # input records; page_content is the record's text carried through.
        self.assertEqual(
            results,
            [
                ("id-1", [0.1, 0.2], "text one", {"name": "one"}),
                ("id-2", [0.3, 0.4], "text two", {"name": "two"}),
            ],
        )

    @patch("apps.ai_service.embedder.connection")
    def test_batching_splits_into_multiple_embed_calls(self, mock_connection):
        mock_connection.embedding_available.return_value = True
        # Two batches of size 2 -> two embed_documents calls.
        mock_connection.embedding_model.embed_documents.side_effect = [
            [[0.0], [1.0]],
            [[2.0]],
        ]

        records = [
            ("id-1", "t1", {"n": 1}),
            ("id-2", "t2", {"n": 2}),
            ("id-3", "t3", {"n": 3}),
        ]

        results = list(embed_records(records, batch_size=2))

        self.assertEqual(
            mock_connection.embedding_model.embed_documents.call_count, 2
        )
        self.assertEqual(
            mock_connection.embedding_model.embed_documents.call_args_list[0][0][0],
            ["t1", "t2"],
        )
        self.assertEqual(
            mock_connection.embedding_model.embed_documents.call_args_list[1][0][0],
            ["t3"],
        )
        self.assertEqual(
            results,
            [
                ("id-1", [0.0], "t1", {"n": 1}),
                ("id-2", [1.0], "t2", {"n": 2}),
                ("id-3", [2.0], "t3", {"n": 3}),
            ],
        )


class EmbedRecordsUnavailableTests(unittest.TestCase):
    """Honest failure when the embedding model is unavailable (Property 8)."""

    @patch("apps.ai_service.embedder.connection")
    def test_raises_and_does_not_embed_when_unavailable(self, mock_connection):
        mock_connection.embedding_available.return_value = False
        mock_connection.embedding_model.unavailable_reason = (
            "embedding model not configured"
        )
        mock_connection.embedding_model.embed_documents = MagicMock()

        with self.assertRaises(VectorStoreUnavailableError) as ctx:
            # Force evaluation of the generator.
            list(embed_records([("id-1", "text", {})]))

        # Error carries the embedding model's unavailable reason.
        self.assertEqual(str(ctx.exception), "embedding model not configured")
        # No embedding attempted on a degraded embedding model.
        mock_connection.embedding_model.embed_documents.assert_not_called()
