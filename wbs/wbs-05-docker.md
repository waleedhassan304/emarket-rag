# WBS-05: Docker & Docker Compose

**Scope**: Multi-stage Dockerfile for the Django application, Docker Compose orchestration of all services, Nginx reverse proxy, health checks, volumes, networking, and environment management.

---

## Architecture — Container Stack

```
                    ┌─────────────────────┐
                    │     Nginx (:80)      │
                    │   reverse proxy +    │
                    │   static files       │
                    └─────────┬───────────┘
                              │
                    ┌─────────▼───────────┐
                    │  Django / Gunicorn   │
                    │      (:8000)         │
                    └──┬──────┬───────────┘
                       │      │
          ┌────────────┤      ├────────────────┐
          │            │      │                │
  ┌───────▼──────┐  ┌──▼─────▼──┐  ┌──────────▼────────┐
  │  PgBouncer   │  │   Redis    │  │  Celery Worker    │
  │   (:6432)    │  │  (:6379)   │  │  (async tasks)    │
  └───────┬──────┘  └────────────┘  └───────────────────┘
          │                                    
  ┌───────▼──────┐              ┌──────────────────────┐
  │  PostgreSQL  │              │    Celery Beat        │
  │   (:5432)    │              │  (periodic scheduler) │
  │              │              └──────────────────────┘
  └──────────────┘                     
                                ┌──────────────────────┐
                                │   Flower (:5555)      │
                                │  (task monitoring)    │
                                └──────────────────────┘
```

---

## 1. Multi-Stage Dockerfile

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 1.1 | Create `Dockerfile` | Multi-stage build: `builder` stage (install deps) → `production` stage (copy only needed files). Base: `python:3.11-slim-bookworm`. | — | 30m |
| 1.2 | `.dockerignore` | Exclude: `.git`, `__pycache__`, `*.pyc`, `.env*`, `node_modules`, `docker/`, `docs/`, `.agents/`, `.kiro/`, `*.md`, `backups/`, `.vscode/` | 1.1 | 5m |
| 1.3 | Non-root user | Create `pulse` user (UID 1000) in Dockerfile. Run application as non-root. | 1.1 | 5m |
| 1.4 | System dependencies | `build-essential`, `libpq-dev`, `curl` (for health checks) | 1.1 | 5m |
| 1.5 | Entrypoint script | `docker/entrypoint.sh`: wait for DB, run migrations, collect static, then exec the CMD | 1.1 | 15m |

### Dockerfile
```dockerfile
# ============================================================
# Stage 1: Builder — install Python dependencies
# ============================================================
FROM python:3.11-slim-bookworm AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install system dependencies for building Python packages
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies
COPY requirements/ requirements/
RUN pip install --no-cache-dir --prefix=/install -r requirements/prod.txt

# ============================================================
# Stage 2: Production — lean runtime image
# ============================================================
FROM python:3.11-slim-bookworm AS production

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DJANGO_SETTINGS_MODULE=pulse.settings.production

WORKDIR /app

# Install runtime-only system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Create non-root user
RUN groupadd -g 1000 pulse && \
    useradd -u 1000 -g pulse -m -s /bin/bash pulse

# Copy installed Python packages from builder
COPY --from=builder /install /usr/local

# Copy application code
COPY --chown=pulse:pulse . .

# Copy entrypoint
COPY --chown=pulse:pulse docker/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

# Collect static files (at build time for Nginx)
RUN python manage.py collectstatic --noinput 2>/dev/null || true

USER pulse

EXPOSE 8000

ENTRYPOINT ["/entrypoint.sh"]
CMD ["gunicorn", "pulse.wsgi:application", "--bind", "0.0.0.0:8000"]
```

### Entrypoint Script
```bash
#!/bin/bash
set -e

echo "Waiting for PostgreSQL..."
while ! python -c "
import psycopg
conn = psycopg.connect('${DATABASE_URL}')
conn.close()
" 2>/dev/null; do
    sleep 1
done
echo "PostgreSQL is ready."

echo "Waiting for Redis..."
while ! python -c "
import redis
r = redis.from_url('${CELERY_BROKER_URL}')
r.ping()
" 2>/dev/null; do
    sleep 1
done
echo "Redis is ready."

# Run migrations (only for web service, not workers)
if [ "$1" = "gunicorn" ]; then
    echo "Running migrations..."
    python manage.py migrate --noinput
    echo "Collecting static files..."
    python manage.py collectstatic --noinput
fi

exec "$@"
```

