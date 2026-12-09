"""Property-based test for honest failure when the vector store is unavailable.

# Feature: catalog-batch-ingestion, Property 8: Honest failure when store unavailable

For any ingestion trigger, when ``embedding_available()`` is ``False`` the
pipeline marks the run failed with an honest reason (never succeeded), and the
API responds 503 rather than an empty success.

Validates: Requirements 4.3, 7.4, 7.5, 8.5

This test covers the pure-logic core of that invariant at the embedder level:
``embed_records`` first calls ``connection.embedding_available()``; when it
returns ``False`` the embedder MUST raise ``VectorStoreUnavailableError`` and
MUST NOT call ``connection.embedding_model.embed_documents`` — regardless of how
many records it was handed. The key assertion is that no "empty success"
(e.g. yielding nothing / returning ``[]``) ever occurs: it must raise.

This is logic with mocks (no database), so we use plain ``hypothesis`` with
``unittest.TestCase`` and patch ``apps.ai_service.embedder.connection``.
"""

import unittest
from unittest import mock

from hypothesis import given, settings
from hypothesis import strategies as st

from apps.ai_service.embedder import embed_records, VectorStoreUnavailableError


# An arbitrary extractor record: (id_str, text_str, metadata_dict).
_record = st.tuples(
    st.text(),
    st.text(),
    st.dictionaries(keys=st.text(), values=st.text()),
)

# A list of 0..20 arbitrary records — including the empty list, which is the
# most important edge case: even with zero records the embedder must abort
# honestly rather than trivially "succeed" by yielding nothing.
_record_lists = st.lists(_record, min_size=0, max_size=20)


class HonestFailureProperty(unittest.TestCase):
    """Property 8 — unavailable store aborts before embedding, never empty success."""

    @settings(max_examples=200)
    @given(records=_record_lists)
    def test_raises_and_never_embeds_when_unavailable(self, records):
        """For ANY record list, an unavailable store raises before embedding.

        Patches ``apps.ai_service.embedder.connection`` so
        ``embedding_available()`` returns ``False``. The generator must raise
        ``VectorStoreUnavailableError`` when fully evaluated, and
        ``embedding_model.embed_documents`` must never be called (no empty
        success).
        """
        with mock.patch("apps.ai_service.embedder.connection") as mock_conn:
            mock_conn.embedding_available.return_value = False
            mock_conn.embedding_model.unavailable_reason = (
                "embedding model not configured"
            )

            # Fully evaluate the generator — must raise, never yield an empty
            # (or any) success result on a degraded store.
            with self.assertRaises(VectorStoreUnavailableError):
                list(embed_records(records))

            # The embedder must abort BEFORE embedding regardless of record count.
            mock_conn.embedding_model.embed_documents.assert_not_called()
