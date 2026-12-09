# Design: Docker & Docker Compose Infrastructure

**Spec ID:** wbs-05-docker
**Date:** 2025-06-30
**Status:** Draft

## Overview

This design covers the complete Docker infrastructure for the Pulse LMS Django application. The approach uses a multi-stage Dockerfile (builder → production) to produce a lean image (<500MB), an entrypoint script with dependency waiting, Nginx as a reverse proxy with rate limiting and security headers, and Docker Compose orchestration across dev and production profiles.

**Key Technical Decisions:**
- Python 3.12-slim as the base image (balances size vs compatibility)
- Multi-stage build: `builder` stage installs dependencies, `production` stage copies only what's needed
- Non-root user `pulse` (UID 1000) for security
- Gunicorn with 4 workers × 2 threads per worker (suitable for IO-bound Django apps)
- Nginx Alpine for reverse proxy (minimal footprint, serves static/media directly)
- `pg_isready` + `redis-cli ping` loops in entrypoint for dependency readiness
- Single `requirements.txt` install (no split requirements files)

## Database Changes

No database schema changes. The entrypoint script conditionally runs `python manage.py migrate` when the container CMD is `gunicorn`.

## API Changes

No API endpoint changes. Nginx proxies existing endpoints:
- `/api/` → Django (gunicorn)
- `/admin/` → Django (gunicorn)
- `/api/docs/` → Django (gunicorn)

## Celery Tasks

No Celery task changes. Existing `celery-worker` and `celery-beat` services continue using the same Docker image but with different CMD (bypassing migration in entrypoint).

## Elasticsearch Changes

None.

## Integration Changes

None. External service integrations (Stripe, etc.) are unaffected by the containerization layer.

## Permissions & Auth

No changes to authentication or permissions. The Nginx layer adds security headers but does not modify Django's auth pipeline.

## Backend Changes

### 1. Dockerfile (multi-stage)

Location: `pulse-api/Dockerfile`

```dockerfile
# Stage 1: Builder
FROM python:3.12-slim AS builder

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

# Stage 2: Production
FROM python:3.12-slim AS production

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/install/bin:$PATH" \
    PYTHONPATH="/install/lib/python3.12/site-packages"

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    postgresql-client \
    redis-tools \
    curl \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd -g 1000 pulse \
    && useradd -u 1000 -g pulse -m -s /bin/bash pulse

COPY --from=builder /install /install
COPY . .
COPY docker/entrypoint.sh /entrypoint.sh

RUN chmod +x /entrypoint.sh \
    && chown -R pulse:pulse /app

USER pulse

EXPOSE 8000

ENTRYPOINT ["/entrypoint.sh"]
CMD ["gunicorn", "pulse.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "4", "--threads", "2", "--timeout", "120"]
```

**Design Rationale:**
- `build-essential` + `libpq-dev` only needed at build time (psycopg compilation)
- Production stage needs only `libpq5` runtime lib, `postgresql-client` (for `pg_isready`), and `redis-tools` (for `redis-cli`)
- `--prefix=/install` keeps pip output isolated for clean copy
- Non-root user created before `USER` directive

### 2. .dockerignore

Location: `pulse-api/.dockerignore`

```
.git
__pycache__
*.pyc
*.pyo
.env
.env.*
!.env.example
node_modules
docker/
.agents/
.kiro/
*.md
!requirements.txt
backups/
.vscode/
.idea/
*.egg-info
.pytest_cache
.coverage
htmlcov/
graphify-out/
.venv/
venv/
```

**Rationale:** Exclude everything not needed in the image to minimize build context transfer time and final image size.

### 3. docker/entrypoint.sh

Location: `pulse-api/docker/entrypoint.sh`

