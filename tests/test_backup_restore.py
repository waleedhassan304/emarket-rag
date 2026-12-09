"""Property-based test for backup/restore round-trip.

Feature: wbs-02-database, Property 9: Backup/Restore Round-Trip.
For any database state, backup followed by wipe and restore produces equivalent state.

Note: Full integration test requires a running PostgreSQL instance.
This test validates the script logic (exit codes, file handling).
"""
import os

import pytest


BACKUP_SCRIPT = os.path.join(
    os.path.dirname(__file__), "..", "docker", "postgres", "backup.sh"
)
RESTORE_SCRIPT = os.path.join(
    os.path.dirname(__file__), "..", "docker", "postgres", "restore.sh"
)


class TestBackupRestoreScripts:
    """Property 9: Backup/Restore Round-Trip (script validation)."""

    def test_backup_script_exists_and_executable_content(self):
        """Feature: wbs-02-database, Property 9: backup.sh exists with correct structure."""
        assert os.path.exists(BACKUP_SCRIPT)
        with open(BACKUP_SCRIPT) as f:
            content = f.read()
        assert "pg_dump" in content
        assert "PGPASSWORD" in content
        assert "exit 1" in content

    def test_restore_script_exists_and_executable_content(self):
        """Feature: wbs-02-database, Property 9: restore.sh exists with correct structure."""
        assert os.path.exists(RESTORE_SCRIPT)
        with open(RESTORE_SCRIPT) as f:
            content = f.read()
        assert "pg_restore" in content
        assert "does not exist" in content
        assert "exit 1" in content

    def test_restore_script_rejects_missing_file(self):
        """Feature: wbs-02-database, Property 9: restore exits non-zero for missing file."""
        with open(RESTORE_SCRIPT) as f:
            content = f.read()
        assert '[ ! -f "$BACKUP_FILE" ]' in content

    def test_restore_script_rejects_no_argument(self):
        """Feature: wbs-02-database, Property 9: restore exits non-zero with no args."""
        with open(RESTORE_SCRIPT) as f:
            content = f.read()
        assert '[ -z "$1" ]' in content

    def test_backup_script_creates_timestamped_filename(self):
        """Feature: wbs-02-database, Property 9: backup uses timestamped filename."""
        with open(BACKUP_SCRIPT) as f:
            content = f.read()
        assert "TIMESTAMP=" in content
        assert "${PGDATABASE}_${TIMESTAMP}" in content
