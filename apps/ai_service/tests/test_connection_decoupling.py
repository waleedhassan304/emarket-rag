"""Unit tests for the decoupled embedding / vector-store init in connection.py.

# Feature: decouple-embedding-init

``apps/ai_service/connection.py`` initialises ``embedding_model`` and
``vector_store`` at import time in two independent ``try/except`` branches. To
exercise that import-time logic we reload the module under patched settings with
every Vertex AI / GCS SDK call mocked, so **zero real network calls** occur.

Covered here (Requirements 7.1, 7.3, 7.7):
- (a) store construction raises while embedding config/init succeed ->
      ``embedding_model`` is NOT a ``_DummyEmbedding``, ``embedding_available()``
      is ``True``, ``vector_store_available()`` is ``False``.
- (b) embedding init raises -> ``embedding_available()`` is ``False`` and
      ``vector_store`` is a ``_DummyStore``.
- (c) ``VectorSearchVectorStoreDatastore.from_components`` is called with
      ``index_staging_bucket_name=VECTOR_SEARCH_STAGING_BUCKET`` and never with
      ``GCS_BUCKET``.
- (d) ``embedding_available()`` truth table (dummy -> False, real -> True).

Reload strategy: ``connection.py`` performs its heavy imports lazily *inside*
the init branches (``from vertexai import init``,
``from langchain_google_vertexai import VertexAIEmbeddings`` /
``VectorSearchVectorStoreDatastore``). Patching those symbols on their source
modules means the lazy imports inside the reloaded ``connection`` module pick up
the mocks, guaranteeing no real SDK/network activity. ``sys.argv`` is patched to
a non-management value so the real (non-dummy) init path is taken.
"""

import importlib
import sys
import unittest
from unittest import mock

from django.test import override_settings
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

# Settings that make BOTH branches' required-config sets complete, so the
# happy path is attempted (and then selectively forced to fail via mocks).
_COMPLETE_SETTINGS = dict(
    GOOGLE_APPLICATION_CREDENTIALS="",
    GCP_PROJECT_ID="test-project",
    GCP_REGION="us-central1",
    VERTEX_INDEX_ID="test-index",
    VERTEX_INDEX_ENDPOINT_ID="test-endpoint",
    VERTEX_EMBEDDING_MODEL="text-embedding-005",
    GCS_BUCKET="embeddings-output-bucket",
    VECTOR_SEARCH_STAGING_BUCKET="staging-bucket-for-vector-search",
)


def _reload_connection():
    """Reload ``apps.ai_service.connection`` and return the fresh module.

    ``sys.argv`` is forced to a non-management-command value so the module runs
    its real init branches (not the quiet management-command dummy path).
    """
    import apps.ai_service.connection as connection

    with mock.patch.object(sys, "argv", ["pytest", "runtests"]):
        importlib.reload(connection)
        # importlib.reload keeps the old module dict, so a public
        # ``embedding_model`` / ``vector_store`` attribute set by a previous
        # test (e.g. the truth-table test) would survive the reload and shadow
        # the lazy ``__getattr__``. Drop them so the fresh build governs.
        for _leaked in ("embedding_model", "vector_store"):
            if _leaked in connection.__dict__:
                delattr(connection, _leaked)
        # Init is now lazy (PEP 562 __getattr__): importing/reloading performs
        # no Vertex build, so no blocking network I/O happens at import — the
        # bug that hung gunicorn workers. These tests exercise the real-init
        # branches with the SDK mocked, so force materialisation here (inside
        # the caller's SDK-patch + assertLogs context) to reproduce the
        # original import-time build behaviour under the mocks.
        connection._build_connections()
    return connection


