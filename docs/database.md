# Database Architecture

## Overview

Pulse LMS uses PostgreSQL 16 as the primary database with PgBouncer for connection pooling. The database is configured with custom performance tuning, Row-Level Security (RLS) for multi-tenant isolation, and automated backup/restore scripts.

## Stack

| Component | Version | Port | Purpose |
|-----------|---------|------|---------|
| PostgreSQL | 16-alpine | 5432 | Primary database |
| PgBouncer | latest | 6432 | Connection pooling (transaction mode) |

## Connection Strategy

- **Application** connects via PgBouncer on port 6432 (pooled connections)
- **Migrations** run via direct PostgreSQL on port 5432 (bypasses pooler)
- **Pool mode**: Transaction (connections returned to pool after each transaction)

### Connection URLs
```
# Via PgBouncer (for application queries)
DATABASE_URL=postgres://pulse:pulse@pgbouncer:6432/pulse

# Direct PostgreSQL (for migrations and admin)
DATABASE_URL_DIRECT=postgres://pulse:pulse@postgres:5432/pulse
```

## PostgreSQL Configuration

Key settings in `docker/postgres/postgresql.conf`:

| Setting | Value | Purpose |
|---------|-------|---------|
| max_connections | 200 | Total connection limit |
| shared_buffers | 128MB | Shared memory (tuned at startup) |
| effective_cache_size | 512MB | Query planner hint |
| work_mem | 4MB | Per-operation memory |
| statement_timeout | 30000 | 30s query timeout (server-level) |
| max_parallel_workers | 8 | Parallel query execution |
| log_min_duration_statement | 500 | Log slow queries (>500ms) |

## PgBouncer Configuration

Key settings in `docker/pgbouncer/pgbouncer.ini`:

| Setting | Value | Purpose |
|---------|-------|---------|
| pool_mode | transaction | Return connection after each transaction |
| default_pool_size | 100 | Connections per database |
| max_client_conn | 1000 | Maximum client connections |
| max_db_connections | 200 | Maximum database connections |
| ignore_startup_parameters | extra_float_digits,statement_timeout,options | psycopg3 compatibility |

## Row-Level Security (RLS)

Brand-scoped tables use RLS policies to enforce tenant isolation at the database level. RLS is applied via custom migration operations (`EnableRLS`).

## Backup & Restore

```bash
# Backup
docker compose exec postgres /scripts/backup.sh

# Restore
docker compose exec postgres /scripts/restore.sh <backup_file>
```

Scripts located in `docker/postgres/backup.sh` and `docker/postgres/restore.sh`.

## Init Scripts

Executed on first database creation (alphabetical order):
- Extensions: `uuid-ossp`, `pgcrypto`
- Roles and permissions setup
- Dynamic memory tuning based on available RAM

## Migrations

```bash
# Create migrations
make makemigrations

# Apply migrations
make migrate
```

Migrations run via the direct PostgreSQL connection (not PgBouncer) to avoid transaction mode limitations.
