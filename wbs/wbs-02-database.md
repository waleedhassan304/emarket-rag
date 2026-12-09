# WBS-02: Database Setup (PostgreSQL)

**Scope**: PostgreSQL 16+ containerisation, Row-Level Security (RLS), connection pooling, migration strategy, and performance tuning for 5,000 concurrent users.

---

## 1. PostgreSQL Docker Container

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 1.1 | Create custom PostgreSQL Dockerfile | Base: `postgres:16-alpine`. Create init scripts directory. | — | 30m |
| 1.2 | Create `docker/postgres/init/` scripts directory | SQL scripts that run on first container start (alphabetical order) | 1.1 | 5m |
| 1.3 | `01-create-extensions.sql` | `CREATE EXTENSION IF NOT EXISTS "uuid-ossp"; CREATE EXTENSION IF NOT EXISTS "pgcrypto";` | 1.2 | 5m |
| 1.4 | `02-create-database.sql` | Create `pulse_db` database and `pulse_user` role with appropriate permissions | 1.2 | 5m |
| 1.5 | Environment variables | `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` — read from `.env` file | 1.1 | 5m |
| 1.6 | Data volume | Named volume `pulse_postgres_data` for persistence across container restarts | 1.1 | 5m |

### Custom Dockerfile
```dockerfile
FROM postgres:16-alpine

COPY docker/postgres/init/ /docker-entrypoint-initdb.d/
```

---

## 2. Row-Level Security (RLS)

Per ADR-005: PostgreSQL RLS on ALL brand-scoped tables.

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 3.1 | Create RLS migration template | Reusable Django migration operation that enables RLS on a table and creates the `brand_isolation` policy | — | 30m |
| 3.2 | RLS policy for `seller_listings` | `CREATE POLICY brand_isolation ON seller_listings USING (brand_account_id = current_setting('app.current_brand_id')::uuid);` | 3.1 | 10m |
| 3.3 | RLS policy for `offers` | Same pattern as 3.2 | 3.1 | 5m |
| 3.4 | RLS policy for `matches` | Same pattern | 3.1 | 5m |
| 3.5 | RLS policy for `automation_rules` | Same pattern | 3.1 | 5m |
| 3.6 | RLS policy for `brand_locations` | Same pattern | 3.1 | 5m |
| 3.7 | Django middleware integration | `TenantScopeMiddleware`: on authenticated brand requests, execute `SET LOCAL app.current_brand_id = '{brand_account_id}'` on the DB connection at the start of each request. Uses `connection.cursor().execute()`. | 3.1 | 30m |
| 3.8 | RLS bypass for platform admins | Platform admin role bypasses RLS via `SET LOCAL app.current_brand_id = ''` or by using a separate DB role without RLS restrictions | 3.7 | 15m |
| 3.9 | RLS unit tests | Test that Brand A cannot read Brand B data. Test that platform admin CAN read all data. Test that unauthenticated requests have NO brand scope. | 3.7, 3.8 | 30m |

### RLS Migration Operation (reusable)
```python
class EnableRLS(migrations.operations.base.Operation):
    """Custom migration operation to enable RLS on a table."""
    
    def __init__(self, table_name, policy_column='brand_account_id'):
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
            f"""CREATE POLICY brand_isolation ON {self.table_name}
                USING ({self.policy_column} = current_setting('app.current_brand_id')::uuid);"""
        )
```

---

## 3. Connection Pooling (PgBouncer)

Required for 5,000 concurrent users. Django's default persistent connections are insufficient.

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 4.1 | Add PgBouncer to Docker Compose | Image: `edoburu/pgbouncer:latest`. Sits between Django and PostgreSQL. | 1.1 | 15m |
| 4.2 | PgBouncer configuration | `pool_mode = transaction` (required for `SET LOCAL` RLS), `default_pool_size = 100`, `max_client_conn = 1000`, `max_db_connections = 200`, `server_idle_timeout = 600` | 4.1 | 20m |
| 4.3 | Django DATABASE_URL update | Point Django's `DATABASES['default']` to PgBouncer (port 6432) instead of PostgreSQL directly (port 5432) | 4.2 | 5m |
| 4.4 | PgBouncer auth | `auth_type = md5`, `auth_file = /etc/pgbouncer/userlist.txt` with the Django DB user credentials | 4.2 | 10m |
| 4.5 | Health check for PgBouncer | `SHOW STATS` query to verify pool health | 4.1 | 10m |

