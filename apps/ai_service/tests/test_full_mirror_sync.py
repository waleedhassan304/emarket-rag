"""Unit tests for ``apps.ai_service.tasks.full_mirror_sync``.

``full_mirror_sync`` reconciles the Vertex index + Datastore to exactly mirror
the GCS embeddings root: it upserts every truth doc in place (by deterministic
id), then prunes the same ``stale`` id-set (``current_ids - truth_ids``) from
BOTH stores so they stay in lockstep. It gates on ``vector_store_available()``
before any read/write and aborts before any prune on a truth-build error or an
empty truth set (the no-mass-prune guard). Failures mark the run ``failed`` with
an honest ``error_detail`` and re-raise.

Every Vertex/GCS/Datastore boundary is mocked; no real network call is made.
The task imports ``connection`` and ``IndexUpdater`` from their source modules
inside the function body, so those are patched at source
(``apps.ai_service.connection`` / ``apps.ai_service.index_updater.IndexUpdater``)
while ``build_gcs_truth_set`` / ``_embeddings_root_uri`` are patched on the
``tasks`` module where they live.

Validates Requirements 2.1-2.6, 4.1, 4.2, 5.2, 5.3, 6.1, 6.2, 6.3, 7.1, 7.2,
9.1, 9.2, 9.3, 9.4.
"""

from contextlib import ExitStack
from unittest.mock import MagicMock, patch

from django.test import TestCase

from apps.ai_service.models import IngestionRun
from apps.ai_service.tasks import full_mirror_sync


def _doc(vid):
    """Return a truth doc tuple: (id, page_content, metadata)."""
    return (vid, f"content-{vid}", {"vid": vid})


class _SyncHarness(TestCase):
    """Shared scaffolding: a real IngestionRun row + boundary mocks."""

    def _make_run(self):
        return IngestionRun.objects.create(
            brand_account=None,
            run_type=IngestionRun.RUN_TYPE_FULL,
            trigger_source=IngestionRun.TRIGGER_FULL_MIRROR,
            status=IngestionRun.STATUS_PENDING,
        )

    def _run_sync(
        self,
        run,
        *,
        truth=None,
        truth_side_effect=None,
        yield_keys=None,
        available=True,
        unavailable_reason="vector store unavailable",
    ):
        """Invoke ``full_mirror_sync`` with all boundaries mocked.

        Returns ``(updater_mock, connection_mock, result_or_exc)`` where the last
        element is the return value, or the raised exception if one propagated.
        """
        updater = MagicMock(name="IndexUpdater_instance")
        # write_documents returns the upserted count (len of truth docs by default).
        if truth is not None:
            updater.write_documents.return_value = len(truth[1])
        updater_cls = MagicMock(name="IndexUpdater", return_value=updater)

        conn = MagicMock(name="connection")
        conn.vector_store_available.return_value = available
        conn.vector_store.unavailable_reason = unavailable_reason
        conn.vector_store.document_storage.yield_keys.return_value = iter(
            yield_keys if yield_keys is not None else []
        )

        with ExitStack() as stack:
            stack.enter_context(
                patch("apps.ai_service.index_updater.IndexUpdater", updater_cls)
            )
            stack.enter_context(patch("apps.ai_service.connection", conn))
            stack.enter_context(
                patch("apps.ai_service.tasks._embeddings_root_uri",
                      return_value="gs://bucket/catalog-ingestion/embeddings/")
            )
            stack.enter_context(
                patch("apps.ai_service.tasks._stage_flat_import",
                      return_value="gs://bucket/catalog-ingestion/full-mirror-import/")
            )
            bts = stack.enter_context(
                patch("apps.ai_service.tasks.build_gcs_truth_set")
            )
            if truth_side_effect is not None:
                bts.side_effect = truth_side_effect
            else:
                bts.return_value = truth

            try:
                result = full_mirror_sync.run(run_id=str(run.id))
            except Exception as exc:  # noqa: BLE001 - propagated for assertions
                return updater, conn, exc
        return updater, conn, result


