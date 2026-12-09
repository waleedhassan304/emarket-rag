# Design: WBS-02 Database Setup (PostgreSQL)

**Spec ID:** wbs-02-database
**Date:** 2025-01-27
**Status:** Draft

## Overview

This design covers the complete PostgreSQL infrastructure for the Pulse platform: a containerised PostgreSQL 16 instance with PgBouncer connection pooling, Row-Level Security (RLS) for multi-tenant brand isolation, dynamic performance tuning, migration strategy, seed data, test fixtures, and backup/restore scripts.

The architecture places PgBouncer between Django and PostgreSQL in transaction-pool mode, which is required because RLS relies on `SET LOCAL app.current_brand_id` — a transaction-scoped session variable. The existing `TenantScopeMiddleware` in `apps/core/middleware.py` already issues this `SET LOCAL` statement per request, so the database layer enforces isolation at the row level regardless of application-layer bugs.

### Key Design Decisions

1. **Transaction-mode pooling** — PgBouncer uses `pool_mode = transaction` so each Django request gets a dedicated connection for the duration of its transaction, ensuring `SET LOCAL` scoping is correct.
2. **FORCE ROW LEVEL SECURITY** — RLS is forced even for table owners to prevent accidental bypass. Platform admin access uses a separate connection with the table-owner role that PostgreSQL exempts from RLS.
3. **Dynamic memory tuning** — A shell init script calculates PostgreSQL memory parameters at container start based on available RAM, making the container portable across dev laptops and CI environments.
4. **Reusable EnableRLS operation** — A Django migration operation class in `apps.core.operations` that any app can import to enable RLS on its tables, ensuring consistency.

## Architecture

```mermaid
graph LR
    subgraph Docker Compose
        Django["Django App<br/>(port 8000)"]
        PgBouncer["PgBouncer<br/>(port 6432)"]
        Postgres["PostgreSQL 16<br/>(port 5432)"]
        Redis["Redis<br/>(port 6379)"]
    end

    Django -->|DATABASE_URL| PgBouncer
    PgBouncer -->|pool_mode=transaction| Postgres
    Django --> Redis

    subgraph PostgreSQL Internals
        Extensions["Extensions<br/>uuid-ossp, pgcrypto"]
        RLS["Row-Level Security<br/>brand_isolation policies"]
        AutoConf["postgresql.auto.conf<br/>dynamic memory tuning"]
    end

    Postgres --> Extensions
    Postgres --> RLS
    Postgres --> AutoConf
```

### Request Flow (RLS)

```mermaid
sequenceDiagram
    participant Client
    participant Django
    participant Middleware as TenantScopeMiddleware
    participant PgBouncer
    participant PostgreSQL

    Client->>Django: Request (JWT with brand_account_id)
    Django->>Middleware: process_request()
    Middleware->>PgBouncer: SET LOCAL app.current_brand_id = '{uuid}'
    PgBouncer->>PostgreSQL: Forward (transaction-scoped)
    Django->>PgBouncer: SELECT * FROM seller_listings
    PgBouncer->>PostgreSQL: Forward query
    PostgreSQL->>PostgreSQL: RLS policy filters rows
    PostgreSQL-->>PgBouncer: Only brand's rows
    PgBouncer-->>Django: Result set
    Django-->>Client: Response (brand-scoped data only)
```

## Components and Interfaces

### 1. Docker Infrastructure

| Component | Image | Port | Purpose |
|-----------|-------|------|---------|
| postgres | postgres:16-alpine (custom Dockerfile) | 5432 (internal) | Primary data store |
| pgbouncer | edoburu/pgbouncer:latest | 6432 (host-mapped) | Connection pooling |
| redis | redis:7-alpine | 6379 | Cache + Celery broker |

### 2. Init Scripts (`docker/postgres/init/`)

Scripts execute alphabetically on first container start:

| Script | Type | Purpose |
|--------|------|---------|
| `00-tune-memory.sh` | Shell | Dynamic memory parameter calculation |
| `01-create-extensions.sql` | SQL | Create uuid-ossp and pgcrypto extensions |
| `02-create-roles.sql` | SQL | Create pulse user and grant permissions |

