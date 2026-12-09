# Seed Data

Bootstrap the development database with baseline records required for the platform to function.

## Quick Start

```bash
# Run all seed migrations
make seed-data

# Reset and re-seed (wipes seed data first)
make seed-data-reset
```

Or directly via Docker:

```bash
docker compose exec web python manage.py seed_data
docker compose exec web python manage.py seed_data --reset
```

## Seeded Data

### Superuser

| Field | Value |
|-------|-------|
| Username | `admin` |
| Email | `admin@pulse.local` |
| Password | `PulseAdmin123!` (default) |
| Role | `admin` |
| is_staff | `True` |
| is_superuser | `True` |

> **Login:** Use username `admin` or email `admin@pulse.local` with password `PulseAdmin123!`

### Test Users (Development Only)

| Username | Email | Password | Role | RBAC Group | is_staff |
|----------|-------|----------|------|------------|----------|
| `brand_owner` | `brand_owner@pulse.local` | `PulseTest123!` | brand | brand_owner | Yes |
| `brand_admin` | `brand_admin@pulse.local` | `PulseTest123!` | brand | brand_admin | Yes |
| `brand_staff` | `brand_staff@pulse.local` | `PulseTest123!` | brand | brand_staff | No |
| `consumer` | `consumer@pulse.local` | `PulseTest123!` | consumer | consumer | No |

> All test users are assigned to the `pulse-default` BrandAccount. Skipped in production.

### Default BrandAccount (Organization)

| Field | Value |
|-------|-------|
| Name | `Pulse Default` |
| Slug | `pulse-default` |
| is_active | `True` |
| Owner | `admin` (superuser above) |

### RBAC Groups

| Group Name | Description |
|------------|-------------|
| `consumer` | End-user / student role |
| `brand_staff` | Brand team member |
| `brand_admin` | Brand administrator |
| `brand_owner` | Brand owner |
| `platform_admin` | Full platform access |

The superuser is automatically assigned the `platform_admin` role scoped to the `pulse-default` BrandAccount.

### Mobile App Config

| Platform | min_supported_version | latest_version | maintenance_mode |
|----------|----------------------|----------------|-----------------|
| `ios` | `1.0.0` | `1.0.0` | `False` |
| `android` | `1.0.0` | `1.0.0` | `False` |

### Periodic Tasks (Celery Beat)

Already seeded via `apps/core/migrations/0004_seed_periodic_tasks.py`:

- Activate Scheduled Intents (every 60s)
- Expire Offers (every 60s)
- Expire Delivery Radius Overrides (every 5min)
- Trigger Renewal Scans (daily 02:00)
- Hard Delete Soft Deleted (daily 03:00)
- Compute Analytics (hourly :05)
- Refresh Savings Dashboard (daily 04:00)
- Health Check External Services (every 5min)
- DLQ Monitor (every 5min)

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `SEED_SUPERUSER_PASSWORD` | `PulseAdmin123!` | Password for the seeded admin user |
| `SEED_USER_PASSWORD` | `PulseTest123!` | Password for all seeded test users |
| `SEED_BRAND_NAME` | `Pulse Default` | Name of the default BrandAccount |
| `DJANGO_ENV` | `development` | When set to `production`, skips demo data |

## Production Behavior

When `DJANGO_ENV=production`:

- **Created:** Superuser, RBAC Groups (essential system records)
- **Skipped:** BrandAccount, MobileAppConfig, UserOrganizationRole assignment

## Execution Order

```
1. identity  → Superuser + BrandAccount
2. rbac      → Groups + role assignment
3. mobile    → iOS/Android app configs
4. core      → Periodic tasks (already exists)
```

## Reversing Seeds

```bash
# Reset flag reverses all seeds, then re-runs them
docker compose exec core python manage.py seed_data --reset
```

Individual migrations can also be reversed via Django's standard mechanism:

```bash
docker compose exec web python manage.py migrate identity 0002
docker compose exec web python manage.py migrate rbac 0001
docker compose exec web python manage.py migrate mobile 0001
```

## Idempotency

All seed functions use `get_or_create`. Running `seed_data` multiple times is safe — existing records are skipped, no duplicates are created.