### PgBouncer pgbouncer.ini
```ini
[databases]
pulse_db = host=postgres port=5432 dbname=pulse_db

[pgbouncer]
listen_addr = 0.0.0.0
listen_port = 6432
auth_type = md5
auth_file = /etc/pgbouncer/userlist.txt
pool_mode = transaction
default_pool_size = 100
max_client_conn = 1000
max_db_connections = 200
server_idle_timeout = 600
server_lifetime = 3600
log_connections = 0
log_disconnections = 0
```

> [!WARNING]
> **PgBouncer `pool_mode = transaction`** is required because RLS uses `SET LOCAL` which is transaction-scoped. Session pooling would share connections across different tenants and break isolation.

---

## 4. PostgreSQL Performance Tuning

Tuned dynamically based on available system RAM for 5,000 concurrent users.

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 5.1 | Create `docker/postgres/init/00-tune-memory.sh` | Init script to calculate available RAM at runtime and dynamically set `shared_buffers` (25%), `effective_cache_size` (75%), `work_mem`, and `maintenance_work_mem` | 1.1 | 30m |
| 5.2 | Base `postgresql.conf` | Create base config for non-memory parameters (connections, WAL, logging) and mount via Docker volume | 5.1 | 15m |

### Dynamic Memory Allocation Script (`00-tune-memory.sh`)
```bash
#!/bin/bash
set -e

# Calculate total memory in MB
TOTAL_MEM_KB=$(grep MemTotal /proc/meminfo | awk '{print $2}')
TOTAL_MEM_MB=$((TOTAL_MEM_KB / 1024))

# Calculate optimal memory settings
SHARED_BUFFERS=$((TOTAL_MEM_MB / 4))MB         # 25% of available RAM
EFFECTIVE_CACHE=$((TOTAL_MEM_MB * 3 / 4))MB    # 75% of available RAM
MAINTENANCE_WORK_MEM=$((TOTAL_MEM_MB / 16))MB  # ~6% of RAM
WORK_MEM=$((TOTAL_MEM_MB / 128))MB             # Split across connections

echo "Configuring PostgreSQL dynamically based on ${TOTAL_MEM_MB}MB total RAM"

# Write to postgresql.auto.conf which overrides postgresql.conf
cat >> "$PGDATA/postgresql.auto.conf" <<EOF
shared_buffers = '${SHARED_BUFFERS}'
effective_cache_size = '${EFFECTIVE_CACHE}'
work_mem = '${WORK_MEM}'
maintenance_work_mem = '${MAINTENANCE_WORK_MEM}'
EOF
```

### Base `postgresql.conf` (Non-memory parameters)
```
# Connection settings
max_connections = 200
superuser_reserved_connections = 3

# WAL
wal_buffers = 64MB
min_wal_size = 1GB
max_wal_size = 4GB
checkpoint_completion_target = 0.9

# Query planner
random_page_cost = 1.1            # SSD storage
effective_io_concurrency = 200    # SSD storage
default_statistics_target = 100

# Parallel queries
max_worker_processes = 8
max_parallel_workers_per_gather = 4
max_parallel_workers = 8
max_parallel_maintenance_workers = 4

# Logging
log_min_duration_statement = 500  # Log queries > 500ms
log_checkpoints = on
log_connections = off
log_disconnections = off
log_lock_waits = on
log_temp_files = 0
```

---

## 5. Migration Strategy

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 5.1 | Migration order convention | Extensions → Identity (User model) → Core → RBAC → All other apps. Enforced by Django `dependencies` in migration files. | — | 10m |
| 5.2 | Create `0001_extensions` migration | Custom migration in `core` app that creates `uuid-ossp` and `pgcrypto` extensions | 1.3 | 10m |
| 5.3 | Index strategy | All FK columns indexed. `created_at` indexed on high-volume tables. Composite indexes for common query patterns (e.g., `(brand_account_id, status)` on `offers`). | — | 20m |
| 5.4 | Migration review checklist | Document checklist: rollback safety, index impact, RLS compliance, no raw SQL outside custom operations | — | 15m |