### 3. EnableRLS Migration Operation

**Location:** `apps/core/operations.py`

```python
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
```

### 4. PgBouncer Configuration

**File:** `docker/pgbouncer/pgbouncer.ini`

```ini
[databases]
pulse = host=postgres port=5432 dbname=pulse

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
server_reset_query = DISCARD ALL
log_connections = 0
log_disconnections = 0
```

**File:** `docker/pgbouncer/userlist.txt`

```
"pulse" "md5<hash>"
```

> The userlist.txt is generated at container start from environment variables.

### 5. Management Commands

| Command | Location | Purpose |
|---------|----------|---------|
| `seed_data` | `apps/core/management/commands/seed_data.py` | Create dev/test data |

### 6. Backup/Restore Scripts

| Script | Location | Purpose |
|--------|----------|---------|
| `backup.sh` | `docker/postgres/backup.sh` | pg_dump with timestamped filename |
| `restore.sh` | `docker/postgres/restore.sh` | pg_restore from backup file |

## Data Models

No new Django models are introduced in this WBS. The work focuses on infrastructure and database-level configuration. The following existing tables receive RLS policies:

| Table | App | Policy Column |
|-------|-----|---------------|
| `seller_listings` | catalog | `brand_account_id` |
| `offers` | offer | `brand_account_id` |
| `matches` | offer | `brand_account_id` |
| `automation_rules` | intent | `brand_account_id` |
| `brand_locations` | identity | `brand_account_id` |

### Migration Dependencies

```mermaid
graph TD
    A["core: 0001_extensions<br/>(uuid-ossp, pgcrypto)"] --> B["identity: 0001_initial<br/>(User model)"]
    B --> C["core: 0002_initial<br/>(BaseModel dependents)"]
    C --> D["rbac: 0001_initial<br/>(Roles, Permissions)"]
    D --> E["catalog: 0001_initial"]
    D --> F["offer: 0001_initial"]
    D --> G["intent: 0001_initial"]
    E --> H["catalog: 0002_enable_rls"]
    F --> I["offer: 0002_enable_rls"]
    G --> J["intent: 0002_enable_rls"]
    B --> K["identity: 0002_enable_rls"]
```

## Database Changes

### Extensions

```sql
-- 01-create-extensions.sql
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "pgcrypto";
```

### RLS Policies (applied via EnableRLS operation in migrations)

```sql
-- Example: what EnableRLS generates for seller_listings
ALTER TABLE seller_listings ENABLE ROW LEVEL SECURITY;
ALTER TABLE seller_listings FORCE ROW LEVEL SECURITY;
CREATE POLICY brand_isolation ON seller_listings
    USING (brand_account_id = current_setting('app.current_brand_id')::uuid);
```

### Performance Configuration (postgresql.conf)

```
max_connections = 200
superuser_reserved_connections = 3
wal_buffers = 64MB
min_wal_size = 1GB
max_wal_size = 4GB
checkpoint_completion_target = 0.9
random_page_cost = 1.1
effective_io_concurrency = 200
default_statistics_target = 100
max_worker_processes = 8
max_parallel_workers_per_gather = 4
max_parallel_workers = 8
max_parallel_maintenance_workers = 4
log_min_duration_statement = 500
log_checkpoints = on
log_lock_waits = on
```

### Index Strategy

Composite indexes for common query patterns (added in app migrations):

```sql
CREATE INDEX idx_offers_brand_status ON offers (brand_account_id, status);
CREATE INDEX idx_seller_listings_brand_created ON seller_listings (brand_account_id, created_at);
CREATE INDEX idx_matches_brand_created ON matches (brand_account_id, created_at);
```

## API Changes

None. This WBS is infrastructure-only with no new API endpoints.

## Celery Tasks

| Task | Schedule | Purpose |
|------|----------|---------|
| `backup_database` | Daily 2:00 AM UTC (Celery Beat) | Invoke `docker/postgres/backup.sh` |