---

## 2. Docker Compose Configuration

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 2.1 | Create `docker-compose.yml` | Main development compose file with all services | 1.1 | 45m |
| 2.2 | Create `docker-compose.override.yml` | Dev-specific overrides: volume mounts for live reload, debug ports, relaxed resource limits | 2.1 | 15m |
| 2.3 | Create `docker-compose.prod.yml` | Production overrides: no volume mounts, resource limits, restart policies, no debug ports | 2.1 | 15m |
| 2.4 | Environment file structure | `.env.example` (committed), `.env` (gitignored, copied from example) | 2.1 | 10m |

### `docker-compose.yml`
```yaml
version: '3.9'

services:
  # ─────────────────────────────────────────────
  # PostgreSQL 16
  # ─────────────────────────────────────────────
  postgres:
    build:
      context: .
      dockerfile: docker/postgres/Dockerfile
    environment:
      POSTGRES_DB: ${POSTGRES_DB:-pulse_db}
      POSTGRES_USER: ${POSTGRES_USER:-pulse_user}
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:-pulse_dev_password}
    volumes:
      - pulse_postgres_data:/var/lib/postgresql/data
      - ./docker/postgres/postgresql.conf:/etc/postgresql/postgresql.conf
    ports:
      - "${POSTGRES_PORT:-5432}:5432"
    command: postgres -c config_file=/etc/postgresql/postgresql.conf
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U ${POSTGRES_USER:-pulse_user} -d ${POSTGRES_DB:-pulse_db}"]
      interval: 10s
      timeout: 5s
      retries: 5
      start_period: 30s
    restart: unless-stopped

  # ─────────────────────────────────────────────
  # PgBouncer — Connection Pooling
  # ─────────────────────────────────────────────
  pgbouncer:
    image: edoburu/pgbouncer:1.22.1
    environment:
      DATABASE_URL: postgres://${POSTGRES_USER:-pulse_user}:${POSTGRES_PASSWORD:-pulse_dev_password}@postgres:5432/${POSTGRES_DB:-pulse_db}
      POOL_MODE: transaction
      DEFAULT_POOL_SIZE: 100
      MAX_CLIENT_CONN: 1000
      MAX_DB_CONNECTIONS: 200
    ports:
      - "${PGBOUNCER_PORT:-6432}:6432"
    depends_on:
      postgres:
        condition: service_healthy
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -h localhost -p 6432"]
      interval: 10s
      timeout: 5s
      retries: 3
    restart: unless-stopped

  # ─────────────────────────────────────────────
  # Redis 7
  # ─────────────────────────────────────────────
  redis:
    image: redis:7-alpine
    volumes:
      - pulse_redis_data:/data
      - ./docker/redis/redis.conf:/usr/local/etc/redis/redis.conf
    ports:
      - "${REDIS_PORT:-6379}:6379"
    command: redis-server /usr/local/etc/redis/redis.conf
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 10s
      timeout: 5s
      retries: 3
    restart: unless-stopped

  # ─────────────────────────────────────────────
  # Django API (Gunicorn)
  # ─────────────────────────────────────────────
  web:
    build:
      context: .
      dockerfile: Dockerfile
    command: gunicorn pulse.wsgi:application --bind 0.0.0.0:8000 --workers 4 --worker-class gevent --worker-connections 2000 --timeout 120 --access-logfile - --error-logfile -
    volumes:
      - .:/app
      - pulse_static:/app/staticfiles
      - pulse_media:/app/media
    env_file: .env
    environment:
      DJANGO_SETTINGS_MODULE: pulse.settings.development
      DATABASE_URL: postgres://${POSTGRES_USER:-pulse_user}:${POSTGRES_PASSWORD:-pulse_dev_password}@pgbouncer:6432/${POSTGRES_DB:-pulse_db}
      CELERY_BROKER_URL: redis://redis:6379/0
      REDIS_URL: redis://redis:6379/2
    ports:
      - "${DJANGO_PORT:-8000}:8000"
    depends_on:
      pgbouncer:
        condition: service_healthy
      redis:
        condition: service_healthy
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8000/health/"]
      interval: 30s
      timeout: 10s
      retries: 3
      start_period: 40s
    restart: unless-stopped

  # ─────────────────────────────────────────────
  # Celery Worker
  # ─────────────────────────────────────────────
  celery-worker:
    build:
      context: .
      dockerfile: Dockerfile
    command: celery -A pulse worker -l info -c 8 -Q default,ai_processing,notifications,scheduled_jobs,analytics --without-heartbeat --without-gossip --without-mingle
    volumes:
      - .:/app
    env_file: .env
    environment:
      DJANGO_SETTINGS_MODULE: pulse.settings.development
      DATABASE_URL: postgres://${POSTGRES_USER:-pulse_user}:${POSTGRES_PASSWORD:-pulse_dev_password}@pgbouncer:6432/${POSTGRES_DB:-pulse_db}
      CELERY_BROKER_URL: redis://redis:6379/0
      REDIS_URL: redis://redis:6379/2
    depends_on:
      pgbouncer:
        condition: service_healthy
      redis:
        condition: service_healthy
    restart: unless-stopped
    deploy:
      resources:
        limits:
          memory: 2G

  # ─────────────────────────────────────────────
  # Celery Beat (single instance)
  # ─────────────────────────────────────────────
  celery-beat:
    build:
      context: .
      dockerfile: Dockerfile
    command: celery -A pulse beat -l info --scheduler django_celery_beat.schedulers:DatabaseScheduler
    volumes:
      - .:/app
    env_file: .env
    environment:
      DJANGO_SETTINGS_MODULE: pulse.settings.development
      DATABASE_URL: postgres://${POSTGRES_USER:-pulse_user}:${POSTGRES_PASSWORD:-pulse_dev_password}@pgbouncer:6432/${POSTGRES_DB:-pulse_db}
      CELERY_BROKER_URL: redis://redis:6379/0
      REDIS_URL: redis://redis:6379/2
    depends_on:
      pgbouncer:
        condition: service_healthy
      redis:
        condition: service_healthy
    restart: unless-stopped
    deploy:
      replicas: 1

  # ─────────────────────────────────────────────
  # Flower (Celery monitoring)
  # ─────────────────────────────────────────────
  flower:
    image: mher/flower:2.0
    command: celery --broker=redis://redis:6379/0 flower --port=5555 --persistent=True --db=flower.db
    ports:
      - "${FLOWER_PORT:-5555}:5555"
    depends_on:
      - redis
    restart: unless-stopped

  # ─────────────────────────────────────────────
  # Nginx (reverse proxy + static files)
  # ─────────────────────────────────────────────
  nginx:
    image: nginx:1.25-alpine
    volumes:
      - ./docker/nginx/nginx.conf:/etc/nginx/nginx.conf:ro
      - ./docker/nginx/conf.d/:/etc/nginx/conf.d/:ro
      - pulse_static:/var/www/static:ro
      - pulse_media:/var/www/media:ro
    ports:
      - "${NGINX_PORT:-80}:80"
    depends_on:
      web:
        condition: service_healthy
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost/health/"]
      interval: 30s
      timeout: 10s
      retries: 3
    restart: unless-stopped

volumes:
  pulse_postgres_data:
    driver: local
  pulse_redis_data:
    driver: local
  pulse_static:
    driver: local
  pulse_media:
    driver: local

networks:
  default:
    name: pulse_network
    driver: bridge
```

