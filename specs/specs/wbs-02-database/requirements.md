# Requirements Document

## Introduction

This document specifies the requirements for WBS-02: Database Setup (PostgreSQL) for the Pulse platform. The scope covers PostgreSQL 16+ containerisation with Docker, Row-Level Security (RLS) for multi-tenant brand isolation, connection pooling via PgBouncer, dynamic performance tuning, migration strategy, seed data and test fixtures, and backup/restore scripts. The Django project scaffolding (WBS-01) is already complete with 14 apps, multi-environment settings, and a `TenantScopeMiddleware` that sets `SET LOCAL app.current_brand_id`.

## Glossary

- **PostgreSQL_Container**: The custom Docker container running PostgreSQL 16 on Alpine Linux, serving as the primary data store for Pulse
- **RLS**: Row-Level Security — a PostgreSQL feature that restricts row access based on session variables, used to enforce brand-level data isolation
- **RLS_Policy**: A PostgreSQL policy created on a brand-scoped table that filters rows using `current_setting('app.current_brand_id')::uuid`
- **PgBouncer**: A lightweight connection pooler sitting between Django and PostgreSQL, using transaction-level pooling
- **Brand_Account**: A tenant entity in the Pulse platform representing a brand that owns listings, offers, matches, automation rules, and locations
- **Platform_Admin**: A user role with elevated privileges that bypasses RLS to access data across all brand accounts
- **TenantScopeMiddleware**: Existing Django middleware that extracts `brand_account_id` from JWT claims and executes `SET LOCAL app.current_brand_id` on the database connection
- **EnableRLS_Operation**: A reusable Django migration operation class that enables RLS on a table and creates the brand isolation policy
- **Init_Script**: A SQL or shell script placed in `/docker-entrypoint-initdb.d/` that executes automatically on first container start
- **Dynamic_Memory_Script**: A shell script that calculates PostgreSQL memory parameters at runtime based on available container RAM
- **Seed_Command**: A Django management command (`seed_data`) that creates test users, brand accounts, and sample data for development
- **Backup_Script**: A shell script that performs `pg_dump` with timestamped filenames for database backup
- **Docker_Compose**: The `docker-compose.yml` file defining multi-container services for the Pulse development environment
- **Django_Settings**: The Django settings module (`pulse/settings/base.py`) that configures database connection parameters
- **Migration_Strategy**: The documented conventions for ordering, structuring, and reviewing database migrations
- **Test_Fixtures**: Pytest fixtures and factory_boy factories used in automated tests

## Requirements

### Requirement 1: PostgreSQL Docker Container

**User Story:** As a developer, I want a containerised PostgreSQL 16 instance with required extensions pre-installed, so that the team has a consistent, reproducible database environment for local development and CI.

#### Acceptance Criteria

1. THE PostgreSQL_Container SHALL use `postgres:16-alpine` as the base Docker image
2. WHEN the PostgreSQL_Container starts for the first time, THE Init_Script SHALL create the `uuid-ossp` extension
3. WHEN the PostgreSQL_Container starts for the first time, THE Init_Script SHALL create the `pgcrypto` extension
4. WHEN the PostgreSQL_Container starts for the first time, THE Init_Script SHALL create the `pulse` database and `pulse` user role with full privileges on that database
5. THE PostgreSQL_Container SHALL read `POSTGRES_DB`, `POSTGRES_USER`, and `POSTGRES_PASSWORD` from environment variables defined in the `.env` file
6. THE PostgreSQL_Container SHALL persist data to a named Docker volume `pulse_postgres_data` so that data survives container restarts
7. THE PostgreSQL_Container SHALL expose port 5432 to the Docker network for connections from PgBouncer and direct access

### Requirement 2: Row-Level Security Migration Operation

**User Story:** As a developer, I want a reusable Django migration operation that enables RLS on any brand-scoped table, so that I can consistently enforce brand isolation without writing raw SQL in each migration.

#### Acceptance Criteria

1. THE EnableRLS_Operation SHALL accept `table_name` and `policy_column` parameters, with `policy_column` defaulting to `brand_account_id`
2. WHEN the EnableRLS_Operation runs forward, THE EnableRLS_Operation SHALL execute `ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY`
3. WHEN the EnableRLS_Operation runs forward, THE EnableRLS_Operation SHALL execute `ALTER TABLE {table_name} FORCE ROW LEVEL SECURITY`
4. WHEN the EnableRLS_Operation runs forward, THE EnableRLS_Operation SHALL create a policy named `brand_isolation` with the clause `USING ({policy_column} = current_setting('app.current_brand_id')::uuid)`
5. WHEN the EnableRLS_Operation runs in reverse, THE EnableRLS_Operation SHALL drop the `brand_isolation` policy and disable RLS on the table
6. THE EnableRLS_Operation SHALL be importable from `apps.core.operations` for use in any app's migrations