> Note: The Celery Beat schedule will be configured in WBS-04 (Celery setup). The backup script is created in this WBS.

## Backend Changes

### 1. `apps/core/operations.py` (NEW)

Contains the `EnableRLS` migration operation class. Importable by any app's migrations:

```python
from apps.core.operations import EnableRLS
```

### 2. `apps/core/middleware.py` (NO CHANGE)

The `TenantScopeMiddleware` already exists and correctly issues `SET LOCAL app.current_brand_id`. No modifications needed — this WBS provides the database-level enforcement that the middleware already assumes.

### 3. `apps/core/management/commands/seed_data.py` (NEW)

Management command that creates:
- 3 users: consumer, brand_admin, platform_admin
- 2 brand accounts with associated data
- Sample products linked to each brand
- Idempotent: skips existing records on re-run
- Outputs creation summary to stdout

```python
class Command(BaseCommand):
    help = "Seed database with test data for development"

    def handle(self, *args, **options):
        created = {"users": 0, "brands": 0, "products": 0}
        # ... creation logic with get_or_create ...
        self.stdout.write(self.style.SUCCESS(
            f"Seed complete: {created['users']} users, "
            f"{created['brands']} brands, {created['products']} products"
        ))
```

### 4. Test Fixtures (`tests/conftest.py`, `tests/factories.py`) (NEW)

**Factories (factory_boy):**

```python
class UserFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = "identity.User"

    id = factory.LazyFunction(uuid.uuid4)
    email = factory.Faker("email")
    # ...

class BrandAccountFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = "identity.BrandAccount"

    id = factory.LazyFunction(uuid.uuid4)
    name = factory.Faker("company")
    # ...

class ProductFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = "catalog.Product"

    brand_account = factory.SubFactory(BrandAccountFactory)
    brand_account_id = factory.LazyAttribute(lambda o: o.brand_account.id)
    # ...
```

**Pytest fixtures:**

```python
@pytest.fixture
def brand_account(db):
    return BrandAccountFactory()

@pytest.fixture
def brand_admin_user(db, brand_account):
    user = UserFactory(brand_account=brand_account, role="brand_admin")
    return user

@pytest.fixture
def platform_admin_user(db):
    return UserFactory(role="platform_admin", is_staff=True)

@pytest.fixture
def authenticated_brand_client(brand_admin_user):
    client = APIClient()
    # ... set up JWT with brand_account_id claim ...
    return client
```

### 5. Docker Files (NEW)

| File | Purpose |
|------|---------|
| `docker-compose.yml` | Service orchestration |
| `docker/postgres/Dockerfile` | Custom PostgreSQL image |
| `docker/postgres/init/00-tune-memory.sh` | Dynamic memory tuning |
| `docker/postgres/init/01-create-extensions.sql` | Extension creation |
| `docker/postgres/init/02-create-roles.sql` | User/role creation |
| `docker/postgres/postgresql.conf` | Base PostgreSQL config |
| `docker/postgres/backup.sh` | Backup script |
| `docker/postgres/restore.sh` | Restore script |
| `docker/pgbouncer/pgbouncer.ini` | PgBouncer configuration |
| `docker/pgbouncer/entrypoint.sh` | Generate userlist.txt from env |

### 6. Settings Update (`pulse/settings/base.py`)

Update `DATABASE_URL` default to point to PgBouncer port 6432 and add connection options:

```python
# In DATABASES config:
"OPTIONS": {
    "options": "-c statement_timeout=30000",  # 30s query timeout
},
```

### 7. `.env.example` Update

```dotenv
# Database (via PgBouncer)
DATABASE_URL=postgres://pulse:pulse@localhost:6432/pulse

# Direct PostgreSQL (for migrations and admin)
DATABASE_URL_DIRECT=postgres://pulse:pulse@localhost:5432/pulse
```

## Integration Changes

### Docker Compose (`docker-compose.yml`)

