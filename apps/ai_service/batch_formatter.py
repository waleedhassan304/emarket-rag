"""Format embedded catalog products into Vertex batch-update JSONL.

The :class:`BatchFormatter` turns extractor/embedder output into the JSON
datapoint lines that a Vertex AI Vector Search batch index update reads from a
GCS ``contentsDeltaUri``. Each product becomes one self-contained JSONL line::

    {"id": ..., "embedding": [...], "restricts": [...], "crowding_tag": ...,
     "page_content": ..., "metadata": {...}}

The Vertex batch index update reads only ``id``, ``embedding``, and
``restricts`` and ignores the extra ``page_content`` / ``metadata`` keys; those
let the deferred index-push phase reconstruct the Datastore document from the
artifact alone. ``restricts`` are expressed in the Vertex ``namespace``/``allow``
shape. Restrict
namespaces are strings, so numeric/boolean values are cast to strings. Lines are
sharded into files of at most ``MAX_SHARD_BYTES`` (500 MB) each so no single
staged file exceeds the batch-update size limit.
"""

import json

# Vertex restrict namespaces attached to every datapoint. Values are read from
# the extractor metadata and cast to strings (Vertex restricts are string-only).
RESTRICT_NAMESPACES = (
    "brand_uuid",
    "outlet_uuid",
    "category_top",
    "category_path",
    "in_stock",
)

# Maximum size of a single JSONL shard file (500 MB).
MAX_SHARD_BYTES = 500 * 1024 * 1024


class BatchFormatter:
    """Build sharded Vertex batch JSONL datapoints from embedded products."""

    def __init__(self, max_shard_bytes: int = MAX_SHARD_BYTES):
        self.max_shard_bytes = max_shard_bytes

    def build_datapoint(
        self, vector_id: str, embedding, page_content: str, metadata: dict
    ) -> dict:
        """Return a single self-contained batch datapoint dict for one product.

        ``metadata`` carries the extractor-resolved ``brand_uuid``,
        ``outlet_uuid``, ``category_top``, ``category_path``, and ``in_stock``.
        Restrict values are cast to strings; ``crowding_tag`` is ``brand_uuid``.

        The datapoint also carries ``page_content`` text and the full
        ``metadata`` object so the index-push phase can reconstruct the
        Datastore document from the artifact alone. The Vertex batch index
        update reads only ``id``, ``embedding``, and ``restricts`` and ignores
        the extra keys.
        """
        restricts = []
        for namespace in RESTRICT_NAMESPACES:
            if namespace not in metadata:
                continue
            restricts.append(
                {"namespace": namespace, "allow": [str(metadata[namespace])]}
            )

        return {
            "id": vector_id,
            "embedding": list(embedding),
            "restricts": restricts,
            "crowding_tag": str(metadata.get("brand_uuid", "")),
            "page_content": page_content,
            "metadata": metadata,
        }

    def format_line(
        self, vector_id: str, embedding, page_content: str, metadata: dict
    ) -> str:
        """Return one newline-terminated JSONL line for a product datapoint."""
        return (
            json.dumps(
                self.build_datapoint(vector_id, embedding, page_content, metadata)
            )
            + "\n"
        )

    def shard(self, records):
        """Group formatted JSONL lines into shards of at most ``max_shard_bytes``.

        ``records`` is an iterable of
        ``(vector_id, embedding, page_content, metadata)`` tuples. Yields lists
        of JSONL line strings; each list's encoded size stays at or below
        ``max_shard_bytes``. A single line larger than the limit is emitted as
        its own shard rather than being dropped.
        """
        current: list[str] = []
        current_bytes = 0

        for vector_id, embedding, page_content, metadata in records:
            line = self.format_line(vector_id, embedding, page_content, metadata)
            line_bytes = len(line.encode("utf-8"))

            if current and current_bytes + line_bytes > self.max_shard_bytes:
                yield current
                current = []
                current_bytes = 0

            current.append(line)
            current_bytes += line_bytes

        if current:
            yield current
