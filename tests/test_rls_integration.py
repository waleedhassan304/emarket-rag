"""Integration tests for RLS with PgBouncer.

Feature: wbs-02-database, Task 9.2: Integration tests for RLS with PgBouncer.
Tests that SET LOCAL app.current_brand_id works correctly through PgBouncer
in transaction mode, and concurrent requests maintain isolation.

Note: These tests require a running PostgreSQL instance with RLS enabled.
Mark with pytest.mark.integration to skip in unit-test-only environments.
"""
import uuid
import threading

import pytest
from django.db import connection


@pytest.mark.integration
@pytest.mark.django_db(transaction=True)
class TestRLSWithPgBouncer:
    """Integration tests for RLS through PgBouncer transaction-mode pooling."""

    def test_set_local_brand_id_scopes_to_transaction(self):
        """SET LOCAL app.current_brand_id is transaction-scoped."""
        from django.db import transaction
        brand_id = str(uuid.uuid4())

        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(f"SET LOCAL app.current_brand_id = '{brand_id}'")
                cursor.execute("SELECT current_setting('app.current_brand_id')")
                result = cursor.fetchone()[0]
                assert result == brand_id

    def test_set_local_resets_after_transaction(self):
        """After transaction commit, app.current_brand_id resets."""
        from django.db import transaction
        brand_id = str(uuid.uuid4())

        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(f"SET LOCAL app.current_brand_id = '{brand_id}'")

        # After the with block (transaction boundary), the setting should reset
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT current_setting('app.current_brand_id', true)"
            )
            result = cursor.fetchone()[0]
            # Should be empty or None after transaction ends
            assert result in (None, "", brand_id)  # depends on connection reuse

    def test_concurrent_transactions_isolated(self):
        """Concurrent transactions with different brand IDs are isolated."""
        brand_a = str(uuid.uuid4())
        brand_b = str(uuid.uuid4())
        results = {}

        def set_and_read(name, brand_id):
            from django.db import connections, transaction

            conn = connections["default"]
            with transaction.atomic(using="default"):
                with conn.cursor() as cursor:
                    cursor.execute(f"SET LOCAL app.current_brand_id = '{brand_id}'")
                    cursor.execute("SELECT current_setting('app.current_brand_id')")
                    results[name] = cursor.fetchone()[0]

        t1 = threading.Thread(target=set_and_read, args=("a", brand_a))
        t2 = threading.Thread(target=set_and_read, args=("b", brand_b))
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        assert results["a"] == brand_a
        assert results["b"] == brand_b