### Requirement 3: RLS Policies for Brand-Scoped Tables

**User Story:** As a platform operator, I want RLS policies enforced on all brand-scoped tables, so that one brand's data is never accessible to another brand's users.

#### Acceptance Criteria

1. THE RLS_Policy SHALL be applied to the `seller_listings` table using the `brand_account_id` column
2. THE RLS_Policy SHALL be applied to the `offers` table using the `brand_account_id` column
3. THE RLS_Policy SHALL be applied to the `matches` table using the `brand_account_id` column
4. THE RLS_Policy SHALL be applied to the `automation_rules` table using the `brand_account_id` column
5. THE RLS_Policy SHALL be applied to the `brand_locations` table using the `brand_account_id` column
6. WHEN a database session has `app.current_brand_id` set to a valid UUID, THE RLS_Policy SHALL return only rows where `brand_account_id` matches that UUID
7. WHEN a database session has `app.current_brand_id` set to an empty string, THE RLS_Policy SHALL return zero rows from brand-scoped tables

### Requirement 4: Platform Admin RLS Bypass

**User Story:** As a platform administrator, I want to query data across all brands without RLS restrictions, so that I can perform cross-brand reporting and support operations.

#### Acceptance Criteria

1. WHEN the Platform_Admin accesses the database, THE TenantScopeMiddleware SHALL set `app.current_brand_id` to an empty string or skip the SET LOCAL statement
2. THE PostgreSQL_Container SHALL provide a database role (table owner) that bypasses RLS due to PostgreSQL's owner-bypasses-RLS behaviour
3. WHEN the Platform_Admin role is used, THE RLS_Policy SHALL not restrict row access on brand-scoped tables

### Requirement 5: RLS Integration Tests

**User Story:** As a developer, I want automated tests that verify RLS isolation, so that tenant data leaks are caught before deployment.

#### Acceptance Criteria

1. WHEN Brand A's `brand_account_id` is set in the session, THE RLS_Policy SHALL prevent access to Brand B's rows
2. WHEN no `brand_account_id` is set in the session, THE RLS_Policy SHALL return zero rows from brand-scoped tables
3. WHEN the Platform_Admin role is active, THE RLS_Policy SHALL return rows from all brands
4. WHEN concurrent requests from different brands execute simultaneously, THE RLS_Policy SHALL maintain correct isolation per transaction

### Requirement 6: PgBouncer Connection Pooling

**User Story:** As a platform operator, I want connection pooling between Django and PostgreSQL, so that the system supports 5,000 concurrent users without exhausting database connections.

#### Acceptance Criteria

1. THE PgBouncer SHALL operate in `transaction` pool mode to ensure `SET LOCAL` RLS scoping remains per-transaction
2. THE PgBouncer SHALL accept a maximum of 1000 client connections (`max_client_conn = 1000`)
3. THE PgBouncer SHALL maintain a default pool size of 100 connections per database (`default_pool_size = 100`)
4. THE PgBouncer SHALL limit total database connections to 200 (`max_db_connections = 200`)
5. THE PgBouncer SHALL use `md5` authentication with credentials stored in `/etc/pgbouncer/userlist.txt`
6. THE PgBouncer SHALL listen on port 6432 and forward connections to PostgreSQL on port 5432
7. THE PgBouncer SHALL be defined as a Docker Compose service with a health check using `SHOW STATS` query
8. WHEN Django connects to the database, THE Django_Settings SHALL point `DATABASE_URL` to PgBouncer on port 6432 instead of PostgreSQL directly

### Requirement 7: PostgreSQL Performance Tuning

**User Story:** As a platform operator, I want PostgreSQL memory parameters dynamically tuned based on available container RAM, so that the database performs optimally regardless of the host environment.

#### Acceptance Criteria

1. WHEN the PostgreSQL_Container starts, THE Dynamic_Memory_Script SHALL calculate `shared_buffers` as 25% of available RAM
2. WHEN the PostgreSQL_Container starts, THE Dynamic_Memory_Script SHALL calculate `effective_cache_size` as 75% of available RAM
3. WHEN the PostgreSQL_Container starts, THE Dynamic_Memory_Script SHALL calculate `maintenance_work_mem` as approximately 6% of available RAM
4. WHEN the PostgreSQL_Container starts, THE Dynamic_Memory_Script SHALL calculate `work_mem` based on available RAM divided by expected connection count
5. THE Dynamic_Memory_Script SHALL write computed values to `postgresql.auto.conf` to override base configuration
6. THE PostgreSQL_Container SHALL use a base `postgresql.conf` with `max_connections = 200`, `wal_buffers = 64MB`, `max_wal_size = 4GB`, and `checkpoint_completion_target = 0.9`
7. THE PostgreSQL_Container SHALL enable parallel query execution with `max_parallel_workers_per_gather = 4` and `max_parallel_workers = 8`
8. THE PostgreSQL_Container SHALL log queries exceeding 500ms via `log_min_duration_statement = 500`

