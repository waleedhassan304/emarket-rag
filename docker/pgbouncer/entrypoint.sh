#!/bin/bash
# Generate PgBouncer userlist.txt from environment variables at container start.

set -e

PGBOUNCER_USER="${POSTGRES_USER:-pulse}"
PGBOUNCER_PASS="${POSTGRES_PASSWORD:-pulse}"

# Generate MD5 hash for PgBouncer auth
MD5_PASS=$(echo -n "${PGBOUNCER_PASS}${PGBOUNCER_USER}" | md5sum | awk '{print $1}')

# Write userlist.txt
echo "\"${PGBOUNCER_USER}\" \"md5${MD5_PASS}\"" > /etc/pgbouncer/userlist.txt

echo "Generated userlist.txt for user: ${PGBOUNCER_USER}"

# Start PgBouncer
exec pgbouncer /etc/pgbouncer/pgbouncer.ini