class ReconciliationSemanticsTests(_SyncHarness):
    """Task 4.2 — add + upsert semantics. Requirements 2.1, 2.2, 2.3, 2.4."""

    def test_batch_update_called_with_flat_import_uri(self):
        run = self._make_run()
        truth_ids = {"a:1", "a:2"}
        truth = (truth_ids, [_doc("a:1"), _doc("a:2")])

        updater, _conn, _result = self._run_sync(run, truth=truth, yield_keys=list(truth_ids))

        # The task now stages a FLAT import dir and points batch_update at it,
        # not at the nested embeddings root, with is_complete_overwrite=True so
        # Vertex replaces the entire index natively.
        updater.batch_update.assert_called_once_with(
            "gs://bucket/catalog-ingestion/full-mirror-import/",
            is_complete_overwrite=True,
        )

    def test_write_documents_receives_every_truth_doc(self):
        run = self._make_run()
        docs = [_doc("a:1"), _doc("a:2"), _doc("b:1")]
        truth = ({"a:1", "a:2", "b:1"}, docs)

        updater, _conn, _result = self._run_sync(
            run, truth=truth, yield_keys=["a:1", "a:2", "b:1"]
        )

        updater.write_documents.assert_called_once_with(docs)

    def test_existing_ids_upserted_in_place_no_duplicate_calls(self):
        """Upsert is a single mset/batch pass — one call each, no per-id duplication."""
        run = self._make_run()
        truth = ({"a:1", "a:2"}, [_doc("a:1"), _doc("a:2")])

        updater, _conn, _result = self._run_sync(
            run, truth=truth, yield_keys=["a:1", "a:2"]
        )

        self.assertEqual(updater.batch_update.call_count, 1)
        self.assertEqual(updater.write_documents.call_count, 1)


class PruneAndTwoStoreConsistencyTests(_SyncHarness):
    """Task 4.3 — prune parity. Requirements 2.5, 2.6, 4.1, 4.2."""

    def test_datastore_stale_pruned_and_index_prune_is_native(self):
        run = self._make_run()
        truth_ids = {"a:1", "a:2"}
        truth = (truth_ids, [_doc("a:1"), _doc("a:2")])
        # Datastore keys are a superset: two extra ids must be pruned.
        current = ["a:1", "a:2", "gone:1", "gone:2"]

        updater, _conn, _result = self._run_sync(run, truth=truth, yield_keys=current)

        expected_stale = set(current) - truth_ids
        # Datastore metadata store is reconciled explicitly.
        updater.remove_documents.assert_called_once_with(expected_stale)
        # Index prune is native (is_complete_overwrite) — no remove_datapoints.
        updater.remove_datapoints.assert_not_called()

    def test_datastore_id_set_equals_truth_set_after_run(self):
        """current - stale == truth for Datastore → it mirrors the truth set."""
        run = self._make_run()
        truth_ids = {"a:1", "a:2"}
        truth = (truth_ids, [_doc("a:1"), _doc("a:2")])
        current = ["a:1", "a:2", "gone:1"]

        updater, _conn, _result = self._run_sync(run, truth=truth, yield_keys=current)

        pruned = updater.remove_documents.call_args[0][0]
        self.assertEqual(set(current) - pruned, truth_ids)
        updater.remove_datapoints.assert_not_called()


class SafetyGuardTests(_SyncHarness):
    """Task 4.4 — abort without prune. Requirements 6.1, 6.2, 6.3."""

    def test_truth_build_error_marks_failed_and_never_prunes(self):
        run = self._make_run()

        updater, _conn, exc = self._run_sync(
            run, truth_side_effect=RuntimeError("gcs listing failed")
        )

        self.assertIsInstance(exc, RuntimeError)
        run.refresh_from_db()
        self.assertEqual(run.status, IngestionRun.STATUS_FAILED)
        updater.remove_datapoints.assert_not_called()
        updater.remove_documents.assert_not_called()

    def test_empty_truth_set_marks_failed_with_reason_and_never_prunes(self):
        run = self._make_run()

        updater, _conn, exc = self._run_sync(run, truth=(set(), []))

        self.assertIsInstance(exc, RuntimeError)
        run.refresh_from_db()
        self.assertEqual(run.status, IngestionRun.STATUS_FAILED)
        self.assertIn("empty", run.error_detail.lower())
        updater.remove_datapoints.assert_not_called()
        updater.remove_documents.assert_not_called()


