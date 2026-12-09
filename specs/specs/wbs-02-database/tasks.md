# Implementation Plan: WBS-02 Database Setup (PostgreSQL)

## Overview

This plan implements the PostgreSQL 16 containerised infrastructure for Pulse: Docker setup with init scripts, PgBouncer connection pooling, Row-Level Security (RLS) for multi-tenant brand isolation, dynamic memory tuning, seed data, test fixtures, and backup/restore scripts. Tasks are ordered so that infrastructure comes first, followed by application-layer code that depends on it.

## Tasks

- [x] 1. Docker infrastructure and PostgreSQL container
  - [x] 1.1 Create PostgreSQL Dockerfile and base configuration
    - Create `docker/postgres/Dockerfile` using `postgres:16-alpine` as base image
    - Create `docker/postgres/postgresql.conf` with base settings: `max_connections = 200`, `wal_buffers = 64MB`, `max_wal_size = 4GB`, `checkpoint_completion_target = 0.9`, parallel query settings (`max_parallel_workers_per_gather = 4`, `max_parallel_workers = 8`), and `log_min_duration_statement = 500`
    - The Dockerfile should copy `postgresql.conf` and init scripts into the image
    - _Requirements: 1.1, 1.7, 7.6, 7.7, 7.8_

  - [x] 1.2 Create init scripts for extensions, roles, and memory tuning
    - Create `docker/postgres/init/01-create-extensions.sql` with `CREATE EXTENSION IF NOT EXISTS "uuid-ossp"` and `CREATE EXTENSION IF NOT EXISTS "pgcrypto"`
    - Create `docker/postgres/init/02-create-roles.sql` to create the `pulse` database and `pulse` user role with full privileges, reading from environment variables
    - Create `docker/postgres/init/00-tune-memory.sh` that calculates `shared_buffers` (25% RAM), `effective_cache_size` (75% RAM), `maintenance_work_mem` (~RAM/16), and `work_mem` (~RAM/128), writing results to `postgresql.auto.conf`
    - _Requirements: 1.2, 1.3, 1.4, 1.5, 7.1, 7.2, 7.3, 7.4, 7.5_

  - [x] 1.3 Create docker-compose.yml with PostgreSQL and PgBouncer services
    - Define `postgres` service with custom Dockerfile build, env vars from `.env`, named volume `pulse_postgres_data`, init scripts mounted to `/docker-entrypoint-initdb.d/`, port 5432, custom `postgresql.conf` via command flag, and health check using `pg_isready`
    - Define `pgbouncer` service using `edoburu/pgbouncer:latest`, depends_on postgres (service_healthy), port 6432 mapped to host, mounted `pgbouncer.ini`, health check using `SHOW STATS`
    - Define `redis` service using `redis:7-alpine` with port 6379 and health check
    - Define named volume `pulse_postgres_data`
    - All services read env vars from project `.env` file
    - _Requirements: 1.5, 1.6, 1.7, 6.7, 12.1, 12.2, 12.3, 12.4, 12.5_

  - [x] 1.4 Create PgBouncer configuration files
    - Create `docker/pgbouncer/pgbouncer.ini` with `pool_mode = transaction`, `default_pool_size = 100`, `max_client_conn = 1000`, `max_db_connections = 200`, `auth_type = md5`, listen on port 6432, forward to postgres:5432
    - Create `docker/pgbouncer/entrypoint.sh` that generates `/etc/pgbouncer/userlist.txt` from environment variables at container start
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5, 6.6_

- [x] 2. Checkpoint — Verify Docker infrastructure
  - Ensure docker-compose.yml is valid (`docker compose config`), ask the user if questions arise.

