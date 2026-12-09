"""Reusable Django migration operations for database-level features."""
from django.db import migrations


class EnableRLS(migrations.operations.base.Operation):
    """Reusable migration operation to enable RLS on a brand-scoped table."""

    reversible = True

    def __init__(self, table_name: str, policy_column: str = "brand_account_id"):
        self.table_name = table_name
        self.policy_column = policy_column

    def state_forwards(self, app_label, state):
        pass

    def database_forwards(self, app_label, schema_editor, from_state, to_state):
        schema_editor.execute(
            f"ALTER TABLE {self.table_name} ENABLE ROW LEVEL SECURITY;"
        )
        schema_editor.execute(
            f"ALTER TABLE {self.table_name} FORCE ROW LEVEL SECURITY;"
        )
        schema_editor.execute(
            f"CREATE POLICY brand_isolation ON {self.table_name} "
            f"USING ({self.policy_column} = current_setting('app.current_brand_id')::uuid);"
        )

    def database_backwards(self, app_label, schema_editor, from_state, to_state):
        schema_editor.execute(
            f"DROP POLICY IF EXISTS brand_isolation ON {self.table_name};"
        )
        schema_editor.execute(
            f"ALTER TABLE {self.table_name} DISABLE ROW LEVEL SECURITY;"
        )

    def describe(self):
        return f"Enable RLS on {self.table_name} with policy column {self.policy_column}"

    @property
    def migration_name_fragment(self):
        return f"enable_rls_{self.table_name}"
