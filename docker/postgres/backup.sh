#!/bin/bash
# Backup PostgreSQL database with timestamped filename.
# Usage: ./backup.sh
# Reads credentials from environment variables.

set -e

PGHOST="${PGHOST:-localhost}"
PGPORT="${PGPORT:-5432}"
PGUSER="${POSTGRES_USER:-pulse}"
PGPASSWORD="${POSTGRES_PASSWORD:-pulse}"
PGDATABASE="${POSTGRES_DB:-pulse}"
BACKUP_DIR="${BACKUP_DIR:-./backups}"

export PGPASSWORD

# Ensure backup directory exists
mkdir -p "$BACKUP_DIR"

TIMESTAMP=$(date +%Y%m%d_%H%M%S)
BACKUP_FILE="${BACKUP_DIR}/${PGDATABASE}_${TIMESTAMP}.dump"

echo "Starting backup of database '${PGDATABASE}' to ${BACKUP_FILE}..."

if ! pg_dump -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -Fc "$PGDATABASE" > "$BACKUP_FILE"; then
    echo "ERROR: Failed to backup database '${PGDATABASE}'" >&2
    rm -f "$BACKUP_FILE"
    exit 1
fi

echo "Backup completed: ${BACKUP_FILE} ($(du -h "$BACKUP_FILE" | cut -f1))"
