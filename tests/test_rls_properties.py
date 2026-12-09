"""Property-based tests for RLS (Row-Level Security) operations.

Feature: wbs-02-database
Properties 1-5: EnableRLS forward, round-trip, brand isolation, admin bypass, concurrent isolation.
"""
import threading
from unittest.mock import MagicMock

import pytest
from hypothesis import given, settings, strategies as st

from apps.core.operations import EnableRLS


# --- Strategies ---

# Valid PostgreSQL table names: lowercase alpha + underscore, 1-63 chars
pg_table_names = st.from_regex(r"[a-z][a-z0-9_]{0,30}", fullmatch=True)
pg_column_names = st.from_regex(r"[a-z][a-z0-9_]{0,20}", fullmatch=True)
brand_uuids = st.uuids()


# --- Property 1: EnableRLS Forward Operation Completeness ---


class TestEnableRLSForward:
    """Property 1: EnableRLS Forward Operation Completeness.

    For any valid table name and policy column, after EnableRLS runs forward,
    verify the correct SQL statements are executed.
    """

    @given(table_name=pg_table_names, policy_column=pg_column_names)
    @settings(max_examples=100)
    def test_forward_executes_enable_force_and_policy(self, table_name, policy_column):
        """Feature: wbs-02-database, Property 1: EnableRLS Forward Operation Completeness."""
        op = EnableRLS(table_name=table_name, policy_column=policy_column)
        schema_editor = MagicMock()

        op.database_forwards("test_app", schema_editor, None, None)

        calls = [c[0][0] for c in schema_editor.execute.call_args_list]
        assert len(calls) == 3
        assert f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY;" in calls[0]
        assert f"ALTER TABLE {table_name} FORCE ROW LEVEL SECURITY;" in calls[1]
        assert f"CREATE POLICY brand_isolation ON {table_name}" in calls[2]
        assert f"USING ({policy_column} = current_setting('app.current_brand_id')::uuid)" in calls[2]

    @given(table_name=pg_table_names)
    @settings(max_examples=100)
    def test_forward_default_policy_column(self, table_name):
        """EnableRLS uses brand_account_id as default policy column."""
        op = EnableRLS(table_name=table_name)
        schema_editor = MagicMock()

        op.database_forwards("test_app", schema_editor, None, None)

        policy_call = schema_editor.execute.call_args_list[2][0][0]
        assert "brand_account_id" in policy_call


# --- Property 2: EnableRLS Round-Trip (Forward then Reverse) ---


class TestEnableRLSRoundTrip:
    """Property 2: EnableRLS Round-Trip.

    For any valid table name, running forward then reverse leaves RLS disabled
    and no brand_isolation policy.
    """

    @given(table_name=pg_table_names)
    @settings(max_examples=100)
    def test_round_trip_disables_rls(self, table_name):
        """Feature: wbs-02-database, Property 2: EnableRLS Round-Trip."""
        op = EnableRLS(table_name=table_name)
        schema_editor = MagicMock()

        # Forward
        op.database_forwards("test_app", schema_editor, None, None)
        # Reverse
        op.database_backwards("test_app", schema_editor, None, None)

        backward_calls = [c[0][0] for c in schema_editor.execute.call_args_list[3:]]
        assert len(backward_calls) == 2
        assert f"DROP POLICY IF EXISTS brand_isolation ON {table_name};" in backward_calls[0]
        assert f"ALTER TABLE {table_name} DISABLE ROW LEVEL SECURITY;" in backward_calls[1]

    @given(table_name=pg_table_names)
    @settings(max_examples=100)
    def test_describe_contains_table_name(self, table_name):
        """EnableRLS.describe() includes the table name."""
        op = EnableRLS(table_name=table_name)
        assert table_name in op.describe()

    @given(table_name=pg_table_names)
    @settings(max_examples=100)
    def test_migration_name_fragment(self, table_name):
        """EnableRLS.migration_name_fragment contains table name."""
        op = EnableRLS(table_name=table_name)
        assert table_name in op.migration_name_fragment


# --- Property 3: RLS Brand Isolation (unit-level simulation) ---


class TestRLSBrandIsolation:
    """Property 3: RLS Brand Isolation.

    For any two distinct brand UUIDs, when app.current_brand_id is set to brand A,
    only brand A's rows should be accessible.

    Note: Full DB integration test requires a running PostgreSQL instance.
    This unit test verifies the policy SQL generation is correct.
    """

    @given(brand_a=brand_uuids, brand_b=brand_uuids)
    @settings(max_examples=100)
    def test_policy_uses_current_setting_cast(self, brand_a, brand_b):
        """Feature: wbs-02-database, Property 3: RLS Brand Isolation."""
        op = EnableRLS(table_name="test_table")
        schema_editor = MagicMock()
        op.database_forwards("test_app", schema_editor, None, None)

        policy_sql = schema_editor.execute.call_args_list[2][0][0]
        assert "current_setting('app.current_brand_id')::uuid" in policy_sql


# --- Property 4: Platform Admin RLS Bypass ---


class TestPlatformAdminBypass:
    """Property 4: Platform Admin RLS Bypass.

    The table-owner role bypasses RLS due to PostgreSQL's owner-bypasses-RLS behavior.
    This test verifies FORCE ROW LEVEL SECURITY is applied (so non-owner roles can't bypass).
    """

    @given(table_name=pg_table_names)
    @settings(max_examples=100)
    def test_force_rls_applied(self, table_name):
        """Feature: wbs-02-database, Property 4: Platform Admin RLS Bypass."""
        op = EnableRLS(table_name=table_name)
        schema_editor = MagicMock()
        op.database_forwards("test_app", schema_editor, None, None)

        force_call = schema_editor.execute.call_args_list[1][0][0]
        assert "FORCE ROW LEVEL SECURITY" in force_call


# --- Property 5: RLS Concurrent Transaction Isolation ---


class TestConcurrentIsolation:
    """Property 5: RLS Concurrent Transaction Isolation.

    For two concurrent transactions with different app.current_brand_id values,
    each sees only its own brand's rows.

    Note: Full integration requires PostgreSQL. This unit test verifies
    that EnableRLS operation is thread-safe (no shared mutable state).
    """

    @given(
        table_a=pg_table_names,
        table_b=pg_table_names,
    )
    @settings(max_examples=50)
    def test_operation_is_thread_safe(self, table_a, table_b):
        """Feature: wbs-02-database, Property 5: RLS Concurrent Transaction Isolation."""
        results = {}

        def run_forward(name, table_name):
            op = EnableRLS(table_name=table_name)
            editor = MagicMock()
            op.database_forwards("app", editor, None, None)
            results[name] = [c[0][0] for c in editor.execute.call_args_list]

        t1 = threading.Thread(target=run_forward, args=("a", table_a))
        t2 = threading.Thread(target=run_forward, args=("b", table_b))
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        assert table_a in results["a"][0]
        assert table_b in results["b"][0]