- [x] 3. EnableRLS migration operation and RLS policies
  - [x] 3.1 Implement EnableRLS migration operation
    - Create `apps/core/operations.py` with `EnableRLS` class extending `migrations.operations.base.Operation`
    - Accept `table_name` and `policy_column` (default `"brand_account_id"`) parameters
    - `database_forwards`: execute `ALTER TABLE ... ENABLE ROW LEVEL SECURITY`, `ALTER TABLE ... FORCE ROW LEVEL SECURITY`, and `CREATE POLICY brand_isolation ON ... USING ({policy_column} = current_setting('app.current_brand_id')::uuid)`
    - `database_backwards`: execute `DROP POLICY IF EXISTS brand_isolation ON ...` and `ALTER TABLE ... DISABLE ROW LEVEL SECURITY`
    - Implement `state_forwards`, `describe`, and `migration_name_fragment` methods
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6_

  - [x]* 3.2 Write property test for EnableRLS forward operation completeness
    - **Property 1: EnableRLS Forward Operation Completeness**
    - For any valid table name and policy column, after EnableRLS runs forward, verify `relrowsecurity = true`, `relforcerowsecurity = true` in `pg_class`, and `brand_isolation` policy exists in `pg_policies`
    - **Validates: Requirements 2.2, 2.3, 2.4**

  - [x]* 3.3 Write property test for EnableRLS round-trip consistency
    - **Property 2: EnableRLS Round-Trip (Forward then Reverse)**
    - For any valid table name, running forward then reverse leaves RLS disabled and no `brand_isolation` policy
    - **Validates: Requirements 2.5**

  - [x] 3.4 Create RLS migrations for brand-scoped tables
    - Create migration in `catalog` app enabling RLS on `seller_listings` table using `EnableRLS` operation
    - Create migration in `offer` app enabling RLS on `offers` and `matches` tables using `EnableRLS` operation
    - Create migration in `intent` app enabling RLS on `automation_rules` table using `EnableRLS` operation
    - Create migration in `identity` app enabling RLS on `brand_locations` table using `EnableRLS` operation
    - Each migration imports `EnableRLS` from `apps.core.operations`
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5_

  - [x] 3.5 Create core extensions migration
    - Create `apps/core/migrations/0002_extensions.py` with `CREATE EXTENSION IF NOT EXISTS "uuid-ossp"` and `CREATE EXTENSION IF NOT EXISTS "pgcrypto"` using `RunSQL`
    - Ensure it has no dependencies so it runs first in the migration graph
    - _Requirements: 8.1, 8.2_

  - [x]* 3.6 Write property test for RLS brand isolation
    - **Property 3: RLS Brand Isolation**
    - For any two distinct brand UUIDs and any set of rows, when `app.current_brand_id` is set to brand A, SELECT returns only brand A's rows and zero of brand B's rows
    - **Validates: Requirements 3.6, 5.1, 5.2**

  - [x]* 3.7 Write property test for platform admin RLS bypass
    - **Property 4: Platform Admin RLS Bypass**
    - For any set of rows across multiple brands, when query is executed by the table-owner role, ALL rows are returned regardless of `app.current_brand_id`
    - **Validates: Requirements 4.2, 4.3, 5.3**

  - [x]* 3.8 Write property test for concurrent transaction isolation
    - **Property 5: RLS Concurrent Transaction Isolation**
    - For two concurrent transactions with different `app.current_brand_id` values, each sees only its own brand's rows
    - **Validates: Requirements 5.4**

- [x] 4. Checkpoint — Verify EnableRLS and migrations
  - Ensure all tests pass, ask the user if questions arise.

- [x] 5. Dynamic memory tuning and performance configuration
  - [x]* 5.1 Write property test for dynamic memory calculation
    - **Property 6: Dynamic Memory Calculation Correctness**
    - For any RAM value (512–131072 MB), verify `shared_buffers` = 25% RAM, `effective_cache_size` = 75% RAM, `maintenance_work_mem` ≈ RAM/16, `work_mem` ≈ RAM/128
    - Test the calculation logic as a pure function (bash script unit test or Python wrapper)
    - **Validates: Requirements 7.1, 7.2, 7.3, 7.4**

