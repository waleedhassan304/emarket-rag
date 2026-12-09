# Implementation Plan: Docker & Docker Compose Infrastructure

## Overview

Implement the complete Docker infrastructure for Pulse LMS: a multi-stage Dockerfile producing a lean production image (<500MB), entrypoint script with dependency waiting, Nginx reverse proxy with rate limiting and security headers, Docker Compose orchestration (dev + prod profiles), environment variable documentation, and Makefile expansion with Docker-wrapped commands.

## Tasks

- [x] 1. Docker Build Files
  - [x] 1.1 Create `Dockerfile` (multi-stage build)
    - Stage 1 (builder): python:3.12-slim, install build-essential + libpq-dev, pip install --prefix=/install from requirements.txt
    - Stage 2 (production): python:3.12-slim, install libpq5 + postgresql-client + redis-tools + curl, create pulse user (UID 1000, GID 1000)
    - Copy /install from builder, copy app source, copy entrypoint.sh, set USER pulse
    - EXPOSE 8000, ENTRYPOINT /entrypoint.sh, CMD gunicorn with 4 workers / 2 threads / 120s timeout
    - Acceptance: `docker build .` succeeds, image <500MB, runs as non-root user `pulse`
    - _Requirements: AC1, AC2_

  - [x] 1.2 Create `.dockerignore`
    - Exclude: .git, __pycache__, *.pyc, *.pyo, .env, .env.*, node_modules, docker/, .agents/, .kiro/, *.md, backups/, .vscode/, .idea/, *.egg-info, .pytest_cache, .coverage, htmlcov/, graphify-out/, .venv/, venv/
    - Keep: !.env.example, !requirements.txt
    - Acceptance: build context excludes all listed paths, image doesn't contain dev artifacts
    - _Requirements: AC3_

- [x] 2. Entrypoint Script
  - [x] 2.1 Create `docker/entrypoint.sh`
    - pg_isready loop waiting for DB_HOST:DB_PORT with 2s retry
    - redis-cli ping loop waiting for REDIS_HOST:REDIS_PORT with 2s retry
    - Conditional block: if $1 == "gunicorn" → run migrate --noinput + collectstatic --noinput
    - exec "$@" to replace shell with CMD process
    - Set file as executable (chmod +x)
    - Acceptance: script waits for DB/Redis, runs migrations only for gunicorn CMD, celery workers skip migrations
    - _Requirements: AC4, AC5_