---

## 3. Nginx Configuration

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 3.1 | Create `docker/nginx/nginx.conf` | Main Nginx config: worker_processes auto, worker_connections 4096, gzip, security headers | — | 20m |
| 3.2 | Create `docker/nginx/conf.d/pulse.conf` | Server block: proxy to Gunicorn, serve static/media, rate limiting, health check passthrough | 3.1 | 20m |

### `docker/nginx/conf.d/pulse.conf`
```nginx
upstream django {
    server web:8000;
    keepalive 32;
}

# Rate limiting zones
limit_req_zone $binary_remote_addr zone=api:10m rate=30r/s;
limit_req_zone $binary_remote_addr zone=auth:10m rate=10r/m;

server {
    listen 80;
    server_name _;

    client_max_body_size 20M;

    # Security headers
    add_header X-Content-Type-Options "nosniff" always;
    add_header X-Frame-Options "DENY" always;
    add_header X-XSS-Protection "1; mode=block" always;
    add_header Referrer-Policy "strict-origin-when-cross-origin" always;

    # Gzip
    gzip on;
    gzip_types text/plain application/json application/javascript text/css;
    gzip_min_length 1000;

    # Static files (served directly by Nginx)
    location /static/ {
        alias /var/www/static/;
        expires 30d;
        add_header Cache-Control "public, immutable";
        access_log off;
    }

    # Media files
    location /media/ {
        alias /var/www/media/;
        expires 7d;
        access_log off;
    }

    # Health check (no rate limit)
    location /health/ {
        proxy_pass http://django;
        proxy_set_header Host $host;
        access_log off;
    }

    # Auth endpoints (strict rate limit)
    location /api/v1/identity/auth/ {
        limit_req zone=auth burst=5 nodelay;
        proxy_pass http://django;
        include /etc/nginx/conf.d/proxy_params.conf;
    }

    # API endpoints
    location /api/ {
        limit_req zone=api burst=50 nodelay;
        proxy_pass http://django;
        include /etc/nginx/conf.d/proxy_params.conf;
    }

    # Swagger / ReDoc (no rate limit)
    location /api/docs/ {
        proxy_pass http://django;
        include /etc/nginx/conf.d/proxy_params.conf;
    }

    # Django admin
    location /admin/ {
        limit_req zone=auth burst=5 nodelay;
        proxy_pass http://django;
        include /etc/nginx/conf.d/proxy_params.conf;
    }

    # Default — proxy to Django
    location / {
        proxy_pass http://django;
        include /etc/nginx/conf.d/proxy_params.conf;
    }
}
```