### Requirement 8: Migration Strategy and Ordering

**User Story:** As a developer, I want a defined migration order and conventions, so that migrations execute reliably and avoid dependency conflicts.

#### Acceptance Criteria

1. THE Migration_Strategy SHALL enforce the order: Extensions → Identity (User model) → Core → RBAC → all other apps
2. THE Migration_Strategy SHALL include a custom `0001_extensions` migration in the `core` app that creates `uuid-ossp` and `pgcrypto` extensions using `CREATE EXTENSION IF NOT EXISTS`
3. THE Migration_Strategy SHALL require all foreign key columns to be indexed
4. THE Migration_Strategy SHALL require `created_at` columns on high-volume tables to be indexed
5. THE Migration_Strategy SHALL define composite indexes for common query patterns including `(brand_account_id, status)` on the `offers` table
6. THE Migration_Strategy SHALL include a review checklist covering: rollback safety, index impact, RLS compliance, and prohibition of raw SQL outside custom operations

### Requirement 9: Seed Data Management Command

**User Story:** As a developer, I want a management command that populates the database with realistic test data, so that I can develop and test features without manual data entry.

#### Acceptance Criteria

1. WHEN `python manage.py seed_data` is executed, THE Seed_Command SHALL create test users with roles: consumer, brand_admin, and platform_admin
2. WHEN `python manage.py seed_data` is executed, THE Seed_Command SHALL create sample brand accounts with associated data
3. WHEN `python manage.py seed_data` is executed, THE Seed_Command SHALL create sample products linked to brand accounts
4. IF the Seed_Command is run against a database that already contains seed data, THEN THE Seed_Command SHALL skip creation of duplicate records
5. THE Seed_Command SHALL output a summary of created records to stdout upon completion

### Requirement 10: Test Fixtures and Factories

**User Story:** As a developer, I want pytest fixtures and factory_boy factories for all core models, so that tests are fast to write and produce realistic data.

#### Acceptance Criteria

1. THE Test_Fixtures SHALL provide pytest fixtures for: authenticated consumer, authenticated brand admin, brand account with products, and platform admin
2. THE Test_Fixtures SHALL use `factory_boy` factories including: `UserFactory`, `BrandAccountFactory`, `ProductFactory`
3. THE Test_Fixtures SHALL support the `hypothesis` property-based testing library for generating arbitrary model instances
4. WHEN a factory creates a brand-scoped object, THE factory SHALL automatically set `brand_account_id` to match the parent brand fixture

### Requirement 11: Backup and Restore Scripts

**User Story:** As a platform operator, I want automated backup and restore scripts, so that I can recover from data loss with minimal downtime.

#### Acceptance Criteria

1. WHEN the Backup_Script executes, THE Backup_Script SHALL run `pg_dump` and save the output with a timestamped filename to a `backups/` directory
2. WHEN the Backup_Script executes, THE Backup_Script SHALL use the PostgreSQL credentials from environment variables
3. WHEN the Restore_Script is given a backup file path, THE Restore_Script SHALL restore the database from that file using `pg_restore`
4. IF the Backup_Script fails to connect to PostgreSQL, THEN THE Backup_Script SHALL exit with a non-zero status code and print an error message
5. IF the Restore_Script is given a non-existent file path, THEN THE Restore_Script SHALL exit with a non-zero status code and print an error message

### Requirement 12: Docker Compose Orchestration

**User Story:** As a developer, I want a single `docker compose up` command to start PostgreSQL and PgBouncer together, so that the local development environment is easy to set up.

#### Acceptance Criteria

1. THE Docker_Compose SHALL define services for `postgres` and `pgbouncer` with correct dependency ordering (pgbouncer depends on postgres)
2. THE Docker_Compose SHALL mount the named volume `pulse_postgres_data` for PostgreSQL data persistence
3. THE Docker_Compose SHALL mount the `docker/postgres/init/` directory as `/docker-entrypoint-initdb.d/` in the postgres container
4. THE Docker_Compose SHALL expose PgBouncer port 6432 to the host for Django connections
5. THE Docker_Compose SHALL read environment variables from the project `.env` file
6. WHEN `make docker-up` is executed, THE Docker_Compose SHALL start both services in detached mode
7. WHEN `make docker-down` is executed, THE Docker_Compose SHALL stop and remove both containers while preserving the data volume
