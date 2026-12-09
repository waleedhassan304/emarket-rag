"""Unit tests for ``apps.ai_service.tasks.build_gcs_truth_set``.

``build_gcs_truth_set`` fully drains ``_read_embeddings_root()`` into an
id-set and the matching ``(id, page_content, metadata)`` docs. It has no
try/except: any listing/reading/parsing error propagates so the caller aborts
BEFORE any prune, and a partially assembled truth set is never returned.

Clean-read and mid-listing-error cases mock ``_read_embeddings_root`` directly
(the builder's only dependency). The unparsable-line case feeds a bad JSONL
body through a mocked bucket so the real ``parse_staged_line`` raises — proving
the error surfaces through the real reader rather than being swallowed.

Validates Requirements 6.1, 6.3.
"""

import json
import unittest
from unittest.mock import MagicMock, patch

from apps.ai_service.tasks import build_gcs_truth_set


def _datapoint(vid):
    """Return a reader tuple: (id, embedding, restricts, page_content, metadata)."""
    return (vid, [0.1, 0.2], [{"namespace": "brand", "allow": ["b"]}], f"content-{vid}", {"vid": vid})


class BuildGcsTruthSetTests(unittest.TestCase):
    """Exercise clean union, mid-listing error propagation, and parse errors."""

    def test_clean_read_returns_exact_union_of_ids_and_docs(self):
        """A clean drain returns every id and its matching doc, no more, no less."""
        datapoints = [_datapoint("a:1"), _datapoint("a:2"), _datapoint("b:1")]

        with patch("apps.ai_service.tasks._read_embeddings_root", return_value=iter(datapoints)):
            truth_ids, truth_docs = build_gcs_truth_set()

        self.assertEqual(truth_ids, {"a:1", "a:2", "b:1"})
        self.assertEqual(
            truth_docs,
            [
                ("a:1", "content-a:1", {"vid": "a:1"}),
                ("a:2", "content-a:2", {"vid": "a:2"}),
                ("b:1", "content-b:1", {"vid": "b:1"}),
            ],
        )

    def test_read_error_mid_listing_propagates_no_partial_set(self):
        """A read error after some ids propagates; no partial tuple is returned."""

        def _exploding_reader():
            yield _datapoint("a:1")
            raise RuntimeError("listing failed mid-stream")

        with patch("apps.ai_service.tasks._read_embeddings_root", side_effect=_exploding_reader):
            with self.assertRaises(RuntimeError):
                build_gcs_truth_set()

    def test_unparsable_shard_line_raises_rather_than_dropping_ids(self):
        """An unparsable JSONL line raises through the real reader, dropping nothing."""
        blob = MagicMock()
        blob.name = "catalog-ingestion/embeddings/brand-a/run-1/data-0.jsonl"
        good = json.dumps(
            {
                "id": "a:1",
                "embedding": [0.1, 0.2],
                "restricts": [{"namespace": "brand", "allow": ["b"]}],
                "page_content": "content-a:1",
                "metadata": {"vid": "a:1"},
            }
        )
        blob.download_as_text.return_value = f"{good}\n{{not valid json"
        bucket = MagicMock()
        bucket.list_blobs.return_value = [blob]

        with patch("apps.ai_service.connection.get_bucket", return_value=bucket):
            with self.assertRaises(Exception):
                build_gcs_truth_set()


if __name__ == "__main__":
    unittest.main()
