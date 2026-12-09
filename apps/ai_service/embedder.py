"""Embedding helper for the catalog batch ingestion pipeline.

Sits between ``CatalogExtractor`` and ``BatchFormatter``: it takes the
extractor's ``(id, text, metadata)`` records, embeds the texts in batches via
the shared Vertex ``text-embedding-005`` model, and yields
``(id, embedding, metadata)`` records aligned for the batch formatter.

Reuses ``connection.embedding_model`` — never constructs a new Vertex
connection. Embeddings use LangChain's ``embed_documents``, which the
``VertexAIEmbeddings`` model issues with the ``RETRIEVAL_DOCUMENT`` task type.

Honest-failure contract (Property 8): before embedding anything the helper
gates on ``connection.embedding_available()``. When it returns ``False`` the
embedder raises ``VectorStoreUnavailableError`` carrying the embedding model's
``unavailable_reason`` instead of returning empty vectors. The caller
(``run_catalog_ingestion``) marks the run failed with that reason rather than
reporting an empty success on a degraded embedding model.
"""

import logging

from apps.ai_service import connection

logger = logging.getLogger(__name__)

# Number of texts sent to the embedding model per request.
DEFAULT_BATCH_SIZE = 100


class VectorStoreUnavailableError(Exception):
    """Raised when the vector store is unavailable, aborting embedding.

    Carries the store's ``unavailable_reason`` so the caller can mark the
    ingestion run failed with an honest reason (never empty success).
    """


def _unavailable_reason() -> str:
    """Return the embedding model's honest unavailable reason, if any."""
    return getattr(
        connection.embedding_model, "unavailable_reason", "embedding model unavailable"
    )


def _batched(items, batch_size):
    """Yield successive ``batch_size``-length chunks from ``items``."""
    batch = []
    for item in items:
        batch.append(item)
        if len(batch) >= batch_size:
            yield batch
            batch = []
    if batch:
        yield batch


def embed_records(records, batch_size: int = DEFAULT_BATCH_SIZE):
    """Embed extractor records in batches, yielding
    ``(id, embedding, page_content, metadata)``.

    Args:
        records: iterable of ``(id, text, metadata)`` tuples from
            ``CatalogExtractor.extract()``.
        batch_size: number of texts embedded per ``embed_documents`` call.

    Yields:
        ``(vector_id, embedding, page_content, metadata)`` tuples aligned for
        ``BatchFormatter`` — the embedding is the 768-dim vector for that
        product's text and ``page_content`` is that same text, carried through
        so the staged JSONL line is self-contained.

    Raises:
        VectorStoreUnavailableError: if ``embedding_available()`` is
            ``False``. Aborts before any embedding so the run fails honestly
            rather than reporting empty success on a degraded embedding model.
    """
    if not connection.embedding_available():
        reason = _unavailable_reason()
        logger.error(
            "Aborting embedding — embedding model unavailable (%s). "
            "The ingestion run must fail honestly rather than report empty "
            "success.",
            reason,
        )
        raise VectorStoreUnavailableError(reason)

    for batch in _batched(records, batch_size):
        texts = [text for _vector_id, text, _metadata in batch]
        embeddings = connection.embedding_model.embed_documents(texts)
        for (vector_id, text, metadata), embedding in zip(batch, embeddings):
            yield vector_id, embedding, text, metadata