---

## 4. Docker Directory Structure

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 4.1 | Create directory tree | All Docker config files in `docker/` subdirectory | — | 10m |

```
docker/
├── entrypoint.sh              # Django container entrypoint
├── nginx/
│   ├── nginx.conf             # Main Nginx config
│   └── conf.d/
│       ├── pulse.conf         # Server block
│       └── proxy_params.conf  # Shared proxy headers
├── postgres/
│   ├── Dockerfile             # PostgreSQL custom image
│   ├── init/
│   │   ├── 01-create-extensions.sql
│   │   └── 02-configure-rls.sql
│   └── postgresql.conf        # Tuned PostgreSQL config
└── redis/
    └── redis.conf             # Redis configuration
```

---

## 5. Environment Management

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 5.1 | Create `.env.example` | All env vars with safe defaults and documentation | — | 15m |
| 5.2 | Document env vars | Table of all environment variables with descriptions | 5.1 | 10m |

### `.env.example`
```bash
# ─── Django ───
DJANGO_SETTINGS_MODULE=pulse.settings.development
SECRET_KEY=change-me-to-a-real-secret-key
DEBUG=True
ALLOWED_HOSTS=localhost,127.0.0.1

# ─── Database ───
POSTGRES_DB=pulse_db
POSTGRES_USER=pulse_user
POSTGRES_PASSWORD=pulse_dev_password
DATABASE_URL=postgres://pulse_user:pulse_dev_password@pgbouncer:6432/pulse_db

# ─── Redis ───
CELERY_BROKER_URL=redis://redis:6379/0
CELERY_RESULT_BACKEND=django-db
REDIS_URL=redis://redis:6379/2

# ─── Celery ───
CELERY_WORKER_CONCURRENCY=8

# ─── Gunicorn ───
GUNICORN_WORKERS=4
GUNICORN_WORKER_CLASS=gevent
GUNICORN_WORKER_CONNECTIONS=2000

# ─── Ports (host mapping) ───
DJANGO_PORT=8000
POSTGRES_PORT=5432
PGBOUNCER_PORT=6432
REDIS_PORT=6379
NGINX_PORT=80
FLOWER_PORT=5555

# ─── Stripe (placeholder) ───
STRIPE_SECRET_KEY=sk_test_xxx
STRIPE_PUBLISHABLE_KEY=pk_test_xxx
STRIPE_WEBHOOK_SECRET=whsec_xxx
PLATFORM_FEE_PERCENTAGE=5.0

# ─── Sentry ───
SENTRY_DSN=

# ─── Flower ───
FLOWER_BASIC_AUTH=admin:flower_password
```

---

## 6. Health Checks & Readiness

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 6.1 | PostgreSQL health check | `pg_isready` command in Docker health check | 2.1 | 5m |
| 6.2 | Redis health check | `redis-cli ping` in Docker health check | 2.1 | 5m |
| 6.3 | PgBouncer health check | `pg_isready -p 6432` in Docker health check | 2.1 | 5m |
| 6.4 | Django health check | `curl http://localhost:8000/health/` — checks DB, Redis, Celery | 2.1 | 5m |
| 6.5 | Nginx health check | `curl http://localhost/health/` — proxied to Django | 2.1 | 5m |
| 6.6 | Service dependency ordering | `depends_on` with `condition: service_healthy` ensures correct startup order | 6.1-6.5 | 10m |

