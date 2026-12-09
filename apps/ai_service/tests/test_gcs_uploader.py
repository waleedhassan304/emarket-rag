"""Unit tests for ``apps.ai_service.gcs_uploader.upload_shards``.

Pure logic with mocks â€” no DB. Patches ``apps.ai_service.connection.get_bucket``
so no real GCS client is constructed, and patches ``connection.GCS_BUCKET`` for
deterministic gs:// prefixes.

Covers Requirement 6.1 (upload each formatted JSONL shard to the configured GCS
staging path):
- correct blob names per shard and correct returned gs:// prefix (brand path,
  and 'all' path when brand_uuid is falsy),
- ``upload_from_string`` called exactly once per shard,
- an upload exception aborts by raising ``GCSUploadError``.

Validates Requirements 6.1.
"""

import unittest
from unittest.mock import MagicMock, patch

from apps.ai_service import gcs_uploader
from apps.ai_service.gcs_uploader import GCSUploadError, upload_shards


class UploadShardsTests(unittest.TestCase):
    """Exercise blob naming, gs:// prefix construction, and abort-on-failure."""

    def _make_bucket(self):
        """Return a MagicMock bucket whose .blob(name) yields a fresh blob.

        Each blob is tracked by name so tests can assert per-shard calls.
        """
        bucket = MagicMock()
        blobs = {}

        def _blob(name):
            blob = blobs.get(name)
            if blob is None:
                blob = MagicMock(name=f"blob:{name}")
                blobs[name] = blob
            return blob

        bucket.blob.side_effect = _blob
        bucket._blobs = blobs
        return bucket

    def test_brand_scoped_blob_names_and_prefix(self):
        """Brand-scoped run: blob names and returned gs:// prefix use brand_uuid."""
        bucket = self._make_bucket()
        shards = ["shard-0-content", "shard-1-content"]

        with patch.object(gcs_uploader.connection, "get_bucket", return_value=bucket), \
                patch.object(gcs_uploader.connection, "GCS_BUCKET", "test-bucket"):
            result = upload_shards(shards, brand_uuid="brand-123", run_id=42)

        expected_prefix = "catalog-ingestion/embeddings/brand-123/42/"
        self.assertEqual(result, f"gs://test-bucket/{expected_prefix}")

        # Correct blob name per shard.
        blob_names = [call.args[0] for call in bucket.blob.call_args_list]
        self.assertEqual(
            blob_names,
            [f"{expected_prefix}data-0.jsonl", f"{expected_prefix}data-1.jsonl"],
        )

    def test_all_brand_path_when_brand_uuid_falsy(self):
        """Falsy brand_uuid stages under the 'all/' segment."""
        bucket = self._make_bucket()
        shards = ["only-shard"]

        with patch.object(gcs_uploader.connection, "get_bucket", return_value=bucket), \
                patch.object(gcs_uploader.connection, "GCS_BUCKET", "test-bucket"):
            result = upload_shards(shards, brand_uuid=None, run_id=7)

        expected_prefix = "catalog-ingestion/embeddings/all/7/"
        self.assertEqual(result, f"gs://test-bucket/{expected_prefix}")
        self.assertEqual(
            bucket.blob.call_args_list[0].args[0], f"{expected_prefix}data-0.jsonl"
        )

    def test_upload_from_string_called_once_per_shard(self):
        """Each shard triggers exactly one upload_from_string on its own blob."""
        bucket = self._make_bucket()
        shards = ["a", "b", "c"]

        with patch.object(gcs_uploader.connection, "get_bucket", return_value=bucket), \
                patch.object(gcs_uploader.connection, "GCS_BUCKET", "test-bucket"):
            upload_shards(shards, brand_uuid="brand-9", run_id=1)

        prefix = "catalog-ingestion/embeddings/brand-9/1/"
        for shard_index in range(len(shards)):
            blob = bucket._blobs[f"{prefix}data-{shard_index}.jsonl"]
            self.assertEqual(blob.upload_from_string.call_count, 1)

    def test_upload_failure_raises_gcs_upload_error(self):
        """An upload exception aborts the whole staging with GCSUploadError."""
        bucket = self._make_bucket()

        def _blob(name):
            blob = MagicMock(name=f"blob:{name}")
            blob.upload_from_string.side_effect = RuntimeError("boom")
            return blob

        bucket.blob.side_effect = _blob

        with patch.object(gcs_uploader.connection, "get_bucket", return_value=bucket), \
                patch.object(gcs_uploader.connection, "GCS_BUCKET", "test-bucket"):
            with self.assertRaises(GCSUploadError):
                upload_shards(["will-fail"], brand_uuid="brand-1", run_id=99)


if __name__ == "__main__":
    unittest.main()
