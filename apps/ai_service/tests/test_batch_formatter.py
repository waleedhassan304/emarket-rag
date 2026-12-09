"""Unit tests for ``apps.ai_service.batch_formatter.BatchFormatter``.

Pure formatting/sharding logic (no DB, no external mocks):
- datapoint schema keys (``id``, ``embedding``, ``restricts``, ``crowding_tag``,
  ``page_content``, ``metadata``)
- restrict namespaces + string-cast allow values
- ``crowding_tag`` == metadata ``brand_uuid``
- ``page_content``/``metadata`` echo the inputs (self-contained line)
- each JSONL line parses as valid JSON with the required keys
- shard rollover at the byte boundary
- a single oversized line becomes its own shard

Validates Requirements 3.1, 3.2, 3.3, 5.1, 5.2, 5.3.
"""

import json
import unittest

from apps.ai_service.batch_formatter import (
    MAX_SHARD_BYTES,
    RESTRICT_NAMESPACES,
    BatchFormatter,
)


class BatchFormatterDatapointTests(unittest.TestCase):
    """Exercise ``build_datapoint`` schema, restricts, and crowding_tag."""

    def setUp(self):
        self.formatter = BatchFormatter()
        self.metadata = {
            "brand_uuid": "brand-123",
            "outlet_uuid": "outlet-456",
            "category_top": "Snacks",
            "category_path": "Food > Snacks",
            "in_stock": True,
        }
        self.page_content = "Snack Bar\nA tasty snack\nFood > Snacks"
        self.datapoint = self.formatter.build_datapoint(
            "vec-1", [0.1, 0.2, 0.3], self.page_content, self.metadata
        )

    def test_datapoint_has_required_keys(self):
        self.assertEqual(
            set(self.datapoint.keys()),
            {"id", "embedding", "restricts", "crowding_tag", "page_content", "metadata"},
        )

    def test_datapoint_id_and_embedding(self):
        self.assertEqual(self.datapoint["id"], "vec-1")
        self.assertEqual(self.datapoint["embedding"], [0.1, 0.2, 0.3])

    def test_datapoint_carries_page_content_and_metadata(self):
        self.assertEqual(self.datapoint["page_content"], self.page_content)
        self.assertEqual(self.datapoint["metadata"], self.metadata)

    def test_restrict_namespaces_present(self):
        namespaces = {r["namespace"] for r in self.datapoint["restricts"]}
        self.assertEqual(namespaces, set(RESTRICT_NAMESPACES))

    def test_restrict_values_cast_to_string(self):
        for restrict in self.datapoint["restricts"]:
            self.assertIsInstance(restrict["allow"], list)
            for value in restrict["allow"]:
                self.assertIsInstance(value, str)
        # boolean in_stock -> "True"
        in_stock = next(
            r for r in self.datapoint["restricts"] if r["namespace"] == "in_stock"
        )
        self.assertEqual(in_stock["allow"], ["True"])

    def test_crowding_tag_equals_brand_uuid(self):
        self.assertEqual(self.datapoint["crowding_tag"], "brand-123")

    def test_missing_namespace_skipped(self):
        dp = self.formatter.build_datapoint(
            "vec-2", [0.0], "content", {"brand_uuid": "b1"}
        )
        namespaces = {r["namespace"] for r in dp["restricts"]}
        self.assertEqual(namespaces, {"brand_uuid"})


class BatchFormatterLineTests(unittest.TestCase):
    """Exercise ``format_line`` JSONL output."""

    def setUp(self):
        self.formatter = BatchFormatter()
        self.metadata = {
            "brand_uuid": "brand-123",
            "outlet_uuid": "outlet-456",
            "category_top": "Snacks",
            "category_path": "Food > Snacks",
            "in_stock": False,
        }

    def test_line_is_newline_terminated(self):
        line = self.formatter.format_line(
            "vec-1", [0.1, 0.2], "page text", self.metadata
        )
        self.assertTrue(line.endswith("\n"))

    def test_line_parses_as_valid_json(self):
        line = self.formatter.format_line(
            "vec-1", [0.1, 0.2], "page text", self.metadata
        )
        parsed = json.loads(line)
        self.assertEqual(
            set(parsed.keys()),
            {"id", "embedding", "restricts", "crowding_tag", "page_content", "metadata"},
        )
        self.assertEqual(parsed["id"], "vec-1")
        self.assertEqual(parsed["embedding"], [0.1, 0.2])
        self.assertEqual(parsed["crowding_tag"], "brand-123")
        self.assertEqual(parsed["page_content"], "page text")
        self.assertEqual(parsed["metadata"], self.metadata)


class BatchFormatterShardTests(unittest.TestCase):
    """Exercise ``shard`` rollover behaviour at the byte boundary."""

    @staticmethod
    def _record(i):
        return (
            f"vec-{i}",
            [0.1, 0.2, 0.3],
            f"Snack {i}\nA tasty snack\nFood > Snacks",
            {
                "brand_uuid": "brand-123",
                "outlet_uuid": "outlet-456",
                "category_top": "Snacks",
                "category_path": "Food > Snacks",
                "in_stock": True,
            },
        )

    def test_default_max_shard_bytes(self):
        self.assertEqual(BatchFormatter().max_shard_bytes, MAX_SHARD_BYTES)

    def test_all_lines_are_valid_jsonl_across_shards(self):
        formatter = BatchFormatter()
        records = [self._record(i) for i in range(5)]
        shards = list(formatter.shard(records))
        self.assertEqual(len(shards), 1)
        for line in shards[0]:
            parsed = json.loads(line)
            self.assertEqual(
                set(parsed.keys()),
                {"id", "embedding", "restricts", "crowding_tag", "page_content", "metadata"},
            )

    def test_rollover_into_multiple_shards(self):
        records = [self._record(i) for i in range(6)]
        line_bytes = len(
            BatchFormatter().format_line(*records[0]).encode("utf-8")
        )
        # Cap each shard to roughly two lines' worth of bytes.
        formatter = BatchFormatter(max_shard_bytes=line_bytes * 2 + 1)
        shards = list(formatter.shard(records))

        self.assertGreater(len(shards), 1)
        # Every shard stays at or below the cap.
        for shard in shards:
            total = sum(len(line.encode("utf-8")) for line in shard)
            self.assertLessEqual(total, formatter.max_shard_bytes)
        # No records are dropped.
        total_lines = sum(len(shard) for shard in shards)
        self.assertEqual(total_lines, len(records))

    def test_single_oversized_line_becomes_its_own_shard(self):
        records = [self._record(i) for i in range(3)]
        # Cap smaller than any single line so each becomes its own shard.
        formatter = BatchFormatter(max_shard_bytes=1)
        shards = list(formatter.shard(records))

        self.assertEqual(len(shards), len(records))
        for shard in shards:
            self.assertEqual(len(shard), 1)


if __name__ == "__main__":
    unittest.main()