- [x] 6. Seed data and test fixtures
  - [x] 6.1 Implement seed_data management command
    - Create `apps/core/management/commands/seed_data.py`
    - Create test users with roles: consumer, brand_admin, platform_admin (using `get_or_create` for idempotency)
    - Create 2 sample brand accounts with associated data
    - Create sample products linked to each brand
    - Output creation summary to stdout on completion
    - Skip duplicate records on re-run
    - _Requirements: 9.1, 9.2, 9.3, 9.4, 9.5_

  - [x]* 6.2 Write property test for seed data idempotency
    - **Property 7: Seed Data Idempotency**
    - Running `seed_data` twice produces the same database state as running it once — no duplicates on second run
    - **Validates: Requirements 9.4**

  - [x] 6.3 Create test factories and pytest fixtures
    - Create `tests/factories.py` with `UserFactory`, `BrandAccountFactory`, `ProductFactory` using `factory_boy`
    - Each brand-scoped factory automatically sets `brand_account_id` to match parent brand
    - Create `tests/conftest.py` with pytest fixtures: `brand_account`, `brand_admin_user`, `platform_admin_user`, `authenticated_brand_client`
    - Add `hypothesis` strategy support for generating arbitrary model instances
    - _Requirements: 10.1, 10.2, 10.3, 10.4_

  - [x]* 6.4 Write property test for factory brand scoping consistency
    - **Property 8: Factory Brand Scoping Consistency**
    - For any factory that creates a brand-scoped object, `brand_account_id` equals the parent brand's `id`
    - **Validates: Requirements 10.4**

- [x] 7. Backup/restore scripts and settings
  - [x] 7.1 Create backup and restore scripts
    - Create `docker/postgres/backup.sh`: run `pg_dump` with credentials from env vars, save to `backups/` directory with timestamped filename, exit non-zero with error message on connection failure
    - Create `docker/postgres/restore.sh`: accept backup file path as argument, run `pg_restore`, exit non-zero with error message if file doesn't exist or restore fails
    - Make both scripts executable
    - _Requirements: 11.1, 11.2, 11.3, 11.4, 11.5_

  - [x]* 7.2 Write property test for backup/restore round-trip
    - **Property 9: Backup/Restore Round-Trip**
    - For any database state, backup followed by wipe and restore produces equivalent state (all rows, constraints, indexes preserved)
    - **Validates: Requirements 11.1, 11.3**

  - [x] 7.3 Update Django settings and .env.example
    - Update `pulse/settings/base.py` to set `DATABASE_URL` default pointing to PgBouncer on port 6432, add connection options with `statement_timeout=30000`
    - Update `.env.example` with `DATABASE_URL=postgres://pulse:pulse@localhost:6432/pulse` and `DATABASE_URL_DIRECT=postgres://pulse:pulse@localhost:5432/pulse`
    - _Requirements: 6.8, 12.5_

- [x] 8. Checkpoint — Verify complete infrastructure
  - Ensure all tests pass, docker-compose validates, and settings are correct. Ask the user if questions arise.

- [x] 9. Integration and composite index migrations
  - [x] 9.1 Create composite index migrations for common query patterns
    - Add index `(brand_account_id, status)` on `offers` table
    - Add index `(brand_account_id, created_at)` on `seller_listings` table
    - Add index `(brand_account_id, created_at)` on `matches` table
    - _Requirements: 8.3, 8.4, 8.5_

  - [x]* 9.2 Write integration tests for RLS with PgBouncer
    - Test that `SET LOCAL app.current_brand_id` works correctly through PgBouncer in transaction mode
    - Test concurrent requests from different brands maintain isolation
    - _Requirements: 5.1, 5.4, 6.1_

- [x] 10. Final checkpoint — Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for faster MVP
- Each task references specific requirements for traceability
- Checkpoints ensure incremental validation
- Property tests validate universal correctness properties from the design document
- Unit tests validate specific examples and edge cases
- The design uses Python/Django — all implementation tasks use Python
- RLS property tests require a real PostgreSQL instance (not SQLite)
- The `00-tune-memory.sh` script must be executable and run before other init scripts (alphabetical ordering ensures this)
- Migration ordering follows: Extensions → Identity → Core → RBAC → app-specific → RLS enablement

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "1.4"] },
    { "id": 1, "tasks": ["1.2", "3.1", "3.5"] },
    { "id": 2, "tasks": ["1.3", "3.2", "3.3"] },
    { "id": 3, "tasks": ["3.4", "5.1", "6.1"] },
    { "id": 4, "tasks": ["3.6", "3.7", "6.2", "6.3", "7.1"] },
    { "id": 5, "tasks": ["3.8", "6.4", "7.2", "7.3"] },
    { "id": 6, "tasks": ["9.1"] },
    { "id": 7, "tasks": ["9.2"] }
  ]
}
```