class ConnectionDecouplingTests(unittest.TestCase):
    """Import-time decoupling behaviour with all Vertex/GCS calls mocked."""

    def tearDown(self):
        # Restore the module to its natural (import-time) state so a mutated
        # reload does not leak into other tests that import connection.
        import apps.ai_service.connection as connection

        with mock.patch.object(sys, "argv", ["pytest", "runtests"]):
            importlib.reload(connection)

    # -- (a) store fails, embedding survives --------------------------------
    @override_settings(**_COMPLETE_SETTINGS)
    def test_store_failure_does_not_disable_working_embedding(self):
        """Branch B raising must leave Branch A's real embedding intact."""
        with mock.patch("vertexai.init"), mock.patch(
            "langchain_google_vertexai.VertexAIEmbeddings"
        ) as mock_emb_cls, mock.patch(
            "langchain_google_vertexai.VectorSearchVectorStoreDatastore"
        ) as mock_store_cls:
            # Real embedding succeeds; a distinct sentinel instance is returned.
            # ``is_dummy=False`` so the real-object contract holds (a bare
            # MagicMock would auto-create a truthy ``is_dummy``).
            mock_emb_cls.return_value = mock.MagicMock(name="RealEmbedding", is_dummy=False)
            # Store construction raises -> Branch B falls back to _DummyStore.
            mock_store_cls.from_components.side_effect = RuntimeError(
                "vector search endpoint spend cap reached"
            )

            connection = _reload_connection()

            self.assertNotIsInstance(
                connection.embedding_model, connection._DummyEmbedding
            )
            self.assertTrue(connection.embedding_available())
            self.assertFalse(connection.vector_store_available())
            self.assertIsInstance(connection.vector_store, connection._DummyStore)

    # -- (b) embedding fails, store honestly dummy --------------------------
    @override_settings(**_COMPLETE_SETTINGS)
    def test_embedding_failure_disables_embedding_and_store(self):
        """Branch A raising -> embedding dummy; store cannot build -> dummy."""
        with mock.patch("vertexai.init"), mock.patch(
            "langchain_google_vertexai.VertexAIEmbeddings"
        ) as mock_emb_cls, mock.patch(
            "langchain_google_vertexai.VectorSearchVectorStoreDatastore"
        ) as mock_store_cls:
            # Embedding init raises -> Branch A falls back to _DummyEmbedding.
            mock_emb_cls.side_effect = RuntimeError("embedding IAM permission denied")

            connection = _reload_connection()

            self.assertFalse(connection.embedding_available())
            self.assertIsInstance(
                connection.embedding_model, connection._DummyEmbedding
            )
            self.assertIsInstance(connection.vector_store, connection._DummyStore)
            # Store must not be built against a real embedding when embedding
            # itself failed.
            mock_store_cls.from_components.assert_not_called()

    # -- (c) from_components staging-bucket wiring ---------------------------
    @override_settings(**_COMPLETE_SETTINGS)
    def test_from_components_uses_staging_bucket_not_gcs_bucket(self):
        """Datastore staging bucket = VECTOR_SEARCH_STAGING_BUCKET, never GCS_BUCKET."""
        with mock.patch("vertexai.init"), mock.patch(
            "langchain_google_vertexai.VertexAIEmbeddings"
        ) as mock_emb_cls, mock.patch(
            "langchain_google_vertexai.VectorSearchVectorStoreDatastore"
        ) as mock_store_cls:
            mock_emb_cls.return_value = mock.MagicMock(name="RealEmbedding", is_dummy=False)
            # Real store object needs a mutable ``_document_storage`` for the
            # kind/field fix that runs after from_components.
            fake_store = mock.MagicMock(name="RealStore")
            fake_store._document_storage = mock.MagicMock()
            mock_store_cls.from_components.return_value = fake_store

            connection = _reload_connection()

            mock_store_cls.from_components.assert_called_once()
            _, kwargs = mock_store_cls.from_components.call_args
            self.assertEqual(
                kwargs["index_staging_bucket_name"],
                _COMPLETE_SETTINGS["VECTOR_SEARCH_STAGING_BUCKET"],
            )
            self.assertNotEqual(
                kwargs["index_staging_bucket_name"],
                _COMPLETE_SETTINGS["GCS_BUCKET"],
            )
            # No invocation may pass the embeddings-output bucket as staging.
            for _call in mock_store_cls.from_components.call_args_list:
                self.assertNotEqual(
                    _call.kwargs.get("index_staging_bucket_name"),
                    _COMPLETE_SETTINGS["GCS_BUCKET"],
                )

    # -- (d) embedding_available() truth table ------------------------------
    @override_settings(**_COMPLETE_SETTINGS)
    def test_embedding_available_truth_table(self):
        """dummy embedding -> False; real embedding -> True."""
        # Reload with the SDK mocked so no real Vertex construction occurs, then
        # swap ``embedding_model`` directly to drive the truth table.
        with mock.patch("vertexai.init"), mock.patch(
            "langchain_google_vertexai.VertexAIEmbeddings"
        ), mock.patch(
            "langchain_google_vertexai.VectorSearchVectorStoreDatastore"
        ):
            connection = _reload_connection()

        original = connection.embedding_model
        try:
            connection.embedding_model = connection._DummyEmbedding()
            self.assertFalse(connection.embedding_available())

            # Real (non-dummy) object contract: ``is_dummy`` is False.
            connection.embedding_model = mock.MagicMock(
                name="RealEmbedding", is_dummy=False
            )
            self.assertTrue(connection.embedding_available())
        finally:
            connection.embedding_model = original


