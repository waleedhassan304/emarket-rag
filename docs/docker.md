# Docker Infrastructure

## Overview

Pulse LMS runs as a fully containerized stack with 8 services orchestrated via Docker Compose. The architecture uses a multi-stage Dockerfile for lean production images, Nginx as a reverse proxy, and PgBouncer for connection pooling.

## Architecture

```
                    ┌─────────────────────────────────────────────────┐
                    │              Docker Compose Stack                │
                    │                                                  │
  Browser ────────▶│  nginx:80                                        │
                    │    │                                             │
                    │    ├── /static/ ──▶ staticfiles volume (direct) │
                    │    ├── /media/  ──▶ media volume (direct)       │
                    │    └── /api/, /admin/, /health/ ──▶ web:8000    │
                    │                                                  │
                    │  web:8000 (gunicorn + Django)                    │
                    │    ├── depends_on: postgres, redis               │
                    │    └── connects via: pgbouncer:6432              │
                    │                                                  │
                    │  celery-worker (8 concurrency, 5 queues)        │
                    │  celery-beat (DatabaseScheduler)                 │
                    │  flower:5555 (monitoring UI)                     │
                    │                                                  │
                    │  postgres:5432 (PostgreSQL 16)                   │
                    │  pgbouncer:6432 (connection pooling)             │
                    │  redis:6379 (cache + broker)                     │
                    └─────────────────────────────────────────────────┘
```

## Services

| Service | Image | Port | Purpose |
|---------|-------|------|---------|
| postgres | Custom (postgres:16-alpine) | 5432 | Primary database |
| pgbouncer | edoburu/pgbouncer:latest | 6432 | Connection pooling (transaction mode) |
| redis | redis:7-alpine | 6379 | Cache + Celery broker |
| web | Custom (python:3.12-slim) | 8000 (internal) | Django/Gunicorn application |
| nginx | nginx:alpine | 80 | Reverse proxy, static/media serving |
| celery-worker | Same as web | — | Async task processing |
| celery-beat | Same as web | — | Periodic task scheduler |
| flower | mher/flower:2.0 | 5555 | Celery monitoring dashboard |

## Dockerfile

Multi-stage build:

- **Stage 1 (builder)**: Installs build dependencies (`build-essential`, `libpq-dev`) and pip packages with `--prefix=/install`
- **Stage 2 (production)**: Copies only runtime dependencies (`libpq5`, `postgresql-client`, `redis-tools`, `curl`), creates non-root `pulse` user (UID 1000), copies app code and entrypoint

Target image size: <500MB

## Entrypoint Script

`docker/entrypoint.sh` handles startup sequencing:

1. Waits for PostgreSQL via `pg_isready` loop (2s retry interval)
2. Waits for Redis via `redis-cli ping` loop (2s retry interval)
3. If CMD is `gunicorn`: runs `migrate --noinput` + `collectstatic --noinput`
4. If CMD is anything else (celery, etc.): skips migrations
5. Replaces shell with CMD process via `exec "$@"`

## Nginx Configuration

### Rate Limiting
- API endpoints (`/api/`): 30 requests/second, burst 50
- Auth endpoints (`/api/*/auth|token/`): 10 requests/minute, burst 5
- Admin panel (`/admin/`): 30 requests/second, burst 20

### Security Headers
All proxied responses include:
- `X-Content-Type-Options: nosniff`
- `X-Frame-Options: DENY`
- `X-XSS-Protection: 1; mode=block`
- `Referrer-Policy: strict-origin-when-cross-origin`

### Static File Serving
- `/static/` → `/app/staticfiles/` (30-day cache, immutable)
- `/media/` → `/app/media/` (7-day cache)

## Compose Profiles

### Development (default)
Uses `docker-compose.yml` + `docker-compose.override.yml`:
- Volume mounts `.:/app` for live code reload
- Gunicorn with `--reload` flag, 2 workers
- `DJANGO_SETTINGS_MODULE=pulse.settings.development`

### Production
Uses `docker-compose.yml` + `docker-compose.prod.yml`:
- No volume mounts (code baked into image)
- Resource limits enforced per service
- `restart: always` with restart policies
- `DJANGO_SETTINGS_MODULE=pulse.settings.production`

```bash
# Start in production mode
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d
```

## Volumes

| Volume | Purpose | Persists across restarts? |
|--------|---------|--------------------------|
| pulse_postgres_data | PostgreSQL data directory | Yes |
| pulse_redis_data | Redis RDB snapshots | Yes |
| pulse_flower_data | Flower task history | Yes |
| pulse_static_data | Django collectstatic output | Yes |
| pulse_media_data | User-uploaded media files | Yes |

## Health Checks

| Service | Check | Interval | Timeout | Retries |
|---------|-------|----------|---------|---------|
| postgres | `pg_isready -U pulse` | 10s | 5s | 5 |
| pgbouncer | `pg_isready -h localhost -p 6432 -U pulse` | 10s | 5s | 5 |
| redis | `redis-cli ping` | 10s | 5s | 5 |
| web | `curl -f http://localhost:8000/health/` | 30s | 10s | 3 (start_period: 40s) |
| nginx | `curl -f http://localhost:80/health/` | 30s | 10s | 3 |

## Dependency Chain

```
postgres (healthy) → pgbouncer
postgres (healthy) + redis (healthy) → web → nginx
postgres (healthy) + redis (healthy) → celery-worker
postgres (healthy) + redis (healthy) → celery-beat
redis (healthy) → flower
```

## Troubleshooting

### PgBouncer `unsupported startup parameter`
PgBouncer in transaction mode cannot forward session-level parameters. `statement_timeout` is enforced at the PostgreSQL server level in `postgresql.conf`. The `ignore_startup_parameters` setting in `pgbouncer.ini` handles any residual parameters.

### Debug Toolbar `'djdt' is not a registered namespace`
Ensure `DEBUG=True` in your settings. The toolbar URLs are conditionally registered in `pulse/urls.py` only when DEBUG is enabled.

### Web container unhealthy
The `/health/` endpoint checks database, Redis, and Celery connectivity. If celery workers haven't started yet, the health check returns 503. The 40-second `start_period` gives workers time to come online.