class AvailabilityGatingTests(_SyncHarness):
    """Task 4.5 — availability gating + honest failure. Requirements 5.2, 5.3."""

    def test_unavailable_store_fails_before_any_operation(self):
        run = self._make_run()

        updater, conn, exc = self._run_sync(
            run,
            available=False,
            unavailable_reason="index endpoint not deployed",
        )

        self.assertIsInstance(exc, RuntimeError)
        run.refresh_from_db()
        self.assertEqual(run.status, IngestionRun.STATUS_FAILED)
        self.assertIn("index endpoint not deployed", run.error_detail)
        # No index / Datastore / prune operation performed.
        updater.batch_update.assert_not_called()
        updater.write_documents.assert_not_called()
        updater.remove_datapoints.assert_not_called()
        updater.remove_documents.assert_not_called()
        conn.vector_store.document_storage.yield_keys.assert_not_called()

    def test_reconciliation_stage_error_marks_failed_records_detail_and_reraises(self):
        run = self._make_run()
        truth = ({"a:1"}, [_doc("a:1")])

        updater = MagicMock()
        updater.write_documents.return_value = 1
        # Fail during the reconciliation push stage.
        updater.batch_update.side_effect = RuntimeError("vertex upsert exploded")
        updater_cls = MagicMock(return_value=updater)

        conn = MagicMock()
        conn.vector_store_available.return_value = True
        conn.vector_store.document_storage.yield_keys.return_value = iter([])

        with patch("apps.ai_service.index_updater.IndexUpdater", updater_cls), patch(
            "apps.ai_service.connection", conn
        ), patch(
            "apps.ai_service.tasks._embeddings_root_uri",
            return_value="gs://bucket/catalog-ingestion/embeddings/",
        ), patch(
            "apps.ai_service.tasks._stage_flat_import",
            return_value="gs://bucket/catalog-ingestion/full-mirror-import/",
        ), patch(
            "apps.ai_service.tasks.build_gcs_truth_set", return_value=truth
        ):
            with self.assertRaises(RuntimeError):
                full_mirror_sync.run(run_id=str(run.id))

        run.refresh_from_db()
        self.assertEqual(run.status, IngestionRun.STATUS_FAILED)
        self.assertIn("vertex upsert exploded", run.error_detail)


class IdempotencyAndObservabilityTests(_SyncHarness):
    """Task 4.6 — idempotency + observability. Requirements 7.1, 7.2, 9.1-9.4."""

    def test_yield_keys_equal_truth_ids_prunes_empty_set(self):
        run = self._make_run()
        truth_ids = {"a:1", "a:2"}
        truth = (truth_ids, [_doc("a:1"), _doc("a:2")])

        updater, _conn, _result = self._run_sync(
            run, truth=truth, yield_keys=list(truth_ids)
        )

        # Datastore prunes the empty set; index prune is native (no call).
        updater.remove_documents.assert_called_once_with(set())
        updater.remove_datapoints.assert_not_called()

    def test_rerun_remains_no_op_on_id_sets(self):
        """A second run with stores already mirroring the truth prunes nothing."""
        truth_ids = {"a:1", "a:2"}
        truth = (truth_ids, [_doc("a:1"), _doc("a:2")])

        for _ in range(2):
            run = self._make_run()
            updater, _conn, _result = self._run_sync(
                run, truth=truth, yield_keys=list(truth_ids)
            )
            self.assertEqual(updater.remove_documents.call_args[0][0], set())
            updater.remove_datapoints.assert_not_called()

    def test_counts_and_timestamps_and_status_recorded(self):
        run = self._make_run()
        truth_ids = {"a:1", "a:2"}
        truth = (truth_ids, [_doc("a:1"), _doc("a:2")])
        current = ["a:1", "a:2", "gone:1"]

        _updater, _conn, result = self._run_sync(run, truth=truth, yield_keys=current)

        run.refresh_from_db()
        self.assertEqual(run.status, IngestionRun.STATUS_SUCCEEDED)
        self.assertEqual(run.upserted_count, 2)
        self.assertEqual(run.removed_count, 1)
        self.assertIsNotNone(run.started_at)
        self.assertIsNotNone(run.finished_at)
        # Observable payload carries per-store counts.
        self.assertEqual(result["index_added_updated"], 2)
        self.assertEqual(result["index_pruned"], 1)
        self.assertEqual(result["datastore_added_updated"], 2)
        self.assertEqual(result["datastore_pruned"], 1)

    def test_error_detail_carries_no_secret_or_credential_values(self):
        """A failure records the honest reason without leaking secrets/credentials."""
        run = self._make_run()

        _updater, _conn, _exc = self._run_sync(
            run,
            available=False,
            unavailable_reason="index endpoint not deployed",
        )

        run.refresh_from_db()
        detail = run.error_detail.lower()
        for token in ("password", "secret", "credential", "api_key", "apikey", "token=", "bearer"):
            self.assertNotIn(token, detail)