# Store-init exceptions to feed Branch B. Vertex/GCS SDK errors surface as a
# range of exception types with arbitrary messages, so the property must hold
# for any of them (not a single hand-picked RuntimeError).
_STORE_EXCEPTION_TYPES = (RuntimeError, ValueError, ConnectionError, TimeoutError, OSError)


class StoreFailureNeverDisablesEmbeddingPropertyTests(unittest.TestCase):
    """Property 1: Store failure never disables a working embedding.

    **Validates: Requirements 1.1, 1.5, 7.1**

    For any store-init failure (arbitrary exception type + message), as long as
    the embedding config is valid and embedding init succeeds, Branch A's real
    embedding must survive: ``embedding_available()`` stays ``True`` while
    ``vector_store_available()`` becomes ``False``. Branches A and B are
    independent, so a Branch B exception must never flip Branch A to a dummy.

    All Vertex/GCS SDK entry points are mocked, so zero real network calls occur.
    """

    def tearDown(self):
        # Match the unit-test class: restore the module to its import-time state
        # so a mutated reload does not leak into other tests.
        import apps.ai_service.connection as connection

        with mock.patch.object(sys, "argv", ["pytest", "runtests"]):
            importlib.reload(connection)

    @settings(max_examples=50, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
    @given(
        exc_type=st.sampled_from(_STORE_EXCEPTION_TYPES),
        reason=st.text(min_size=0, max_size=200),
    )
    @override_settings(**_COMPLETE_SETTINGS)
    def test_store_failure_keeps_embedding_available(self, exc_type, reason):
        """∀ store_error: valid embedding config ⟹ embedding_available() is True."""
        with mock.patch("vertexai.init"), mock.patch(
            "langchain_google_vertexai.VertexAIEmbeddings"
        ) as mock_emb_cls, mock.patch(
            "langchain_google_vertexai.VectorSearchVectorStoreDatastore"
        ) as mock_store_cls:
            # Real embedding succeeds (non-dummy sentinel).
            mock_emb_cls.return_value = mock.MagicMock(
                name="RealEmbedding", is_dummy=False
            )
            # Store construction raises the generated exception -> Branch B falls
            # back to _DummyStore, independently of Branch A.
            mock_store_cls.from_components.side_effect = exc_type(reason)

            connection = _reload_connection()

            self.assertNotIsInstance(
                connection.embedding_model, connection._DummyEmbedding
            )
            self.assertTrue(connection.embedding_available())
            self.assertFalse(connection.vector_store_available())
            self.assertIsInstance(connection.vector_store, connection._DummyStore)


class HonestFailureContractPerBranchTests(unittest.TestCase):
    """Property 6: Honest-failure contract preserved per branch.

    **Validates: Requirements 2.1, 2.2, 2.3, 2.4**

    Each failing branch must yield a dummy with ``is_dummy=True`` + a non-empty
    ``unavailable_reason`` AND log the failure at ERROR level. ``connection.py``
    logs via ``logger = logging.getLogger(__name__)``, so the logger name is
    ``apps.ai_service.connection``; the init logging fires when the module is
    reloaded, so ``assertLogs`` wraps the ``_reload_connection()`` call.

    All Vertex/GCS SDK entry points are mocked, so zero real network calls occur.
    """

    _LOGGER_NAME = "apps.ai_service.connection"

    def tearDown(self):
        # Restore the module to its import-time state so a mutated reload does
        # not leak into other tests that import connection.
        import apps.ai_service.connection as connection

        with mock.patch.object(sys, "argv", ["pytest", "runtests"]):
            importlib.reload(connection)

    # -- (1) embedding branch failure --------------------------------------
    @override_settings(**_COMPLETE_SETTINGS)
    def test_embedding_branch_failure_honest_dummy_and_error_log(self):
        """Branch A raising -> dummy embedding with reason + ERROR log."""
        with mock.patch("vertexai.init"), mock.patch(
            "langchain_google_vertexai.VertexAIEmbeddings"
        ) as mock_emb_cls, mock.patch(
            "langchain_google_vertexai.VectorSearchVectorStoreDatastore"
        ):
            # Embedding init raises -> Branch A falls back to _DummyEmbedding.
            mock_emb_cls.side_effect = RuntimeError("embedding IAM permission denied")

            # _reload_connection() materialises the build inside this
            # assertLogs context, so the honest-failure ERROR log fires here.
            with self.assertLogs(self._LOGGER_NAME, level="ERROR") as log_ctx:
                connection = _reload_connection()

            self.assertIsInstance(
                connection.embedding_model, connection._DummyEmbedding
            )
            self.assertTrue(connection.embedding_model.is_dummy)
            self.assertIsInstance(
                connection.embedding_model.unavailable_reason, str
            )
            self.assertTrue(
                connection.embedding_model.unavailable_reason.strip(),
                "embedding dummy unavailable_reason must be a non-empty string",
            )
            # An ERROR-level record was emitted by the connection logger.
            self.assertTrue(
                any(rec.levelname == "ERROR" for rec in log_ctx.records),
                "embedding branch failure must log at ERROR level",
            )

    # -- (2) store branch failure ------------------------------------------
    @override_settings(**_COMPLETE_SETTINGS)
    def test_store_branch_failure_honest_dummy_and_error_log(self):
        """Branch B raising (real embedding) -> dummy store with reason + ERROR log."""
        with mock.patch("vertexai.init"), mock.patch(
            "langchain_google_vertexai.VertexAIEmbeddings"
        ) as mock_emb_cls, mock.patch(
            "langchain_google_vertexai.VectorSearchVectorStoreDatastore"
        ) as mock_store_cls:
            # Real embedding succeeds; store construction raises.
            mock_emb_cls.return_value = mock.MagicMock(
                name="RealEmbedding", is_dummy=False
            )
            mock_store_cls.from_components.side_effect = RuntimeError(
                "staging bucket permission denied"
            )

            # _reload_connection() materialises the build inside this
            # assertLogs context, so the honest-failure ERROR log fires here.
            with self.assertLogs(self._LOGGER_NAME, level="ERROR") as log_ctx:
                connection = _reload_connection()

            self.assertIsInstance(connection.vector_store, connection._DummyStore)
            self.assertTrue(connection.vector_store.is_dummy)
            self.assertIsInstance(
                connection.vector_store.unavailable_reason, str
            )
            self.assertTrue(
                connection.vector_store.unavailable_reason.strip(),
                "store dummy unavailable_reason must be a non-empty string",
            )
            # An ERROR-level record was emitted by the connection logger.
            self.assertTrue(
                any(rec.levelname == "ERROR" for rec in log_ctx.records),
                "store branch failure must log at ERROR level",
            )


if __name__ == "__main__":
    unittest.main()