---

## 6. Seed Data & Test Fixtures

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 6.1 | Create `seed_data` management command | `python manage.py seed_data` — creates test users (consumer, brand_admin, platform_admin), sample brand accounts, sample products | 2.1-2.4 | 30m |
| 6.2 | Create pytest fixtures | Database fixtures for common test scenarios: authenticated consumer, authenticated brand, brand with products, intent with matches | 2.1-2.4 | 20m |
| 6.3 | Factory classes | `factory_boy` factories for all models: `UserFactory`, `BrandAccountFactory`, `ProductFactory`, `IntentFactory` | 2.1-2.4 | 30m |

---

## 7. Backup Configuration

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 7.1 | Backup script | `docker/postgres/backup.sh` — `pg_dump` with timestamped filename to a `backups/` volume | 1.1 | 15m |
| 7.2 | Restore script | `docker/postgres/restore.sh` — `pg_restore` from a backup file | 7.1 | 10m |
| 7.3 | Backup cron (via Celery Beat) | Nightly backup task at 2:00 AM UTC | WBS-04 | 10m |

---

## 8. Testing & Verification

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 8.1 | PostgreSQL container smoke test | Verify container starts, extensions load, init scripts execute, data persists across restart | 1.1–1.6 | 3h |
| 8.2 | RLS security tests | Test cross-brand isolation (Brand A cannot read Brand B). Test platform admin bypass. Test unauthenticated scope. Test RLS under concurrent requests. Test RLS with PgBouncer transaction pooling. | 2.1–2.9 | 6h |
| 8.3 | PgBouncer load test | Simulate 200+ concurrent DB connections through PgBouncer. Verify pooling works. Verify `SET LOCAL` RLS scope is per-transaction. Monitor pool stats. | 3.1–3.5 | 4h |
| 8.4 | Performance benchmark | Run `pgbench` with custom queries. Measure query latency under load. Validate tuning parameters produce expected improvements. | 4.1–4.2 | 4h |
| 8.5 | Migration rollback test | Test forward and backward migration for each migration file. Verify rollback safety on all custom operations (RLS, extensions). | 5.1–5.4 | 3h |
| 8.6 | Seed data & factory tests | Test `seed_data` management command creates all expected records. Test factory classes produce valid model instances. Test fixtures work in pytest. | 6.1–6.3 | 2h |
| 8.7 | Backup/restore test | Run backup script, destroy data, restore from backup, verify data integrity | 7.1–7.3 | 2h |
| 8.8 | Code review & documentation | Review all SQL, migration code, config files. Document tuning rationale. Write runbook for DB operations. | All | 4h |

---

## Summary

| Phase | Tasks | Estimated Time |
|-------|-------|---------------|
| PostgreSQL container | 1.1–1.6 | 0.5 day |
| RLS implementation | 2.1–2.9 | 1 day |
| PgBouncer | 3.1–3.5 | 0.5 day |
| Performance tuning | 4.1–4.2 | 0.5 day |
| Migrations & seed data | 5.1–5.4, 6.1–6.3 | 0.5 day |
| Backups | 7.1–7.3 | 0.5 day |
| Testing & verification | 8.1–8.7 | 1.5 days |
| Code review & docs | 8.8 | 0.5 day |
| **Total** | **34 tasks** | **~5.5 days (5–7 days)** |

---

## Dependencies Graph

```mermaid
graph TD
    A["1.1 PostgreSQL Dockerfile"] --> B["1.3 Extensions Script"]
    A --> C["1.6 Data Volume"]
    A --> F["2.1 RLS Migration Template"]
    F --> G["2.2-2.6 RLS Policies"]
    F --> H["2.7 Tenant Middleware"]
    H --> I["2.9 RLS Tests"]
    A --> J["3.1 PgBouncer"]
    J --> K["3.2 PgBouncer Config"]
    K --> L["3.3 Django DB URL"]
    A --> M["4.1 Tune Memory Script"]
    I --> N["8.2 RLS Security Tests"]
    L --> O["8.3 PgBouncer Load Test"]
    M --> P["8.4 Performance Benchmark"]
    N --> Q["8.8 Code Review"]
    O --> Q
    P --> Q
```
