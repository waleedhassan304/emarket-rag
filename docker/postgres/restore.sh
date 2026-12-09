#!/bin/bash
# Restore PostgreSQL database from a backup file.
# Usage: ./restore.sh <backup_file_path>
# Reads credentials from environment variables.

set -e

PGHOST="${PGHOST:-localhost}"
PGPORT="${PGPORT:-5432}"
PGUSER="${POSTGRES_USER:-pulse}"
PGPASSWORD="${POSTGRES_PASSWORD:-pulse}"
PGDATABASE="${POSTGRES_DB:-pulse}"

export PGPASSWORD

# Validate arguments
if [ -z "$1" ]; then
    echo "ERROR: No backup file specified." >&2
    echo "Usage: $0 <backup_file_path>" >&2
    exit 1
fi

BACKUP_FILE="$1"

if [ ! -f "$BACKUP_FILE" ]; then
    echo "ERROR: Backup file '${BACKUP_FILE}' does not exist." >&2
    exit 1
fi

echo "Restoring database '${PGDATABASE}' from ${BACKUP_FILE}..."

if ! pg_restore -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$PGDATABASE" --clean --if-exists "$BACKUP_FILE"; then
    echo "ERROR: Failed to restore database '${PGDATABASE}' from '${BACKUP_FILE}'" >&2
    exit 1
fi

echo "Restore completed successfully."
