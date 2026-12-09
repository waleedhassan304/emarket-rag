"""Unit tests for ``apps.ai_service.tasks._read_embeddings_root``.

``_read_embeddings_root`` lists the whole ``catalog-ingestion/embeddings/``
prefix through the SAME bucket handle used elsewhere
(``connection.get_bucket()`` — no new storage/Vertex/Datastore client), yields
parsed datapoints from every ``.jsonl`` shard across all brand segments and run
directories, and excludes every non-shard object.

Pure logic with mocks — no DB, no real GCS/Vertex/Datastore client. The task
imports ``connection`` and ``parse_staged_line`` from their source modules
inside the function body, so patches target those source names. Real JSONL
bodies are fed so the real ``parse_staged_line`` runs.

Validates Requirements 3.1, 3.2, 3.3, 3.4, 3.5.
"""

import json
import unittest
from unittest.mock import MagicMock, patch

from apps.ai_service.tasks import EMBEDDINGS_PREFIX, _read_embeddings_root


def _shard(name, ids):
    """Return a MagicMock blob whose body is one JSONL line per id."""
    blob = MagicMock()
    blob.name = name
    blob.download_as_text.return_value = "\n".join(
        json.dumps(
            {
                "id": vid,
                "embedding": [0.1, 0.2],
                "restricts": [{"namespace": "brand", "allow": ["b"]}],
                "page_content": f"content-{vid}",
                "metadata": {"vid": vid},
            }
        )
        for vid in ids
    )
    return blob


def _non_jsonl(name, body="not-a-shard"):
    """Return a MagicMock blob for a non-`.jsonl` object."""
    blob = MagicMock()
    blob.name = name
    blob.download_as_text.return_value = body
    return blob


class ReadEmbeddingsRootTests(unittest.TestCase):
    """Exercise unioning, `.jsonl`-only filtering, and no-new-client reuse."""

    def _bucket_with(self, blobs):
        """Return a MagicMock bucket whose list_blobs(prefix=...) yields blobs."""
        bucket = MagicMock()
        bucket.list_blobs.return_value = blobs
        return bucket

    def test_unions_ids_across_brands_and_runs(self):
        """Ids from every brand/run shard are yielded (unioned across all)."""
        blobs = [
            _shard("catalog-ingestion/embeddings/brand-a/run-1/data-0.jsonl", ["a:1", "a:2"]),
            _shard("catalog-ingestion/embeddings/brand-a/run-2/data-0.jsonl", ["a:3"]),
            _shard("catalog-ingestion/embeddings/brand-b/run-9/data-0.jsonl", ["b:1"]),
            _shard("catalog-ingestion/embeddings/all/run-5/data-1.jsonl", ["c:1"]),
        ]
        bucket = self._bucket_with(blobs)

        with patch("apps.ai_service.connection.get_bucket", return_value=bucket):
            yielded = list(_read_embeddings_root())

        ids = {dp[0] for dp in yielded}
        self.assertEqual(ids, {"a:1", "a:2", "a:3", "b:1", "c:1"})
        # Listing is scoped to the embeddings prefix (union happens recursively).
        bucket.list_blobs.assert_called_once_with(prefix=EMBEDDINGS_PREFIX)

    def test_excludes_non_jsonl_and_batch_input_objects(self):
        """Non-`.jsonl` objects (incl. batch-input) never yield datapoints."""
        blobs = [
            _shard("catalog-ingestion/embeddings/brand-a/run-1/data-0.jsonl", ["a:1"]),
            _non_jsonl("catalog-ingestion/embeddings/brand-a/run-1/_SUCCESS"),
            _non_jsonl("catalog-ingestion/embeddings/brand-a/run-1/data-0.json"),
            _non_jsonl("catalog-ingestion/batch-input/brand-a/req.jsonl.meta"),
            _non_jsonl("catalog-ingestion/batch-input/brand-a/input.txt"),
        ]
        bucket = self._bucket_with(blobs)

        with patch("apps.ai_service.connection.get_bucket", return_value=bucket):
            yielded = list(_read_embeddings_root())

        ids = {dp[0] for dp in yielded}
        self.assertEqual(ids, {"a:1"})

    def test_reuses_bucket_handle_constructs_no_new_client(self):
        """No new storage/Vertex/Datastore client is constructed."""
        bucket = self._bucket_with(
            [_shard("catalog-ingestion/embeddings/brand-a/run-1/data-0.jsonl", ["a:1"])]
        )

        with patch("apps.ai_service.connection.get_bucket", return_value=bucket) as mock_get_bucket, \
                patch("apps.ai_service.connection.get_storage_client") as mock_storage_client:
            list(_read_embeddings_root())

        # The shared bucket handle is used, and no raw storage client is built.
        mock_get_bucket.assert_called_once_with()
        mock_storage_client.assert_not_called()


if __name__ == "__main__":
    unittest.main()