### Startup Order
```
PostgreSQL → PgBouncer → Redis → Django (web) → Celery Worker → Celery Beat → Nginx → Flower
```

---

## 7. Development Workflow Commands

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 7.1 | `Makefile` — Docker commands | `make docker-up`, `make docker-down`, `make docker-build`, `make docker-logs`, `make docker-shell`, `make docker-restart` | 2.1 | 15m |
| 7.2 | `Makefile` — Django commands | `make migrate`, `make makemigrations`, `make createsuperuser`, `make shell`, `make test`, `make lint` | 7.1 | 10m |

### Makefile Snippet
```makefile
.PHONY: docker-up docker-down docker-build docker-logs

docker-up:
	docker compose up -d

docker-down:
	docker compose down

docker-build:
	docker compose build --no-cache

docker-logs:
	docker compose logs -f

docker-shell:
	docker compose exec web bash

migrate:
	docker compose exec web python manage.py migrate

makemigrations:
	docker compose exec web python manage.py makemigrations

createsuperuser:
	docker compose exec web python manage.py createsuperuser

shell:
	docker compose exec web python manage.py shell_plus

test:
	docker compose exec web python manage.py test --verbosity=2

lint:
	docker compose exec web ruff check .
```

---

## 8. Testing & Verification

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 8.1 | Docker build test | Verify multi-stage Dockerfile builds successfully. Verify image size is optimised (<500MB). Verify non-root user is active. Verify `.dockerignore` excludes expected files. | 1.1–1.5 | 3h |
| 8.2 | Docker Compose full stack test | `docker compose up --build` — all 8 services start. Verify health checks pass for all services. Test `docker compose down && docker compose up` (data persistence via volumes). | 2.1–2.4 | 4h |
| 8.3 | Entrypoint script test | Test DB wait loop (start Django before Postgres — verify it waits). Test Redis wait loop. Test migration runs on `gunicorn` CMD but not on `celery` CMD. Test collectstatic. | 1.5 | 3h |
| 8.4 | Nginx proxy test | Verify static files served directly by Nginx (check response headers). Verify API requests proxied to Django. Verify rate limiting works (flood `/api/v1/identity/auth/` — expect 429). Verify security headers present. | 3.1–3.2 | 4h |
| 8.5 | Network & service isolation test | Verify services can communicate within `pulse_network`. Verify PostgreSQL NOT accessible from outside Docker (only via PgBouncer). Verify internal ports not exposed to host (only mapped ports). | 2.1 | 3h |
| 8.6 | Volume persistence test | Stop and remove containers (`docker compose down`). Restart (`docker compose up`). Verify PostgreSQL data persists. Verify Redis data persists. Verify static/media files persist. | 2.1 | 2h |
| 8.7 | Environment variable test | Test with missing `.env` — verify sensible defaults. Test with production overrides. Test `.env.example` contains all required vars. | 5.1–5.2 | 2h |
| 8.8 | Dev vs prod compose test | Test `docker compose -f docker-compose.yml -f docker-compose.prod.yml up` — verify no volume mounts, resource limits applied, debug ports closed. | 2.2, 2.3 | 3h |
| 8.9 | Makefile command test | Test all Makefile targets execute correctly: `make docker-up`, `make migrate`, `make test`, `make lint`, etc. | 7.1–7.2 | 2h |
| 8.10 | Cross-platform test | Test Docker setup on macOS and Linux (or WSL2). Verify no Windows-specific path issues. Document any platform-specific notes. | All | 3h |
| 8.11 | Code review & documentation | Review all Dockerfiles, Compose files, Nginx config for best practices and security. Write Docker operations runbook. Document troubleshooting guide. | All | 4h |

---

## Summary

| Phase | Tasks | Estimated Time |
|-------|-------|---------------|
| Dockerfile & entrypoint | 1.1–1.5 | 0.5 day |
| Docker Compose (all envs) | 2.1–2.4 | 1 day |
| Nginx configuration | 3.1–3.2 | 0.5 day |
| Directory, env & health checks | 4.1, 5.1–5.2, 6.1–6.6 | 0.5 day |
| Dev workflow & Makefile | 7.1–7.2 | 0.5 day |
| Testing & verification | 8.1–8.10 | 2.5 days |
| Code review & docs | 8.11 | 0.5 day |
| **Total** | **34 tasks** | **~6 days (5–7 days)** |