```yaml
services:
  postgres:
    build:
      context: .
      dockerfile: docker/postgres/Dockerfile
    environment:
      POSTGRES_DB: ${POSTGRES_DB:-pulse}
      POSTGRES_USER: ${POSTGRES_USER:-pulse}
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:-pulse}
    volumes:
      - pulse_postgres_data:/var/lib/postgresql/data
      - ./docker/postgres/init:/docker-entrypoint-initdb.d
      - ./docker/postgres/postgresql.conf:/etc/postgresql/postgresql.conf
    ports:
      - "5432:5432"
    command: postgres -c config_file=/etc/postgresql/postgresql.conf
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U ${POSTGRES_USER:-pulse}"]
      interval: 10s
      timeout: 5s
      retries: 5

  pgbouncer:
    image: edoburu/pgbouncer:latest
    depends_on:
      postgres:
        condition: service_healthy
    environment:
      DATABASE_URL: postgres://${POSTGRES_USER:-pulse}:${POSTGRES_PASSWORD:-pulse}@postgres:5432/${POSTGRES_DB:-pulse}
      POOL_MODE: transaction
      DEFAULT_POOL_SIZE: 100
      MAX_CLIENT_CONN: 1000
      MAX_DB_CONNECTIONS: 200
    volumes:
      - ./docker/pgbouncer/pgbouncer.ini:/etc/pgbouncer/pgbouncer.ini
    ports:
      - "6432:6432"
    healthcheck:
      test: ["CMD-SHELL", "psql -h localhost -p 6432 -U ${POSTGRES_USER:-pulse} -c 'SHOW STATS' ${POSTGRES_DB:-pulse} || exit 1"]
      interval: 10s
      timeout: 5s
      retries: 5

  redis:
    image: redis:7-alpine
    ports:
      - "6379:6379"
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 10s
      timeout: 5s
      retries: 5

volumes:
  pulse_postgres_data:
```

### Makefile Integration

The existing `make docker-up` and `make docker-down` targets already use `docker compose up -d` and `docker compose down`, so they will work once `docker-compose.yml` is created. No Makefile changes needed.

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: EnableRLS Forward Operation Completeness

*For any* valid PostgreSQL table name and policy column, after the EnableRLS operation runs forward, the table SHALL have `relrowsecurity = true`, `relforcerowsecurity = true` in `pg_class`, and a policy named `brand_isolation` SHALL exist in `pg_policies` referencing the specified column.

**Validates: Requirements 2.2, 2.3, 2.4**

### Property 2: EnableRLS Round-Trip (Forward then Reverse)

*For any* valid PostgreSQL table name, running the EnableRLS operation forward and then in reverse SHALL leave the table with RLS disabled (`relrowsecurity = false`) and no `brand_isolation` policy in `pg_policies`.

**Validates: Requirements 2.5**

### Property 3: RLS Brand Isolation

*For any* two distinct brand UUIDs (A and B) and any set of rows belonging to each brand, when `app.current_brand_id` is set to brand A's UUID, a SELECT on the table SHALL return only rows where `brand_account_id = A` and zero rows where `brand_account_id = B`.

**Validates: Requirements 3.6, 5.1, 5.2**

### Property 4: Platform Admin RLS Bypass

*For any* set of rows across multiple brands, when a query is executed by the table-owner database role (which bypasses RLS), ALL rows SHALL be returned regardless of the `app.current_brand_id` session variable value.

**Validates: Requirements 4.2, 4.3, 5.3**

### Property 5: RLS Concurrent Transaction Isolation

*For any* two concurrent database transactions with different `app.current_brand_id` values (A and B), each transaction SHALL see only its own brand's rows, even when executing simultaneously.

**Validates: Requirements 5.4**

### Property 6: Dynamic Memory Calculation Correctness

*For any* total RAM value (in MB, within valid range 512MB–131072MB), the dynamic memory script SHALL calculate `shared_buffers` as exactly 25% of total RAM, `effective_cache_size` as exactly 75% of total RAM, `maintenance_work_mem` as approximately total_ram / 16, and `work_mem` as approximately total_ram / 128.

**Validates: Requirements 7.1, 7.2, 7.3, 7.4**