```bash
#!/bin/bash
set -e

# Wait for PostgreSQL
echo "Waiting for PostgreSQL..."
until pg_isready -h "${DB_HOST:-postgres}" -p "${DB_PORT:-5432}" -U "${DB_USER:-pulse}" -q; do
  echo "PostgreSQL not ready, retrying in 2s..."
  sleep 2
done
echo "PostgreSQL is ready."

# Wait for Redis
echo "Waiting for Redis..."
until redis-cli -h "${REDIS_HOST:-redis}" -p "${REDIS_PORT:-6379}" ping | grep -q PONG; do
  echo "Redis not ready, retrying in 2s..."
  sleep 2
done
echo "Redis is ready."

# Run migrations and collectstatic only for gunicorn (web) process
if [ "$1" = "gunicorn" ]; then
  echo "Running migrations..."
  python manage.py migrate --noinput

  echo "Collecting static files..."
  python manage.py collectstatic --noinput
fi

exec "$@"
```

**Design Rationale:**
- `pg_isready` is a lightweight PostgreSQL check (no full connection needed)
- `redis-cli ping` validates Redis availability
- Migrations run only when CMD starts with `gunicorn` — celery workers/beat skip this
- `exec "$@"` replaces the shell process with the actual CMD (proper signal handling)

### 4. Nginx Configuration

#### 4a. docker/nginx/nginx.conf (main config)

```nginx
user nginx;
worker_processes auto;
error_log /var/log/nginx/error.log warn;
pid /var/run/nginx.pid;

events {
    worker_connections 1024;
}

http {
    include /etc/nginx/mime.types;
    default_type application/octet-stream;

    log_format main '$remote_addr - $remote_user [$time_local] "$request" '
                    '$status $body_bytes_sent "$http_referer" '
                    '"$http_user_agent" "$http_x_forwarded_for"';

    access_log /var/log/nginx/access.log main;

    sendfile on;
    tcp_nopush on;
    tcp_nodelay on;
    keepalive_timeout 65;
    types_hash_max_size 2048;
    client_max_body_size 50M;

    # Rate limiting zones
    limit_req_zone $binary_remote_addr zone=api:10m rate=30r/s;
    limit_req_zone $binary_remote_addr zone=auth:10m rate=10r/m;

    include /etc/nginx/conf.d/*.conf;
}
```

#### 4b. docker/nginx/conf.d/pulse.conf (server block)

```nginx
upstream django {
    server web:8000;
}

server {
    listen 80;
    server_name _;

    # Security headers
    include /etc/nginx/conf.d/proxy_params.conf;

    # Static files (served directly by Nginx)
    location /static/ {
        alias /app/staticfiles/;
        expires 30d;
        add_header Cache-Control "public, immutable";
    }

    # Media files (served directly by Nginx)
    location /media/ {
        alias /app/media/;
        expires 7d;
        add_header Cache-Control "public";
    }

    # Auth endpoints (stricter rate limit)
    location ~ ^/api/(v[0-9]+/)?(auth|token)/ {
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

    # Admin panel
    location /admin/ {
        limit_req zone=api burst=20 nodelay;
        proxy_pass http://django;
        include /etc/nginx/conf.d/proxy_params.conf;
    }

    # API docs (Swagger/ReDoc)
    location /api/docs/ {
        limit_req zone=api burst=10 nodelay;
        proxy_pass http://django;
        include /etc/nginx/conf.d/proxy_params.conf;
    }

    # Health check (no rate limit)
    location /health/ {
        proxy_pass http://django;
        include /etc/nginx/conf.d/proxy_params.conf;
    }
}
```

#### 4c. docker/nginx/conf.d/proxy_params.conf (shared proxy headers)

```nginx
proxy_set_header Host $host;
proxy_set_header X-Real-IP $remote_addr;
proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
proxy_set_header X-Forwarded-Proto $scheme;
proxy_redirect off;

# Security headers
add_header X-Content-Type-Options nosniff always;
add_header X-Frame-Options DENY always;
add_header X-XSS-Protection "1; mode=block" always;
add_header Referrer-Policy strict-origin-when-cross-origin always;
```

### 5. Docker Compose Updates

#### 5a. Updates to existing docker-compose.yml