class StageFlatImportTests(TestCase):
    """Unit tests for ``_stage_flat_import`` — flatten nested shards for Vertex."""

    def _blob(self, name, body=None):
        blob = MagicMock(name=f"blob:{name}")
        blob.name = name
        if body is not None:
            blob.download_as_text.return_value = body
        return blob

    def test_clears_import_dir_then_writes_flat_shards_and_returns_uri(self):
        from apps.ai_service.tasks import (
            EMBEDDINGS_PREFIX,
            FULL_MIRROR_IMPORT_PREFIX,
            _stage_flat_import,
        )

        # Pre-existing stale objects in the import staging dir must be deleted.
        stale_a = self._blob(FULL_MIRROR_IMPORT_PREFIX + "data-0.json")
        stale_b = self._blob(FULL_MIRROR_IMPORT_PREFIX + "data-1.json")

        # Two nested source shards with known bodies (plus a non-jsonl object
        # that must be skipped).
        src_a = self._blob(EMBEDDINGS_PREFIX + "brandA/run1/data-0.jsonl", "line-a1\nline-a2")
        src_b = self._blob(EMBEDDINGS_PREFIX + "brandB/run2/data-0.jsonl", "line-b1")
        src_other = self._blob(EMBEDDINGS_PREFIX + "brandA/run1/manifest.txt")

        bucket = MagicMock(name="bucket")

        def _list_blobs(prefix):
            if prefix == FULL_MIRROR_IMPORT_PREFIX:
                return iter([stale_a, stale_b])
            if prefix == EMBEDDINGS_PREFIX:
                return iter([src_a, src_other, src_b])
            return iter([])

        bucket.list_blobs.side_effect = _list_blobs

        # Track the flat blobs created for upload assertions.
        flat_blobs = {}

        def _blob_factory(name):
            b = MagicMock(name=f"flat:{name}")
            flat_blobs[name] = b
            return b

        bucket.blob.side_effect = _blob_factory

        conn = MagicMock(name="connection")
        conn.get_bucket.return_value = bucket
        conn.GCS_BUCKET = "bucket"

        with patch("apps.ai_service.connection", conn):
            result = _stage_flat_import()

        # (a) Pre-existing import-dir blobs are deleted.
        stale_a.delete.assert_called_once_with()
        stale_b.delete.assert_called_once_with()

        # (b) Flat data-0/data-1 written under the import prefix with exact bodies.
        flat_0 = FULL_MIRROR_IMPORT_PREFIX + "data-0.json"
        flat_1 = FULL_MIRROR_IMPORT_PREFIX + "data-1.json"
        flat_blobs[flat_0].upload_from_string.assert_called_once_with(
            "line-a1\nline-a2", content_type="application/json"
        )
        flat_blobs[flat_1].upload_from_string.assert_called_once_with(
            "line-b1", content_type="application/json"
        )
        # Non-jsonl source object produced no flat file.
        self.assertEqual(len(flat_blobs), 2)

        # (c) Returns the flat import URI.
        self.assertEqual(
            result, "gs://bucket/catalog-ingestion/full-mirror-import/"
        )