### Property 7: Seed Data Idempotency

*For any* initial database state, running `seed_data` twice SHALL produce the same database state as running it once — no duplicate records SHALL be created on the second execution.

**Validates: Requirements 9.4**

### Property 8: Factory Brand Scoping Consistency

*For any* factory_boy factory that creates a brand-scoped model instance, the created object's `brand_account_id` SHALL equal the `id` of the parent brand account provided to the factory.

**Validates: Requirements 10.4**

### Property 9: Backup/Restore Round-Trip

*For any* database state containing data across multiple tables, performing a backup followed by a database wipe and restore SHALL produce a database state equivalent to the original (all rows, constraints, and indexes preserved).

**Validates: Requirements 11.1, 11.3**

## Error Handling

| Scenario | Handling |
|----------|----------|
| `app.current_brand_id` not set (empty GUC) | RLS policy returns zero rows — fails safe |
| `app.current_brand_id` set to invalid UUID | `::uuid` cast fails, query returns error — Django catches and returns 500 |
| PgBouncer cannot reach PostgreSQL | Health check fails, Docker restarts PgBouncer. Django gets connection error. |
| PgBouncer pool exhausted | Client gets "too many connections" error. Monitor via `SHOW POOLS`. |
| Init script fails on first start | Container exits with error. Named volume empty, safe to retry. |
| Backup script cannot connect | Script exits with non-zero code and stderr message |
| Restore script given invalid file | Script exits with non-zero code and stderr message |
| Migration rollback on EnableRLS | Drops policy and disables RLS cleanly |
| Concurrent SET LOCAL race | Transaction isolation guarantees each connection's SET LOCAL is independent |

## Testing Strategy

### Unit Tests

- `EnableRLS` operation: verify forward/reverse against a test table
- `seed_data` command: verify record creation and idempotency
- Dynamic memory script: verify calculations for various RAM values (bash unit test)
- Backup/restore scripts: verify exit codes on error conditions

### Property-Based Tests (Hypothesis)

Property-based testing is appropriate for this feature because:
- RLS isolation has universal properties that must hold for ALL brand ID combinations
- The EnableRLS operation must work correctly for ANY valid table name
- Memory calculations are pure functions of RAM input
- Backup/restore is a classic round-trip property

**Library:** `hypothesis` (already referenced in requirements for factory support)
**Minimum iterations:** 100 per property

Each property test SHALL be tagged with:
```python
# Feature: wbs-02-database, Property {N}: {property_text}
```

| Property | Test Type | Key Generators |
|----------|-----------|----------------|
| 1: EnableRLS forward | DB integration + hypothesis | Random valid table names |
| 2: EnableRLS round-trip | DB integration + hypothesis | Random valid table names |
| 3: RLS brand isolation | DB integration + hypothesis | Random UUID pairs, random row counts |
| 4: Platform admin bypass | DB integration + hypothesis | Random multi-brand data sets |
| 5: Concurrent isolation | DB integration (threading) | Random brand ID pairs |
| 6: Memory calculation | Pure function + hypothesis | Random RAM values (512–131072 MB) |
| 7: Seed idempotency | DB integration | Run twice, compare state |
| 8: Factory brand scoping | DB integration + hypothesis | Random brand IDs |
| 9: Backup/restore round-trip | DB integration | Create random data, backup, wipe, restore |

### Integration Tests

- Container smoke test: start, verify extensions, verify data persistence
- PgBouncer connectivity: verify pooling works with SET LOCAL
- Migration ordering: verify dependency chain resolves correctly
- Docker Compose: verify `make docker-up` / `make docker-down` lifecycle

### Test Database Configuration

Tests requiring RLS verification need a real PostgreSQL instance (not SQLite). The test configuration should use a dedicated test database with RLS-enabled tables.

```python
# pulse/settings/test.py
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": "pulse_test",
        "USER": "pulse",
        "PASSWORD": "pulse",
        "HOST": "localhost",
        "PORT": "5432",  # Direct to PostgreSQL for tests
    }
}
```