Add `web` and `nginx` services, a `pulse_static_data` volume, and a `pulse_media_data` volume:

```yaml
  web:
    build: .
    env_file: .env
    volumes:
      - pulse_static_data:/app/staticfiles
      - pulse_media_data:/app/media
    expose:
      - "8000"
    depends_on:
      postgres:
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

  nginx:
    image: nginx:alpine
    ports:
      - "${NGINX_PORT:-80}:80"
    volumes:
      - ./docker/nginx/nginx.conf:/etc/nginx/nginx.conf:ro
      - ./docker/nginx/conf.d:/etc/nginx/conf.d:ro
      - pulse_static_data:/app/staticfiles:ro
      - pulse_media_data:/app/media:ro
    depends_on:
      web:
        condition: service_healthy
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:80/health/"]
      interval: 30s
      timeout: 10s
      retries: 3
    restart: unless-stopped
```

Update `celery-worker` and `celery-beat` to use the entrypoint (they already `build: .` and will get the new Dockerfile/entrypoint). Their CMD does not start with `gunicorn`, so migrations are skipped.

Add to volumes section:
```yaml
  pulse_static_data:
  pulse_media_data:
```

#### 5b. docker-compose.override.yml (dev)

Location: `pulse-api/docker-compose.override.yml`

```yaml
services:
  web:
    volumes:
      - .:/app
      - pulse_static_data:/app/staticfiles
      - pulse_media_data:/app/media
    environment:
      - DJANGO_SETTINGS_MODULE=pulse.settings.development
    command: gunicorn pulse.wsgi:application --bind 0.0.0.0:8000 --workers 2 --threads 1 --reload

  celery-worker:
    volumes:
      - .:/app
    environment:
      - DJANGO_SETTINGS_MODULE=pulse.settings.development

  celery-beat:
    volumes:
      - .:/app
    environment:
      - DJANGO_SETTINGS_MODULE=pulse.settings.development
```

**Rationale:** Volume mount `.:/app` enables live code reload. `--reload` flag on gunicorn detects file changes. Reduced workers for dev (less resource usage).

#### 5c. docker-compose.prod.yml (production)

Location: `pulse-api/docker-compose.prod.yml`

```yaml
services:
  web:
    environment:
      - DJANGO_SETTINGS_MODULE=pulse.settings.production
    deploy:
      resources:
        limits:
          cpus: "2.0"
          memory: 1G
        reservations:
          cpus: "0.5"
          memory: 512M
      restart_policy:
        condition: on-failure
        delay: 5s
        max_attempts: 3
    restart: always

  nginx:
    deploy:
      resources:
        limits:
          cpus: "1.0"
          memory: 256M
        reservations:
          cpus: "0.25"
          memory: 128M
      restart_policy:
        condition: on-failure
        delay: 5s
        max_attempts: 3
    restart: always

  celery-worker:
    volumes: []
    environment:
      - DJANGO_SETTINGS_MODULE=pulse.settings.production
    deploy:
      resources:
        limits:
          cpus: "2.0"
          memory: 2G
        reservations:
          cpus: "0.5"
          memory: 512M
      restart_policy:
        condition: on-failure
        delay: 5s
        max_attempts: 3
    restart: always

  celery-beat:
    volumes: []
    environment:
      - DJANGO_SETTINGS_MODULE=pulse.settings.production
    deploy:
      resources:
        limits:
          cpus: "0.5"
          memory: 256M
        reservations:
          cpus: "0.25"
          memory: 128M
      restart_policy:
        condition: on-failure
        delay: 5s
        max_attempts: 3
    restart: always

  postgres:
    restart: always

  redis:
    restart: always
```

**Rationale:** Production removes volume mounts (code baked into image), adds resource limits to prevent runaway processes, and uses `restart: always` for resilience.

### 6. .env.example Updates

Additional variables to add:

```dotenv
# Docker / Gunicorn
GUNICORN_WORKERS=4
GUNICORN_THREADS=2
GUNICORN_TIMEOUT=120
NGINX_PORT=80

# Database connection (used by entrypoint wait loop)
DB_HOST=postgres
DB_PORT=5432
DB_USER=pulse
POSTGRES_DB=pulse
POSTGRES_USER=pulse
POSTGRES_PASSWORD=pulse

# Redis connection (used by entrypoint wait loop)
REDIS_HOST=redis
REDIS_PORT=6379

# Static/Media
STATIC_ROOT=/app/staticfiles
MEDIA_ROOT=/app/media
```

### 7. Makefile Expansion

New targets to add to the existing Makefile:

```makefile
# === Docker Commands ===
docker-build:
	docker compose build

docker-up:
	docker compose up -d

docker-down:
	docker compose down

docker-restart:
	docker compose restart

docker-logs:
	docker compose logs -f

docker-shell:
	docker compose exec web bash

# === Docker-Wrapped Django Commands ===
migrate:
	docker compose exec web python manage.py migrate

makemigrations:
	docker compose exec web python manage.py makemigrations

createsuperuser:
	docker compose exec web python manage.py createsuperuser

shell:
	docker compose exec web python manage.py shell_plus

test:
	docker compose exec web pytest

lint:
	docker compose exec web ruff check .

# === Production ===
docker-prod-up:
	docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d

docker-prod-build:
	docker compose -f docker-compose.yml -f docker-compose.prod.yml build
```

**Rationale:** Makefile wraps Docker commands so devs use `make migrate` instead of `docker compose exec web python manage.py migrate`. Production targets explicitly compose the prod override file.

### 8. File Structure Summary

```
pulse-api/
├── Dockerfile                          # NEW - multi-stage build
├── .dockerignore                       # NEW - build context exclusions
├── docker/
│   ├── entrypoint.sh                   # NEW - dependency wait + conditional migrate
│   ├── nginx/
│   │   ├── nginx.conf                  # NEW - main nginx config
│   │   └── conf.d/
│   │       ├── pulse.conf              # NEW - server block
│   │       └── proxy_params.conf       # NEW - shared proxy headers
│   ├── postgres/                       # EXISTS - unchanged
│   ├── pgbouncer/                      # EXISTS - unchanged
│   └── redis/                          # EXISTS - unchanged
├── docker-compose.yml                  # UPDATE - add web + nginx services
├── docker-compose.override.yml         # NEW - dev overrides
├── docker-compose.prod.yml             # NEW - production overrides
├── .env.example                        # UPDATE - add new vars
└── Makefile                            # UPDATE - add Docker-wrapped targets
```

## Testing Strategy

Since this feature is infrastructure configuration (Dockerfiles, Compose files, Nginx configs, shell scripts), property-based testing is not applicable. The feature is validated through:

**Smoke Tests (manual/CI):**
- `docker compose build` completes without errors
- `docker compose up` starts all 8 services
- All health checks pass within 60 seconds
- `curl http://localhost/health/` returns 200
- `curl http://localhost/api/` proxies to Django
- `curl http://localhost/static/` serves files directly
- Image size check: `docker images | grep pulse` shows <500MB
- Container runs as non-root: `docker compose exec web whoami` returns `pulse`

**Integration Tests (CI pipeline):**
- Rate limiting: 31+ requests/s to `/api/` get 429 responses
- Auth rate limiting: 11+ requests/m to `/api/auth/` get 429 responses
- Security headers present on responses (X-Content-Type-Options, X-Frame-Options, X-XSS-Protection, Referrer-Policy)
- Data persistence: create data → `docker compose down` → `docker compose up` → data still present
- Entrypoint logic: celery containers do NOT run migrations (check logs)

**Why PBT does not apply:** This feature creates declarative configuration files (Dockerfile, YAML, Nginx conf, shell scripts). There are no pure functions with varying inputs to test. Validation is done through building, running, and verifying the containers behave correctly — classic integration/smoke testing territory.
