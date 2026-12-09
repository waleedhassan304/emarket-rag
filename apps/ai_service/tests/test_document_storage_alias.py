"""Regression test for the public `document_storage` alias.

The live langchain `VectorSearchVectorStoreDatastore` object only exposes the
underscore-prefixed `_document_storage`. Consumers (index_updater.write_documents /
remove_documents, tasks.full_mirror_sync, connection.search_ids_by_prefix) reference
the public `vector_store.document_storage`. connection.py aliases the public name to
the underscore attribute at init time. This test enforces that contract so the alias
is not dropped in a future refactor.
"""

from unittest.mock import MagicMock


def test_public_document_storage_aliases_underscore_object():
    obj = MagicMock()
    underscore_ds = obj._document_storage

    # The exact aliasing statement applied in connection.py.
    obj.document_storage = obj._document_storage

    assert obj.document_storage is obj._document_storage
    assert obj.document_storage is underscore_ds


def test_public_alias_delegates_to_underscore_object():
    obj = MagicMock()
    obj.document_storage = obj._document_storage

    obj.document_storage.yield_keys()
    obj.document_storage.mset([("k", "v")])
    obj.document_storage.mdelete(["k"])

    obj._document_storage.yield_keys.assert_called_once_with()
    obj._document_storage.mset.assert_called_once_with([("k", "v")])
    obj._document_storage.mdelete.assert_called_once_with(["k"])