- [x] 3. Nginx Configuration
  - [x] 3.1 Create `docker/nginx/nginx.conf` (main config)
    - worker_processes auto, worker_connections 1024
    - client_max_body_size 50M, sendfile on, tcp_nopush on
    - Rate limiting zones: api (30r/s), auth (10r/m) using $binary_remote_addr
    - Include /etc/nginx/conf.d/*.conf
    - Acceptance: valid nginx config, rate limit zones defined
    - _Requirements: AC10_

  - [x] 3.2 Create `docker/nginx/conf.d/pulse.conf` (server block)
    - Upstream `django` pointing to web:8000
    - /static/ → alias /app/staticfiles/ with 30d cache
    - /media/ → alias /app/media/ with 7d cache
    - /api/(v[0-9]+/)?(auth|token)/ → proxy to django with auth rate limit (burst=5)
    - /api/ → proxy to django with api rate limit (burst=50)
    - /admin/ → proxy to django with api rate limit (burst=20)
    - /api/docs/ → proxy to django with api rate limit (burst=10)
    - /health/ → proxy to django (no rate limit)
    - Acceptance: static/media served directly, API/admin/docs proxied, rate limits applied
    - _Requirements: AC8, AC9, AC10_

  - [x] 3.3 Create `docker/nginx/conf.d/proxy_params.conf` (proxy headers + security)
    - Proxy headers: Host, X-Real-IP, X-Forwarded-For, X-Forwarded-Proto, proxy_redirect off
    - Security headers: X-Content-Type-Options nosniff, X-Frame-Options DENY, X-XSS-Protection "1; mode=block", Referrer-Policy strict-origin-when-cross-origin
    - Acceptance: all 4 security headers present on proxied responses
    - _Requirements: AC11_

- [x] 4. Checkpoint - Verify build files
  - Ensure `docker build .` succeeds from pulse-api/ directory
  - Verify image size <500MB with `docker images`
  - Verify user: `docker run --rm <image> whoami` returns `pulse`
  - Ask the user if questions arise.

- [x] 5. Docker Compose Updates
  - [x] 5.1 Add `web` service to `docker-compose.yml`
    - build: ., env_file: .env, expose 8000
    - Volumes: pulse_static_data:/app/staticfiles, pulse_media_data:/app/media
    - depends_on postgres (service_healthy) + redis (service_healthy)
    - Healthcheck: curl -f http://localhost:8000/health/ (interval 30s, timeout 10s, retries 3, start_period 40s)
    - restart: unless-stopped
    - Acceptance: web service builds and starts, health check passes
    - _Requirements: AC6, AC7_

  - [x] 5.2 Add `nginx` service to `docker-compose.yml`
    - image: nginx:alpine, port ${NGINX_PORT:-80}:80
    - Volumes: nginx.conf:ro, conf.d:ro, pulse_static_data:/app/staticfiles:ro, pulse_media_data:/app/media:ro
    - depends_on web (service_healthy)
    - Healthcheck: curl -f http://localhost:80/health/ (interval 30s, timeout 10s, retries 3)
    - restart: unless-stopped
    - Acceptance: nginx starts, proxies to web, serves static files
    - _Requirements: AC6, AC7, AC8, AC9_

  - [x] 5.3 Add `pulse_static_data` and `pulse_media_data` volumes to `docker-compose.yml`
    - Append to existing volumes section
    - Acceptance: volumes persist across docker compose down/up
    - _Requirements: AC16_

- [x] 6. Docker Compose Override Files
  - [x] 6.1 Create `docker-compose.override.yml` (dev)
    - web: volume mount .:/app, DJANGO_SETTINGS_MODULE=pulse.settings.development, gunicorn --reload with 2 workers
    - celery-worker: volume mount .:/app, DJANGO_SETTINGS_MODULE=pulse.settings.development
    - celery-beat: volume mount .:/app, DJANGO_SETTINGS_MODULE=pulse.settings.development
    - Acceptance: code changes reflect immediately without rebuild, dev settings active
    - _Requirements: AC12_

  - [x] 6.2 Create `docker-compose.prod.yml` (production)
    - web: DJANGO_SETTINGS_MODULE=pulse.settings.production, resource limits (2 CPU, 1G mem), restart always
    - nginx: resource limits (1 CPU, 256M mem), restart always
    - celery-worker: volumes: [] (no mounts), resource limits (2 CPU, 2G mem), restart always
    - celery-beat: volumes: [] (no mounts), resource limits (0.5 CPU, 256M mem), restart always
    - postgres + redis: restart always
    - Acceptance: no volume mounts, resource limits enforced, restart policies set
    - _Requirements: AC13_

- [x] 7. Environment & Makefile
  - [x] 7.1 Update `.env.example` with Docker-related variables
    - Add: GUNICORN_WORKERS=4, GUNICORN_THREADS=2, GUNICORN_TIMEOUT=120, NGINX_PORT=80
    - Add: DB_HOST=postgres, DB_PORT=5432, DB_USER=pulse
    - Add: REDIS_HOST=redis, REDIS_PORT=6379
    - Add: STATIC_ROOT=/app/staticfiles, MEDIA_ROOT=/app/media
    - Acceptance: all new vars documented with safe defaults
    - _Requirements: AC14_

  - [x] 7.2 Expand `Makefile` with Docker-wrapped commands
    - Docker lifecycle: docker-build, docker-up, docker-down, docker-restart, docker-logs, docker-shell
    - Docker-wrapped Django: migrate, makemigrations, createsuperuser, shell, test, lint (all via `docker compose exec web`)
    - Production: docker-prod-up, docker-prod-build (using -f docker-compose.yml -f docker-compose.prod.yml)
    - Replace existing basic targets with Docker-wrapped versions
    - Acceptance: all Makefile targets listed in requirements are present and functional
    - _Requirements: AC15_

- [x] 8. Final checkpoint - Full stack verification
  - Ensure `docker compose config` validates without errors
  - Ensure `docker compose build` completes successfully
  - Ensure `docker compose up -d` starts all services (postgres, pgbouncer, redis, celery-worker, celery-beat, flower, web, nginx)
  - Verify health checks pass within 60 seconds
  - Verify `curl http://localhost/health/` returns 200 (proxied through nginx)
  - Verify `curl http://localhost/static/` serves files directly from nginx
  - Ask the user if questions arise.

## Notes

- Each task references specific acceptance criteria from requirements.md for traceability
- Checkpoints ensure incremental validation of build and runtime behavior
- No property-based tests — this is an infrastructure/configuration feature with no pure functions to test
- The design has no Correctness Properties section; validation is via smoke/integration tests
- Existing celery-worker and celery-beat services already `build: .` — they'll automatically use the new Dockerfile and entrypoint (migrations skipped since their CMD isn't gunicorn)
- The `/health/` endpoint must exist in Django before nginx healthcheck will pass — verify `apps/core/views.py` has a health endpoint

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "1.2", "3.1", "3.3"] },
    { "id": 1, "tasks": ["2.1", "3.2"] },
    { "id": 2, "tasks": ["5.1", "5.2", "5.3"] },
    { "id": 3, "tasks": ["6.1", "6.2", "7.1"] },
    { "id": 4, "tasks": ["7.2"] }
  ]
}
```
